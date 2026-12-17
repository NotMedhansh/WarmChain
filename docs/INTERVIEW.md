# 15 likely interview questions about WarmChain

These answers describe the code as it is in this repo. Read the file named in
each answer before the interview so you can open it and point. If you change the
code, change the answer. Where an answer says [measured], use your own number.

One rule for all of them: say what you chose, why, what it costs, and what you
would change. Interviewers trust a candidate who names the weak spot first.

---

**1. Walk me through what happens when a cold wave is declared.**

The API Lambda (`app.py: cold_wave`) runs one DynamoDB transaction with three
parts: an idempotency marker that must not already exist, the zone's temperature
override, and an activity-feed entry. Then it publishes `ColdWaveDeclared` to an
EventBridge bus. A rule invokes the allocator Lambda. The allocator reads the
table with consistent reads, `plan()` recomputes every need's priority and
returns a list of moves, and `apply()` executes each move as its own transaction.
The browser polls `/state` every two seconds and redraws.

**2. How do you guarantee two shelters never get the same item?**

Every allocation is a `TransactWriteItems` call (`allocation.py: assign`). The
item update carries the condition `status = AVAILABLE`. The need's counter update
carries `qty_allocated < qty_needed`. If two requests race, DynamoDB serialises
them; the second finds the status already ALLOCATED, its condition fails, and
the whole transaction is cancelled, including its counter increment. I do not
rely on reading first. The read can be stale and it is still safe.

**3. Why a transaction? Isn't one conditional write enough?**

One conditional write protects the item. But the need has a counter that must
move with it. Two separate writes could crash in between and leave the counter
wrong, so a shelter would look full when it is not. The transaction makes both
rows change or neither. Cost: transactional writes consume double the write
capacity, and there is a limit of 100 items per transaction. I use 3 or 4.

**4. How do you know it works under real concurrency?**

Three levels. Unit tests reproduce the stale-read interleaving deterministically.
An integration test on the deployed stack releases 40 threads at the same
instant to claim one item: [measured: 1 won, 39 got HTTP 409]. The load test
fires [N] claims at [M] items with capacity for half of them, then calls
`/audit`, which recomputes every counter from the raw item rows. [State your
result.] The limit of this evidence: it is a test, not a proof, and my local
mode uses an in-memory imitation of DynamoDB that serialises requests, so I only
trust the runs against real DynamoDB.

**5. EventBridge delivers at least once. What happens on a duplicate?**

Two layers (`allocator.py`). First, the allocator records a marker per event ID
after it finishes and skips events it has already finished. Second, the engine
is a reconciler: it computes what should change from current state, so running
it again on an unchanged world produces an empty plan. Even two copies running
at the same moment are safe, because every write is conditional. I write the
marker after the work, not before, so a crash causes a retry rather than a
silently skipped event.

**6. What if the API writes to DynamoDB and crashes before publishing the event?**

That is the dual-write problem and my design has that gap. The event is lost.
Today it is softened in two ways: a client retry re-publishes with the same
event ID, and any later event triggers a full reconcile that picks up the missed
change. The correct fix is an outbox: enable DynamoDB Streams and publish events
from the stream, so the write and the event cannot diverge. I did not build that
in three days and I say so in the README.

**7. Why DynamoDB and not a relational database?**

I needed atomic conditional updates on single rows, pay-per-request pricing that
costs nothing when idle, and no connection management from Lambda. DynamoDB gives
all three. What I gave up: ad-hoc queries and joins. My "list everything" reads
are scans. With PostgreSQL the allocation would be `SELECT ... FOR UPDATE SKIP
LOCKED`, which is also a good design; I would then need RDS Proxy or Aurora
Serverless and something always running.

**8. Your allocator scans the whole table. What happens at 1 million items?**

