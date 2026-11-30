"""Routing over the parcel network.

Four tools, from simple to rich:

* ``shortest_path``: static Dijkstra / A* on any non-negative lane weight.
* ``k_shortest``: Yen's algorithm for loopless k-shortest paths.
* ``earliest_arrival``: time-dependent Dijkstra that respects lane departure schedules and hub dwell.
* ``pareto_routes``: the set of routes that cannot be beaten on arrival time, cost and CO2 together.

The time-dependent model has the FIFO property (leaving later never arrives earlier), which is what
makes plain Dijkstra correct on it. ``tests/test_routing.py`` checks that property.
"""

from __future__ import annotations

import heapq
from dataclasses import dataclass, field
from typing import Callable, Mapping

from .network import (
    AIR_SPEED_KMH, MIN_DWELL_H, SEA_CO2_PER_KM, SEA_COST_PER_KM, Lane, Network,
)

# --- Conditions: what is going wrong right now -------------------------------------------------


@dataclass(frozen=True)
class Conditions:
    """Live modifiers the planner must respect. All fields default to 'nothing wrong'."""

    lane_delay_h: Mapping[str, float] = field(default_factory=dict)
    closed_lanes: frozenset[str] = frozenset()
    closed_hubs: frozenset[str] = frozenset()
    hub_dwell_h: Mapping[str, float] = field(default_factory=dict)

    def dwell(self, hub: str) -> float:
        return max(MIN_DWELL_H, self.hub_dwell_h.get(hub, MIN_DWELL_H))

    def lane_open(self, lane: Lane, origin: str | None = None) -> bool:
        """A lane is usable if it is not closed and does not enter a closed hub.

        A parcel already sitting in a closed hub (``origin``) may still leave it.
        """
        return (
            lane.id not in self.closed_lanes
            and lane.b not in self.closed_hubs
            and (lane.a not in self.closed_hubs or lane.a == origin)
        )


    def banned_lanes(self, net: Network, origin: str | None = None) -> frozenset[str]:
        """Every lane the planner must not use (closed lanes plus lanes into or out of closed hubs)."""
        banned = set(self.closed_lanes)
        for hub in self.closed_hubs:
            for lid in net.touching[hub]:
                ln = net.lanes[lid]
                if not self.lane_open(ln, origin):
                    banned.add(lid)
        return frozenset(banned)


NO_CONDITIONS = Conditions()

# --- Result types -----------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Leg:
    lane_id: str
    a: str
    b: str
    mode: str
    km: float
    dep_t: float
    arr_t: float


@dataclass(frozen=True)
class Path:
    """A fully timed route. Times are hours on the simulation clock."""

    legs: tuple[Leg, ...]
    t0: float
    cost: float  # USD for the shipment's weight
    co2: float  # kg CO2 for the shipment's weight

    @property
    def nodes(self) -> tuple[str, ...]:
        return (self.legs[0].a, *(leg.b for leg in self.legs)) if self.legs else ()

    @property
    def arrive_t(self) -> float:
        return self.legs[-1].arr_t if self.legs else self.t0

    @property
    def transit_h(self) -> float:
        return self.arrive_t - self.t0

    def to_json(self) -> dict:
        return {
            "nodes": list(self.nodes),
            "depart_t": self.t0,
            "arrive_t": round(self.arrive_t, 3),
            "transit_h": round(self.transit_h, 2),
            "cost": round(self.cost, 2),
            "co2": round(self.co2, 2),
            "legs": [
                {
                    "lane": leg.lane_id, "a": leg.a, "b": leg.b, "mode": leg.mode, "km": round(leg.km),
                    "dep_t": round(leg.dep_t, 3), "arr_t": round(leg.arr_t, 3),
                }
                for leg in self.legs
            ],
        }


@dataclass(frozen=True)
class StaticPath:
    nodes: tuple[str, ...]
    lane_ids: tuple[str, ...]
    cost: float


@dataclass(frozen=True)
class RouteOption:
    path: Path
    labels: tuple[str, ...]  # subset of: fastest, cheapest, greenest, balanced
    meets_deadline: bool

    def to_json(self) -> dict:
        return {**self.path.to_json(), "labels": list(self.labels), "meets_deadline": self.meets_deadline}


# --- Timed evaluation -------------------------------------------------------------------------


def evaluate_path(
    net: Network,
    nodes: tuple[str, ...] | list[str],
    t0: float,
    cond: Conditions = NO_CONDITIONS,
    weight_kg: float = 1.0,
) -> Path | None:
    """Fly a fixed node sequence through the schedule. Returns None if any lane is unavailable."""
    legs: list[Leg] = []
    cost = co2 = 0.0
    ready = t0 + cond.dwell(nodes[0])
    for a, b in zip(nodes, nodes[1:]):
        lane = net.lane(a, b)
        if lane is None or not cond.lane_open(lane, origin=nodes[0]):
            return None
        dep = lane.next_departure(ready)
        arr = dep + lane.hours + cond.lane_delay_h.get(lane.id, 0.0)
        legs.append(Leg(lane.id, a, b, lane.mode, lane.km, dep, arr))
        cost += lane.cost_per_kg * weight_kg
        co2 += lane.co2_per_kg * weight_kg
        ready = arr + cond.dwell(b)
    return Path(tuple(legs), t0, cost, co2)


