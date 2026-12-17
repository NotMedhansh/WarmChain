#!/usr/bin/env python3
"""Optional check: how close is the deployed router to OR-Tools?

    pip install ortools moto boto3
    python scripts/compare_ortools.py

Builds the seed world in memory, then solves the same two-phase problem
(hub -> all pickups, then -> all deliveries, open path) with OR-Tools and
prints both lengths. OR-Tools is NOT deployed: this script only runs locally.
"""
import os
import sys

os.environ.update({"TABLE_NAME": "cmp", "EVENT_MODE": "inline", "VISION_MODE": "mock",
                   "ADMIN_TOKEN": "x", "AWS_DEFAULT_REGION": "ap-south-1",
                   "AWS_ACCESS_KEY_ID": "x", "AWS_SECRET_ACCESS_KEY": "x"})
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend", "src"))

import boto3  # noqa: E402
from moto import mock_aws  # noqa: E402
from ortools.constraint_solver import pywrapcp, routing_enums_pb2  # noqa: E402


def ortools_open_path(start, stops):
    """Shortest open path from `start` through all stops (free end) in metres."""
    if not stops:
        return [], 0.0
    from wc import routing
    pts = [start] + stops
    n = len(pts)
    dummy = n  # zero-cost end node makes the tour an open path
    dist = [[0 if dummy in (i, j) else int(routing.km(pts[i], pts[j]) * 1000)
             for j in range(n + 1)] for i in range(n + 1)]
    mgr = pywrapcp.RoutingIndexManager(n + 1, 1, [0], [dummy])
    model = pywrapcp.RoutingModel(mgr)
    cb = model.RegisterTransitCallback(lambda a, b: dist[mgr.IndexToNode(a)][mgr.IndexToNode(b)])
    model.SetArcCostEvaluatorOfAllVehicles(cb)
    params = pywrapcp.DefaultRoutingSearchParameters()
    params.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC
    params.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
    params.time_limit.FromSeconds(3)
    sol = model.SolveWithParameters(params)
    order, idx = [], model.Start(0)
    while not model.IsEnd(idx):
        node = mgr.IndexToNode(idx)
        if 0 < node < n:
            order.append(pts[node])
        idx = sol.Value(model.NextVar(idx))
    return order, routing.path_len(start, order)


with mock_aws():
    boto3.client("dynamodb").create_table(
        TableName="cmp", BillingMode="PAY_PER_REQUEST",
        KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}, {"AttributeName": "sk", "KeyType": "RANGE"}],
        AttributeDefinitions=[{"AttributeName": "pk", "AttributeType": "S"},
                              {"AttributeName": "sk", "AttributeType": "S"}])
    import app
    from wc import db, routing, seed
    app.reset()
    world = db.load_world()
    ours = routing.build(world, seed.HUB)
    pickups = [s for s in ours["stops"] if s["kind"] == "pickup"]
    drops = [s for s in ours["stops"] if s["kind"] == "delivery"]
    p_order, p_len = ortools_open_path(seed.HUB, pickups)
    d_order, d_len = ortools_open_path(p_order[-1] if p_order else seed.HUB, drops)
    best = p_len + d_len
    print(f"stops: {len(pickups)} pickups + {len(drops)} deliveries (seed data)")
    print(f"deployed router:      {ours['total_km']:.2f} km")
    print(f"OR-Tools (3 s/phase): {best:.2f} km")
    print(f"gap: {(ours['total_km'] - best) / best * 100:+.1f}%")
