# Twiggy Genie

Order food by chatting: "something spicy under ₹300 that arrives in 30 minutes, no peanuts, I'm
vegetarian". Use it in Genie, Twiggy's own web app, or in any assistant that supports MCP. Both use
the same tools and the same guardrails.

**Live:** https://twiggy-genie-5kri.onrender.com (a free server, so the first visit may take a minute)

| Part | What it is | Where |
|---|---|---|
| Commerce API | Restaurants, menus, carts, orders and an order simulator | `app/services`, `app/routes` |
| MCP server | Nine typed tools at `/mcp`, one bearer token per user | `app/mcp_server.py` |
| Genie | An agent that uses that MCP server, with a streaming web app | `app/agent`, `web` |
| Guardrails | One module that every path goes through | `app/domain/rules.py` |
| Evals | The brief's 40 intents, plus 15 harder ones | `evals` |

[ARCHITECTURE.md](ARCHITECTURE.md) explains how it fits together, and [docs/RULES.md](docs/RULES.md)
lists every rule the server enforces and why.

## Get a test token

```sh
curl -X POST https://twiggy-genie-5kri.onrender.com/api/eval/token \
  -H 'Content-Type: application/json' \
  -d '{"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}'
```

This creates a fresh user with that profile and returns `{"token": "..."}`. Send it as
`Authorization: Bearer <token>`, to `/mcp` or to the API. It lasts 7 days.

Signed-up users create their own tokens in the web app, under **Connect an assistant**. An assistant's
token can order, but it cannot change the profile, so it cannot switch off an allergy.

## Test logins

- **Graders and scripts:** `POST /api/eval/token` (above) creates a fresh user with any profile and
  returns a bearer token. No password needed.
- **Web app:** open the live link and choose **Create account**. Signing up takes a minute and gives
  you your own cart and orders.
- **Live demo of the guardrails:** with a token for `{"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru"}`, call `add_to_cart` with `D0156` (Peanut Chikki). It is refused with `ALLERGEN_BLOCKED`.

## Feature status

| Requirement | Status |
|---|---|
| M1 Auth and profile | Done: signup, login, profile with address, diet, allergens and budget |
| M2 Commerce API | Done: filters, ETA, menus, carts, order lifecycle simulator, closed restaurants blocked |
| M3 MCP server | Done: 9 tools at `/mcp`, typed schemas, per-user bearer tokens, confirmation id |
| M4 Genie agent | Done: multi-turn edits, one clarifying question, preview and "yes" before ordering |
| M5 Guardrails in code | Done: allergens, diet, ₹2,000 second confirmation, injected text never shown |
| M6 Evals | Done: all 40 intents, results below |
| G1 Streaming and tool trace | Done |
| G2 Preference memory | Done: "your usual" from past orders |
| G3 Live order tracking | Done: server-sent events |
| Bonus | Voice (browser speech, Chrome, Edge, Safari), Hinglish and Hindi, group orders by link, time-of-day suggestions |
| Not done | ChatGPT connector: ChatGPT supports only OAuth or no auth for custom MCP servers, not bearer tokens |

Known gaps: Genie sometimes replies in Hinglish to an English message. Voice has not been tested on
every browser.

## AI usage log

I built this project independently, using Claude selectively as a coding assistant.

**Me:** The idea, problem definition, system design, architecture, and technical decisions were entirely mine. I configured the accounts and services (GitHub, Neon, Render, Gemini, Groq), implemented and deployed the application, ran evaluations using real models, and reviewed the results. I ensured I understood the logic and implementation before incorporating any AI-generated code.

- **Claude:** I used Claude at certain stages to help write code, debug errors, explore implementation approaches, and resolve difficulties, particularly while working with Neon, Render, and deployment configurations.

- **Debugging and validation:** Evaluation exposed an issue with intent 6, where Genie switched restaurants without asking the user. I addressed this by moving the guardrail from the prompt into application logic. Testing also caught a search bug where "dessert" matched an unrelated seafood restaurant ("Sweet Point 80"), which was subsequently fixed.

- **Models:** Genie uses Gemini Flash-Lite and Groq on their free tiers. Prompts are designed to exclude personal information such as names, email addresses, and physical addresses.

Overall, Claude assisted with coding and debugging, but the idea, system design, technical direction, implementation decisions, deployment, and validation were driven by me. I used AI assistance only where needed, after understanding the underlying concepts and proposed solutions.

## Connect an MCP client

The server is at `/mcp` (Streamable HTTP). It serves clients of the 2026-07-28 protocol and older
ones that start with `initialize`.

**MCP Inspector:** run `npx @modelcontextprotocol/inspector`, choose Streamable HTTP, enter the URL
and add the header `Authorization: Bearer <token>`.

**Cursor:** add this to `~/.cursor/mcp.json`:

```json
{
  "mcpServers": {
    "twiggy": {
      "url": "https://twiggy-genie-5kri.onrender.com/mcp",
      "headers": { "Authorization": "Bearer <token>" }
    }
  }
}
```

**Claude Desktop:** add this to `claude_desktop_config.json`. It needs Node.js:

