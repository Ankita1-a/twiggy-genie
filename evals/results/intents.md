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
