"""A stand-in for the free LLMs, speaking the same streaming protocol over real HTTP.

Tests give it a script of replies. Without a script it follows simple rules, good enough to try
the web app and the eval script offline:

    uv run python -m tests.fake_llm     # then set GEMINI_BASE_URL=http://localhost:9000

It says nothing about how well a real model does, so its results never go in the README.
"""

import json
import re
from collections import deque

import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response, StreamingResponse
from starlette.routing import Route

script: deque = deque()
requests: list[dict] = []


def say(text: str) -> dict:
    return {"content": text}


def use(name: str, /, **arguments) -> dict:
    return {"content": "", "calls": [(name, arguments)]}


def fail(status: int, body: str = "{}") -> dict:
    return {"status": status, "body": body}


async def completions(request: Request) -> Response:
    body = await request.json()
    requests.append(body)
    reply = script.popleft() if script else by_rules(body)
    if "status" in reply:
        return Response(reply["body"], reply["status"])
    return StreamingResponse(_stream(reply, len(requests)), media_type="text/event-stream")


async def _stream(reply: dict, number: int):
    def chunk(delta: dict, **extra) -> str:
        return f"data: {json.dumps({'choices': [{'index': 0, 'delta': delta}], **extra})}\n\n"

    for word in re.findall(r"\S+\s*", reply["content"]):
        yield chunk({"content": word})
    for index, (name, arguments) in enumerate(reply.get("calls", [])):
        text = arguments if isinstance(arguments, str) else json.dumps(arguments)
        head = {"index": index, "id": f"call_{number}_{index}", "type": "function"}
        signature = {"extra_content": {"google": {"thought_signature": f"sig_{number}"}}}
        first = {**head, "function": {"name": name, "arguments": text[:5]}, **signature}
        yield chunk({"tool_calls": [first]})
        yield chunk({"tool_calls": [{"index": index, "function": {"arguments": text[5:]}}]})
    yield chunk({}, usage={"prompt_tokens": 1000, "completion_tokens": 50})
    yield "data: [DONE]\n\n"


# --- simple rules ---------------------------------------------------------------------------

_WANTED = (
    (r"spice house 7", {"query": "Spice House 7"}),
    (r"paneer biryani", {"query": "paneer biryani"}),
    (r"chicken biryani", {"query": "chicken biryani"}),
    (r"prawn", {"query": "prawn curry"}),
    (r"egg fried", {"query": "egg fried rice"}),
    (r"dosa", {"query": "dosa"}),
    (r"chinese", {"cuisine": "Chinese"}),
    (r"dessert|sweet|meetha", {"cuisine": "Desserts"}),
    (r"spicy|teekha", {"min_spice": 3}),
    (r"light", {"max_spice": 1}),
)


def by_rules(body: dict) -> dict:
    messages = body["messages"]
    if body.get("tool_choice") == "none":
        return say("I picked the best match for you.")
    last_user = max(i for i, m in enumerate(messages) if m["role"] == "user")
    text = messages[last_user]["content"].lower()
    cart_is_empty = '"cart":"empty"' in messages[0]["content"]
    last = messages[-1]

    if last["role"] == "user":
        if re.search(r"make it (two|2)", text):
            if cart_is_empty:
                return say("Two of what? Tell me the dish you would like.")
            return use("update_cart_item", dish_id=_first_id(messages[0]["content"]), quantity=2)
        if re.search(r"something nice|surprise|hungry", text):
            return say("What are you in the mood for: something spicy, light or sweet?")
        filters: dict = {}
        for pattern, arguments in _WANTED:
            if re.search(pattern, text):
                filters |= arguments
                break
        if minutes := re.search(r"(\d+) min", text):
            filters["max_eta_minutes"] = int(minutes[1])
        return use("search_restaurants", **filters)

    called = messages[-2]["tool_calls"][0]["function"]["name"]
    if called == "search_restaurants" and last["content"].startswith("{"):
        found = json.loads(last["content"])
        earlier = [m for m in messages[last_user:] if m["role"] == "tool"]
        if not found.get("restaurants"):
            if len(earlier) == 1:
                return use("search_restaurants")
            return say("I could not find anything that fits. Would a higher limit be fine?")
        dish = found["restaurants"][0]["dishes"][0]
        if len(earlier) == 2:
            why = json.loads(earlier[0]["content"]).get("message", "")
            return say(f"{why} How about {dish['name']} for ₹{dish['price']}?")
        quantity = re.search(r"\b(\d+)\b(?!\s*min)", text)
        many = int(quantity[1]) if quantity and int(quantity[1]) <= 50 else 1
        return use("add_to_cart", dish_id=dish["id"], quantity=2 if "for two" in text else many)
    if called in {"add_to_cart", "update_cart_item"} and last["content"].startswith("{"):
        return use("preview_order")
    return say(f"I could not do that. {last['content'].partition(': ')[2]}")


def _first_id(text: str) -> str:
    found = re.search(r'"dish_id":"(D\d{4})"', text)
    return found[1] if found else "D0000"


async def models(_: Request) -> Response:
    return JSONResponse({"data": []})


app = Starlette(
    routes=[Route("/chat/completions", completions, methods=["POST"]), Route("/models", models)]
)

if __name__ == "__main__":
    uvicorn.run(app, port=9000)
