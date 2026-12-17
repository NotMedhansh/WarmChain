"""Integrity check: recompute every invariant from the raw rows.

Used by the tests, the load test and the 'Integrity' badge in the UI.
If any of these fail, the conditional-write design has a hole.
"""
from collections import Counter

from . import db

HELD = ("ALLOCATED", "SHIPPED")


def audit(world=None):
    world = world or db.load_world(consistent=True)
    violations = []
    held_by_need = Counter()
    for it in world["ITEM"].values():
        if it["status"] in HELD:
            nid = it.get("need_id")
            if not nid or nid not in world["NEED"]:
                violations.append(f"item {it['id']} is {it['status']} without a valid need")
                continue
            held_by_need[nid] += 1
            if it.get("shelter_id") != world["NEED"][nid]["shelter_id"]:
                violations.append(f"item {it['id']} shelter does not match its need")
        elif it.get("status") == "AVAILABLE" and it.get("need_id"):
            violations.append(f"item {it['id']} is AVAILABLE but points at a need")
    for n in world["NEED"].values():
        if n["qty_allocated"] != held_by_need[n["id"]]:
            violations.append(f"need {n['id']} counter={n['qty_allocated']} "
                              f"but {held_by_need[n['id']]} items point at it")
        if n["qty_allocated"] > n["qty_needed"]:
            violations.append(f"need {n['id']} is over-allocated")
        if n["qty_allocated"] < 0:
            violations.append(f"need {n['id']} has a negative counter")
    return {"ok": not violations, "violations": violations,
            "items": len(world["ITEM"]), "needs": len(world["NEED"]),
            "items_held": sum(held_by_need.values())}
