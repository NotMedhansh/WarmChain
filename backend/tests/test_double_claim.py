"""Two shelters must never get the same item."""
import random

from conftest import ADMIN
from wc import allocation, audit, db


def _free_item_and_two_needs(api):
    """Gloves have stock but no seeded need, so they stay AVAILABLE."""
    world = db.load_world()
    item = next(i for i in world["ITEM"].values()
                if i["item_type"] == "gloves" and i["status"] == "AVAILABLE")
    # Size S never matches a ONE-size glove, so the engine leaves these needs alone
    # and the only way to fill them is the manual claim under test.
    ids = []
    for shelter in ("s-sec14", "s-badsh"):
        _, body = api("POST", "/needs", {"shelter_id": shelter, "item_type": "gloves",
                                         "size": "S", "qty": 1, "urgency": 3})
        ids.append(body["need"]["id"])
    return item["id"], ids


def test_second_claim_of_same_item_is_rejected(api, seeded):
    item_id, (need_a, need_b) = _free_item_and_two_needs(api)
    s1, _ = api("POST", f"/items/{item_id}/claim", {"need_id": need_a})
    s2, body = api("POST", f"/items/{item_id}/claim", {"need_id": need_b})
    assert (s1, s2) == (200, 409)
    item = db.get("ITEM", item_id)
    assert item["need_id"] == need_a and item["shelter_id"] == "s-sec14"
    assert db.get("NEED", need_a)["qty_allocated"] == 1
    assert db.get("NEED", need_b)["qty_allocated"] == 0   # loser's counter untouched
    assert audit.audit()["ok"]


def test_stale_read_race_has_exactly_one_winner(api, seeded):
    """Both writers read the item while it was AVAILABLE, then both try to write.
    This is the interleaving a real race produces; the condition must pick one."""
    item_id, (need_a, need_b) = _free_item_and_two_needs(api)
    a, b = db.get("NEED", need_a), db.get("NEED", need_b)   # both snapshots taken first
    assert db.get("ITEM", item_id)["status"] == "AVAILABLE"
    results = [allocation.assign(item_id, a, "race A"), allocation.assign(item_id, b, "race B")]
    assert results == [True, False]
    assert audit.audit()["ok"]


def test_need_cannot_be_overfilled(api, seeded):
    world = db.load_world()
    gloves = [i["id"] for i in world["ITEM"].values() if i["item_type"] == "gloves"]
    _, body = api("POST", "/needs", {"shelter_id": "s-iffco", "item_type": "gloves",
                                     "size": "S", "qty": 2, "urgency": 1})
    need_id = body["need"]["id"]
    statuses = [api("POST", f"/items/{g}/claim", {"need_id": need_id})[0] for g in gloves]
    assert statuses == [200, 200, 409]
    assert db.get("NEED", need_id)["qty_allocated"] == 2
    assert db.get("ITEM", gloves[2])["status"] == "AVAILABLE"   # the rejected item is still free


def test_shipped_item_cannot_be_claimed_or_reallocated(api, seeded):
    world = db.load_world()
    jacket = next(i for i in world["ITEM"].values() if i.get("need_id") == "n-01")
    assert api("POST", f"/items/{jacket['id']}/ship")[0] == 200
    assert api("POST", f"/items/{jacket['id']}/ship")[0] == 409
    assert allocation.move(jacket["id"], world["NEED"]["n-01"], world["NEED"]["n-02"], "x") is False
    assert db.get("ITEM", jacket["id"])["need_id"] == "n-01"
    assert audit.audit()["ok"]


def test_random_operations_never_break_invariants(api, seeded):
    """Throw 120 random claims, ships, cold waves and engine runs at the system."""
    rng = random.Random(42)
    zones = ["z-sec14", "z-badsh", "z-sikand", "z-rlystn"]
    for step in range(120):
        world = db.load_world()
        items, needs = list(world["ITEM"]), list(world["NEED"])
        op = rng.choice(["claim", "claim", "ship", "cold", "clear", "engine", "donate"])
        if op == "claim":
            api("POST", f"/items/{rng.choice(items)}/claim", {"need_id": rng.choice(needs)})
        elif op == "ship":
            api("POST", f"/items/{rng.choice(items)}/ship")
        elif op == "cold":
            api("POST", "/admin/coldwave", {"zone_id": rng.choice(zones),
                                            "temp_c": rng.choice([1, 2, 3])}, ADMIN)
        elif op == "clear":
            api("POST", "/admin/coldwave/clear", {"zone_id": rng.choice(zones)}, ADMIN)
        elif op == "engine":
            api("POST", "/admin/allocate", headers=ADMIN)
        else:
            api("POST", "/items", {"item_type": rng.choice(["jacket", "blanket"]),
                                   "size": rng.choice(["M", "ONE"]), "condition": "good",
                                   "zone_id": rng.choice(zones)})
        result = audit.audit()
        assert result["ok"], f"step {step} ({op}): {result['violations']}"
