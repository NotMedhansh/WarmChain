"""Domain events. On AWS they go to an EventBridge bus and a rule invokes the
allocator Lambda. In local mode (EVENT_MODE=inline) the allocator is called
in-process so the app runs without AWS; the UI labels that mode."""
import json
import os
import uuid

import boto3

SOURCE = "warmchain"
_events = None


def publish(detail_type, detail=None, event_id=None):
    detail = dict(detail or {})
    detail["event_id"] = event_id or detail.get("event_id") or uuid.uuid4().hex
    if os.environ.get("EVENT_MODE", "eventbridge") == "inline":
        import allocator  # local import: avoids a cycle and keeps Lambda cold start small
        allocator.handler({"id": uuid.uuid4().hex, "detail-type": detail_type,
                           "source": SOURCE, "detail": detail}, None)
        return detail["event_id"]
    global _events
    if _events is None:
        _events = boto3.client("events")
    r = _events.put_events(Entries=[{
        "EventBusName": os.environ["EVENT_BUS"], "Source": SOURCE,
        "DetailType": detail_type, "Detail": json.dumps(detail)}])
    if r.get("FailedEntryCount"):
        raise RuntimeError(f"EventBridge rejected the event: {r['Entries']}")
    return detail["event_id"]
