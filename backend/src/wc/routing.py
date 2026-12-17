"""Volunteer route: hub -> pickup points -> shelters.

NOT OR-Tools. One volunteer run has a handful of stops, so:
  - up to EXACT_LIMIT stops per phase: try every ordering (exact, 7! = 5,040)
  - more than that: nearest-neighbour then 2-opt (a heuristic, labelled as such)
scripts/compare_ortools.py checks the result against OR-Tools on the seed data
if you install ortools locally.

Distances are straight-line (haversine), NOT road distances. The UI says so.
"""
from itertools import permutations
from math import asin, cos, radians, sin, sqrt

EXACT_LIMIT = 7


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


def best_by_end(start, stops):
    """Exact: for each possible final stop, the shortest ordering that ends there."""
    d = {(id(a), id(b)): km(a, b) for a in [start] + stops for b in stops}
    best = {}
    for perm in permutations(stops):
        total, prev = 0.0, start
        for s in perm:
            total += d[(id(prev), id(s))]
            prev = s
        if total < best.get(id(prev), (float("inf"),))[0]:
            best[id(prev)] = (total, list(perm))
    return list(best.values())


def plan_two_phase(hub, pickups, drops):
    """Returns (ordered pickups, ordered drops, method)."""
    if len(pickups) > EXACT_LIMIT or len(drops) > EXACT_LIMIT:
        first = order_stops(hub, pickups)
        return first, order_stops(first[-1] if first else hub, drops), \
            "nearest-neighbour + 2-opt heuristic"
    options = best_by_end(hub, pickups) if pickups else [(0.0, [])]
    best = None
    for p_len, p_order in options:  # the best last pickup depends on where deliveries start
        ends = best_by_end(p_order[-1] if p_order else hub, drops) if drops else [(0.0, [])]
        d_len, d_order = min(ends, key=lambda e: e[0])
        if best is None or p_len + d_len < best[0]:
            best = (p_len + d_len, p_order, d_order)
    return best[1], best[2], "exact search over every ordering (pickups first, then deliveries)"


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
    first, second, method = plan_two_phase(hub, list(pickups.values()), list(drops.values()))
    stops, prev, total = [], hub, 0.0
    for s in first + second:
        leg = km(prev, s)
        total += leg
        stops.append({**s, "leg_km": round(leg, 2)})
        prev = s
    return {"hub": hub, "stops": stops, "total_km": round(total, 2),
            "method": method,
            "distance": "straight-line (haversine), not road distance"}
