import itertools

from hypothesis import given, settings, strategies as st

from linehaul.network import default_network
from linehaul.routing import (
    Conditions, earliest_arrival, evaluate_path, k_shortest, pareto_front, pareto_routes,
    scalar_heuristic, scalar_weight, shortest_path,
)

NET = default_network()
HUBS = sorted(NET.hubs)
hub = st.sampled_from(HUBS)
blend = st.tuples(st.integers(0, 4), st.integers(0, 4), st.integers(0, 4)).filter(lambda t: sum(t) > 0)


@settings(max_examples=120, deadline=None)
@given(hub, hub, blend)
def test_astar_matches_dijkstra(src, dst, w):
    a, b, c = (x / sum(w) for x in w)
    wf = scalar_weight(a, b, c)
    plain = shortest_path(NET, src, dst, wf)
    astar = shortest_path(NET, src, dst, wf, heuristic=scalar_heuristic(NET, dst, a, b, c))
    assert plain is not None and astar is not None
    assert abs(plain.cost - astar.cost) < 1e-9


@settings(max_examples=60, deadline=None)
@given(hub, hub)
def test_yen_paths_are_loopless_distinct_and_sorted(src, dst):
    if src == dst:
        return
    wf = scalar_weight(1, 0, 0)
    paths = k_shortest(NET, src, dst, wf, 5)
    assert paths, "network is connected so at least one path exists"
    assert paths[0].cost == shortest_path(NET, src, dst, wf).cost
    assert len({p.nodes for p in paths}) == len(paths)
    assert all(len(set(p.nodes)) == len(p.nodes) for p in paths)  # loopless
    costs = [p.cost for p in paths]
    assert costs == sorted(costs)
    for p in paths:
        assert p.nodes[0] == src and p.nodes[-1] == dst


@settings(max_examples=60, deadline=None)
@given(hub, hub, st.floats(0, 200, allow_nan=False))
def test_earliest_arrival_beats_every_static_candidate(src, dst, t0):
    if src == dst:
        return
    best = earliest_arrival(NET, src, dst, t0)
    assert best is not None
    for sp in k_shortest(NET, src, dst, scalar_weight(1, 0, 0), 6):
        alt = evaluate_path(NET, sp.nodes, t0)
        assert best.arrive_t <= alt.arrive_t + 1e-9


@settings(max_examples=80, deadline=None)
@given(hub, hub, st.floats(0, 200, allow_nan=False), st.floats(0, 60, allow_nan=False))
def test_fifo_leaving_later_never_arrives_earlier(src, dst, t0, dt):
    if src == dst:
        return
    a = earliest_arrival(NET, src, dst, t0)
    b = earliest_arrival(NET, src, dst, t0 + dt)
    assert b.arrive_t >= a.arrive_t - 1e-9


@settings(max_examples=60, deadline=None)
@given(hub, hub, st.floats(0, 200, allow_nan=False))
def test_legs_chain_and_times_ascend(src, dst, t0):
    if src == dst:
        return
    p = earliest_arrival(NET, src, dst, t0)
    assert p.legs[0].a == src and p.legs[-1].b == dst
    prev_arr = t0
    for i, leg in enumerate(p.legs):
        if i:
            assert p.legs[i - 1].b == leg.a
        assert leg.dep_t >= prev_arr - 1e-9
        assert leg.arr_t > leg.dep_t
        prev_arr = leg.arr_t


def test_trivial_route_same_hub():
    p = earliest_arrival(NET, "IDR", "IDR", 5.0)
    assert p.legs == () and p.arrive_t == 5.0


def test_closed_hub_is_avoided_but_can_be_left():
    base = earliest_arrival(NET, "IDR", "CVG", 0.0)
    transit = next(n for n in base.nodes[1:-1])  # some intermediate hub
    cond = Conditions(closed_hubs=frozenset({transit}))
    rerouted = earliest_arrival(NET, "IDR", "CVG", 0.0, cond)
    assert rerouted is not None and transit not in rerouted.nodes
    assert rerouted.arrive_t >= base.arrive_t - 1e-9
    # a parcel sitting inside the closed hub can still be routed out
    out = earliest_arrival(NET, transit, "CVG", 10.0, cond)
    assert out is not None and out.nodes[0] == transit


def test_closed_lane_and_delay_change_the_plan():
    base = earliest_arrival(NET, "LEJ", "CVG", 0.0)
    cond = Conditions(closed_lanes=frozenset({base.legs[0].lane_id}))
    alt = earliest_arrival(NET, "LEJ", "CVG", 0.0, cond)
    assert alt is not None and alt.legs[0].lane_id != base.legs[0].lane_id
    slow = Conditions(lane_delay_h={base.legs[0].lane_id: 30.0})
    assert evaluate_path(NET, base.nodes, 0.0, slow).arrive_t >= base.arrive_t + 30.0 - 1e-9


def test_pareto_front_is_non_dominated_and_contains_fastest():
    opts = pareto_routes(NET, "IDR", "CVG", 0.0, weight_kg=10)
    assert 1 <= len(opts) <= 6
    paths = [o.path for o in opts]
    assert pareto_front(paths) == paths or len(pareto_front(paths)) == len(paths)
    for p, q in itertools.permutations(paths, 2):
        assert not (p.arrive_t <= q.arrive_t and p.cost <= q.cost and p.co2 <= q.co2
                    and (p.arrive_t, p.cost, p.co2) != (q.arrive_t, q.cost, q.co2))
    fastest = earliest_arrival(NET, "IDR", "CVG", 0.0, weight_kg=10)
    assert abs(min(p.arrive_t for p in paths) - fastest.arrive_t) < 1e-6
    labels = {l for o in opts for l in o.labels}
    assert {"fastest", "cheapest", "greenest"} <= labels


def test_deadline_flag():
    opts = pareto_routes(NET, "IDR", "CVG", 0.0, deadline_t=1.0)
    assert opts and not any(o.meets_deadline for o in opts)
    opts = pareto_routes(NET, "IDR", "CVG", 0.0, deadline_t=10_000.0)
    assert all(o.meets_deadline for o in opts)
