"""DynamoDB access helpers. One table, entity type encoded in the partition key.

Keys
  ZONE#<id>     / META   forecast + optional simulated cold-wave override
  SHELTER#<id>  / META
  NEED#<id>     / META   qty_needed, qty_allocated (guarded counter)
  ITEM#<id>     / META   status AVAILABLE -> ALLOCATED -> SHIPPED
  EVT#<id>      / META   processed-event marker (idempotency), expires via TTL
  ACT           / <ts>#<id>   activity feed, written in the same transaction as the change
"""
import json
import os
import time
import uuid
from datetime import datetime, timezone
from decimal import Decimal

import boto3
from boto3.dynamodb.conditions import Key

_table = None


def table():
    global _table
    if _table is None:
        _table = boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"])
    return _table


def client():
    """Client that accepts plain Python types (the resource layer serialises for us)."""
    return table().meta.client


def reset_cache():
    global _table
    _table = None


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def new_id(prefix=""):
    return prefix + uuid.uuid4().hex[:12]


def to_ddb(obj):
    """floats are not allowed by the DynamoDB serialiser; round-trip through Decimal."""
    return json.loads(json.dumps(obj), parse_float=Decimal)


def clean(obj):
    if isinstance(obj, list):
        return [clean(x) for x in obj]
    if isinstance(obj, dict):
        return {k: clean(v) for k, v in obj.items()}
    if isinstance(obj, Decimal):
        return int(obj) if obj % 1 == 0 else float(obj)
    return obj


def key(kind, id_):
    return {"pk": f"{kind}#{id_}", "sk": "META"}


def get(kind, id_, consistent=True):
    r = table().get_item(Key=key(kind, id_), ConsistentRead=consistent)
    return clean(r.get("Item"))


def put(kind, id_, attrs, only_if_new=False):
    item = to_ddb({**attrs, **key(kind, id_), "id": id_, "kind": kind})
    kwargs = {"Item": item}
    if only_if_new:
        kwargs["ConditionExpression"] = "attribute_not_exists(pk)"
    table().put_item(**kwargs)


def scan_all(consistent=True):
    """Whole-table read. Fine for a demo-sized table (hundreds of rows);
    see docs/DECISIONS.md for what replaces it at scale."""
    items, kwargs = [], {"ConsistentRead": consistent}
    while True:
        r = table().scan(**kwargs)
        items.extend(r["Items"])
        if "LastEvaluatedKey" not in r:
            break
        kwargs["ExclusiveStartKey"] = r["LastEvaluatedKey"]
    return clean(items)


def load_world(consistent=True):
    world = {"ZONE": {}, "SHELTER": {}, "NEED": {}, "ITEM": {}}
    for row in scan_all(consistent):
        kind = row.get("kind")
        if kind in world:
            world[kind][row["id"]] = row
    return world


def activity_item(kind, message, **extra):
    ts = now_iso()
    return to_ddb({"pk": "ACT", "sk": f"{ts}#{uuid.uuid4().hex[:8]}", "kind": "ACT",
                   "type": kind, "message": message, "at": ts,
                   "ttl": int(time.time()) + 7 * 86400, **extra})


def log_activity(kind, message, **extra):
    table().put_item(Item=activity_item(kind, message, **extra))


def recent_activity(limit=40):
    r = table().query(KeyConditionExpression=Key("pk").eq("ACT"),
                      ScanIndexForward=False, Limit=limit)
    return clean(r["Items"])


def event_done(event_id):
    return get("EVT", event_id) is not None


def mark_event_done(event_id, detail_type=""):
    """Returns False if another worker already recorded this event."""
    try:
        put("EVT", event_id, {"detail_type": detail_type, "done_at": now_iso(),
                              "ttl": int(time.time()) + 86400}, only_if_new=True)
        return True
    except client().exceptions.ConditionalCheckFailedException:
        return False


def wipe():
    t = table()
    with t.batch_writer() as bw:
        kwargs = {"ProjectionExpression": "pk, sk"}
        while True:
            r = t.scan(**kwargs)
            for row in r["Items"]:
                bw.delete_item(Key={"pk": row["pk"], "sk": row["sk"]})
            if "LastEvaluatedKey" not in r:
                break
            kwargs["ExclusiveStartKey"] = r["LastEvaluatedKey"]
