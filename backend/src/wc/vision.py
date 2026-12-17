"""Photo tagging.

VISION_MODE=bedrock  Amazon Bedrock Converse API with an image block.
VISION_MODE=mock     Deterministic fake tags derived from the image bytes.
                     Clearly labelled SIMULATED in the API response and the UI.

Whatever the model says is only a suggestion: the donor confirms or corrects
it before the item enters inventory. If Bedrock fails, is not enabled, or the
daily call cap is reached, we return source="manual" and the donor fills the
form by hand. The donation flow never depends on the model being available.
"""
import hashlib
import json
import os
import re
from datetime import datetime, timezone

import boto3

from . import db

TYPES = ["jacket", "sweater", "blanket", "shawl", "cap", "gloves", "socks", "thermal"]
SIZES = ["KIDS", "S", "M", "L", "XL", "ONE"]
CONDITIONS = ["new", "good", "fair", "poor"]
ONE_SIZE = {"blanket", "shawl", "cap", "gloves", "socks"}

PROMPT = (
    "You are sorting donated winter clothing. Look at the photo and reply with ONLY a JSON "
    "object, no other text:\n"
    '{"item_type": one of ' + json.dumps(TYPES) + ' or "other", '
    '"size": one of ' + json.dumps(SIZES) + ' (use "ONE" for blankets, shawls, caps, gloves, '
    'socks; guess adult S/M/L/XL or KIDS from proportions only if no label is visible), '
    '"condition": one of ' + json.dumps(CONDITIONS) + ' ("poor" = torn, stained or unusable), '
    '"confidence": number 0..1, "notes": one short sentence}'
)

_bedrock = None


def _client():
    global _bedrock
    if _bedrock is None:
        _bedrock = boto3.client("bedrock-runtime",
                                region_name=os.environ.get("BEDROCK_REGION") or None)
    return _bedrock


def normalise(raw):
    """Clamp model output to our enums. Returns None if it is unusable."""
    if not isinstance(raw, dict):
        return None
    t = str(raw.get("item_type", "")).lower().strip()
    if t not in TYPES:
        return None
    size = str(raw.get("size", "")).upper().strip()
    if t in ONE_SIZE:
        size = "ONE"
    elif size not in SIZES or size == "ONE":
        size = "M"
    cond = str(raw.get("condition", "")).lower().strip()
    if cond not in CONDITIONS:
        cond = "good"
    try:
        conf = max(0.0, min(1.0, float(raw.get("confidence", 0.5))))
    except (TypeError, ValueError):
        conf = 0.5
    return {"item_type": t, "size": size, "condition": cond, "confidence": round(conf, 2),
            "notes": str(raw.get("notes", ""))[:200]}


def parse_model_text(text):
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return None
    try:
        return normalise(json.loads(m.group(0)))
    except json.JSONDecodeError:
        return None


def _under_daily_cap():
    cap = int(os.environ.get("VISION_DAILY_CAP", "200"))
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    try:
        db.table().update_item(
            Key=db.key("COUNTER", f"vision#{day}"),
            UpdateExpression="ADD calls :one",
            ConditionExpression="attribute_not_exists(calls) OR calls < :cap",
            ExpressionAttributeValues={":one": 1, ":cap": cap})
        return True
    except db.client().exceptions.ConditionalCheckFailedException:
        return False


def _manual(reason):
    return {"source": "manual", "tags": None, "message": reason}


def _mock(image_bytes):
    h = hashlib.sha256(image_bytes).digest()
    t = TYPES[h[0] % len(TYPES)]
    size = "ONE" if t in ONE_SIZE else ["KIDS", "S", "M", "L", "XL"][h[1] % 5]
    return {"source": "mock", "simulated": True,
            "tags": {"item_type": t, "size": size, "condition": CONDITIONS[h[2] % 3],
                     "confidence": 0.0,
                     "notes": "SIMULATED tags. No AI model looked at this photo."},
            "message": "Vision is in mock mode: these tags are simulated."}


def analyze(image_bytes, fmt="jpeg"):
    mode = os.environ.get("VISION_MODE", "mock")
    if mode != "bedrock":
        return _mock(image_bytes)
    if not _under_daily_cap():
        return _manual("Daily AI tagging limit reached. Please fill in the details yourself.")
    try:
        resp = _client().converse(
            modelId=os.environ["BEDROCK_MODEL_ID"],
            messages=[{"role": "user", "content": [
                {"image": {"format": fmt, "source": {"bytes": image_bytes}}},
                {"text": PROMPT}]}],
            inferenceConfig={"maxTokens": 300, "temperature": 0})
        text = "".join(b.get("text", "") for b in resp["output"]["message"]["content"])
    except Exception as e:  # access not enabled, throttled, bad image... never block the donor
        print(f"bedrock_error {type(e).__name__}: {e}")
        return _manual("AI tagging is unavailable right now. Please fill in the details yourself.")
    tags = parse_model_text(text)
    if not tags:
        return _manual("The AI could not recognise a winter clothing item. Please fill in the details.")
    return {"source": "bedrock", "model": os.environ["BEDROCK_MODEL_ID"], "tags": tags,
            "message": "Suggested by AI. Please check before confirming."}
