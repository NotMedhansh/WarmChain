"""Allocator Lambda. Triggered by EventBridge for every domain event
(ItemConfirmed, NeedPosted, ColdWaveDeclared, ColdWaveCleared, ForecastUpdated).

EventBridge delivers at least once, so the same event can arrive twice.
Two layers make that harmless:
  1. EVT#<event_id> marker: a finished event is skipped cheaply.
  2. The engine is a reconciler whose writes are all conditional, so even two
     copies running at the same moment cannot double-apply anything.
The marker is written AFTER the work succeeds, so a crash mid-way lets the
retry run again instead of being silently skipped.
"""
from wc import allocation, db

REASONS = {"ColdWaveDeclared": "cold wave", "ColdWaveCleared": "cold wave ending",
           "ForecastUpdated": "forecast update"}


def handler(event, context):
    detail = event.get("detail") or {}
    detail_type = event.get("detail-type", "")
    event_id = detail.get("event_id") or event.get("id")
    if event_id and db.event_done(event_id):
        print(f"duplicate_event id={event_id} type={detail_type}")
        return {"duplicate": True, "event_id": event_id}
    reason = REASONS.get(detail_type, "")
    if reason and detail.get("zone_name"):
        reason = f"{reason} in {detail['zone_name']}"
    result = allocation.run(reason)
    if event_id:
        db.mark_event_done(event_id, detail_type)
    print(f"allocation_done id={event_id} type={detail_type} {result}")
    return {"duplicate": False, "event_id": event_id, **result}
