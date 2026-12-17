"""Duplicate events and duplicate requests must change nothing the second time."""
import allocator
from conftest import ADMIN
from wc import audit, db


def snapshot():
    w = db.load_world()
    return ({i: (v["status"], v.get("need_id")) for i, v in w["ITEM"].items()},
            {n: v["qty_allocated"] for n, v in w["NEED"].items()},
            {z: v.get("override_min_c") for z, v in w["ZONE"].items()})


def feed_len():
    return len(db.recent_activity(limit=500))


def test_same_eventbridge_event_delivered_twice(api, seeded):
    event = {"id": "eb-1", "detail-type": "ItemConfirmed", "source": "warmchain",
             "detail": {"event_id": "dup-123", "item_id": "i-001"}}
    first = allocator.handler(event, None)
    before, feed = snapshot(), feed_len()
    second = allocator.handler(event, None)
    assert first["duplicate"] is False and second["duplicate"] is True
    assert snapshot() == before and feed_len() == feed


def test_cold_wave_request_repeated_with_same_idempotency_key(api, seeded):
    headers = {**ADMIN, "idempotency-key": "wave-1"}
    body = {"zone_id": "z-badsh", "temp_c": 2}
    s1, r1 = api("POST", "/admin/coldwave", body, headers)
    before, feed = snapshot(), feed_len()
    s2, r2 = api("POST", "/admin/coldwave", body, headers)
    assert (s1, s2) == (200, 200)
    assert r1["duplicate"] is False and r2["duplicate"] is True
    assert snapshot() == before
    assert feed_len() == feed                    # no second feed entry, no second reallocation
    assert audit.audit()["ok"]


def test_engine_rerun_on_unchanged_world_is_a_no_op(api, seeded):
    before, feed = snapshot(), feed_len()
    for _ in range(3):
        _, r = api("POST", "/admin/allocate", headers=ADMIN)
        assert r["applied"] == 0
    assert snapshot() == before and feed_len() == feed


def test_item_confirm_sent_twice_creates_one_item(api, seeded):
    body = {"item_id": "i-retry", "item_type": "blanket", "size": "ONE",
            "condition": "good", "zone_id": "z-sec14"}
    _, r1 = api("POST", "/items", body)
    n_items, state, feed = len(db.load_world()["ITEM"]), snapshot(), feed_len()
    _, r2 = api("POST", "/items", body)
    assert r1["created"] is True and r2["created"] is False
    assert len(db.load_world()["ITEM"]) == n_items
    assert snapshot() == state and feed_len() == feed


def test_need_posted_twice_creates_one_need(api, seeded):
    body = {"need_id": "n-retry", "shelter_id": "s-sadar", "item_type": "shawl",
            "size": "ANY", "qty": 1, "urgency": 4}
    _, r1 = api("POST", "/needs", body)
    state = snapshot()
    _, r2 = api("POST", "/needs", body)
    assert r1["created"] is True and r2["created"] is False
    assert snapshot() == state
    assert db.get("NEED", "n-retry")["qty_allocated"] == 1   # one shawl, allocated once


def test_crash_before_marker_is_retried_not_skipped(api, seeded, monkeypatch):
    """If the allocator dies before recording the event, the redelivery must run."""
    api("POST", "/items", {"item_id": "i-late", "item_type": "jacket", "size": "L",
                           "condition": "good", "zone_id": "z-sec14"})
    assert not db.event_done("never-finished")
    r = allocator.handler({"id": "x", "detail-type": "ItemConfirmed",
                           "detail": {"event_id": "never-finished"}}, None)
    assert r["duplicate"] is False and db.event_done("never-finished")
