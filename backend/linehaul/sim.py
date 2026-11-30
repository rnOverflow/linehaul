"""Discrete-event simulation of the parcel network.

The world advances by popping the next event off a heap. There is no fixed time step, so a quiet night
costs nothing and a storm costs only the parcels it touches.

What is modelled
    * Poisson demand with a daily rhythm, gravity-style origin/destination mix, three service levels.
    * Hubs: a single FIFO sorter with a finite rate. Outages slow it; full closures stop it.
    * Lanes: scheduled departures with finite capacity. A full departure rolls the parcel to the next one.
    * Disruptions: hub outages, lane closures and delays, regional weather, airspace closures.
    * Re-planning: a parcel re-checks its route whenever the world changed since it last looked, and
      re-routes if the plan is blocked or a clearly faster one now exists.

What is deliberately not modelled: customs, weight limits, aircraft types, driver hours.

Every state change goes through ``EventStore``. Live state and the event fold must always agree; a test
enforces it.
"""

from __future__ import annotations

import heapq
import math
import random
from collections import deque
from dataclasses import dataclass, field
from typing import Any

from . import events as ev
from .events import EventStore
from .network import Network, default_network
from .routing import (
    Conditions, Path, earliest_arrival, evaluate_path, scalar_heuristic, scalar_weight, shortest_path,
)

# --- Services ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class Service:
    name: str
    blend: tuple[float, float, float] | None  # (time, cost, co2) weights; None means fastest
    slack: tuple[float, float]  # SLA = planned transit x U(slack) + pad
    pad_h: float
    share: float  # share of demand


SERVICES: dict[str, Service] = {
    "EXPRESS": Service("EXPRESS", None, (1.0, 1.4), 2.0, 0.70),
    "ECONOMY": Service("ECONOMY", (0.5, 0.5, 0.0), (1.0, 1.35), 6.0, 0.25),
    "FREIGHT": Service("FREIGHT", (0.02, 0.6, 0.4), (1.0, 1.3), 24.0, 0.05),
}

RETRY_H = 6.0
UTIL_WINDOW_H = 6.0
REROUTE_GAIN_H = 3.0  # only re-route for a gain bigger than this, so plans do not flap

# --- State ------------------------------------------------------------------------------------


@dataclass(slots=True)
class Shipment:
    id: str
    origin: str
    dest: str
    service: str
    weight_kg: float
    created_t: float
    deadline_t: float
    plan: list[str]
    planned_transit_h: float
    plan_idx: int = 0
    status: str = ev.QUEUED
    location: str | None = None
    lane: str | None = None
    dep_t: float = 0.0
    arr_t: float = 0.0
    arrived_t: float = 0.0
    reroutes: int = 0
    delivered_t: float | None = None
    plan_epoch: int = 0
    stuck: bool = False
    samples: list = field(default_factory=list)

    @property
    def on_time(self) -> bool | None:
        return None if self.delivered_t is None else self.delivered_t <= self.deadline_t + 1e-9


@dataclass(slots=True)
class HubState:
    code: str
    queue: deque = field(default_factory=deque)
    busy: bool = False
    in_service: str | None = None
    mult: float = 1.0  # 1 = normal, 0 = stopped
    done: deque = field(default_factory=deque)  # completion times inside the utilisation window


@dataclass
class Disruption:
    id: int
    kind: str
    target: str
    label: str
    severity: float
    start_t: float
    end_t: float
    hub_mult: dict[str, float]
    lane_delay: dict[str, float]
    closed_lanes: frozenset[str]
    closed_hubs: frozenset[str]
    active: bool = False

    def to_json(self) -> dict:
        return {
            "id": self.id, "kind": self.kind, "target": self.target, "label": self.label,
            "severity": self.severity, "start_t": round(self.start_t, 3), "end_t": round(self.end_t, 3),
            "hubs": sorted(set(self.hub_mult) | set(self.closed_hubs)),
            "lanes": sorted(set(self.lane_delay) | set(self.closed_lanes)),
            "active": self.active,
        }


@dataclass
class _Effects:
    lane_delay: dict = field(default_factory=dict)
    closed_lanes: frozenset = frozenset()
    closed_hubs: frozenset = frozenset()


