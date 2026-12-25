"""Genie's hands: the same MCP server that everyone else uses, called as the same user."""

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from starlette.types import ASGIApp

_URL = "http://genie.internal/mcp"
# place_order is missing on purpose. Only the user's own yes places an order: see genie.py.
_HIDDEN = {"place_order"}
_SCHEMA_KEYS = {
    "type", "properties", "required", "items", "enum", "description", "minimum", "maximum",
}  # fmt: skip

_tools: list[dict] | None = None


@dataclass
class ToolResult:
    ok: bool
    data: dict[str, Any]
    text: str

    @property
    def code(self) -> str:
        """The stable code at the start of a refusal, such as ALLERGEN_BLOCKED."""
        return "" if self.ok else self.text.partition(":")[0]


class Toolbox:
    def __init__(self, client: Client):
        self._client = client

    async def tools(self) -> list[dict]:
        """The tools the model may use, in the OpenAI format."""
        global _tools
        if _tools is None:
            listed = (await self._client.list_tools()).tools
            _tools = [
                {
                    "type": "function",
                    "function": {
                        "name": tool.name,
                        "description": tool.description,
                        "parameters": _plain_schema(tool.input_schema),
                    },
                }
                for tool in listed
                if tool.name not in _HIDDEN
            ]
        return _tools

    async def call(self, name: str, arguments: dict[str, Any]) -> ToolResult:
        result = await self._client.call_tool(name, arguments)
        text = "".join(getattr(part, "text", "") for part in result.content)
        return ToolResult(not result.is_error, result.structured_content or {}, text)


@asynccontextmanager
async def open_toolbox(mcp_endpoint: ASGIApp, token: str) -> AsyncIterator[Toolbox]:
    """Connect to our own MCP server in-process: the real protocol and auth, without a socket."""
    async with (
        httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=mcp_endpoint),
            headers={"Authorization": f"Bearer {token}"},
        ) as http,
        Client(
            streamable_http_client(_URL, http_client=http),
            mode="2026-07-28",
            validate_tool_results=False,
        ) as client,
    ):
        yield Toolbox(client)


def _plain_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Reduce a JSON schema to the parts every provider accepts: no unions with null."""
    if options := [o for o in schema.get("anyOf", []) if o.get("type") != "null"]:
        schema = {**options[0], **{k: v for k, v in schema.items() if k != "anyOf"}}
    plain = {k: v for k, v in schema.items() if k in _SCHEMA_KEYS}
    if "properties" in plain:
        plain["properties"] = {k: _plain_schema(v) for k, v in plain["properties"].items()}
    if "items" in plain:
        plain["items"] = _plain_schema(plain["items"])
    return plain


# What the model does not need, or should not see: it saves tokens and keeps the address and the
# confirmation id out of the conversation.
_NOT_FOR_MODEL = {
    "confirmation_id", "expires_at", "address", "next_step", "open_hours", "price_band",
    "similar_sizes", "timeline", "placed_at",
}  # fmt: skip


def for_model(value: Any) -> Any:
    if isinstance(value, dict):
        slim = {k: for_model(v) for k, v in value.items() if k not in _NOT_FOR_MODEL}
        return {k: v for k, v in slim.items() if v is not None and v != []}
    if isinstance(value, list):
        return [for_model(v) for v in value]
    return value


def compact(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
