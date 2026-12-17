"""Seed data for the demo.

EVERYTHING HERE IS DEMO DATA. The shelter names are fictional, coordinates are
approximate points in the named Gurgaon localities, and the starting
temperatures are placeholders until the forecast Lambda overwrites them.
"""
from datetime import datetime, timedelta, timezone

from . import db

HUB = {"name": "WarmChain Hub (demo), Sector 29", "lat": 28.4680, "lon": 77.0630}

ZONES = [
    ("z-sec14", "Sector 14", 28.4700, 77.0450, 8.0),
    ("z-sadar", "Sadar Bazar", 28.4610, 77.0290, 8.5),
    ("z-rlystn", "Railway Station", 28.4890, 77.0110, 7.5),
    ("z-rajiv", "Rajiv Chowk", 28.4460, 77.0370, 8.0),
    ("z-iffco", "IFFCO Chowk", 28.4720, 77.0720, 8.5),
    ("z-sikand", "Sikanderpur", 28.4810, 77.0930, 9.0),
    ("z-badsh", "Badshahpur", 28.3940, 77.0480, 7.0),
]

SHELTERS = [  # id, fictional name, zone, lat, lon
    ("s-sec14", "Asha Night Shelter (demo)", "z-sec14", 28.4722, 77.0478),
    ("s-sadar", "Sadar Rain Basera (demo)", "z-sadar", 28.4592, 77.0268),
    ("s-rlystn", "Station Road Shelter (demo)", "z-rlystn", 28.4871, 77.0139),
    ("s-rajiv", "Rajiv Chowk Rain Basera (demo)", "z-rajiv", 28.4441, 77.0398),
    ("s-iffco", "Umeed Shelter (demo)", "z-iffco", 28.4741, 77.0752),
    ("s-sikand", "Sikanderpur Night Shelter (demo)", "z-sikand", 28.4833, 77.0904),
    ("s-badsh", "Badshahpur Rain Basera (demo)", "z-badsh", 28.3962, 77.0455),
]

NEEDS = [  # id, shelter, type, size, qty, urgency 1..5
    ("n-01", "s-sec14", "jacket", "M", 4, 4),
    ("n-02", "s-badsh", "jacket", "M", 4, 2),
    ("n-03", "s-rlystn", "blanket", "ONE", 6, 5),
    ("n-04", "s-sikand", "blanket", "ONE", 5, 2),
    ("n-05", "s-sadar", "sweater", "L", 3, 3),
    ("n-06", "s-rajiv", "cap", "ANY", 4, 3),
    ("n-07", "s-iffco", "socks", "ANY", 5, 2),
    ("n-08", "s-badsh", "thermal", "KIDS", 3, 3),
    ("n-09", "s-sikand", "jacket", "L", 2, 3),
]

STOCK = [  # type, size, condition, count
    ("jacket", "M", "good", 6), ("jacket", "L", "good", 1),
    ("blanket", "ONE", "good", 8), ("sweater", "L", "good", 2),
    ("sweater", "M", "fair", 2), ("cap", "ONE", "new", 3),
    ("socks", "ONE", "new", 4), ("thermal", "KIDS", "good", 2),
    ("gloves", "ONE", "good", 3), ("shawl", "ONE", "fair", 2),
]


def rows():
    base = datetime.now(timezone.utc) - timedelta(hours=6)
    stamp = lambda i: (base + timedelta(seconds=i)).isoformat(timespec="microseconds")
    out = []
    for zid, name, lat, lon, temp in ZONES:
        out.append(("ZONE", zid, {"name": name, "lat": lat, "lon": lon,
                                  "forecast_min_c": temp, "forecast_source": "seed",
                                  "override_min_c": None}))
    shelter_zone = {}
    for sid, name, zid, lat, lon in SHELTERS:
        shelter_zone[sid] = zid
        out.append(("SHELTER", sid, {"name": name, "zone_id": zid, "lat": lat, "lon": lon,
                                     "fictional": True}))
    for i, (nid, sid, typ, size, qty, urg) in enumerate(NEEDS):
        out.append(("NEED", nid, {"shelter_id": sid, "zone_id": shelter_zone[sid],
                                  "item_type": typ, "size": size, "qty_needed": qty,
                                  "qty_allocated": 0, "urgency": urg, "created_at": stamp(i)}))
    n = 0
    for typ, size, cond, count in STOCK:
        for _ in range(count):
            n += 1
            out.append(("ITEM", f"i-{n:03d}", {
                "item_type": typ, "size": size, "condition": cond, "status": "AVAILABLE",
                "zone_id": ZONES[n % len(ZONES)][0], "tag_source": "seed",
                "created_at": stamp(100 + n), "updated_at": stamp(100 + n)}))
    return out


def load():
    t = db.table()
    with t.batch_writer() as bw:
        for kind, id_, attrs in rows():
            bw.put_item(Item=db.to_ddb({**attrs, **db.key(kind, id_), "id": id_, "kind": kind}))
