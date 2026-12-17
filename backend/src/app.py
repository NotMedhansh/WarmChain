"""API Lambda behind API Gateway (HTTP API, payload format 2.0).

One Lambda with a small router instead of one Lambda per route: fewer moving
parts to deploy and debug in a three-day build. See docs/DECISIONS.md.
"""
import base64
import hmac
import json
import os
import time
import traceback

import boto3

import forecast
from wc import allocation, audit, db, events, priority, routing, seed, vision

MAX_IMAGE_BYTES = 1_500_000
_s3 = None


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status, self.message = status, message


def respond(status, body):
    return {"statusCode": status, "headers": {"content-type": "application/json"},
            "body": json.dumps(body)}


def is_admin(headers):
    expected = os.environ.get("ADMIN_TOKEN", "")
    return bool(expected) and hmac.compare_digest(headers.get("x-admin-token", ""), expected)


def require_admin(headers):
    if not is_admin(headers):
        raise ApiError(403, "Admin token missing or wrong")


def need_field(body, name):
    if body.get(name) in (None, ""):
        raise ApiError(400, f"Missing field: {name}")
    return body[name]


# ---------- read side ----------

def state():
    world = db.load_world(consistent=False)
    zones = world["ZONE"]
    for z in zones.values():
        z["effective_min_c"] = priority.effective_temp(z)
        z["cold_wave"] = priority.is_cold_wave(z)
        z["simulated"] = z.get("override_min_c") is not None
    needs = []
    for n in world["NEED"].values():
        sh = world["SHELTER"].get(n["shelter_id"], {})
        needs.append({**n, "priority": priority.score(n, zones.get(n["zone_id"])),
                      "shelter_name": sh.get("name", n["shelter_id"]),
                      "zone_name": zones.get(n["zone_id"], {}).get("name", "")})
    needs.sort(key=lambda n: (-n["priority"], n["created_at"]))
    stats = {}
    for it in world["ITEM"].values():
        stats[it["status"]] = stats.get(it["status"], 0) + 1
    return {"zones": list(zones.values()), "shelters": list(world["SHELTER"].values()),
            "needs": needs,
            "items": sorted(world["ITEM"].values(), key=lambda i: i["created_at"], reverse=True),
            "activity": db.recent_activity(), "stats": stats, "hub": seed.HUB,
            "config": {"vision_mode": os.environ.get("VISION_MODE", "mock"),
                       "event_mode": os.environ.get("EVENT_MODE", "eventbridge"),
                       "steal_margin": allocation.STEAL_MARGIN,
                       "cold_wave_c": priority.COLD_WAVE_C,
                       "types": vision.TYPES, "sizes": vision.SIZES,
                       "conditions": vision.CONDITIONS},
            "server_time": db.now_iso()}


# ---------- donor flow ----------

