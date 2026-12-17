#!/usr/bin/env python3
"""WarmChain load test. Standard library only.

    python loadtest/run.py --api https://xxxx.execute-api.ap-south-1.amazonaws.com --token YOUR_ADMIN_TOKEN

What it does
  1. WRITE   Creates --items inventory rows concurrently (POST /items).
  2. CLAIM   Claim storm: --workers threads fight over those items for a set of
             needs whose total capacity is HALF the item count. Every claim is a
             DynamoDB transaction. Expect many 409s: those are the conditional
             writes rejecting the losers, which is the point.
  3. READ    GET /state repeatedly.
  4. AUDIT   GET /audit recomputes every invariant from raw rows. The run FAILS
             if any item is double-allocated, any need is over-filled, or the
             number of successful claims differs from what the table shows.
  5. Resets the demo data (unless --keep).

It uses a dedicated item type ("loadtest", admin only) with sizes that the
allocation engine never matches, so the only writers to these rows are the
racing claims. Results are written to loadtest/results/. Every number in the
report is measured by this run. Nothing is estimated.

Cost: roughly (items + claims + reads) requests, a few thousand by default.
That is far inside the Lambda / API Gateway / DynamoDB free allowances, but it
is real usage on your account.
"""
import argparse
import json
import os
import platform
import random
import statistics
import sys
import time
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone


def request(api, method, path, body=None, token=None):
    data = json.dumps(body or {}).encode() if method == "POST" else None
    req = urllib.request.Request(api + path, data=data, method=method,
                                 headers={"content-type": "application/json",
                                          **({"x-admin-token": token} if token else {})})
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            status, payload = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, payload = e.code, e.read()
    except Exception as e:  # timeout, connection reset
        return 0, {"error": str(e)}, (time.perf_counter() - t0) * 1000
    ms = (time.perf_counter() - t0) * 1000
    try:
        return status, json.loads(payload or b"{}"), ms
    except json.JSONDecodeError:
        return status, {}, ms


def pct(values, p):
    if not values:
        return None
    s = sorted(values)
    return round(s[min(len(s) - 1, int(round(p / 100 * (len(s) - 1))))], 1)


def summarise(name, results, wall):
    lat = [ms for _, _, ms in results]
    codes = {}
    for status, _, _ in results:
        codes[str(status)] = codes.get(str(status), 0) + 1
    return {"phase": name, "requests": len(results), "wall_seconds": round(wall, 2),
            "requests_per_second": round(len(results) / wall, 1) if wall else None,
            "status_codes": codes, "latency_ms": {
                "p50": pct(lat, 50), "p95": pct(lat, 95), "p99": pct(lat, 99),
                "max": round(max(lat), 1) if lat else None,
                "mean": round(statistics.mean(lat), 1) if lat else None}}


