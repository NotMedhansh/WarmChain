"""Allocation engine.

Two halves, kept separate on purpose:

  plan(world)  - pure function. Looks at a snapshot and returns the list of
                 changes it wants (assign an available item, or move an
                 unshipped item from a low-priority need to a high-priority one).
  apply(...)   - turns each change into ONE DynamoDB transaction whose
                 conditions re-check everything the plan assumed.

Because the conditions live in the database, a stale snapshot, a second
allocator running at the same time, or a duplicate event can only cause a
transaction to be rejected. It can never give one item to two shelters.
Re-running the engine on an unchanged world produces an empty plan, which is
what makes event handling idempotent.
"""
from . import db
from .priority import score

# A need must outrank the current holder by this much before we take an item
# back. Stops items ping-ponging when two needs have nearly equal priority.
STEAL_MARGIN = 10
MAX_ROUNDS = 5


def matches(item, need):
    return (item["item_type"] == need["item_type"]
            and need.get("size", "ANY") in ("ANY", item["size"]))


def plan(world):
    needs = list(world["NEED"].values())
    items = list(world["ITEM"].values())
    zones = world["ZONE"]
    pr = {n["id"]: score(n, zones.get(n["zone_id"])) for n in needs}
    short = {n["id"]: max(0, n["qty_needed"] - n["qty_allocated"]) for n in needs}
    order = sorted(needs, key=lambda n: (-pr[n["id"]], n["created_at"], n["id"]))
    actions = []

    # Pass 1: give free stock to the highest-priority needs, oldest stock first.
    available = sorted((i for i in items if i["status"] == "AVAILABLE"),
                       key=lambda i: (i["created_at"], i["id"]))
    taken = set()
    for n in order:
        for it in available:
            if short[n["id"]] == 0:
                break
            if it["id"] in taken or not matches(it, n):
                continue
            taken.add(it["id"])
            short[n["id"]] -= 1
            actions.append({"op": "assign", "item_id": it["id"], "need_id": n["id"],
                            "priority": pr[n["id"]]})

    # Pass 2: reallocate unshipped stock from clearly lower-priority needs.
    holder = {i["id"]: i["need_id"] for i in items
              if i["status"] == "ALLOCATED" and i.get("need_id") in pr}
    by_id = {i["id"]: i for i in items}
    moved = set()
    for n in order:
        if short[n["id"]] == 0:
            continue
        candidates = [by_id[i] for i, h in holder.items()
                      if i not in moved and h != n["id"]
                      and matches(by_id[i], n)
                      and pr[h] <= pr[n["id"]] - STEAL_MARGIN]
        candidates.sort(key=lambda i: (pr[holder[i["id"]]], i["id"]))
        for it in candidates:
            if short[n["id"]] == 0:
                break
            old = holder[it["id"]]
            moved.add(it["id"])
            holder[it["id"]] = n["id"]
            short[n["id"]] -= 1
            short[old] += 1
            actions.append({"op": "move", "item_id": it["id"], "from_need": old,
                            "need_id": n["id"], "priority": pr[n["id"]],
                            "from_priority": pr[old]})
    return actions


def _need_inc(need_id):
    return {"Update": {
        "TableName": db.table().name, "Key": db.key("NEED", need_id),
        "UpdateExpression": "SET qty_allocated = qty_allocated + :one",
        "ConditionExpression": "attribute_exists(pk) AND qty_allocated < qty_needed",
        "ExpressionAttributeValues": {":one": 1}}}


def _need_dec(need_id):
    return {"Update": {
        "TableName": db.table().name, "Key": db.key("NEED", need_id),
        "UpdateExpression": "SET qty_allocated = qty_allocated - :one",
        "ConditionExpression": "attribute_exists(pk) AND qty_allocated > :zero",
        "ExpressionAttributeValues": {":one": 1, ":zero": 0}}}


def _act(kind, message, **extra):
    return {"Put": {"TableName": db.table().name,
                    "Item": db.activity_item(kind, message, **extra)}}


