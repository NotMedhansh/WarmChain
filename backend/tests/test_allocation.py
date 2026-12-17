"""Engine behaviour: priority order, cold-wave reallocation, hysteresis."""
from conftest import ADMIN
from wc import allocation, audit, db, priority, routing, seed, vision


def held(need_id):
    return sum(1 for i in db.load_world()["ITEM"].values()
               if i.get("need_id") == need_id and i["status"] in ("ALLOCATED", "SHIPPED"))


def test_seed_allocates_scarce_stock_to_highest_priority(seeded):
    # 6 medium jackets; n-01 (urgency 4) wants 4, n-02 (urgency 2) wants 4.
    assert (held("n-01"), held("n-02")) == (4, 2)
    # 8 blankets; n-03 (urgency 5) wants 6, n-04 (urgency 2) wants 5.
    assert (held("n-03"), held("n-04")) == (6, 2)
    assert audit.audit()["ok"]


def test_cold_wave_moves_unshipped_stock(api, seeded):
    s, _ = api("POST", "/admin/coldwave", {"zone_id": "z-badsh", "temp_c": 2}, ADMIN)
    assert s == 200
    assert (held("n-01"), held("n-02")) == (2, 4)
    moves = [a for a in db.recent_activity(100) if a["type"] == "REALLOCATED"]
    assert len(moves) == 2 and "cold wave in Badshahpur" in moves[0]["message"]
    assert audit.audit()["ok"]


def test_shipped_stock_is_not_taken_back(api, seeded):
    for it in db.load_world()["ITEM"].values():
        if it.get("need_id") == "n-01":
            api("POST", f"/items/{it['id']}/ship")
    api("POST", "/admin/coldwave", {"zone_id": "z-badsh", "temp_c": 2}, ADMIN)
    assert (held("n-01"), held("n-02")) == (4, 2)
    assert audit.audit()["ok"]


def test_small_priority_gap_does_not_cause_reallocation(api, seeded):
    # Sikanderpur blankets: 71 vs the Station shelter's 65. Gap 6 < margin 10.
    api("POST", "/admin/coldwave", {"zone_id": "z-sikand", "temp_c": 2}, ADMIN)
    assert (held("n-03"), held("n-04")) == (6, 2)


def test_clearing_cold_wave_does_not_thrash(api, seeded):
    api("POST", "/admin/coldwave", {"zone_id": "z-badsh", "temp_c": 2}, ADMIN)
    api("POST", "/admin/coldwave/clear", {"zone_id": "z-badsh"}, ADMIN)
    # n-01 (54) now outranks n-02 (36) by more than the margin, so stock returns.
    assert (held("n-01"), held("n-02")) == (4, 2)
    assert audit.audit()["ok"]


def test_priority_formula():
    need = {"urgency": 3}
    assert priority.score(need, {"forecast_min_c": 15}) == 30
    assert priority.score(need, {"forecast_min_c": 8}) == 44
    assert priority.score(need, {"forecast_min_c": 8, "override_min_c": 2}) == 81
    assert priority.is_cold_wave({"forecast_min_c": 4}) and not priority.is_cold_wave({"forecast_min_c": 4.1})


def test_plan_is_pure_and_deterministic(seeded):
    world = db.load_world()
    world["ZONE"]["z-badsh"]["override_min_c"] = 2
    assert allocation.plan(world) == allocation.plan(world)
    assert {a["op"] for a in allocation.plan(world)} == {"move"}


def test_poor_condition_items_are_never_allocated(api, seeded):
    _, r = api("POST", "/items", {"item_type": "jacket", "size": "M", "condition": "poor",
                                  "zone_id": "z-sec14"})
    assert r["item"]["status"] == "REJECTED"
    assert (held("n-01"), held("n-02")) == (4, 2)


def test_route_visits_pickups_before_deliveries(seeded):
    r = routing.build(db.load_world(), seed.HUB)
    kinds = [s["kind"] for s in r["stops"]]
    assert kinds == sorted(kinds, key=lambda k: k != "pickup") and "delivery" in kinds
    assert abs(sum(s["leg_km"] for s in r["stops"]) - r["total_km"]) < 0.1


def test_vision_mock_is_labelled_and_model_output_is_clamped(api):
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 64
    import base64
    s, r = api("POST", "/items/analyze", {"image_b64": base64.b64encode(png).decode()})
    assert s == 200 and r["source"] == "mock" and r["simulated"] is True
    assert vision.parse_model_text('Sure! {"item_type":"Blanket","size":"XL","condition":"ok"}') == {
        "item_type": "blanket", "size": "ONE", "condition": "good", "confidence": 0.5, "notes": ""}
    assert vision.parse_model_text('{"item_type":"sofa"}') is None
    assert vision.parse_model_text("no json here") is None


def test_bedrock_failure_falls_back_to_manual(monkeypatch):
    monkeypatch.setenv("VISION_MODE", "bedrock")
    monkeypatch.setenv("BEDROCK_MODEL_ID", "x")

    class Boom:
        def converse(self, **kw):
            raise RuntimeError("AccessDeniedException")
    monkeypatch.setattr(vision, "_bedrock", Boom())
    assert vision.analyze(b"img")["source"] == "manual"

    class Ok:
        def converse(self, **kw):
            return {"output": {"message": {"content": [{"text": '{"item_type":"jacket","size":"L",'
                                                                 '"condition":"good","confidence":0.9}'}]}}}
    monkeypatch.setattr(vision, "_bedrock", Ok())
    r = vision.analyze(b"img")
    assert r["source"] == "bedrock" and r["tags"]["item_type"] == "jacket"


def test_admin_routes_need_the_token(api, seeded):
    assert api("POST", "/admin/reset")[0] == 403
    assert api("POST", "/admin/coldwave", {"zone_id": "z-badsh"}, {"x-admin-token": "nope"})[0] == 403
