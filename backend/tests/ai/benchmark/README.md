# R1 benchmark scaffold

Offline checks for the Enterprise AI tool catalog. No live LLM and no database are needed.

Run: `docker compose exec backend pytest -q tests/ai/benchmark`

## What is here

- `fixtures/r1_prompt_cases.json`: 300+ prompts. Each case has `id`, `prompt`, `kind` and `expected`.
  - `kind: "metric"`: `match_metric(prompt)` must return the metric with id `expected` (the zero-token instant answer).
  - `kind: "tool"`: `expected` must be a real agent tool in a domain pack (or core), and no instant metric may steal the prompt.
- `test_r1_benchmark_catalog.py`: catalog guards (expand tool, primary model default, domain packs, metric registry) and the parametrized prompt cases.

## How to grow it to 300+ cases

1. Add cases in batches of about 30 per domain (finance, inventory, merch, production, commercial, hr). Keep `id` unique (`<domain>_<n>`).
2. Cover English, Bangla and Banglish phrasing of the same question. Put the Bangla text straight in the JSON (UTF-8).
3. Add negative cases (`kind: "tool"`) for "why / compare / forecast" questions that must reach the agent, not an instant metric.
4. When a new tool or metric ships, add at least 3 prompts for it in the same change.
5. Later phase: add a second fixture file with `expected_tools` lists, replayed against a recorded model transcript (still offline).
6. Never put real customer names, amounts or secrets in prompts.
