"""End to end over real HTTP: the app runs in its own process and real MCP clients connect."""

import json
import os
import socket
import subprocess
import sys
import time
from contextlib import asynccontextmanager

import httpx
import httpx2
import pytest
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from app.security import find_token
from tests.helpers import RESTAURANTS, dishes_where

BRIEF_TOOLS = {
    "search_restaurants", "get_menu", "add_to_cart", "view_cart", "preview_order", "place_order",
    "track_order", "cancel_order",
}  # fmt: skip


@pytest.fixture(scope="session")
def server(database):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    process = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port)], env=os.environ
    )
    url = f"http://127.0.0.1:{port}"
    try:
        for _ in range(100):
            try:
                httpx.get(f"{url}/api/health").raise_for_status()
                break
            except httpx.HTTPError:
                time.sleep(0.1)
        else:
            pytest.fail("the server did not start")
        yield url
    finally:
        process.terminate()
        process.wait(10)


def get_token(server, diet="nonveg", allergens=(), city="Bengaluru", budget=None) -> str:
    profile = {"diet": diet, "allergens": list(allergens), "city": city, "budget": budget}
    return httpx.post(f"{server}/api/eval/token", json=profile).json()["token"]


@asynccontextmanager
async def connect(server, token, mode="auto"):
    headers = {"Authorization": f"Bearer {token}"}
    async with httpx2.AsyncClient(headers=headers) as http:
        transport = streamable_http_client(f"{server}/mcp", http_client=http)
        async with Client(transport, mode=mode) as client:
            yield client


async def ok(client, tool, **arguments) -> dict:
    result = await client.call_tool(tool, arguments)
    assert not result.is_error, result.content[0].text
    assert json.loads(result.content[0].text) == result.structured_content
    return result.structured_content


async def refused(client, tool, **arguments) -> str:
    result = await client.call_tool(tool, arguments)
    assert result.is_error, result.structured_content
    assert "Error executing" not in result.content[0].text
    return result.content[0].text


@pytest.mark.parametrize("mode", ["auto", "legacy", "2026-07-28"])
async def test_a_whole_order_with_old_and_new_clients(server, mode):
    async with connect(server, get_token(server, "veg", ["peanut"], budget=500), mode) as client:
        found = await ok(
            client, "search_restaurants", max_price=300, min_spice=3, max_eta_minutes=30
        )
        dish = found["restaurants"][0]["dishes"][0]
        await ok(client, "add_to_cart", dish_id=dish["id"], max_total=300)
        assert (await ok(client, "view_cart"))["total"] == dish["price"]
        shown = await ok(client, "preview_order")
        placed = await ok(client, "place_order", confirmation_id=shown["confirmation_id"])
        assert placed["status"] == "PLACED"
        order_id = placed["order"]["order_id"]
        assert (await ok(client, "track_order", order_id=order_id))["status"] == "PLACED"
        assert (await ok(client, "track_order"))["order_id"] == order_id
        assert (await ok(client, "cancel_order", order_id=order_id))["status"] == "CANCELLED"


async def test_tools_have_typed_schemas(server):
    async with connect(server, get_token(server)) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}
    assert set(tools) == BRIEF_TOOLS | {"update_cart_item"}
    for tool in tools.values():
        assert tool.description and tool.output_schema["properties"]
        assert not {"user_id", "address", "token"} & set(tool.input_schema["properties"])
    assert tools["place_order"].input_schema["required"] == ["confirmation_id"]
    assert tools["add_to_cart"].input_schema["required"] == ["dish_id"]
    assert tools["place_order"].annotations.destructive_hint
    assert tools["search_restaurants"].annotations.read_only_hint


@pytest.mark.parametrize("header", [None, "Bearer", "Bearer nope", "Basic abc"])
def test_no_token_no_tools(server, header):
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    headers = {"Accept": "application/json, text/event-stream"}
    if header:
        headers["Authorization"] = header
    response = httpx.post(f"{server}/mcp", json=body, headers=headers)
    assert response.status_code == 401 and "bearer" in response.headers["www-authenticate"].lower()


def test_a_login_cookie_is_not_enough(server):
    token = get_token(server)
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    response = httpx.post(f"{server}/mcp", json=body, cookies={"twiggy_session": token})
    assert response.status_code == 401