def run_phase(name, workers, jobs):
    t0 = time.perf_counter()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(lambda j: j(), jobs))
    return results, summarise(name, results, time.perf_counter() - t0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", required=True)
    ap.add_argument("--token", default=os.environ.get("WARMCHAIN_ADMIN_TOKEN"),
                    help="admin token (or set WARMCHAIN_ADMIN_TOKEN)")
    ap.add_argument("--items", type=int, default=200)
    ap.add_argument("--workers", type=int, default=50)
    ap.add_argument("--claims", type=int, default=1500)
    ap.add_argument("--reads", type=int, default=200)
    ap.add_argument("--keep", action="store_true", help="do not reset the demo afterwards")
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()
    api = a.api.rstrip("/")
    if not a.token:
        sys.exit("Admin token required: --token or WARMCHAIN_ADMIN_TOKEN")
    rng = random.Random(a.seed)
    run_id = uuid.uuid4().hex[:6]

    status, state, _ = request(api, "GET", "/state")
    if status != 200:
        sys.exit(f"GET /state failed with {status}: {state}")
    zones = [z["id"] for z in state["zones"]]
    shelters = [s["id"] for s in state["shelters"]]
    mode = state["config"]

    # Needs first: capacity is half the item count, so the storm must leave
    # half the items unclaimed and every need exactly full.
    per_need = 5
    n_needs = max(1, a.items // (2 * per_need))
    need_ids = [f"lt-{run_id}-n{i}" for i in range(n_needs)]
    for i, nid in enumerate(need_ids):
        s, body, _ = request(api, "POST", "/needs", {
            "need_id": nid, "shelter_id": shelters[i % len(shelters)], "item_type": "loadtest",
            "size": "NEED", "qty": per_need, "urgency": 1}, a.token)
        if s != 200:
            sys.exit(f"Could not create load-test need ({s}): {body}. Is the admin token right?")
    capacity = n_needs * per_need

    item_ids = [f"lt-{run_id}-i{i}" for i in range(a.items)]
    w_results, w_sum = run_phase("write: POST /items", a.workers, [
        (lambda iid=iid: request(api, "POST", "/items", {
            "item_id": iid, "item_type": "loadtest", "size": "STOCK", "condition": "good",
            "zone_id": rng.choice(zones)}, a.token)) for iid in item_ids])

    pairs = [(rng.choice(item_ids), rng.choice(need_ids)) for _ in range(a.claims)]
    c_results, c_sum = run_phase("claim storm: POST /items/{id}/claim", a.workers, [
        (lambda p=p: request(api, "POST", f"/items/{p[0]}/claim", {"need_id": p[1]})) for p in pairs])
    wins = sum(1 for s, _, _ in c_results if s == 200)
    rejected = sum(1 for s, _, _ in c_results if s == 409)
    won_items = [p[0] for p, r in zip(pairs, c_results) if r[0] == 200]

    r_results, r_sum = run_phase("read: GET /state", min(a.workers, 20), [
        (lambda: request(api, "GET", "/state")) for _ in range(a.reads)])

    _, audit, _ = request(api, "GET", "/audit")
    _, after, _ = request(api, "GET", "/state")
    lt_items = [i for i in after.get("items", []) if i["id"].startswith(f"lt-{run_id}-")]
    lt_needs = [n for n in after.get("needs", []) if n["id"].startswith(f"lt-{run_id}-")]
    held = sum(1 for i in lt_items if i["status"] == "ALLOCATED")
    checks = {
        "audit_ok": bool(audit.get("ok")),
        "no_item_won_twice": len(won_items) == len(set(won_items)),
        "successful_claims_equal_items_held": wins == held,
        "need_counters_equal_items_held": sum(n["qty_allocated"] for n in lt_needs) == held,
        "no_need_over_capacity": all(n["qty_allocated"] <= n["qty_needed"] for n in lt_needs),
        "capacity_not_exceeded": held <= capacity,
        "no_unexpected_errors": all(s in (200, 409) for s, _, _ in c_results)
                                and all(s == 200 for s, _, _ in w_results),
    }
    report = {
        "run_id": run_id, "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "target": api, "target_is_local": "localhost" in api or "127.0.0.1" in api,
        "backend_mode": {"events": mode["event_mode"], "vision": mode["vision_mode"]},
        "client": {"python": platform.python_version(), "machine": platform.machine(),
                   "workers": a.workers},
        "config": {"items": a.items, "needs": n_needs, "need_capacity": capacity,
                   "claim_attempts": a.claims, "reads": a.reads},
        "claim_outcome": {"won": wins, "rejected_409": rejected, "items_held_in_table": held},
        "phases": [w_sum, c_sum, r_sum], "integrity_checks": checks,
        "audit_violations": audit.get("violations", ["audit call failed"]),
        "passed": all(checks.values()),
    }
    if not a.keep:
        s, _, _ = request(api, "POST", "/admin/reset", token=a.token)
        report["reset_after"] = s == 200

    out_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "results")
    os.makedirs(out_dir, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    with open(os.path.join(out_dir, f"{stamp}.json"), "w") as f:
        json.dump(report, f, indent=2)

    where = ("LOCAL in-memory backend: single-threaded, NOT representative of AWS"
             if report["target_is_local"] else "deployed AWS stack")
    lines = [f"### Load test {stamp} ({where})", "",
             f"Client: {a.workers} threads, Python {platform.python_version()}. "
             f"Latency is measured at the client and includes network time.", "",
             "| Phase | Requests | Req/s | p50 ms | p95 ms | p99 ms | max ms | Status codes |",
             "|---|---|---|---|---|---|---|---|"]
    for p in report["phases"]:
        l = p["latency_ms"]
        lines.append(f"| {p['phase']} | {p['requests']} | {p['requests_per_second']} | {l['p50']} | "
                     f"{l['p95']} | {l['p99']} | {l['max']} | {p['status_codes']} |")
    lines += ["", f"Claim storm: {a.claims} attempts on {a.items} items for {capacity} places. "
                  f"{wins} won, {rejected} rejected by conditional writes, {held} items held in the table.",
              "", "| Integrity check | Result |", "|---|---|"]
    lines += [f"| {k.replace('_', ' ')} | {'PASS' if v else 'FAIL'} |" for k, v in checks.items()]
    md = "\n".join(lines) + "\n"
    with open(os.path.join(out_dir, f"{stamp}.md"), "w") as f:
        f.write(md)
    print(md)
    print(f"Saved to loadtest/results/{stamp}.json and .md")
    sys.exit(0 if report["passed"] else 1)


if __name__ == "__main__":
    main()