def earliest_arrival(
    net: Network,
    src: str,
    dst: str,
    t0: float,
    cond: Conditions = NO_CONDITIONS,
    weight_kg: float = 1.0,
) -> Path | None:
    """Time-dependent Dijkstra: the route that reaches ``dst`` soonest when leaving ``src`` at ``t0``."""
    if src == dst:
        return Path((), t0, 0.0, 0.0)
    best: dict[str, float] = {src: t0}
    prev: dict[str, tuple[str, Lane, float, float]] = {}
    heap: list[tuple[float, str]] = [(t0, src)]
    done: set[str] = set()
    while heap:
        at, u = heapq.heappop(heap)
        if u in done:
            continue
        done.add(u)
        if u == dst:
            break
        ready = at + cond.dwell(u)
        for lane in net.out[u]:
            if not cond.lane_open(lane, origin=src):
                continue
            dep = lane.next_departure(ready)
            arr = dep + lane.hours + cond.lane_delay_h.get(lane.id, 0.0)
            if arr < best.get(lane.b, float("inf")) - 1e-12:
                best[lane.b] = arr
                prev[lane.b] = (u, lane, dep, arr)
                heapq.heappush(heap, (arr, lane.b))
    if dst not in prev:
        return None
    seq: list[str] = [dst]
    while seq[-1] != src:
        seq.append(prev[seq[-1]][0])
    seq.reverse()
    return evaluate_path(net, seq, t0, cond, weight_kg)


# --- Static shortest paths: Dijkstra, A*, Yen --------------------------------------------------

WeightFn = Callable[[Lane], float]
Heuristic = Callable[[str], float]


def shortest_path(
    net: Network,
    src: str,
    dst: str,
    weight: WeightFn,
    *,
    banned_nodes: frozenset[str] | set[str] = frozenset(),
    banned_lanes: frozenset[str] | set[str] = frozenset(),
    heuristic: Heuristic | None = None,
) -> StaticPath | None:
    """Dijkstra, or A* when ``heuristic`` is given. The heuristic must be admissible and consistent."""
    if src == dst:
        return StaticPath((src,), (), 0.0)
    h = heuristic or (lambda _n: 0.0)
    g: dict[str, float] = {src: 0.0}
    prev: dict[str, tuple[str, str]] = {}
    heap: list[tuple[float, float, str]] = [(h(src), 0.0, src)]
    done: set[str] = set()
    while heap:
        _, gu, u = heapq.heappop(heap)
        if u in done:
            continue
        done.add(u)
        if u == dst:
            break
        for lane in net.out[u]:
            v = lane.b
            if v in banned_nodes or lane.id in banned_lanes or v in done:
                continue
            gv = gu + weight(lane)
            if gv < g.get(v, float("inf")) - 1e-12:
                g[v] = gv
                prev[v] = (u, lane.id)
                heapq.heappush(heap, (gv + h(v), gv, v))
    if dst not in prev:
        return None
    nodes, lanes = [dst], []
    while nodes[-1] != src:
        u, lid = prev[nodes[-1]]
        nodes.append(u)
        lanes.append(lid)
    nodes.reverse()
    lanes.reverse()
    return StaticPath(tuple(nodes), tuple(lanes), g[dst])


def k_shortest(
    net: Network, src: str, dst: str, weight: WeightFn, k: int,
    banned_lanes: frozenset[str] = frozenset(), banned_nodes: frozenset[str] = frozenset(),
) -> list[StaticPath]:
    """Yen's algorithm: the k cheapest loopless paths, cheapest first."""
    first = shortest_path(net, src, dst, weight, banned_nodes=banned_nodes, banned_lanes=banned_lanes)
    if first is None:
        return []
    accepted: list[StaticPath] = [first]
    candidates: list[tuple[float, tuple[str, ...], StaticPath]] = []
    seen: set[tuple[str, ...]] = {first.nodes}
    while len(accepted) < k:
        last = accepted[-1]
        for i in range(len(last.lane_ids)):
            spur = last.nodes[i]
            root_nodes = last.nodes[: i + 1]
            root_lanes = last.lane_ids[:i]
            # forbid the next step of every accepted path that shares this root
            ban_l = set(banned_lanes)
            for p in accepted:
                if p.nodes[: i + 1] == root_nodes and len(p.lane_ids) > i:
                    ban_l.add(p.lane_ids[i])
            ban_n = set(banned_nodes) | set(root_nodes[:-1])
            spur_path = shortest_path(net, spur, dst, weight, banned_nodes=ban_n, banned_lanes=ban_l)
            if spur_path is None:
                continue
            nodes = root_nodes[:-1] + spur_path.nodes
            if nodes in seen:
                continue
            lanes = root_lanes + spur_path.lane_ids
            cost = sum(weight(net.lanes[lid]) for lid in lanes)
            seen.add(nodes)
            heapq.heappush(candidates, (cost, nodes, StaticPath(nodes, lanes, cost)))
        if not candidates:
            break
        accepted.append(heapq.heappop(candidates)[2])
    return accepted