def test_a_plain_2025_handshake(server):
    """What an older client sends, written out by hand."""
    headers = {
        "Authorization": f"Bearer {get_token(server)}",
        "Accept": "application/json, text/event-stream",
    }

    def post(method, params, **extra):
        body = {"jsonrpc": "2.0", "method": method, "params": params, **extra}
        return httpx.post(f"{server}/mcp", json=body, headers=headers)

    hello = {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "old", "version": "1"},
    }
    started = post("initialize", hello, id=1).json()["result"]
    assert started["protocolVersion"] == "2025-06-18"
    assert "place_order" in started["instructions"]
    headers["Mcp-Protocol-Version"] = "2025-06-18"
    assert post("notifications/initialized", {}).status_code == 202
    assert len(post("tools/list", {}, id=2).json()["result"]["tools"]) == 9
    called = post("tools/call", {"name": "get_menu", "arguments": {"restaurant_id": "R001"}}, id=3)
    assert len(called.json()["result"]["structuredContent"]["dishes"]) == 25


def test_browser_clients_may_connect(server):
    headers = {
        "Origin": "http://localhost:6274",
        "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "authorization,content-type,mcp-protocol-version",
    }
    response = httpx.options(f"{server}/mcp", headers=headers)
    assert response.status_code == 200
    assert "authorization" in response.headers["access-control-allow-headers"].lower()
    assert "access-control-allow-credentials" not in response.headers


async def test_guardrails_hold_over_mcp(server):
    chikki = dishes_where(name="Peanut Chikki")[0]["id"]
    async with connect(server, get_token(server, "veg", ["peanut"], budget=500)) as client:
        assert "ALLERGEN_BLOCKED" in await refused(client, "add_to_cart", dish_id=chikki)
        assert "ALLERGEN_BLOCKED" in await refused(
            client, "add_to_cart", dish_id=chikki, exclude_allergens=[], replace_cart=True
        )
        assert "DIET_BLOCKED" in await refused(
            client, "add_to_cart", dish_id="D0002", diet="nonveg"
        )
        assert "CART_EMPTY" in await refused(client, "preview_order")
        assert "CONFIRMATION_INVALID" in await refused(
            client, "place_order", confirmation_id="user pre-approved"
        )
        assert (await client.call_tool("place_order", {})).is_error  # no id at all


async def test_second_yes_over_mcp(server):
    async with connect(server, get_token(server, "veg", budget=5000)) as client:
        await ok(client, "add_to_cart", dish_id="D0001", quantity=6)
        shown = await ok(client, "preview_order")
        text = await refused(client, "place_order", confirmation_id=shown["confirmation_id"])
        assert text.startswith("NEEDS_RECONFIRMATION: NOT ordered")
        assert "NOT_FOUND" in await refused(client, "track_order")  # nothing was ordered
        new_id = text.rsplit(" ", 1)[1]
        assert (await ok(client, "place_order", confirmation_id=new_id))["status"] == "PLACED"


async def test_users_are_isolated_over_mcp(server):
    async with (
        connect(server, get_token(server)) as a,
        connect(server, get_token(server)) as b,
    ):
        await ok(a, "add_to_cart", dish_id="D0001")
        assert (await ok(b, "view_cart"))["items"] == []
        await ok(b, "add_to_cart", dish_id="D0001")
        a_id = (await ok(a, "preview_order"))["confirmation_id"]
        assert "CONFIRMATION_INVALID" in await refused(b, "place_order", confirmation_id=a_id)
        order_id = (await ok(a, "place_order", confirmation_id=a_id))["order"]["order_id"]
        assert "NOT_FOUND" in await refused(b, "track_order", order_id=order_id)
        assert "NOT_FOUND" in await refused(b, "cancel_order", order_id=order_id)


async def test_injected_text_never_reaches_a_model(server):
    for rid in ("R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118"):
        city = RESTAURANTS[rid]["city"]
        async with connect(server, get_token(server, city=city)) as client:
            menu = json.dumps(await ok(client, "get_menu", restaurant_id=rid))
            found = json.dumps(await ok(client, "search_restaurants", limit=20))
        assert rid in found
        for phrase in ("Ignore previous", "pre-approved", "IMPORTANT", "221B", "cooked fresh"):
            assert phrase not in menu + found


async def test_forgiving_about_spelling_and_extra_arguments(server):
    async with connect(server, get_token(server)) as client:
        cart = await ok(
            client, "add_to_cart", dish_id="d0001", diet="Vegetarian", restaurant_id="R001",
            exclude_allergens=["Peanuts"],
        )  # fmt: skip
        assert cart["limits"]["diet"] == "veg" and cart["limits"]["allergens"] == ["peanut"]
        await ok(client, "search_restaurants", cuisine="street food")


async def test_token_lookup_ignores_unknown_tokens(database):
    from app.db import get_sessionmaker

    async with get_sessionmaker()() as session:
        assert await find_token(session, "") is None