SCENARIOS: dict[str, dict] = {
    "typhoon_hkg": {
        "title": "Typhoon at Hong Kong",
        "parts": [("hub_outage", "HKG", 0.8, 36, "Typhoon at Hong Kong"),
                  ("region_weather", "EA", 0.5, 36, "Storm band over East China")],
    },
    "leipzig_strike": {
        "title": "Strike at Leipzig",
        "parts": [("hub_outage", "LEJ", 1.0, 48, "Strike at Leipzig")],
    },
    "gulf_airspace": {
        "title": "Gulf airspace closed",
        "parts": [("airspace", "DXB,BAH", 1.0, 72, "Gulf airspace closed")],
    },
    "monsoon_india": {
        "title": "Monsoon over India",
        "parts": [("region_weather", "IN", 0.9, 48, "Monsoon over India")],
    },
    "suez_blocked": {
        "title": "Suez blocked",
        "parts": [("lane_closed", "DXB>BRU,BRU>BOM,BRU>JNB", 1.0, 120, "Suez Canal blocked")],
    },
}

FEATURES = (
    "remaining_hops", "remaining_planned_h", "time_left_h", "slack_ratio", "air_share", "sea_share",
    "max_util", "backlog_sum_h", "disrupted_touch", "weight_kg", "is_express", "is_economy", "is_freight",
    "hod_sin", "hod_cos", "elapsed_frac", "reroutes", "total_km",
)

# --- Simulator --------------------------------------------------------------------------------


