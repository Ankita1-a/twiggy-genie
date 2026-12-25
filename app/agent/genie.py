"""One turn of a conversation with Genie.

The model chooses dishes and words. Code decides everything that could cost the user money or harm
them:

- The model has no place_order tool. An order is placed here, by code, and only when the user's
  message is a plain yes that directly follows a preview.
- A preview counts for the very next message only, so a later "yes" to something else is not an
  order.
- Limits in the user's message ("no peanuts", "under 300") are read by code and added to every
  tool call, whether or not the model remembers them.
- cancel_order works only if the user's message asks to cancel.
"""

import json
import re
import time
import uuid
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any

import anyio
from starlette.types import ASGIApp

from app.agent.llm import LLM, Completion, LLMUnavailable
from app.agent.prompt import SYSTEM_PROMPT
from app.agent.toolbox import Toolbox, ToolResult, compact, for_model, open_toolbox
from app.db import get_sessionmaker
from app.domain.rules import strictest
from app.domain.understanding import is_no, is_yes, numbers_in, stated_limits, wants_cancel
from app.models import Chat, User
from app.services import cart as carts
from app.services import orders
from app.services.suggestions import INDIA, meal_at
from app.views import CartOut

Event = dict[str, Any]

MAX_STEPS = 8
TURNS_REMEMBERED = 10
TURNS_WITH_FULL_RESULTS = 2
CART_TOOLS = {"add_to_cart", "update_cart_item", "view_cart"}
YES_LINE = "Reply **yes** to place this order, or tell me what to change."


