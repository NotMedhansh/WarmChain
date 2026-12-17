"""Forecast Lambda (hourly schedule, or POST /admin/forecast/refresh).

Fetches the minimum temperature for the next 48 h per zone from Open-Meteo
(https://open-meteo.com, data licensed CC BY 4.0, no API key). If the call
fails the previous values stay in place. Zones in Gurgaon are close together,
so real forecasts differ by well under a degree between them: that is why the
demo needs a SIMULATED cold wave to show reallocation.
"""
import json
import urllib.request

from wc import db, events

URL = ("https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}"
       "&daily=temperature_2m_min&forecast_days=2&timezone=Asia%2FKolkata")


def fetch(zones):
    url = URL.format(lat=",".join(str(z["lat"]) for z in zones),
                     lon=",".join(str(z["lon"]) for z in zones))
    with urllib.request.urlopen(url, timeout=8) as r:
        data = json.loads(r.read())
    if isinstance(data, dict):
        data = [data]
    return [min(d["daily"]["temperature_2m_min"]) for d in data]


def refresh():
    zones = list(db.load_world()["ZONE"].values())
    if not zones:
        return {"updated": 0}
    temps = fetch(zones)
    for z, t in zip(zones, temps):
        db.table().update_item(
            Key=db.key("ZONE", z["id"]),
            UpdateExpression="SET forecast_min_c = :t, forecast_source = :s, forecast_at = :at",
            ExpressionAttributeValues=db.to_ddb({":t": float(t), ":s": "open-meteo",
                                                 ":at": db.now_iso()}))
    db.log_activity("FORECAST", f"Forecast refreshed from Open-Meteo for {len(zones)} zones")
    events.publish("ForecastUpdated", {})
    return {"updated": len(zones)}


def handler(event, context):
    try:
        return refresh()
    except Exception as e:
        print(f"forecast_error {type(e).__name__}: {e}")
        return {"updated": 0, "error": str(e)}
