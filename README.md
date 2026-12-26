# Archie

System design sized to your numbers. Describe an app, set its traffic, users, p95, uptime and MRR, and Archie gives you an architecture with named cloud products, a cost estimate against your budget, a build or migration plan, and a prompt you can paste into Claude or ChatGPT to start building.

Two modes:
- **Founder**: starting from an idea. Cheapest, simplest setup a small team can run, plus an MVP build plan.
- **CTO** (hidden for now, see [Run it](#run-it)): starting from an existing system. Archie maps your current stack, shows what to add, keep and remove, and writes a migration plan.

Drag the growth slider to see how the architecture and cost change as your users grow.

## How it works

```
description ──► Claude (analyze) ──► features + estimated numbers
                                            │  you edit any number
                                            ▼
                               rules engine (instant, deterministic)
                               architecture · cost · warnings · diff
                                            │
                                            ▼
                    Claude (details) ──► summary · data model · API · plan
                                            │
                                            ▼
                                  copy-paste prompt for any LLM
```

Claude doesn't decide the architecture: **the rules do**. That keeps results consistent, testable and explainable: every component shows the rule that added it and the number behind it. Claude reads the free text and writes the parts rules can't (data model, API, plan). If it disagrees with the rules, its changes show up as suggestions, never silent overrides.

## The rules (v1)

| # | When | Then |
|---|---|---|
| R1 | Peak < 50 req/s, team ≤ 3 | One managed app platform |
| R2 | Peak 50–2,000 req/s, or a smaller peak with a team > 3 | Load balancer + ≥ 2 autoscaling app servers |
| R3 | Peak > 2,000 req/s | Container orchestration (Kubernetes only if team ≥ 8) |
| R4 | Peak ≥ 10× average | Serverless instead of R1 or R2; aggressive autoscaling on top of R3 |
| R5 | Always | Managed Postgres (standby at ≥ 99.9%) |
| R6 | Writes > 1,000/s | Write-scalable database for hot paths |
| R7 | Reads > 5× writes and > 300/s | Read replicas |
| R8 | DB data > 2 TB/year | Partitioning + archive |
| R9 | Files or media | Object storage + signed URLs |
| R10 | Reads > 50/s, and p95 < 200 ms or reads > 10× writes | Redis cache |
| R11 | Global users or media | CDN |
| R12 | Search | Postgres full-text, then a search engine past 200 reads/s |
| R13 | Background work or payments | Queue + workers |
| R14 | Realtime | WebSockets + pub/sub |
| R15 | Uptime ≥ 99.9% | Multi-AZ + automatic failover |
| R16 | Uptime ≥ 99.99% | Standby region with a live database replica |
| R17 | Cost > budget | Warning + the cheapest fix for the biggest item |
| R18 | Payments / health data / EU users | Payment provider (PCI), HIPAA, GDPR guidance |

Always included: auth, monitoring, CI/CD, secrets manager, backups. Products are mapped for AWS, Google Cloud and Azure in `engine/catalog.json`. Prices are rough list-price ballparks for sizing, not quotes.

## Run it

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn engine.main:app --reload
```

Open http://localhost:8000. The architecture, costs and prompt work without credentials. "Read my description", "Write the full plan" and CTO mode need Claude, and are switched off and hidden for now: to use them, set `LLM_ENABLED = True` in `engine/main.py`, then run `ant auth login` or set `ANTHROPIC_API_KEY`.

Tests: `.venv/bin/python -m pytest` and `node tests/ui_check.js`

## Layout

- `engine/rules.py`: the rules engine
- `engine/catalog.json`: products per cloud, prices, cost-saving tips
- `engine/llm.py`: the two Claude calls (structured output, validated with Pydantic)
- `engine/handoff.py`: the copy-paste prompt
- `engine/main.py`: FastAPI app; serves `web/`
- `web/`: plain HTML/CSS/JS, no build step

## Deploying

No API key is needed while the Claude features are off. Once they're on, set `ANTHROPIC_API_KEY` in the host's secret store. The LLM endpoints are limited to 30 calls per IP per hour and 200 a day in total, in memory; also set a spending limit on the key. Behind a proxy, set `FORWARDED_ALLOW_IPS` to the proxy's addresses so the limit sees real client IPs. Don't use `*`: visitors could then fake their IP.

## Next

Stack comparison, stress tests, interactive diagram, real pricing data, accounts and saved designs, an MCP server on the same engine, and an evaluation set of example apps.
