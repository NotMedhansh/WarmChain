# Decisions, assumptions and limits

Each decision is written so you can defend it out loud: what was chosen, why,
what it costs, and what you would do with more time.

## Assumptions made without asking

1. One city, one hub, tens of shelters, hundreds of items. Not thousands of requests per second.
2. An item is a single unit. A need is "N items of a type and size".
3. An item matches a need when the type is equal and the size is equal (or the need says ANY).
4. Distance does not affect allocation. All shelters are within about 12 km of the hub.
5. No user accounts. Donors and shelters are trusted in the demo; demo controls need an admin token.
6. Once an item is marked shipped it is never taken back.
7. Poor-condition items are recorded and never allocated.

## Allocation and consistency

**Plan from a snapshot, apply with conditions.** `plan()` is a pure function over a
snapshot. `apply()` turns each planned change into one `TransactWriteItems` call.
The item update is conditional on `status = AVAILABLE` (or, for a move,
`status = ALLOCATED AND need_id = <the need we planned to take it from>`), and the
need counter update is conditional on `qty_allocated < qty_needed`.

- Why: correctness then does not depend on reads being fresh or on only one allocator running. The database is the referee.
- Cost: a transaction uses twice the write capacity of plain writes, and a lost race is wasted work that the next run redoes.
- Why not a lock or a single-writer queue (SQS FIFO): that serialises everything and adds a component. Conditions give the same safety per item, and unrelated items do not block each other.

**Why a transaction and not just one conditional write?** Two rows must change
together: the item and the need's counter. Without a transaction a crash between
them leaves a counter that disagrees with the items. The audit endpoint
recomputes the counters from the items to prove they agree.

**Greedy by priority.** Needs are served highest priority first, oldest stock
first. With unit items and one priority number per need there is no cheaper
pairing to find, so greedy gives the best result for that objective. It would
stop being right if cost depended on the item-shelter pair (for example distance),
which would make it an assignment problem.

**Hysteresis (`STEAL_MARGIN = 10`).** An item is taken back only if the new need
outranks the current holder by at least 10 points. Without it, two needs with
nearly equal scores would trade items on every forecast update. The value 10 is
one urgency level; it is a judgement call, not derived.

**Priority formula.** `urgency × 10 + 2 per degree below 15 °C + 25 at or below 4 °C`.
The 4 °C threshold follows the IMD plains criterion for a cold wave (verify the
exact wording on the IMD site before quoting it). The weights are my own.

## Idempotency

EventBridge delivers at least once, and clients retry. Three mechanisms:

1. **Deterministic IDs.** The client chooses `item_id` and `need_id`. Creation uses `attribute_not_exists(pk)`, so a retry returns the original.
2. **Processed-event markers.** The allocator records `EVT#<event_id>` after finishing and skips events it has finished. The marker is written after the work so a crash leads to a retry, not a skip. Markers expire after 24 hours by TTL.
3. **Convergence.** Even if two copies of an event run at once (both pass the marker check), every write is conditional, and re-planning an unchanged world yields nothing to do.

The cold-wave endpoint takes an `Idempotency-Key` header. The marker, the zone
update and the feed entry commit in one transaction.

**Known gap: dual write.** The API writes to DynamoDB and then publishes to
EventBridge. A crash between the two loses the event. Mitigations in place: the
publish is repeated on a client retry (same event ID), and any later event runs
the full reconciler, which picks up the missed change. The proper fix is the
outbox pattern: let DynamoDB Streams publish the events.

## Data model

Single table, `pk` = `KIND#id`, `sk` = `META`. The activity feed is one partition
(`pk = ACT`) sorted by timestamp.

- **Reads use `Scan`.** `/state` and the allocator read the whole table. At demo size that is one request under 1 MB. It does not scale: cost and latency grow with the table. Next step: a GSI on `status#type` for available stock and open needs, and running the allocator per item type instead of globally.
- **The allocator reads with `ConsistentRead`.** `/state` does not (cheaper; the UI can be two seconds stale anyway).
- **The feed partition is a hot key.** Fine at a few writes per second. At scale, shard by day or hour.

## API and events

- **HTTP API, one "Lambda-lith" for all routes.** Fewer cold starts to warm and one thing to deploy. I would split by read/write once routes need different memory, timeouts or permissions (the Bedrock permission is the first candidate).
- **EventBridge between API and allocator** so a donor's request returns quickly and allocation retries on its own, with a dead-letter queue for events that keep failing. SQS would also work and gives batching; EventBridge was chosen for routing by event type and because the hourly schedule uses the same service.
- **Polling every 2 s instead of WebSockets.** One GET endpoint, works through any proxy, trivial to debug. Cost: up to two seconds of delay and a scan per poll per open tab. With more time: API Gateway WebSockets or AppSync subscriptions fed from DynamoDB Streams.
- **Photos go through the API as base64 after being resized in the browser to 1024 px.** Simpler than presigned S3 uploads and the same code path locally. Limit: 1.5 MB per photo. Presigned uploads are the right design for original-size images.

## Bedrock

- **Default model: Amazon Nova Lite through the APAC inference profile.** Accepts images, is inexpensive, and Amazon's own models do not need the extra use-case form that Anthropic models require. The model ID is a deploy parameter.
- **The model only suggests.** The donor confirms. Output is parsed as JSON and clamped to fixed lists; anything else falls back to manual entry.
- **Risk: access.** New or free-plan accounts can be blocked or have zero quota. Fallbacks: another region, or mock mode with clear labels. Test this on day one.
- **Cost control:** daily call cap stored in DynamoDB, API throttling, photos resized before upload.
- Size from a photo is a guess unless a label is visible. That is why the donor confirms.

## Routing

- **OR-Tools is not deployed.** Measured: OR-Tools 9.15 plus its required numpy and pandas is about 202 MB unpacked, against Lambda's 250 MB zip limit. It would need a container image (Docker, ECR, slower cold starts). Not worth it for a feature ranked last.
- **What runs instead:** with up to 7 pickups and 7 deliveries, every ordering is tried (exact). Above that, nearest-neighbour plus 2-opt. On the seed data the result equals OR-Tools (42.71 km).
- **Limits:** straight-line distance, one vehicle, no capacity, no time windows, all pickups before all deliveries. Real routing needs road distances (for example OSRM) and those constraints, which is where OR-Tools earns its place.

## Security and cost

- No authentication on donor and shelter routes. Acceptable only for a demo. Next: Cognito with shelter and volunteer roles.
- Admin token is a NoEcho parameter stored in a Lambda environment variable. Better: Secrets Manager or SSM Parameter Store.
- The Bedrock IAM permission allows any model (`foundation-model/*`). Tighten to the one model in use.
- CORS allows any origin. Restrict to the Amplify domain.
- Photos: private bucket, encrypted, deleted after 7 days. Donor photos can contain faces or homes; do not use real personal photos in the demo.
- Everything is pay-per-request. No always-on resources.
