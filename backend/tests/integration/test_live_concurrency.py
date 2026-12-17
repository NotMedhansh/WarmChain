"""Real-concurrency test against the DEPLOYED stack (moto cannot prove this).

    WARMCHAIN_API=https://xxxx.execute-api.ap-south-1.amazonaws.com \
    WARMCHAIN_ADMIN_TOKEN=... python -m pytest backend/tests/integration -q

40 threads claim ONE item for 40 different needs at the same instant.
Exactly one must win. Skipped unless WARMCHAIN_API is set.
"""
import json
import os
import threading
import urllib.error
import urllib.request
import uuid

import pytest

API = os.environ.get("WARMCHAIN_API", "").rstrip("/")
TOKEN = os.environ.get("WARMCHAIN_ADMIN_TOKEN", "")
pytestmark = pytest.mark.skipif(not (API and TOKEN), reason="set WARMCHAIN_API and WARMCHAIN_ADMIN_TOKEN")


def post(path, body):
    req = urllib.request.Request(API + path, data=json.dumps(body).encode(), method="POST",
                                 headers={"content-type": "application/json", "x-admin-token": TOKEN})
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def get(path):
    with urllib.request.urlopen(API + path, timeout=40) as r:
        return json.loads(r.read())


def test_forty_simultaneous_claims_one_winner():
    run = uuid.uuid4().hex[:6]
    state = get("/state")
    shelters = [s["id"] for s in state["shelters"]]
    item_id = f"live-{run}-item"
    assert post("/items", {"item_id": item_id, "item_type": "loadtest", "size": "STOCK",
                           "condition": "good", "zone_id": state["zones"][0]["id"]})[0] == 200
    needs = []
    for i in range(40):
        nid = f"live-{run}-n{i}"
        assert post("/needs", {"need_id": nid, "shelter_id": shelters[i % len(shelters)],
                               "item_type": "loadtest", "size": "NEED", "qty": 1, "urgency": 1})[0] == 200
        needs.append(nid)
    gate, results = threading.Barrier(len(needs)), []

    def claim(nid):
        gate.wait()                      # release all threads together
        results.append(post(f"/items/{item_id}/claim", {"need_id": nid})[0])
    threads = [threading.Thread(target=claim, args=(n,)) for n in needs]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(results) == [200] + [409] * 39, results
    assert get("/audit")["ok"] is True


def test_duplicate_cold_wave_request_applies_once():
    key = uuid.uuid4().hex
    zone = get("/state")["zones"][0]["id"]

    def send():
        req = urllib.request.Request(
            API + "/admin/coldwave", data=json.dumps({"zone_id": zone, "temp_c": 2}).encode(),
            method="POST", headers={"content-type": "application/json", "x-admin-token": TOKEN,
                                    "idempotency-key": key})
        with urllib.request.urlopen(req, timeout=40) as r:
            return json.loads(r.read())
    first, second = send(), send()
    assert (first["duplicate"], second["duplicate"]) == (False, True)
    assert post("/admin/coldwave/clear", {"zone_id": zone})[0] == 200
    assert get("/audit")["ok"] is True