class Turn:
    def __init__(self, user: User, chat: Chat, toolbox: Toolbox, llm: LLM, text: str):
        self.user, self.toolbox, self.llm, self.text = user, toolbox, llm, text
        self.messages: list[dict] = list(chat.messages)
        self.limits: dict[str, Any] = dict(chat.state.get("limits") or {})
        # Taken out here. Only a new preview in this turn puts one back.
        self.pending: dict | None = chat.state.get("pending")
        self.next_pending: dict | None = None
        self.preview: dict | None = None
        self.cart_changed = False
        # Set when the restaurant or dish the user named does not exist or is closed.
        self.not_found: str | None = None
        self.traces: list[dict] = []  # shown with the next message added to the chat
        self.stats = {
            "model": None, "llm_calls": 0, "tool_calls": 0, "input_tokens": 0, "output_tokens": 0,
            "paid_cost_usd": 0.0,
        }  # fmt: skip

    @property
    def state(self) -> dict[str, Any]:
        return {"limits": self.limits, "pending": self.next_pending}

    async def run(self) -> AsyncIterator[Event]:
        self.messages.append({"role": "user", "content": self.text})
        self._read_limits()
        if self.pending and is_yes(self.text):
            steps = self._place(self.pending)
        elif self.pending and is_no(self.text):
            steps = self._say("Okay, I have not ordered anything. Your cart is still here.")
        else:
            steps = self._think()
        async for event in steps:
            yield event

    # --- limits read by code --------------------------------------------------------------

    def _read_limits(self) -> None:
        stated = stated_limits(self.text)
        if stated.diet:
            self.limits["diet"] = strictest(stated.diet, self.limits.get("diet"))
        if stated.allergens:
            known = self.limits.get("allergens", [])
            self.limits["allergens"] = sorted({*known, *stated.allergens})
        if stated.max_total:
            self.limits["max_total"] = stated.max_total

    def _with_limits(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        """Add the user's stated limits to a tool call. They can only make it stricter."""
        args = {k: v for k, v in args.items() if v is not None}
        limits = self.limits
        if name in {"search_restaurants", "add_to_cart"}:
            if diet := limits.get("diet"):
                given = args.get("diet")
                known = given in {"jain", "veg", "eggetarian", "nonveg"}
                args["diet"] = strictest(diet, given if known else None)
            if allergens := limits.get("allergens"):
                given = args.get("exclude_allergens")
                args["exclude_allergens"] = [
                    *(given if isinstance(given, list) else []),
                    *allergens,
                ]
        if name in {"add_to_cart", "preview_order"}:
            # Keep a limit from the model only if the user really said that number just now.
            given = args.pop("max_total", None)
            if isinstance(given, int | float) and int(given) in numbers_in(self.text):
                self.limits["max_total"] = int(given)
            if maximum := self.limits.get("max_total"):
                args["max_total"] = maximum
        if name == "search_restaurants" and (maximum := limits.get("max_total")):
            given = args.get("max_price")
            args["max_price"] = min(given, maximum) if isinstance(given, int) else maximum
        return args

    # --- placing an order: code only ------------------------------------------------------

    async def _place(self, pending: dict) -> AsyncIterator[Event]:
        result = None
        async for event in self._call(
            "place_order", {"confirmation_id": pending["confirmation_id"]}, private=True
        ):
            if isinstance(event, ToolResult):
                result = event
            else:
                yield event

        if result.ok:
            order = result.data["order"]
            self.limits = {}
            yield {"type": "order", "order": order}
            yield {"type": "cart", "cart": await self._cart()}
            text = (
                f"Your order from {order['restaurant_name']} is placed. "
                f"It should arrive in about {order['eta_minutes']} minutes."
            )
            async for event in self._say(text, card={"order": order}):
                yield event
        elif result.code == "NEEDS_RECONFIRMATION":
            reasons = " ".join(re.findall(r"The total of ₹\d+ is above [^.]*\.", result.text))
            self.next_pending = {"confirmation_id": result.text.rsplit(" ", 1)[1]}
            text = f"One more check before I order. {reasons} Reply **yes** again to go ahead."
            async for event in self._say(text):
                yield event
        elif result.code in {"CONFIRMATION_EXPIRED", "CART_CHANGED", "CONFIRMATION_USED"}:
            async for event in self._say("Something changed since that preview. Here it is again."):
                yield event
            async for event in self._preview_now():
                yield event
        else:
            async for event in self._say(f"I could not place the order. {_reason(result)}"):
                yield event

    # --- the model's part -----------------------------------------------------------------

    async def _think(self) -> AsyncIterator[Event]:
        system = {"role": "system", "content": await self._system_prompt()}
        tools = await self.toolbox.tools()
        said, asked = "", False
        for _ in range(MAX_STEPS):
            prompt = [system, *_recent(self.messages)]
            try:
                async for piece in self.llm.stream(prompt, tools, use_tools=self.preview is None):
                    if isinstance(piece, str):
                        said += piece
                        yield {"type": "text", "delta": piece}
                    else:
                        completion: Completion = piece
            except LLMUnavailable:
                if self.cart_changed:  # the useful part is done, so finish without the model
                    break
                raise
            self._count(completion)
            self._add(completion.message)
            calls = completion.message.get("tool_calls")
            if not calls:
                asked = "?" in completion.message["content"]
                break
            if said and not said.endswith("\n"):
                said += "\n\n"
                yield {"type": "text", "delta": "\n\n"}
            for call in calls:
                async for event in self._run_call(call):
                    yield event
        else:
            text = "I could not finish that. Could you say it in a simpler way?"
            async for event in self._say(text):
                yield event
            return

        if self.preview is None and self.cart_changed and not asked:
            async for event in self._preview_now():
                yield event
        elif self.preview is not None:
            async for event in self._show_preview():
                yield event

    async def _run_call(self, call: dict) -> AsyncIterator[Event]:
        """Run one tool call the model asked for, and give the model its result."""
        name = call["function"]["name"]
        try:
            args = json.loads(call["function"]["arguments"] or "{}")
            if not isinstance(args, dict):
                raise ValueError
        except ValueError:
            self._answer(call, "INVALID_ARGUMENTS: Send the arguments as a JSON object.")
            return
        if name == "place_order":
            self._answer(call, "NOT_ALLOWED: Only the user's own yes places an order.")
            return
        if name == "cancel_order" and not wants_cancel(self.text):
            self._answer(call, "NOT_ALLOWED: The user did not ask to cancel. Ask them first.")
            return

        if name == "add_to_cart" and self.not_found:
            self._answer(
                call,
                f"NOT_ALLOWED: {self.not_found} Tell the user, suggest one or two close options "
                "with prices, and ask which they want. Add nothing until they answer.",
            )
            return

        args = self._with_limits(name, args)
        async for event in self._call(name, args):
            if not isinstance(event, ToolResult):
                yield event
                continue
            result = event
        self._answer(call, compact(for_model(result.data)) if result.ok else result.text)

        if result.ok and name == "search_restaurants" and not result.data["total_restaurants"]:
            message = result.data.get("message") or ""
            if message.startswith(("Nothing in", "Closed now")):
                self.not_found = message
        if result.ok and name in {"add_to_cart", "update_cart_item"}:
            self.cart_changed, self.preview = bool(result.data["items"]), None
        if result.ok and name in CART_TOOLS:
            yield {"type": "cart", "cart": result.data}
        if result.ok and name == "preview_order":
            self.preview = result.data
        if result.ok and name in {"track_order", "cancel_order"}:
            yield {"type": "order", "order": result.data}

    async def _call(
        self, name: str, args: dict[str, Any], private: bool = False
    ) -> AsyncIterator[Event | ToolResult]:
        """Call an MCP tool, showing the user a trace of it. Yields the result last."""
        call_id, started = uuid.uuid4().hex[:8], time.monotonic()
        self.stats["tool_calls"] += 1
        shown = {} if private else args
        yield {"type": "tool", "id": call_id, "name": name, "args": shown, "status": "running"}
        result = await self.toolbox.call(name, args)
        trace = {
            "id": call_id,
            "name": name,
            "args": shown,
            "status": "ok" if result.ok else "refused",
            "summary": _summary(name, result),
            "ms": round((time.monotonic() - started) * 1000),
        }
        self.traces.append(trace)
        yield {"type": "tool", **trace}
        yield result

    async def _preview_now(self) -> AsyncIterator[Event]:
        async for event in self._call("preview_order", self._with_limits("preview_order", {})):
            if not isinstance(event, ToolResult):
                yield event
            elif event.ok:
                self.preview = event.data
            else:
                async for said in self._say(_reason(event)):
                    yield said
        if self.preview:
            async for event in self._show_preview():
                yield event

    async def _show_preview(self) -> AsyncIterator[Event]:
        """End the turn with the preview. From here on, a plain yes places this order."""
        preview = dict(self.preview)
        self.next_pending = {"confirmation_id": preview.pop("confirmation_id")}
        yield {"type": "preview", "preview": preview}
        async for event in self._say(YES_LINE, card={"preview": preview}):
            yield event

    # --- helpers --------------------------------------------------------------------------

    async def _say(self, text: str, card: dict | None = None) -> AsyncIterator[Event]:
        """Something said by code, not by the model."""
        message: dict[str, Any] = {"role": "assistant", "content": text}
        if card:
            message["_card"] = card
        self._add(message)
        yield {"type": "text", "delta": f"\n\n{text}"}

    def _add(self, message: dict) -> None:
        if self.traces:
            message["_trace"], self.traces = self.traces, []
        self.messages.append(message)

    def _answer(self, call: dict, content: str) -> None:
        self.messages.append({"role": "tool", "tool_call_id": call["id"], "content": content})

    def _count(self, completion: Completion) -> None:
        self.stats["model"] = completion.model
        self.stats["llm_calls"] += 1
        self.stats["input_tokens"] += completion.input_tokens
        self.stats["output_tokens"] += completion.output_tokens
        self.stats["paid_cost_usd"] += completion.paid_cost

    async def _cart(self) -> dict[str, Any]:
        async with get_sessionmaker()() as session:
            return (await carts.view(session, self.user)).model_dump(mode="json")

    async def _system_prompt(self) -> str:
        """The rules plus what is true right now. No name, email or address goes to the model."""
        now = datetime.now(INDIA)
        async with get_sessionmaker()() as session:
            cart: CartOut = await carts.view(session, self.user)
            usuals = await orders.favourites(session, self.user)
            latest = await orders.history(session, self.user, limit=1)
        context = {
            "city": self.user.city,
            "diet": self.user.diet,
            "allergens": self.user.allergens,
            "usual_budget": self.user.default_budget,
            "time": f"{now:%A %H:%M}, time for {meal_at(now)}",
            "limits_stated_in_this_chat": self.limits,
            "cart": for_model(cart.model_dump(exclude={"limits"})) if cart.items else "empty",
            "the_users_usual_dishes": [u.model_dump() for u in usuals] or "no past orders",
            "latest_order": (
                {"order_id": latest[0].order_id, "status": latest[0].status} if latest else None
            ),
        }
        return f"{SYSTEM_PROMPT}\nRight now:\n{compact(for_model(context))}"


def _recent(messages: list[dict]) -> list[dict]:
    """The last few turns, starting at a user message. Old tool results are cut short."""
    starts = [i for i, m in enumerate(messages) if m["role"] == "user"]
    first = starts[-TURNS_REMEMBERED] if len(starts) > TURNS_REMEMBERED else 0
    full_from = starts[-TURNS_WITH_FULL_RESULTS] if len(starts) > TURNS_WITH_FULL_RESULTS else 0
    recent = []
    for index, message in enumerate(messages[first:], first):
        if message["role"] == "tool" and index < full_from and len(message["content"]) > 400:
            message = {**message, "content": message["content"][:400] + " ...(cut)"}
        recent.append(message)
    return recent


def _reason(result: ToolResult) -> str:
    return result.text.partition(": ")[2] or result.text


def _summary(name: str, result: ToolResult) -> str:
    if not result.ok:
        return _reason(result)
    data = result.data
    match name:
        case "search_restaurants":
            if not data["total_restaurants"]:
                return data["message"] or "Nothing found"
            return f"{data['total_restaurants']} restaurants have something for you"
        case "get_menu":
            allowed = sum(d["can_order"] for d in data["dishes"])
            return (
                f"{data['restaurant']['name']}: {allowed} of {len(data['dishes'])} dishes fit you"
            )
        case "add_to_cart" | "update_cart_item" | "view_cart":
            count = sum(i["quantity"] for i in data["items"])
            return f"{count} in the cart, ₹{data['total']}" if count else "The cart is empty"
        case "preview_order":
            return f"₹{data['total']}, about {data['eta_minutes']} minutes"
        case "place_order":
            return data["message"]
        case _:
            return data.get("status", "Done").replace("_", " ").capitalize()


async def run_turn(
    user: User, token: str, text: str, mcp_endpoint: ASGIApp, llm: LLM
) -> AsyncIterator[Event]:
    """Answer one message, streaming events for the web app, and save the conversation."""
    started = time.monotonic()
    async with get_sessionmaker()() as session:
        chat = await session.get(Chat, user.id) or Chat(user_id=user.id, messages=[], state={})
        session.expunge_all()
    async with open_toolbox(mcp_endpoint, token) as toolbox:
        turn = Turn(user, chat, toolbox, llm, text)
        failed = None
        try:
            async for event in turn.run():
                yield event
        except LLMUnavailable as error:
            failed = str(error)
            # Forget this message, so that sending it again starts clean.
            turn.messages, turn.next_pending = list(chat.messages), None
        finally:
            with anyio.CancelScope(shield=True):  # save even if the user closed the page
                async with get_sessionmaker()() as session:
                    saved = Chat(user_id=user.id, messages=turn.messages, state=turn.state)
                    await session.merge(saved)
                    await session.commit()
    if failed:
        yield {
            "type": "error",
            "code": "LLM_UNAVAILABLE",
            "message": f"{failed} Your cart is safe. Try again in a minute.",
        }
    turn.stats["ms"] = round((time.monotonic() - started) * 1000)
    yield {"type": "done", "stats": turn.stats}


def visible_history(messages: list[dict]) -> list[dict]:
    """The conversation as the web app shows it."""
    shown = []
    for message in messages:
        entry = {"role": message["role"], "text": message.get("content") or ""}
        entry |= {k: message[f"_{k}"] for k in ("trace", "card") if f"_{k}" in message}
        if message["role"] in {"user", "assistant"} and (entry["text"] or "trace" in entry):
            shown.append(entry)
    return shown
