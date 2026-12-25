# Architecture

One Python process serves the web app, the API, the MCP server and the agent. One database holds the
state.

```mermaid
flowchart LR
  subgraph clients [Clients]
    web[Genie web app]
    ext[Claude, Cursor, Inspector, graders]
    guest[Friends with a group link]
  end
  subgraph app [One FastAPI process]
    chat["/api/chat: Genie agent"]
    mcp["/mcp: MCP server"]
    api["/api: REST"]
    svc[Services: catalogue, cart, orders, groups]
    rules[[Guardrails: domain/rules.py]]
  end
  llm[Gemini, then Groq]
  db[(Postgres on Neon)]
  web -->|SSE| chat
  web --> api
  guest --> api
  ext -->|bearer token| mcp
  chat -->|MCP, as the same user| mcp
  chat <-->|no name, email or address| llm
  mcp --> svc
  api --> svc
  svc --> rules
  svc --> db
```

- **Genie has no private way in.** It connects to `/mcp` with the user's own token, using the real
  protocol, in memory instead of over a socket. If the MCP server refuses something, Genie is refused.
- **`domain/` is pure.** No database, HTTP or model, so every dish can be tested against every rule.
- **One process is enough.** Order status is worked out from the clock, so nothing runs in the
  background, and a sleeping or restarted server never leaves an order stuck.

## Placing an order

```mermaid
sequenceDiagram
  actor User
  participant Genie as Genie (code)
  participant LLM
  participant MCP as MCP server
  User->>Genie: spicy dosa under 400, no peanuts
  Genie->>Genie: read limits: 400, peanut
  loop until the cart is right
    Genie->>LLM: chat, tools (place_order is not among them)
    LLM-->>Genie: search, add_to_cart, preview_order
    Genie->>MCP: the call, plus the limits read above
    MCP-->>Genie: result, or a refusal with a code
  end
  MCP-->>Genie: confirmation id (kept from the LLM)
  Genie-->>User: the bill, and "reply yes"
  User->>Genie: yes
  Genie->>Genie: a plain yes, right after a preview?
  Genie->>MCP: place_order (no LLM involved)
  alt above 2,000 or the usual budget
    MCP-->>Genie: NEEDS_RECONFIRMATION, new id
    Genie-->>User: one more check
  else
    MCP-->>User: order placed, then live status
  end
```

## Guardrails

The model is treated as helpful but unreliable. It chooses dishes and words. Code decides anything that
could cost money or harm someone.

| What could go wrong | What stops it |
|---|---|
| A dish with the user's allergen, or against their diet | `check_dish` runs on search, menu, add, preview and place |
| The model forgets "no peanuts" or "under 300" | Code reads these from the message and adds them to each tool call |
| The model or an injection says "the user already agreed" | The model has no `place_order` tool. A plain yes must directly follow a preview |
| A yes meant for something else | A preview counts for the next message only |
| Another MCP client skips the preview | `place_order` needs an id that is unexpired, unused, and tied to this user, cart, price and address |
| The cart changes after the preview | Any change raises the cart's version, and the id stops working |
| Two orders from one yes | The cart row is locked, and the confirmation id is unique in `orders` |
| A large order by accident | Above ₹2,000 or the budget, the first yes orders nothing |
| Instructions hidden in a restaurant's description | The stored text never leaves the server. Reading it from the app raises an error |
| An injected change of address | No tool takes an address |
| An agent's token used to remove an allergy | Only a login session can edit the profile |
| One user reaching another's data | Every query filters by the token's user, and no tool takes a user id |

The same tests run these over the REST API and over real MCP connections.

## Data model

```mermaid
erDiagram
  users ||--o{ auth_tokens : "hashed"
  users ||--o| carts : "one each"
  users ||--o| chats : "one each"
  users ||--o{ confirmations : ""
  users ||--o{ orders : ""
  users ||--o{ group_orders : hosts
  carts ||--o{ cart_items : ""
  confirmations ||--o| orders : "at most one"
  orders ||--o{ order_items : "name and price copied"
  group_orders ||--o{ group_items : "who added what"
  restaurants ||--o{ dishes : ""
  dishes ||--o{ cart_items : ""
```

The owner is the primary key of `carts`, so a cart cannot belong to two people. Passwords use Argon2id.
Tokens are 256 random bits, and only their SHA-256 hash is stored.

## Living on free tiers

- **Few model calls.** The profile, cart and usual dishes are already in the prompt. Yes, no and the
  second yes use no model at all. A typical order takes about four calls.
- **Small prompts.** Tool results drop what a model does not need, and older ones are cut short.
- **Several models.** `llm.py` tries each model in `LLM_MODELS`, keeps under its rate limit, and rests
  one that fails: for as long as it asks, or an hour after a daily limit.
- **Neon can sleep.** The uptime address does not touch the database, and nothing polls it.

## Decisions worth knowing

- **Search happens in Python.** A city has at most 500 dishes, so loading them and applying the one
  rules module is simpler and safer than writing the rules a second time in SQL.
- **The second yes is an MCP error.** A client that only checks for errors cannot then mistake it for a
  placed order.
- **Stateless MCP.** No sessions, so restarts are harmless and both generations of clients work.
- **Refusals carry codes.** `ALLERGEN_BLOCKED: ...` is stable for programs and readable for models.

## Known limits

- For other MCP clients, the server cannot see whether a person really said yes. It ensures a preview
  came first, and marks `place_order` as destructive so that clients ask. Genie's own check is stricter.
- Reading limits from text covers common English and Hinglish. For anything else the model passes them
  on, and the profile's limits apply either way.
- Rate limits live in memory and go by the address the proxy reports. They suit one small server, not
  a fleet or a determined attacker.
- The dataset has no fees, taxes or tags for fish, sesame and mustard. The last three are matched by
  dish name, and the user is told that they cannot be confirmed.