def _image_format(data):
    if data[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    raise ApiError(400, "Please upload a JPEG, PNG or WebP photo")


def analyze(body):
    raw = need_field(body, "image_b64")
    if "," in raw[:80]:  # strip a data: URL prefix
        raw = raw.split(",", 1)[1]
    try:
        data = base64.b64decode(raw, validate=True)
    except Exception:
        raise ApiError(400, "image_b64 is not valid base64")
    if len(data) > MAX_IMAGE_BYTES:
        raise ApiError(413, "Photo is too large (the app resizes photos before upload)")
    fmt = _image_format(data)
    item_id = db.new_id("i-")
    photo_key = None
    bucket = os.environ.get("PHOTO_BUCKET")
    if bucket:
        global _s3
        _s3 = _s3 or boto3.client("s3")
        photo_key = f"photos/{item_id}.{fmt}"
        _s3.put_object(Bucket=bucket, Key=photo_key, Body=data, ContentType=f"image/{fmt}")
    return {"item_id": item_id, "photo_key": photo_key, **vision.analyze(data, fmt)}


def create_item(body, headers):
    types = vision.TYPES + (["loadtest"] if is_admin(headers) else [])
    item_type = need_field(body, "item_type")
    size = str(need_field(body, "size")).upper()
    condition = body.get("condition", "good")
    if item_type not in types:
        raise ApiError(400, f"item_type must be one of {vision.TYPES}")
    if item_type != "loadtest" and size not in vision.SIZES:
        raise ApiError(400, f"size must be one of {vision.SIZES}")
    if condition not in vision.CONDITIONS:
        raise ApiError(400, f"condition must be one of {vision.CONDITIONS}")
    zone_id = need_field(body, "zone_id")
    if not db.get("ZONE", zone_id):
        raise ApiError(400, "Unknown zone_id")
    item_id = str(body.get("item_id") or db.new_id("i-"))[:40]
    now = db.now_iso()
    # Items in poor condition are recorded but never offered to shelters.
    status = "REJECTED" if condition == "poor" else "AVAILABLE"
    created = True
    try:
        db.put("ITEM", item_id, {
            "item_type": item_type, "size": size, "condition": condition, "status": status,
            "zone_id": zone_id, "photo_key": body.get("photo_key"),
            "tag_source": body.get("tag_source", "manual"),
            "created_at": now, "updated_at": now}, only_if_new=True)
        if item_type != "loadtest":
            db.log_activity("DONATED", f"New donation: {item_type} ({size}), {condition} condition",
                            item_id=item_id)
    except db.client().exceptions.ConditionalCheckFailedException:
        created = False  # same item_id sent twice: return the original, change nothing
    # Published even for a duplicate request: the event id is derived from the
    # item id, so the allocator drops the repeat. This covers a crash between
    # the write above and the publish on the first attempt.
    events.publish("ItemConfirmed", {"item_id": item_id}, event_id=f"item-{item_id}")
    return {"created": created, "item": db.get("ITEM", item_id)}


# ---------- shelter flow ----------

def create_need(body, headers):
    types = vision.TYPES + (["loadtest"] if is_admin(headers) else [])
    shelter = db.get("SHELTER", need_field(body, "shelter_id"))
    if not shelter:
        raise ApiError(400, "Unknown shelter_id")
    item_type = need_field(body, "item_type")
    if item_type not in types:
        raise ApiError(400, f"item_type must be one of {vision.TYPES}")
    size = str(body.get("size", "ANY")).upper()
    try:
        qty, urgency = int(need_field(body, "qty")), int(need_field(body, "urgency"))
    except (TypeError, ValueError):
        raise ApiError(400, "qty and urgency must be whole numbers")
    if not (1 <= qty <= 500 and 1 <= urgency <= 5):
        raise ApiError(400, "qty must be 1..500 and urgency 1..5")
    need_id = str(body.get("need_id") or db.new_id("n-"))[:40]
    created = True
    try:
        db.put("NEED", need_id, {
            "shelter_id": shelter["id"], "zone_id": shelter["zone_id"], "item_type": item_type,
            "size": size, "qty_needed": qty, "qty_allocated": 0, "urgency": urgency,
            "created_at": db.now_iso()}, only_if_new=True)
        if item_type != "loadtest":
            db.log_activity("NEED", f"{shelter['name']} needs {qty} x {item_type} ({size}), "
                                    f"urgency {urgency}", need_id=need_id)
    except db.client().exceptions.ConditionalCheckFailedException:
        created = False
    events.publish("NeedPosted", {"need_id": need_id}, event_id=f"need-{need_id}")
    return {"created": created, "need": db.get("NEED", need_id)}


def claim(item_id, body):
    """A shelter claims a specific item by hand. Same transaction as the engine."""
    need = db.get("NEED", need_field(body, "need_id"))
    item = db.get("ITEM", item_id)
    if not need or not item:
        raise ApiError(404, "Item or need not found")
    if item["item_type"] != need["item_type"]:
        raise ApiError(400, "This item is not the type the need asks for")
    shelter = db.get("SHELTER", need["shelter_id"]) or {}
    ok = allocation.assign(item_id, need,
                           f"{item['item_type']} ({item['size']}) claimed by "
                           f"{shelter.get('name', need['shelter_id'])}", source="manual")
    if not ok:
        raise ApiError(409, "Item is no longer available, or this need is already full")
    return {"claimed": True, "item_id": item_id, "need_id": need["id"]}


def ship(item_id):
    if not allocation.ship(item_id):
        raise ApiError(409, "Only allocated items can be shipped")
    db.log_activity("SHIPPED", f"Item {item_id} shipped. It can no longer be reallocated.",
                    item_id=item_id)
    return {"shipped": True, "item_id": item_id}


# ---------- admin / demo controls ----------

def cold_wave(body, headers, clear=False):
    """SIMULATED cold wave: overrides one zone's forecast minimum."""
    zone = db.get("ZONE", need_field(body, "zone_id"))
    if not zone:
        raise ApiError(404, "Unknown zone_id")
    key = headers.get("idempotency-key") or db.new_id()
    tname = db.table().name
    if clear:
        update = {"UpdateExpression": "SET override_min_c = :n",
                  "ExpressionAttributeValues": {":n": None}}
        kind, dtype = "COLD_WAVE_CLEARED", "ColdWaveCleared"
        msg = f"Simulated cold wave cleared in {zone['name']}"
    else:
        try:
            temp = float(body.get("temp_c", 2))
        except (TypeError, ValueError):
            raise ApiError(400, "temp_c must be a number")
        if not -10 <= temp <= 25:
            raise ApiError(400, "temp_c must be between -10 and 25")
        update = {"UpdateExpression": "SET override_min_c = :t",
                  "ExpressionAttributeValues": db.to_ddb({":t": temp})}
        kind, dtype = "COLD_WAVE", "ColdWaveDeclared"
        msg = f"SIMULATED cold wave in {zone['name']}: minimum {temp:g} C"
    # Marker + zone change + feed entry commit together, so a repeated request
    # with the same Idempotency-Key changes nothing and adds no feed entry.
    first = allocation._transact([
        {"Put": {"TableName": tname,
                 "Item": {**db.key("EVT", f"api-{key}"), "id": f"api-{key}", "kind": "EVT",
                          "ttl": int(time.time()) + 86400},
                 "ConditionExpression": "attribute_not_exists(pk)"}},
        {"Update": {"TableName": tname, "Key": db.key("ZONE", zone["id"]), **update}},
        {"Put": {"TableName": tname,
                 "Item": db.activity_item(kind, msg, zone_id=zone["id"], simulated=True)}},
    ])
    events.publish(dtype, {"zone_id": zone["id"], "zone_name": zone["name"]},
                   event_id=f"coldwave-{key}")
    return {"duplicate": not first, "zone_id": zone["id"], "simulated": True}


def reset():
    """One-click demo reset: wipe, reseed, run the engine once."""
    db.wipe()
    seed.load()
    db.log_activity("RESET", "Demo reset: seed data loaded (fictional shelters, placeholder forecast)")
    return {"reset": True, **allocation.run()}


# ---------- router ----------

def route(method, path, body, headers):
    parts = [p for p in path.split("/") if p]
    if method == "GET":
        if parts == ["health"]:
            return {"ok": True}
        if parts == ["state"]:
            return state()
        if parts == ["audit"]:
            return audit.audit()
        if parts == ["route"]:
            return routing.build(db.load_world(consistent=False), seed.HUB)
    if method == "POST":
        if parts == ["items", "analyze"]:
            return analyze(body)
        if parts == ["items"]:
            return create_item(body, headers)
        if parts == ["needs"]:
            return create_need(body, headers)
        if len(parts) == 3 and parts[0] == "items" and parts[2] == "claim":
            return claim(parts[1], body)
        if len(parts) == 3 and parts[0] == "items" and parts[2] == "ship":
            return ship(parts[1])
        if parts and parts[0] == "admin":
            require_admin(headers)
            if parts == ["admin", "coldwave"]:
                return cold_wave(body, headers)
            if parts == ["admin", "coldwave", "clear"]:
                return cold_wave(body, headers, clear=True)
            if parts == ["admin", "reset"]:
                return reset()
            if parts == ["admin", "allocate"]:
                return allocation.run()
            if parts == ["admin", "forecast", "refresh"]:
                return forecast.handler({}, None)
    raise ApiError(404, f"No route for {method} {path}")


def handler(event, context):
    try:
        http = event.get("requestContext", {}).get("http", {})
        method = http.get("method", "GET").upper()
        headers = {k.lower(): v for k, v in (event.get("headers") or {}).items()}
        raw = event.get("body") or ""
        if event.get("isBase64Encoded"):
            raw = base64.b64decode(raw).decode()
        try:
            body = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            raise ApiError(400, "Body must be JSON")
        if not isinstance(body, dict):
            raise ApiError(400, "Body must be a JSON object")
        return respond(200, route(method, event.get("rawPath", "/"), body, headers))
    except ApiError as e:
        return respond(e.status, {"error": e.message})
    except Exception:
        traceback.print_exc()
        return respond(500, {"error": "Internal error"})