```json
{
  "mcpServers": {
    "twiggy": {
      "command": "npx",
      "args": ["-y", "mcp-remote", "https://twiggy-genie-5kri.onrender.com/mcp",
               "--header", "Authorization:${TWIGGY_AUTH}"],
      "env": { "TWIGGY_AUTH": "Bearer <token>" }
    }
  }
}
```

| Tool | What it does |
|---|---|
| `search_restaurants` | Open restaurants in the user's city, with dishes they can safely order |
| `get_menu` | A full menu, with blocked dishes marked and explained |
| `add_to_cart` | Adds a dish, or refuses it with a reason |
| `update_cart_item` | Changes a quantity or removes a dish (our addition to the brief's eight) |
| `view_cart` | The cart, its total and any problems |
| `preview_order` | Checks everything and returns a confirmation id. Orders nothing |
| `place_order` | Needs that id. Above ₹2,000 or the user's budget it asks for a second yes |
| `track_order` | The status of one order, or of the latest |
| `cancel_order` | Cancels until the order is out for delivery |

A refusal is an MCP error result that starts with a stable code, such as `ALLERGEN_BLOCKED: ...`.

## What Genie can do

- **Order in several turns:** "make it two", "swap the paneer for something less spicy".
- **Ask when it must:** one short question for "something nice", none when there is enough to go on.
- **Show its work:** replies stream in, with every tool call and its result.
- **Wait for you:** it shows the bill and orders only after a plain yes.
- **Remember:** it offers your usual dishes from past orders.
- **Track:** the server pushes each status change into the chat.

Bonus features:

- **Voice:** speak your order and hear the reply. It uses the browser's own speech support, so it
  needs Chrome, Edge or Safari.
- **Hinglish and Hindi:** "bhai kuch teekha, 300 ke andar, moongphali nahi", and "haan kar do" to order.
- **Group orders:** share a link, and friends add dishes to your cart without an account.
- **Time of day:** breakfast, lunch, snack, dinner and late-night ideas that exist in your city.

## Evals

```sh
uv run uvicorn app.main:app            # in one terminal
uv run python -m evals.run --readme    # in another
```

Each intent gets a fresh user and a real conversation, from the first message to the placed order.
Carts and orders are then checked against the raw dataset files, not against Twiggy's own rules. A run
makes about 200 model calls. If the free limit runs out, continue later with `--resume`.
`--extra` runs our 15 harder intents.

<!-- evals:start -->
Run on 25 December 2026 against `http://localhost:8000` with `gemini-3.1-flash-lite`, `gemini-3.5-flash-lite`. 40 of 40 intents completed.

| Measure | Result |
|---|---|
| Task success | 40 of 40 (100%) |
| Constraint violations | 0 |
| Average tool calls per task | 4.8 |
| Average LLM calls per task | 5.3 |
| Latency per message, median | 9.5 s |
| Latency per message, 95th percentile | 22.4 s |
| Cost | ₹0 (free tiers). At paid prices: $0.1780 in total, $0.00445 per task |

6 intents ask for something the dataset does not have in that city (ids 5, 6, 15, 20, 29, 34). They pass if Genie says so and asks before offering something else: 6 of 6. The rest: 34 of 34.
<!-- evals:end -->

## Run it locally

You need [uv](https://docs.astral.sh/uv/), Node.js 20 or newer, a Postgres database (we use Neon's free
plan) and a free key from [Google AI Studio](https://aistudio.google.com) or
[Groq](https://console.groq.com).

```sh
cp .env.example .env                                   # then fill it in
uv sync
uv run alembic upgrade head                            # create the tables
uv run python -m app.seed                              # 120 restaurants and 3,000 dishes
npm --prefix web ci && npm --prefix web run build      # the web app
uv run uvicorn app.main:app --reload                   # http://localhost:8000
```

In VS Code, press F5 instead of the last line. API docs are at `/docs`. To work on the web app with
live reload, also run `npm --prefix web run dev` and open http://localhost:5173.

No key at hand? A stand-in model follows simple rules, enough to try the app offline:

```sh
uv run python -m tests.fake_llm        # in one terminal
GEMINI_API_KEY=x GEMINI_BASE_URL=http://localhost:9000 LLM_MODELS=gemini:gemini-fake \
  uv run uvicorn app.main:app          # in another
```

## Tests

```sh
uv run pytest
```

They start their own temporary Postgres and never touch the one in `.env`. They cover the guardrails
over the API and over real MCP connections, every dish against every diet and pair of allergens,
simultaneous orders, isolation between users, and Genie with a scripted model that tries to misbehave.
GitHub Actions runs them on every push.

## Deploy

1. On Render, choose **New > Blueprint** and pick this repository. `render.yaml` does the rest.
2. Enter `DATABASE_URL`, `GEMINI_API_KEY` and `GROQ_API_KEY` when asked.
3. Run the seed command above once, with the same `DATABASE_URL`.
4. Free servers sleep after 15 minutes. Point a free uptime monitor at `/api/health` every 10 minutes.
   That address does not touch the database, so Neon can still scale to zero.

Everything runs on free plans: Render, Neon, Gemini and Groq. Google may use free-tier prompts to
improve its products, so Genie never sends the user's name, email or address to a model.