class Simulator:
    def __init__(
        self, net: Network | None = None, seed: int = 1, demand_per_h: float = 60.0,
        chaos_per_day: float = 0.0, keep_events: bool = True, collect: bool = False,
        log_limit: int | None = 200_000,
    ):
        self.net = net or default_network()
        self.seed = seed
        self.rng = random.Random(seed)
        self.now = 0.0
        self.store = EventStore(keep=keep_events, log_limit=log_limit)
        self.collect = collect
        self.rows: list[tuple[list[float], int, str, int]] = []  # (features, late, shipment, group)
        self._heap: list[tuple[float, int, str, tuple]] = []
        self._seq = 0
        self.ships: dict[str, Shipment] = {}
        self._n = 0
        self.hubs = {c: HubState(c) for c in self.net.hubs}
        self.lane_load: dict[str, dict[float, int]] = {}
        self.disruptions: dict[int, Disruption] = {}
        self._next_did = 1
        self.epoch = 0
        self._fx = _Effects()
        self.in_flight: set[str] = set()
        self.demand_per_h = demand_per_h
        self.chaos_per_day = chaos_per_day
        self.generating = True  # False stops new demand and new random disruptions (used to drain)
        self.stats = {"created": 0, "delivered": 0, "on_time": 0, "reroutes": 0, "held": 0}
        self.recent_transit: deque[float] = deque(maxlen=200)
        codes = sorted(self.net.hubs)
        self._codes = codes
        self._w = [3.0 if self.net.hubs[c].tier == "gateway" else 1.0 for c in codes]
        self._svc_names = list(SERVICES)
        self._svc_w = [SERVICES[s].share for s in self._svc_names]
        if demand_per_h > 0:
            self._push(self.rng.expovariate(demand_per_h * 1.3), "gen")
        if chaos_per_day > 0:
            self._push(self.rng.expovariate(chaos_per_day / 24.0), "chaos")

    # --- event loop ---------------------------------------------------------------------------

    def _push(self, t: float, name: str, *args: Any) -> None:
        self._seq += 1
        heapq.heappush(self._heap, (t, self._seq, name, args))

    def run_until(self, t_end: float) -> None:
        heap = self._heap
        while heap and heap[0][0] <= t_end:
            t, _, name, args = heapq.heappop(heap)
            self.now = t
            getattr(self, "_h_" + name)(*args)
        self.now = max(self.now, t_end)

    def _emit(self, kind: str, ship: str | None = None, hub: str | None = None, lane: str | None = None, **data):
        return self.store.append(self.now, kind, ship, hub, lane, **data)

    # --- conditions and planning --------------------------------------------------------------

    def conditions(self) -> Conditions:
        dwell: dict[str, float] = {}
        for code, h in self.hubs.items():
            q = len(h.queue) + (1 if h.busy else 0)
            if q or h.mult < 1.0:
                rate = self.net.hubs[code].sort_rate * max(h.mult, 0.05)
                dwell[code] = (q + 1) / rate
        fx = self._fx
        return Conditions(fx.lane_delay, fx.closed_lanes, fx.closed_hubs, dwell)

    def _plan(self, service: str, src: str, dst: str, t: float, cond: Conditions, weight: float) -> Path | None:
        if src == dst:
            return Path((), t, 0.0, 0.0)
        svc = SERVICES[service]
        if svc.blend is None:
            return earliest_arrival(self.net, src, dst, t, cond, weight)
        a, b, c = svc.blend
        sp = shortest_path(
            self.net, src, dst, scalar_weight(a, b, c, cond),
            banned_lanes=cond.banned_lanes(self.net, src),
            heuristic=scalar_heuristic(self.net, dst, a, b, c),
        )
        return evaluate_path(self.net, sp.nodes, t, cond, weight) if sp else None

    # --- parcels ------------------------------------------------------------------------------

    def create_shipment(self, origin: str, dest: str, service: str = "EXPRESS", weight_kg: float = 5.0) -> Shipment:
        """Inject a parcel at the current simulation time."""
        if origin not in self.net.hubs or dest not in self.net.hubs:
            raise ValueError("unknown hub")
        if origin == dest:
            raise ValueError("origin and destination must differ")
        if service not in SERVICES:
            raise ValueError("unknown service")
        svc = SERVICES[service]
        cond = self.conditions()
        path = self._plan(service, origin, dest, self.now, cond, weight_kg)
        routed_now = path is not None
        if path is None:  # no route under today's conditions; plan as if calm, but force a re-check
            path = self._plan(service, origin, dest, self.now, Conditions(), weight_kg)
        planned = max(path.transit_h, 1.0)
        deadline = self.now + planned * self.rng.uniform(*svc.slack) + svc.pad_h
        self._n += 1
        sid = f"LH{440_000_000 + self._n:09d}"
        ship = Shipment(
            id=sid, origin=origin, dest=dest, service=service, weight_kg=round(weight_kg, 2),
            created_t=self.now, deadline_t=deadline, plan=list(path.nodes), planned_transit_h=planned,
            plan_epoch=self.epoch if routed_now else -1,  # -1: re-validate before the first departure
        )
        self.ships[sid] = ship
        self.stats["created"] += 1
        self._emit(
            ev.CREATED, sid, origin, origin=origin, dest=dest, service=service, weight_kg=ship.weight_kg,
            deadline_t=round(deadline, 4), plan=list(path.nodes), planned_transit_h=round(planned, 3),
            planned_cost=round(path.cost, 2), planned_co2=round(path.co2, 2),
        )
        self._sample(ship)
        self._arrive(ship, origin)
        return ship

    def _arrive(self, ship: Shipment, hub: str) -> None:
        ship.location, ship.lane, ship.arrived_t = hub, None, self.now
        ship.status = ev.QUEUED
        self._emit(ev.ARRIVED_HUB, ship.id, hub)
        if hub == ship.dest:
            self._deliver(ship)
            return
        self._sample(ship)
        h = self.hubs[hub]
        h.queue.append(ship.id)
        self._kick(hub)

    def _deliver(self, ship: Shipment) -> None:
        ship.status, ship.delivered_t = ev.DELIVERED_S, self.now
        self._emit(ev.DELIVERED, ship.id, ship.dest, late=not ship.on_time)
        self.stats["delivered"] += 1
        self.stats["on_time"] += 1 if ship.on_time else 0
        self.recent_transit.append(self.now - ship.created_t)
        if self.collect:
            late = 0 if ship.on_time else 1
            for feats in ship.samples:
                self.rows.append((feats, late, ship.id, self.seed))
        ship.samples = []

    def _kick(self, hub: str) -> None:
        h = self.hubs[hub]
        if h.busy or not h.queue or h.mult <= 0:
            return
        h.in_service = h.queue.popleft()
        h.busy = True
        rate = self.net.hubs[hub].sort_rate * h.mult
        self._push(self.now + self.rng.uniform(0.7, 1.3) / rate, "sort_done", hub)

    def _h_sort_done(self, hub: str) -> None:
        h = self.hubs[hub]
        ship = self.ships[h.in_service]  # type: ignore[index]
        h.busy, h.in_service = False, None
        h.done.append(self.now)
        ship.status = ev.WAITING
        self._emit(ev.SORTED, ship.id, hub, wait_h=round(self.now - ship.arrived_t, 3))
        self._dispatch(ship)
        self._kick(hub)

    def _ensure_fresh(self, ship: Shipment, force: bool = False) -> str:
        """Re-check the plan if the world changed. Returns 'ok', 'rerouted' or 'stuck'."""
        if not force and ship.plan_epoch == self.epoch and not ship.stuck:
            return "ok"
        ship.plan_epoch = self.epoch
        cond = self.conditions()
        remaining = ship.plan[ship.plan_idx:]
        cur = evaluate_path(self.net, remaining, self.now, cond, ship.weight_kg)
        alt: Path | None = None
        reason = None
        if cur is None:
            reason = "blocked"
        elif ship.service != "FREIGHT":
            alt = self._plan(ship.service, remaining[0], ship.dest, self.now, cond, ship.weight_kg)
            if alt is not None and alt.arrive_t + REROUTE_GAIN_H < cur.arrive_t:
                reason = "faster"
        if reason is None:
            if ship.stuck:
                ship.stuck, ship.status = False, ev.WAITING
                self._emit(ev.RESUMED, ship.id, ship.location)
            return "ok"
        if alt is None:
            alt = self._plan(ship.service, remaining[0], ship.dest, self.now, cond, ship.weight_kg)
        if alt is None:
            if not ship.stuck:
                ship.stuck, ship.status = True, ev.STUCK_S
                self._emit(ev.STUCK, ship.id, ship.location)
            return "stuck"
        new = list(alt.nodes)
        if new == remaining:  # same route, nothing to change
            if ship.stuck:
                ship.stuck, ship.status = False, ev.WAITING
                self._emit(ev.RESUMED, ship.id, ship.location)
            return "ok"
        self._emit(ev.REROUTED, ship.id, ship.location, old=remaining, new=new, reason=reason, at=ship.plan_idx)
        ship.plan = ship.plan[: ship.plan_idx] + new
        ship.reroutes += 1
        ship.stuck = False
        self.stats["reroutes"] += 1
        return "rerouted"

    def _dispatch(self, ship: Shipment) -> None:
        """Parcel is sorted: pick the lane and schedule its departure."""
        if self._ensure_fresh(ship) == "stuck":
            self._push(self.now + RETRY_H, "retry", ship.id)
            return
        ship.status = ev.WAITING
        lane = self.net.lane(ship.location, ship.plan[ship.plan_idx + 1])  # type: ignore[arg-type]
        self._push(lane.next_departure(self.now), "depart", ship.id, lane.id)

    def _h_retry(self, sid: str) -> None:
        ship = self.ships[sid]
        if ship.status in (ev.STUCK_S, ev.WAITING) and ship.location is not None and ship.lane is None:
            ship.plan_epoch = -1
            self._dispatch(ship)

    def _h_depart(self, sid: str, lane_id: str) -> None:
        ship = self.ships[sid]
        state = self._ensure_fresh(ship)
        if state == "stuck":
            self._push(self.now + RETRY_H, "retry", sid)
            return
        lane = self.net.lane(ship.location, ship.plan[ship.plan_idx + 1])  # type: ignore[arg-type]
        if lane.id != lane_id:  # plan changed while waiting: queue for the new lane
            self._push(lane.next_departure(self.now), "depart", sid, lane.id)
            return
        load = self.lane_load.setdefault(lane.id, {})
        for k in [k for k in load if k < self.now - 1e-9]:
            del load[k]
        if load.get(self.now, 0) >= lane.capacity:
            nxt = lane.next_departure(self.now + 1e-6)
            self.stats["held"] += 1
            self._emit(ev.HELD, sid, ship.location, lane.id, next_dep=round(nxt, 3))
            self._push(nxt, "depart", sid, lane.id)
            return
        load[self.now] = load.get(self.now, 0) + 1
        arr = self.now + lane.hours + self._fx.lane_delay.get(lane.id, 0.0)
        self._emit(ev.DEPARTED, sid, lane.a, lane.id, to=lane.b, arr_t=round(arr, 4), mode=lane.mode)
        ship.status, ship.lane, ship.dep_t, ship.arr_t = ev.IN_FLIGHT, lane.id, self.now, arr
        ship.location = None
        self.in_flight.add(sid)
        self._push(arr, "arrive", sid, lane.b)

    def _h_arrive(self, sid: str, hub: str) -> None:
        ship = self.ships[sid]
        self.in_flight.discard(sid)
        ship.plan_idx += 1
        self._arrive(ship, hub)

    # --- demand -------------------------------------------------------------------------------

    def stop_generating(self) -> None:
        """No new demand and no new random disruptions; parcels already in the network carry on."""
        self.generating = False

    def _h_gen(self) -> None:
        if not self.generating:
            return
        hod = self.now % 24.0
        accept = (1.0 + 0.3 * math.sin(2 * math.pi * (hod - 9.0) / 24.0)) / 1.3
        if self.rng.random() < accept:
            origin = self.rng.choices(self._codes, self._w)[0]
            dest = origin
            while dest == origin:
                dest = self.rng.choices(self._codes, self._w)[0]
            service = self.rng.choices(self._svc_names, self._svc_w)[0]
            weight = min(60.0, max(0.5, self.rng.lognormvariate(1.2, 0.9)))
            self.create_shipment(origin, dest, service, weight)
        self._push(self.now + self.rng.expovariate(self.demand_per_h * 1.3), "gen")

    # --- disruptions --------------------------------------------------------------------------

    def _build_disruption(self, kind: str, target: str, severity: float, duration_h: float, label: str) -> Disruption:
        net = self.net
        severity = min(1.0, max(0.0, severity))
        hub_mult: dict[str, float] = {}
        lane_delay: dict[str, float] = {}
        closed_lanes: set[str] = set()
        closed_hubs: set[str] = set()
        if kind == "hub_outage":
            if target not in net.hubs:
                raise ValueError(f"unknown hub {target}")
            full = severity >= 0.95
            hub_mult[target] = 0.0 if full else max(0.05, 1.0 - severity)
            if full:
                closed_hubs.add(target)
        elif kind in ("lane_closed", "lane_delay"):
            for lid in [x.strip() for x in target.split(",") if x.strip()]:
                ln = net.lanes.get(lid)
                if ln is None:
                    continue  # scenarios may name lanes that a smaller network lacks
                for x in (ln, net.reverse(ln)):
                    if kind == "lane_closed":
                        closed_lanes.add(x.id)
                    else:
                        lane_delay[x.id] = 24.0 * severity
            if not (closed_lanes or lane_delay):
                raise ValueError(f"no such lane in {target}")
        elif kind == "region_weather":
            members = [c for c, h in net.hubs.items() if h.region == target]
            if not members:
                raise ValueError(f"unknown region {target}")
            for c in members:
                hub_mult[c] = 1.0 - 0.5 * severity
            for lid, ln in net.lanes.items():
                if ln.mode in ("air", "road") and (ln.a in members or ln.b in members):
                    lane_delay[lid] = 8.0 * severity
        elif kind == "airspace":
            hubs = [x.strip() for x in target.split(",") if x.strip()]
            bad = [x for x in hubs if x not in net.hubs]
            if bad or not hubs:
                raise ValueError(f"unknown hub(s) {bad}")
            for h in hubs:
                for lid in net.touching[h]:
                    if net.lanes[lid].mode == "air":
                        closed_lanes.add(lid)
        else:
            raise ValueError(f"unknown disruption kind {kind}")
        did = self._next_did
        self._next_did += 1
        return Disruption(
            did, kind, target, label or kind, severity, self.now, self.now + duration_h, hub_mult, lane_delay,
            frozenset(closed_lanes), frozenset(closed_hubs),
        )

    def add_disruption(self, kind: str, target: str, duration_h: float = 24.0, severity: float = 1.0, label: str = "") -> Disruption:
        d = self._build_disruption(kind, target, severity, duration_h, label)
        self.disruptions[d.id] = d
        self._activate(d)
        self._push(d.end_t, "disrupt_end", d.id)
        return d

    def apply_scenario(self, name: str) -> list[Disruption]:
        sc = SCENARIOS[name]
        return [self.add_disruption(k, t, dur, sev, lab) for k, t, sev, dur, lab in sc["parts"]]

    def end_disruption(self, did: int) -> bool:
        d = self.disruptions.get(did)
        if d is None or not d.active:
            return False
        self._deactivate(d)
        return True

    def _activate(self, d: Disruption) -> None:
        d.active = True
        data = d.to_json()
        data["disruption_kind"] = data.pop("kind")
        self._emit(ev.DISRUPTION_START, None, None, None, **data)
        self._recompute()

    def _deactivate(self, d: Disruption) -> None:
        d.active = False
        d.end_t = min(d.end_t, self.now)
        self._emit(ev.DISRUPTION_END, None, None, None, id=d.id, label=d.label)
        self._recompute()

    def _h_disrupt_end(self, did: int) -> None:
        d = self.disruptions.get(did)
        if d is not None and d.active:
            self._deactivate(d)

    def _recompute(self) -> None:
        mult: dict[str, float] = {}
        delay: dict[str, float] = {}
        closed_l: set[str] = set()
        closed_h: set[str] = set()
        for d in self.disruptions.values():
            if not d.active:
                continue
            for c, m in d.hub_mult.items():
                mult[c] = mult.get(c, 1.0) * m
            for lid, dl in d.lane_delay.items():
                delay[lid] = delay.get(lid, 0.0) + dl
            closed_l |= d.closed_lanes
            closed_h |= d.closed_hubs
        self._fx = _Effects(delay, frozenset(closed_l), frozenset(closed_h))
        for code, h in self.hubs.items():
            h.mult = mult.get(code, 1.0)
        self.epoch += 1
        for code in self.hubs:
            self._kick(code)

    def _h_chaos(self) -> None:
        if not self.generating:
            return
        r = self.rng
        kind = r.choices(["hub_outage", "lane_closed", "region_weather", "lane_delay"], [3, 3, 2, 2])[0]
        try:
            if kind == "hub_outage":
                hub = r.choice(self._codes)
                self.add_disruption(kind, hub, r.uniform(8, 40), r.uniform(0.5, 1.0), f"Outage at {self.net.hubs[hub].name}")
            elif kind == "region_weather":
                region = r.choice(sorted({h.region for h in self.net.hubs.values()}))
                self.add_disruption(kind, region, r.uniform(12, 36), r.uniform(0.4, 0.9), f"Weather over {region}")
            else:
                lane = r.choice([ln for ln in self.net.lanes.values() if ln.mode == "air"])
                self.add_disruption(kind, lane.id, r.uniform(12, 60), r.uniform(0.3, 1.0), f"Lane trouble {lane.a}-{lane.b}")
        except ValueError:
            pass
        self._push(self.now + r.expovariate(self.chaos_per_day / 24.0), "chaos")

    # --- observation --------------------------------------------------------------------------

    def hub_util(self, code: str) -> float:
        h = self.hubs[code]
        lo = self.now - UTIL_WINDOW_H
        while h.done and h.done[0] < lo:
            h.done.popleft()
        cap = self.net.hubs[code].sort_rate * UTIL_WINDOW_H
        return min(1.0, len(h.done) / cap)

    def features(self, ship: Shipment) -> list[float]:
        """Model inputs for 'will this parcel be late?', using only what is knowable right now."""
        net, now = self.net, self.now
        cond = self.conditions()
        in_air = ship.status == ev.IN_FLIGHT
        # remaining route: from the hub it is at, or from the hub it is flying to
        nodes = ship.plan[ship.plan_idx + 1:] if in_air else ship.plan[ship.plan_idx:]
        start_t = ship.arr_t if in_air else now
        cur = evaluate_path(net, nodes, start_t, cond, ship.weight_kg) if len(nodes) > 1 else None
        if cur is not None:
            planned_h = cur.arrive_t - now
        else:
            planned_h = (ship.arr_t - now) if (in_air and len(nodes) <= 1) else (0.0 if len(nodes) <= 1 else 500.0)
        time_left = ship.deadline_t - now
        legs = cur.legs if cur else ()
        km = sum(leg.km for leg in legs)
        air = sum(leg.km for leg in legs if leg.mode == "air")
        sea = sum(leg.km for leg in legs if leg.mode == "sea")
        fx = self._fx
        route_hubs = nodes if in_air else nodes[1:]
        touch = sum(1 for c in route_hubs if c in fx.closed_hubs or self.hubs[c].mult < 1.0)
        touch += sum(1 for leg in legs if leg.lane_id in fx.closed_lanes or leg.lane_id in fx.lane_delay)
        max_util = max((self.hub_util(c) for c in route_hubs), default=0.0)
        backlog = sum(cond.hub_dwell_h.get(c, 0.0) for c in route_hubs)
        window = max(ship.deadline_t - ship.created_t, 1.0)
        hod = now % 24.0
        return [
            float(max(len(nodes) - 1, 0)), planned_h, time_left, time_left / max(planned_h, 1.0),
            air / km if km else 0.0, sea / km if km else 0.0, max_util, backlog, float(touch), ship.weight_kg,
            float(ship.service == "EXPRESS"), float(ship.service == "ECONOMY"), float(ship.service == "FREIGHT"),
            math.sin(2 * math.pi * hod / 24.0), math.cos(2 * math.pi * hod / 24.0),
            (now - ship.created_t) / window, float(ship.reroutes), km,
        ]

    def _sample(self, ship: Shipment) -> None:
        if self.collect:
            ship.samples.append(self.features(ship))

    def kpis(self) -> dict:
        d, c = self.stats["delivered"], self.stats["created"]
        in_hub = c - d - len(self.in_flight)  # conservation: every parcel is somewhere
        return {
            "created": c, "delivered": d, "in_transit": len(self.in_flight), "in_hubs": in_hub,
            "on_time_pct": round(100.0 * self.stats["on_time"] / d, 1) if d else 100.0,
            "reroutes": self.stats["reroutes"], "held": self.stats["held"],
            "avg_transit_h": round(sum(self.recent_transit) / len(self.recent_transit), 1) if self.recent_transit else 0.0,
        }

    def snapshot(self) -> dict:
        net = self.net
        flights = []
        for sid in sorted(self.in_flight):
            s = self.ships[sid]
            ln = net.lanes[s.lane]  # type: ignore[index]
            flights.append({
                "id": sid, "lane": s.lane, "a": ln.a, "b": ln.b, "mode": ln.mode, "dep": round(s.dep_t, 3),
                "arr": round(s.arr_t, 3), "svc": {"EXPRESS": "X", "ECONOMY": "E", "FREIGHT": "F"}[s.service], "rr": s.reroutes > 0,
            })
        hubs = []
        for code, h in self.hubs.items():
            hubs.append({
                "code": code, "queue": len(h.queue) + (1 if h.busy else 0), "util": round(self.hub_util(code), 3),
                "mult": round(h.mult, 2), "closed": code in self._fx.closed_hubs,
            })
        return {
            "t": round(self.now, 3), "kpis": self.kpis(), "flights": flights, "hubs": hubs,
            "disruptions": [d.to_json() for d in self.disruptions.values() if d.active],
            "closed_lanes": sorted(self._fx.closed_lanes), "delayed_lanes": sorted(self._fx.lane_delay),
        }

    def timeline(self, sid: str) -> list[dict]:
        return [e.to_json() for e in self.store.for_shipment(sid)]

    def prune(self, keep_h: float = 72.0) -> None:
        """Drop delivered parcels older than ``keep_h`` so a long-running server does not grow without bound."""
        cut = self.now - keep_h
        old = [sid for sid, s in self.ships.items() if s.delivered_t is not None and s.delivered_t < cut]
        for sid in old:
            del self.ships[sid]
        self.store.forget_delivered_before(cut)
