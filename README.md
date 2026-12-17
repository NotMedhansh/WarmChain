# WarmChain

A small Amazon-style fulfilment system for winter clothing donations in Gurgaon.
Donors photograph an item, shelters post what they need, and an allocation engine
decides which item goes where. When the forecast turns into a cold wave in one
area, unshipped stock is re-routed to the shelters that now need it most.

Built for WeMakeDevs x AWS Winter Hacks (17 to 20 December 2026).

## What is real and what is simulated

Read this first. Nothing in the demo pretends to be more than it is.

| Part | Status |
|---|---|
| Inventory, needs, allocation, reallocation, double-claim protection, idempotency | Real. DynamoDB conditional writes and transactions. |
| Events between the API and the allocator | Real EventBridge on AWS. In local mode they run in-process, and the UI says so. |
| Photo tagging | Real Amazon Bedrock when deployed with `VisionMode=bedrock`. Otherwise **simulated** tags, labelled in the UI. |
| Cold wave | **Simulated.** A demo control overrides one zone's minimum temperature. Labelled "SIMULATED" on the map and in the feed. |
| Forecast | Real Open-Meteo data after the forecast Lambda runs. Until then, **placeholder** seed values, labelled in the UI. |
| Shelters | **Fictional.** Names are invented and marked "(demo)". Coordinates are approximate points in real Gurgaon localities. |
| Volunteer route | Real computation, but distances are **straight-line**, not road distance, and it is **not OR-Tools** (see docs/DECISIONS.md). |
| Sign-in | None. Demo controls are protected by one shared admin token. |

## Architecture

```mermaid
flowchart LR
  subgraph Browser
    UI[React + Vite + Leaflet<br/>hosted on AWS Amplify]
  end
  UI -- HTTPS, polls /state every 2 s --> APIGW[API Gateway<br/>HTTP API, throttled]
  APIGW --> API[API Lambda<br/>Python]
  API -- photo --> S3[(S3<br/>photos, 7-day expiry)]
  API -- Converse API --> BR[Amazon Bedrock<br/>vision model]
  API -- conditional writes --> DDB[(DynamoDB<br/>single table)]
  API -- ItemConfirmed / NeedPosted /<br/>ColdWaveDeclared --> EB{{EventBridge<br/>custom bus}}
  EB --> ALLOC[Allocator Lambda<br/>plan, then transact]
  ALLOC -- TransactWriteItems --> DDB
  ALLOC -. failed events .-> DLQ[(SQS dead-letter queue)]
  SCHED[EventBridge schedule<br/>hourly] --> FC[Forecast Lambda]
  FC -- Open-Meteo --> DDB
  FC -- ForecastUpdated --> EB
  BUD[AWS Budgets alert] -. email .-> You
```

The idea that matters most: **the allocator never trusts what it read.** It plans
from a snapshot, then every change is one DynamoDB transaction whose conditions
re-check the plan's assumptions (item still available, need not full, item not
shipped). A stale read, a second allocator, or a duplicate event can only get a
transaction rejected. It cannot give one item to two shelters.

## Try it in two minutes (no AWS account)

```bash
pip install -r backend/requirements-dev.txt
python local/server.py                 # terminal 1: backend on :8787, admin token "local-demo"
cd frontend && npm install && npm run dev   # terminal 2: open the printed URL
```

Type `local-demo` into the admin token box, choose Badshahpur, press
**Trigger simulated cold wave**. Two jackets move from the Sector 14 shelter to
Badshahpur; the map, queue and feed update within two seconds. **Reset demo** puts
everything back.

Local mode uses an in-memory imitation of DynamoDB and serves one request at a
time. It proves the logic, not concurrency.

## Deploy to AWS

Step-by-step, beginner-friendly, with budget alarm and teardown: [docs/DEPLOY.md](docs/DEPLOY.md).

## Tests

```bash
cd backend && python -m pytest -q        # 23 unit tests, no AWS needed
```

- `test_double_claim.py`: second claim rejected; stale-read race has one winner; needs cannot be over-filled; shipped items cannot move; 120 random operations never break an invariant.
- `test_idempotency.py`: same EventBridge event twice; same cold-wave request twice; engine re-run is a no-op; duplicate item and need posts; crash before the marker is retried.
- `test_allocation.py`: priority order, cold-wave reallocation, hysteresis, routing, vision fallback, admin protection.
- `tests/integration/test_live_concurrency.py`: 40 threads claim one item on the **deployed** stack. Run it after deploying (see DEPLOY.md).

## Load test

```bash
python loadtest/run.py --api <ApiUrl> --token <admin token>
```

**Results: not measured yet.** Run the command against your deployed stack and
paste the generated table from `loadtest/results/` here. Do not report numbers
from local mode as system performance.

<!-- LOADTEST-RESULTS: paste the generated markdown below this line -->

Measured so far (on the build machine, not AWS):

- OR-Tools 9.15 with its required numpy and pandas unpacks to about 202 MB on Linux x86_64, against Lambda's 250 MB zip limit. That is why it is not deployed.
- On the seed data (7 pickups, 7 deliveries) the deployed router and OR-Tools both produce 42.71 km. Reproduce with `python scripts/compare_ortools.py`.

## Repository map

```
template.yaml            AWS SAM: API, Lambdas, DynamoDB, S3, EventBridge, DLQ, budget
backend/src/app.py       API Lambda (router, donor/shelter/admin endpoints)
backend/src/allocator.py Allocator Lambda (EventBridge target, idempotent)
backend/src/forecast.py  Forecast Lambda (Open-Meteo)
backend/src/wc/          allocation engine, priority, audit, vision, routing, seed
backend/tests/           unit tests (moto) and live integration tests
local/server.py          run everything on a laptop without AWS
loadtest/run.py          load test with integrity checks
frontend/                React + Vite + Leaflet
docs/                    deploy guide, decisions, submission writeup, video script, interview prep
```

## Credits and licences

Everything not written for this project, as the hackathon rules require:

| What | Licence | Use |
|---|---|---|
| React, Vite | MIT | frontend |
| Leaflet | BSD-2-Clause | map |
| OpenStreetMap tiles and data | ODbL, © OpenStreetMap contributors | base map (attribution shown on the map) |
| Open-Meteo forecast API | data CC BY 4.0, free for non-commercial use | minimum temperatures |
| boto3 | Apache-2.0 | AWS SDK (in the Lambda runtime) |
| moto, pytest | Apache-2.0, MIT | tests only |
| OR-Tools | Apache-2.0 | optional local comparison script only |

**AI tools used:** Claude (Anthropic) generated the first version of the code,
tests and documents in this repository from my specification. I reviewed,
ran, deployed and changed it. <!-- Edit this sentence so it is exactly true for you. -->

Project code: MIT, see [LICENSE](LICENSE).