# --- Multi-objective weights and the Pareto front ----------------------------------------------

_TIME_REF_H = 24.0
_COST_REF = 2.0  # USD per kg
_CO2_REF = 2.0  # kg CO2 per kg


def scalar_weight(alpha: float, beta: float, gamma: float, cond: Conditions = NO_CONDITIONS) -> WeightFn:
    """Blend time, cost and CO2 into one non-negative lane weight. Time includes expected schedule wait."""

    def w(lane: Lane) -> float:
        t = lane.hours + lane.headway_h / 2 + MIN_DWELL_H + cond.lane_delay_h.get(lane.id, 0.0)
        return alpha * t / _TIME_REF_H + beta * lane.cost_per_kg / _COST_REF + gamma * lane.co2_per_kg / _CO2_REF

    return w


def scalar_heuristic(net: Network, dst: str, alpha: float, beta: float, gamma: float) -> Heuristic:
    """Admissible and consistent lower bound for ``scalar_weight``: great-circle distance at best-case rates."""

    def h(n: str) -> float:
        d = net.km(n, dst)
        return (
            alpha * (d / AIR_SPEED_KMH) / _TIME_REF_H
            + beta * (d * SEA_COST_PER_KM) / _COST_REF
            + gamma * (d * SEA_CO2_PER_KM) / _CO2_REF
        )

    return h


def _dominates(a: Path, b: Path, eps: float = 1e-9) -> bool:
    ka = (a.arrive_t, a.cost, a.co2)
    kb = (b.arrive_t, b.cost, b.co2)
    return all(x <= y + eps for x, y in zip(ka, kb)) and any(x < y - eps for x, y in zip(ka, kb))


def pareto_front(paths: list[Path]) -> list[Path]:
    """Keep only paths no other path beats on arrival, cost and CO2 simultaneously."""
    return [p for p in paths if not any(_dominates(q, p) for q in paths if q is not p)]


def pareto_routes(
    net: Network,
    src: str,
    dst: str,
    t0: float,
    *,
    cond: Conditions = NO_CONDITIONS,
    weight_kg: float = 1.0,
    deadline_t: float | None = None,
    k: int = 4,
    grid: int = 4,
    max_options: int = 6,
) -> list[RouteOption]:
    """Candidate routes from a weight sweep plus the exact fastest, reduced to the Pareto front.

    Candidates come from Yen's k-shortest under every (time, cost, CO2) blend on a simplex grid. Each is
    then timed against the real schedule, so the numbers reported are what the parcel would experience.
    """
    banned_l = cond.banned_lanes(net, origin=src)
    node_seqs: set[tuple[str, ...]] = set()
    for i in range(grid + 1):
        for j in range(grid + 1 - i):
            m = grid - i - j
            if i == j == m == 0:
                continue
            a, b, c = i / grid, j / grid, m / grid
            for sp in k_shortest(net, src, dst, scalar_weight(a, b, c, cond), k, banned_lanes=banned_l):
                node_seqs.add(sp.nodes)
    fastest = earliest_arrival(net, src, dst, t0, cond, weight_kg)
    if fastest is not None:
        node_seqs.add(fastest.nodes)
    timed = [p for s in sorted(node_seqs) if (p := evaluate_path(net, s, t0, cond, weight_kg)) is not None]
    if not timed:
        return []
    front = sorted(pareto_front(timed), key=lambda p: (p.arrive_t, p.cost, p.co2))
    # label
    lab: dict[int, list[str]] = {i: [] for i in range(len(front))}
    lab[min(range(len(front)), key=lambda i: (front[i].arrive_t, front[i].cost))].append("fastest")
    lab[min(range(len(front)), key=lambda i: (front[i].cost, front[i].arrive_t))].append("cheapest")
    lab[min(range(len(front)), key=lambda i: (front[i].co2, front[i].arrive_t))].append("greenest")
    if len(front) > 2:
        spans = [
            (max(p.transit_h for p in front) - min(p.transit_h for p in front)) or 1.0,
            (max(p.cost for p in front) - min(p.cost for p in front)) or 1.0,
            (max(p.co2 for p in front) - min(p.co2 for p in front)) or 1.0,
        ]
        lows = [min(p.transit_h for p in front), min(p.cost for p in front), min(p.co2 for p in front)]

        def score(p: Path) -> float:
            return sum((v - lo) / sp for v, lo, sp in zip((p.transit_h, p.cost, p.co2), lows, spans))

        bi = min(range(len(front)), key=lambda i: score(front[i]))
        if not lab[bi]:
            lab[bi].append("balanced")
    options = [
        RouteOption(p, tuple(lab[i]), deadline_t is None or p.arrive_t <= deadline_t + 1e-9)
        for i, p in enumerate(front)
    ]
    # keep labelled routes first, then fill by fastest; cap the list
    options.sort(key=lambda o: (not o.labels, o.path.arrive_t))
    options = options[:max_options]
    options.sort(key=lambda o: o.path.arrive_t)
    return options
