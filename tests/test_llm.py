import threading
import time

import pytest
import uvicorn

from app.agent.llm import LLM, Completion, LLMUnavailable
from app.config import Settings
from tests import fake_llm
from tests.fake_llm import fail, say, use

HELLO = [{"role": "user", "content": "hi"}]
PER_DAY = '{"error": {"details": [{"quotaId": "GenerateRequestsPerDayPerProject"}]}}'


@pytest.fixture(scope="module")
def base_url():
    server = uvicorn.Server(uvicorn.Config(fake_llm.app, port=0, log_level="warning"))
    thread = threading.Thread(target=server.run)
    thread.start()
    while not server.started:
        time.sleep(0.01)
    yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
    server.should_exit = True
    thread.join()


@pytest.fixture
async def make_llm(base_url):
    made = []
    fake_llm.script.clear()
    fake_llm.requests.clear()

    def make(models="gemini:gemini-a,gemini:gemini-b,groq:other", **settings) -> LLM:
        llm = LLM(
            Settings(
                llm_models=models, gemini_base_url=base_url, groq_base_url=base_url,
                gemini_api_key="k", groq_api_key="k", **settings,
            )
        )  # fmt: skip
        made.append(llm)
        return llm

    yield make
    for llm in made:
        await llm.aclose()


async def ask(llm, messages=HELLO) -> tuple[str, Completion]:
    *text, completion = [piece async for piece in llm.stream(messages, [])]
    return "".join(text), completion


async def test_streams_text_and_counts_tokens(make_llm):
    fake_llm.script.append(say("Namaste, what would you like?"))
    text, done = await ask(make_llm())
    assert text == done.message["content"] == "Namaste, what would you like?"
    assert (done.model, done.input_tokens, done.output_tokens) == ("gemini-a", 1000, 50)


async def test_puts_split_tool_calls_together(make_llm):
    fake_llm.script.append(
        {"content": "", "calls": [("search", {"query": "dosa"}), ("view_cart", {})]}
    )
    _, done = await ask(make_llm())
    names = [
        (c["function"]["name"], c["function"]["arguments"]) for c in done.message["tool_calls"]
    ]
    assert names == [("search", '{"query": "dosa"}'), ("view_cart", "{}")]


@pytest.mark.parametrize("problem", [fail(429), fail(429, PER_DAY), fail(500), fail(404), say("")])
async def test_falls_back_to_the_next_model(make_llm, problem):
    llm = make_llm()
    fake_llm.script.extend([problem, say("hello")])
    assert (await ask(llm))[1].model == "gemini-b"
    fake_llm.script.append(say("again"))
    assert (await ask(llm))[1].model == "gemini-b"  # the first one is still resting


async def test_a_daily_limit_rests_for_long(make_llm):
    llm = make_llm("gemini:gemini-a")
    fake_llm.script.append(fail(429, PER_DAY))
    with pytest.raises(LLMUnavailable, match="limits"):
        await ask(llm)
    assert len(fake_llm.requests) == 1


async def test_waits_for_a_short_limit(make_llm):
    llm = make_llm("gemini:gemini-a")
    fake_llm.script.extend([fail(429, '{"retryDelay": "0.1s"}'), say("hello")])
    assert (await ask(llm))[0] == "hello"


async def test_stays_under_its_own_rate(make_llm):
    llm = make_llm("gemini:gemini-a,groq:other", llm_rpm=2)
    fake_llm.script.extend([say("x")] * 3)
    assert [(await ask(llm))[1].model for _ in range(3)] == ["gemini-a", "gemini-a", "other"]


async def test_no_key_says_what_to_do(base_url):
    with pytest.raises(LLMUnavailable, match="GEMINI_API_KEY"):
        await ask(LLM(Settings(gemini_api_key="", groq_api_key="")))


async def test_thought_signatures_go_back_only_to_their_own_model(make_llm):
    fake_llm.script.extend([use("search"), say("x"), say("x"), say("x")])
    _, first = await ask(make_llm("gemini:gemini-a"))
    history = [*HELLO, first.message, {"role": "tool", "tool_call_id": "1", "content": "{}"}]
    for models in ("gemini:gemini-a", "gemini:gemini-b", "groq:other"):
        await ask(make_llm(models), history)
    same, other_gemini, other = (r["messages"][1] for r in fake_llm.requests[1:])
    extra = [m["tool_calls"][0].get("extra_content") for m in (same, other_gemini, other)]
    assert extra[0]["google"]["thought_signature"] == "sig_1"
    assert extra[1]["google"]["thought_signature"] == "skip_thought_signature_validator"
    assert extra[2] is None
    assert not any(k.startswith("_") for m in (same, other_gemini, other) for k in m)


async def test_a_refused_option_is_left_out_on_the_next_try(make_llm):
    fake_llm.script.extend([fail(400, "unknown field reasoning_effort"), say("hello")])
    assert (await ask(make_llm("gemini:gemini-a")))[0] == "hello"
    first, second = fake_llm.requests
    assert "reasoning_effort" in first and "reasoning_effort" not in second


async def test_neighbouring_assistant_messages_become_one(make_llm):
    fake_llm.script.append(say("x"))
    history = [
        *HELLO, {"role": "assistant", "content": "Here."}, {"role": "assistant", "content": "Yes?"},
        *HELLO,
    ]  # fmt: skip
    await ask(make_llm(), history)
    sent = fake_llm.requests[0]["messages"]
    assert [m["role"] for m in sent] == ["user", "assistant", "user"]
    assert sent[1]["content"] == "Here.\n\nYes?" and history[1]["content"] == "Here."