def _transact(ops):
    try:
        db.client().transact_write_items(TransactItems=ops)
        return True
    except db.client().exceptions.TransactionCanceledException:
        return False


def assign(item_id, need, message, source="engine"):
    """Item AVAILABLE -> ALLOCATED and need counter +1, atomically."""
    return _transact([
        {"Update": {
            "TableName": db.table().name, "Key": db.key("ITEM", item_id),
            "UpdateExpression": "SET #s = :alloc, need_id = :n, shelter_id = :sh, updated_at = :t",
            "ConditionExpression": "attribute_exists(pk) AND #s = :avail",
            "ExpressionAttributeNames": {"#s": "status"},
            "ExpressionAttributeValues": {":alloc": "ALLOCATED", ":avail": "AVAILABLE",
                                          ":n": need["id"], ":sh": need["shelter_id"],
                                          ":t": db.now_iso()}}},
        _need_inc(need["id"]),
        _act("ALLOCATED", message, item_id=item_id, need_id=need["id"],
             shelter_id=need["shelter_id"], source=source),
    ])


def move(item_id, old_need, new_need, message):
    """Reallocate an unshipped item. Fails if it shipped or moved in the meantime."""
    return _transact([
        {"Update": {
            "TableName": db.table().name, "Key": db.key("ITEM", item_id),
            "UpdateExpression": "SET need_id = :new, shelter_id = :sh, updated_at = :t",
            "ConditionExpression": "#s = :alloc AND need_id = :old",
            "ExpressionAttributeNames": {"#s": "status"},
            "ExpressionAttributeValues": {":alloc": "ALLOCATED", ":old": old_need["id"],
                                          ":new": new_need["id"],
                                          ":sh": new_need["shelter_id"],
                                          ":t": db.now_iso()}}},
        _need_dec(old_need["id"]),
        _need_inc(new_need["id"]),
        _act("REALLOCATED", message, item_id=item_id, need_id=new_need["id"],
             from_need=old_need["id"], shelter_id=new_need["shelter_id"],
             from_shelter=old_need["shelter_id"]),
    ])


def ship(item_id):
    try:
        db.table().update_item(
            Key=db.key("ITEM", item_id),
            UpdateExpression="SET #s = :ship, updated_at = :t",
            ConditionExpression="#s = :alloc",
            ExpressionAttributeNames={"#s": "status"},
            ExpressionAttributeValues={":ship": "SHIPPED", ":alloc": "ALLOCATED",
                                       ":t": db.now_iso()})
        return True
    except db.client().exceptions.ConditionalCheckFailedException:
        return False


def _label(world, need):
    sh = world["SHELTER"].get(need["shelter_id"], {})
    return sh.get("name", need["shelter_id"])


def apply(world, actions, reason=""):
    applied = conflicts = 0
    for a in actions:
        need = world["NEED"][a["need_id"]]
        item = world["ITEM"][a["item_id"]]
        what = f"{item['item_type']} ({item['size']})"
        if a["op"] == "assign":
            ok = assign(a["item_id"], need,
                        f"{what} allocated to {_label(world, need)} "
                        f"[priority {a['priority']}]")
        else:
            old = world["NEED"][a["from_need"]]
            why = f" after {reason}" if reason else ""
            ok = move(a["item_id"], old, need,
                      f"{what} moved from {_label(world, old)} to {_label(world, need)}{why} "
                      f"[priority {a['from_priority']} -> {a['priority']}]")
        applied += ok
        conflicts += (not ok)
    return applied, conflicts


def run(reason=""):
    """Plan and apply until the plan is empty (or we give up and let the next event retry)."""
    total = {"applied": 0, "conflicts": 0, "rounds": 0}
    for _ in range(MAX_ROUNDS):
        world = db.load_world(consistent=True)
        actions = plan(world)
        if not actions:
            break
        applied, conflicts = apply(world, actions, reason)
        total["applied"] += applied
        total["conflicts"] += conflicts
        total["rounds"] += 1
    return total
