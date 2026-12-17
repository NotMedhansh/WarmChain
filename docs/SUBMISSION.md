# WarmChain: submission writeup

> Fill every [bracket] with your own facts before submitting. Do not submit a number you have not measured.

## The problem

In a North Indian winter, people sleeping rough survive the night around an
alaav, a small street fire. Warm clothing is the other defence, and it mostly
arrives as donations. Donations are plentiful but badly distributed: collection
drives do not know which shelter is short of what, so one shelter gets a third
pile of sweaters while another has no blankets on the coldest night.
[Add one sourced fact about Gurgaon or Delhi NCR winters here, with a link. If you cannot source it, leave this out.]

That is a fulfilment problem: inventory, demand, priorities that change with the
weather, and a rule that one item cannot be promised twice.

## What I built

WarmChain treats donated clothing the way a fulfilment network treats stock.

1. **Donate.** A donor photographs an item. Amazon Bedrock suggests type, size and condition. The donor confirms and the item enters inventory.
2. **Need.** Shelters post what they need. Each need gets a priority from its urgency and the forecast minimum temperature of its area.
3. **Allocate.** An engine matches stock to the highest-priority needs. One item can never be allocated to two shelters.
4. **Re-plan.** When an area's forecast drops into cold-wave range, priorities change and unshipped stock is re-routed. The map updates within two seconds.
5. **Deliver.** A volunteer gets a pickup-then-delivery route.

## Where AWS fits

| Service | Role |
|---|---|
| Lambda (Python) | API, allocation engine, forecast fetcher |
| API Gateway (HTTP API) | Public API with throttling |
| DynamoDB | Single table. Conditional writes and `TransactWriteItems` enforce "one item, one shelter" |
| EventBridge | Custom bus for domain events, plus the hourly forecast schedule |
| Bedrock | Vision model tags donated items ([model ID you deployed]) |
| S3 | Donated-item photos, private, auto-deleted after 7 days |
| SQS | Dead-letter queue for allocation events that keep failing |
| Amplify Hosting | React frontend |
| AWS SAM | All infrastructure as code, one command to deploy and to delete |
| AWS Budgets | Spend alert |

## The part I am proudest of

The allocator plans from a snapshot and then applies each change as a DynamoDB
transaction that re-checks its own assumptions. Stale reads, concurrent
allocators and duplicate events can only cause a rejected write. An audit
endpoint recomputes every invariant from raw rows, and the UI shows the result.

Evidence:
- 23 unit tests, including a 120-step random-operation test that audits after every step.
- On the deployed stack, 40 threads claimed one item at the same instant: [result of your run, e.g. "1 succeeded, 39 rejected"].
- Load test: [paste the measured table from loadtest/results]. Integrity checks: [all passed / state exactly what failed].

## What is simulated

- The cold wave in the demo is a simulated temperature override, labelled on screen.
- Shelters are fictional. Coordinates are approximate.
- [If you stayed in mock mode: photo tagging in the video is simulated and labelled so. Otherwise delete this line.]
- Route distances are straight-line, and the router is not OR-Tools.
- There is no sign-in.

## What I would do next

Real shelter onboarding with accounts, road-distance routing with vehicle
capacity, WebSocket updates instead of polling, an outbox via DynamoDB Streams
so no event can be lost, and index-based reads so the table can grow.

## Tools and credits

- AI tools: Claude (Anthropic) generated the first version of the code, tests and documents from my specification; I reviewed, deployed, tested and modified it. [Edit so this is exactly true. List any other AI tool you used.]
- Open source and data: React, Vite, Leaflet, OpenStreetMap (ODbL), Open-Meteo (CC BY 4.0), boto3, moto, pytest. Full table with licences in the README.

## Links

- Repository: [public GitHub URL]
- Demo video: [YouTube URL, public or unlisted, checked in a signed-out window]
- Live app: [Amplify URL]