It breaks: a scan reads every row, so cost and latency grow linearly, and one
scan page is capped at 1 MB. I chose it because the demo has under 500 rows and
one scan is one request. To scale I would add a GSI keyed on status and item
type so the allocator queries only available stock and open needs for one type,
trigger allocation per item type rather than globally, and keep a small summary
item for the dashboard instead of scanning on every poll. Note that GSIs are
eventually consistent, which is fine here because conditions guard every write.

**9. How does the priority score work, and why greedy matching?**

Score = urgency × 10, plus 2 per degree the forecast minimum is below 15 °C, plus
25 at or below 4 °C (`priority.py`). The 4 °C threshold follows the IMD's plains
criterion; the weights are mine and I would tune them with shelter staff. Greedy
is correct here because items are single units and each need has one number: the
best outcome is simply to serve needs in priority order. If I added distance or
per-pair cost it would become an assignment problem, and I would use min-cost
flow or the Hungarian algorithm.

**10. What stops items bouncing between two shelters?**

A margin. A need must outrank the current holder by at least 10 points to take
an item back (`STEAL_MARGIN`). There is a test where a 6-point gap causes no
movement. Shipped items never move, enforced by the condition `status =
ALLOCATED` in the move transaction, not by application logic alone.

**11. Why polling instead of WebSockets?**

Time and risk. Polling is one GET endpoint and works everywhere. The price is up
to two seconds of delay and a table read per open tab every two seconds. At real
scale that is wasteful. Next step: DynamoDB Streams to a Lambda that pushes over
API Gateway WebSockets or AppSync subscriptions.

**12. Why one Lambda for the whole API?**

Speed of delivery: one package, one set of logs, one thing to keep warm. The
cost is coarse permissions (the whole API role can call Bedrock and write to the
table) and a shared timeout and memory size. I would split out the image-analysis
route first, because it is the only one that needs Bedrock and S3 access and has
a different latency profile.

**13. How did you handle Bedrock being unreliable or unavailable?**

Three decisions (`vision.py`). The model only suggests; a human confirms, because
size from a photo is a guess. Model output is parsed and clamped to fixed lists,
and anything unparseable becomes manual entry. Any Bedrock error, including no
access, falls back to manual entry so donation never blocks. There is also a
daily call cap in DynamoDB for cost. And a mock mode, labelled as simulated in
the UI, so the rest of the system is testable without the model.

**14. You planned OR-Tools. Why isn't it there?**

I measured it. OR-Tools with its required numpy and pandas unpacks to about
202 MB, and a Lambda zip is limited to 250 MB, so it realistically needs a
container image. That is Docker, ECR and slower cold starts for the feature I
ranked last. A volunteer run has few stops, so I enumerate every ordering up to 7
stops per phase, which is exact, and fall back to nearest-neighbour plus 2-opt
above that. I checked it against OR-Tools locally: same 42.71 km on the seed
data. What is missing: road distances, vehicle capacity, time windows. Those are
exactly what would justify OR-Tools.

**15. What would you do differently, and what did AI write?**

Differently: build the outbox from the start, design the GSI before writing the
scan, and add authentication, because an open API with a shared admin token is
only acceptable for a demo. On AI: answer this truthfully in your own words. For
example: "I specified the features, the guarantees and the stack. Claude wrote
the first version of the code and docs. I read it, deployed it, ran the
concurrency and load tests against real AWS, and changed [what you changed]. The
rules required disclosing AI tools and I did, in the writeup." Then be ready to
open `allocation.py` and explain any line. That file is the interview.

---

## Bonus: questions to practise answering without notes

- What is the difference between optimistic and pessimistic concurrency control, and which is this? (Optimistic: no lock is held; a condition is checked at write time.)
- What does `ConsistentRead` change, and why does `/state` not use it?
- What is in the dead-letter queue and when would a message land there?
- If the allocator Lambda times out halfway through applying a plan, what state is the system in? (Each move is its own transaction, so a consistent prefix is applied. The marker was not written, so the retry re-plans and finishes.)
- Who is the customer here, and how would you find out whether the priority formula is right for them?
