"""Volunteer route: hub -> pickup points -> shelters.

This is a HEURISTIC, not OR-Tools: nearest-neighbour to build a route, then
2-opt to remove crossings. For the handful of stops in one volunteer run that
is typically optimal or within a few percent. scripts/compare_ortools.py
checks it against OR-Tools on the seed data if you install ortools locally.

Distances are straight-line (haversine), NOT road distances. The UI says so.
"""
from math import asin, cos, radians, sin, sqrt


def km(a, b):
    lat1, lon1, lat2, lon2 = map(radians, (a["lat"], a["lon"], b["lat"], b["lon"]))
    h = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371.0 * asin(sqrt(h))


def path_len(start, stops):
    total, prev = 0.0, start
    for s in stops:
        total += km(prev, s)
        prev = s
    return total


def order_stops(start, stops):
    """Open path from a fixed start: nearest neighbour, then 2-opt."""
    remaining, route, cur = list(stops), [], start
    while remaining:
        nxt = min(remaining, key=lambda s: km(cur, s))
        remaining.remove(nxt)
        route.append(nxt)
        cur = nxt
    improved = True
    while improved:
        improved = False
        for i in range(len(route) - 1):
            for j in range(i + 1, len(route)):
                cand = route[:i] + route[i:j + 1][::-1] + route[j + 1:]
                if path_len(start, cand) + 1e-9 < path_len(start, route):
                    route, improved = cand, True
    return route


def build(world, hub):
    """Two phases so every pickup happens before any delivery that needs it."""
    pickups, drops = {}, {}
    for it in world["ITEM"].values():
        if it["status"] != "ALLOCATED":
            continue
        zone = world["ZONE"].get(it.get("zone_id"))
        shelter = world["SHELTER"].get(it.get("shelter_id"))
        if not zone or not shelter:
            continue
        p = pickups.setdefault(zone["id"], {"kind": "pickup", "id": zone["id"],
                                            "name": f"Collection point, {zone['name']}",
                                            "lat": zone["lat"], "lon": zone["lon"], "items": 0})
        p["items"] += 1
        d = drops.setdefault(shelter["id"], {"kind": "delivery", "id": shelter["id"],
                                             "name": shelter["name"], "lat": shelter["lat"],
                                             "lon": shelter["lon"], "items": 0})
        d["items"] += 1
    first = order_stops(hub, list(pickups.values()))
    second = order_stops(first[-1] if first else hub, list(drops.values()))
    stops, prev, total = [], hub, 0.0
    for s in first + second:
        leg = km(prev, s)
        total += leg
        stops.append({**s, "leg_km": round(leg, 2)})
        prev = s
    return {"hub": hub, "stops": stops, "total_km": round(total, 2),
            "method": "nearest-neighbour + 2-opt heuristic",
            "distance": "straight-line (haversine), not road distance"}
