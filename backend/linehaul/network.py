"""The parcel network: hubs, lanes and their schedules.

Everything here is synthetic. Hub coordinates are real places, but capacities, schedules,
costs and emissions are illustrative numbers derived from distance. The graph is built
deterministically, so the same code always produces the same network.
"""

from __future__ import annotations

import math
import zlib
from dataclasses import dataclass
from functools import lru_cache
from typing import Iterable

# --- Tunable physical constants ------------------------------------------------------------

AIR_SPEED_KMH = 820.0
AIR_FIXED_H = 1.5  # taxi, load, unload
ROAD_SPEED_KMH = 62.0
ROAD_FIXED_H = 0.5
ROAD_MAX_KM = 2300.0  # beyond this a same-region lane flies

AIR_COST_BASE, AIR_COST_PER_KM = 0.55, 0.00085  # USD per kg
ROAD_COST_BASE, ROAD_COST_PER_KM = 0.12, 0.00032
AIR_CO2_PER_KM, ROAD_CO2_PER_KM = 0.00060, 0.00010  # kg CO2 per kg of cargo per km

SEA_SPEED_KMH = 30.0
SEA_FIXED_H = 24.0  # port handling and customs queue
SEA_COST_BASE, SEA_COST_PER_KM = 0.05, 0.00004
SEA_CO2_PER_KM = 0.000016
SEA_HEADWAY_H = 72.0
SEA_CAPACITY = 120

MIN_DWELL_H = 1.0  # fastest possible hub turnaround

GATEWAY_SORT_RATE = 30.0  # parcels per hour
REGIONAL_SORT_RATE = 14.0


@dataclass(frozen=True, slots=True)
class Hub:
    code: str
    name: str
    country: str
    region: str
    lat: float
    lon: float
    tier: str  # "gateway" | "regional"
    port: bool = False  # can load and unload ships

    @property
    def sort_rate(self) -> float:
        return GATEWAY_SORT_RATE if self.tier == "gateway" else REGIONAL_SORT_RATE


@dataclass(frozen=True, slots=True)
class Lane:
    """A directed lane. Departures leave at ``offset_h + k * headway_h`` for integer k >= 0."""

    id: str
    a: str
    b: str
    mode: str  # "air" | "road" | "sea"
    km: float
    hours: float
    cost_per_kg: float
    co2_per_kg: float
    headway_h: float
    offset_h: float
    capacity: int  # parcels per departure

    def next_departure(self, t: float) -> float:
        """Earliest departure at or after time ``t`` (hours since epoch 0)."""
        if t <= self.offset_h:
            return self.offset_h
        k = math.ceil((t - self.offset_h) / self.headway_h - 1e-12)
        return self.offset_h + k * self.headway_h


# (code, name, country, region, lat, lon, tier)
_HUBS: tuple[tuple[str, str, str, str, float, float, str], ...] = (
    ("LEJ", "Leipzig", "DE", "EU", 51.42, 12.24, "gateway"),
    ("EMA", "East Midlands", "GB", "EU", 52.83, -1.33, "gateway"),
    ("BRU", "Brussels", "BE", "EU", 50.90, 4.48, "regional"),
    ("MXP", "Milan", "IT", "EU", 45.63, 8.72, "regional"),
    ("WAW", "Warsaw", "PL", "EU", 52.17, 20.97, "regional"),
    ("IST", "Istanbul", "TR", "ME", 41.26, 28.74, "regional"),
    ("CVG", "Cincinnati", "US", "NA", 39.05, -84.66, "gateway"),
    ("ORD", "Chicago", "US", "NA", 41.98, -87.90, "regional"),
    ("JFK", "New York", "US", "NA", 40.64, -73.78, "regional"),
    ("LAX", "Los Angeles", "US", "NA", 33.94, -118.41, "regional"),
    ("MIA", "Miami", "US", "NA", 25.79, -80.29, "regional"),
    ("YYZ", "Toronto", "CA", "NA", 43.68, -79.63, "regional"),
    ("MEX", "Mexico City", "MX", "NA", 19.44, -99.07, "regional"),
    ("GRU", "São Paulo", "BR", "SA", -23.43, -46.47, "regional"),
    ("BOG", "Bogotá", "CO", "SA", 4.70, -74.14, "regional"),
    ("SCL", "Santiago", "CL", "SA", -33.39, -70.79, "regional"),
    ("JNB", "Johannesburg", "ZA", "AF", -26.13, 28.24, "regional"),
    ("NBO", "Nairobi", "KE", "AF", -1.32, 36.93, "regional"),
    ("LOS", "Lagos", "NG", "AF", 6.58, 3.32, "regional"),
    ("CAI", "Cairo", "EG", "AF", 30.12, 31.41, "regional"),
    ("DXB", "Dubai", "AE", "ME", 25.25, 55.36, "gateway"),
    ("BAH", "Bahrain", "BH", "ME", 26.27, 50.63, "regional"),
    ("IDR", "Indore", "IN", "IN", 22.72, 75.80, "regional"),
    ("BOM", "Mumbai", "IN", "IN", 19.09, 72.87, "regional"),
    ("DEL", "Delhi", "IN", "IN", 28.56, 77.10, "regional"),
    ("BLR", "Bengaluru", "IN", "IN", 13.20, 77.71, "regional"),
    ("MAA", "Chennai", "IN", "IN", 12.99, 80.17, "regional"),
    ("HYD", "Hyderabad", "IN", "IN", 17.24, 78.43, "regional"),
    ("HKG", "Hong Kong", "CN", "EA", 22.31, 113.91, "gateway"),
    ("PVG", "Shanghai", "CN", "EA", 31.14, 121.80, "regional"),
    ("NRT", "Tokyo", "JP", "JP", 35.77, 140.39, "regional"),
    ("ICN", "Seoul", "KR", "KR", 37.46, 126.44, "regional"),
    ("SIN", "Singapore", "SG", "SEA", 1.36, 103.99, "gateway"),
    ("KUL", "Kuala Lumpur", "MY", "SEA", 2.74, 101.71, "regional"),
    ("BKK", "Bangkok", "TH", "SEA", 13.69, 100.75, "regional"),
    ("SYD", "Sydney", "AU", "OC", -33.94, 151.18, "regional"),
    ("MEL", "Melbourne", "AU", "OC", -37.67, 144.84, "regional"),
)


PORTS = frozenset({"BRU", "JFK", "LAX", "MIA", "GRU", "SCL", "JNB", "LOS", "DXB", "BOM", "MAA",
                   "SIN", "HKG", "PVG", "SYD", "MEL"})

# Curated ocean links. A pair is skipped when the graph already has a lane between those hubs.
_SEA_PAIRS = (
    ("BRU", "JFK"), ("BRU", "MIA"), ("BRU", "LOS"), ("BRU", "BOM"), ("BRU", "JNB"), ("BRU", "GRU"),
    ("PVG", "LAX"), ("HKG", "LAX"), ("SYD", "LAX"), ("SCL", "LAX"), ("MIA", "GRU"), ("JFK", "LOS"),
    ("LOS", "GRU"), ("JNB", "GRU"), ("JNB", "BOM"), ("JNB", "SYD"), ("BOM", "SIN"), ("MAA", "SIN"),
    ("DXB", "SIN"), ("DXB", "BRU"), ("PVG", "SIN"), ("SYD", "SIN"), ("MEL", "SIN"), ("JFK", "GRU"),
    ("MIA", "LOS"), ("SCL", "SYD"), ("HKG", "SYD"), ("PVG", "SYD"),
)


def great_circle_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Haversine distance on a sphere of radius 6371 km."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = p2 - p1
    dl = math.radians(lon2 - lon1)
    h = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371.0 * math.asin(min(1.0, math.sqrt(h)))


class Network:
    """Immutable directed multigraph-free network (at most one lane per ordered hub pair)."""

    def __init__(self, hubs: Iterable[Hub], lanes: Iterable[Lane]):
        self.hubs: dict[str, Hub] = {h.code: h for h in hubs}
        self.lanes: dict[str, Lane] = {ln.id: ln for ln in lanes}
        self.out: dict[str, list[Lane]] = {c: [] for c in self.hubs}
        for ln in self.lanes.values():
            self.out[ln.a].append(ln)
        for c in self.out:
            self.out[c].sort(key=lambda ln: ln.b)  # deterministic iteration order
        self.touching: dict[str, list[str]] = {c: [] for c in self.hubs}
        for ln in self.lanes.values():
            self.touching[ln.a].append(ln.id)
            self.touching[ln.b].append(ln.id)

    def km(self, a: str, b: str) -> float:
        ha, hb = self.hubs[a], self.hubs[b]
        return great_circle_km(ha.lat, ha.lon, hb.lat, hb.lon)

    def lane(self, a: str, b: str) -> Lane | None:
        return self.lanes.get(f"{a}>{b}")

    def reverse(self, lane: Lane) -> Lane:
        return self.lanes[f"{lane.b}>{lane.a}"]

    def is_connected(self) -> bool:
        """Strong connectivity: every hub reaches every other (lanes come in pairs, so BFS from one suffices)."""
        start = next(iter(self.hubs))
        seen = {start}
        stack = [start]
        while stack:
            u = stack.pop()
            for ln in self.out[u]:
                if ln.b not in seen:
                    seen.add(ln.b)
                    stack.append(ln.b)
        return len(seen) == len(self.hubs)

    def to_json(self) -> dict:
        return {
            "hubs": [
                {
                    "code": h.code, "name": h.name, "country": h.country, "region": h.region,
                    "lat": h.lat, "lon": h.lon, "tier": h.tier, "port": h.port, "sort_rate": h.sort_rate,
                }
                for h in self.hubs.values()
            ],
            # one entry per undirected pair keeps the payload small; the client draws both directions
            "lanes": [
                {
                    "id": ln.id, "a": ln.a, "b": ln.b, "mode": ln.mode, "km": round(ln.km),
                    "hours": round(ln.hours, 2), "headway_h": ln.headway_h, "capacity": ln.capacity,
                }
                for ln in self.lanes.values() if ln.a < ln.b
            ],
        }


def _make_lane(a: Hub, b: Hub, km: float, sea: bool = False) -> Lane:
    same_region = a.region == b.region
    mode = "sea" if sea else ("road" if same_region and km <= ROAD_MAX_KM else "air")
    both_gw = a.tier == "gateway" and b.tier == "gateway"
    any_gw = a.tier == "gateway" or b.tier == "gateway"
    if mode == "sea":
        hours = km / SEA_SPEED_KMH + SEA_FIXED_H
        cost = SEA_COST_BASE + km * SEA_COST_PER_KM
        co2 = km * SEA_CO2_PER_KM
        headway = SEA_HEADWAY_H
        capacity = SEA_CAPACITY
    elif mode == "air":
        hours = km / AIR_SPEED_KMH + AIR_FIXED_H
        cost = AIR_COST_BASE + km * AIR_COST_PER_KM
        co2 = km * AIR_CO2_PER_KM
        headway = 6.0 if both_gw else (12.0 if any_gw else 24.0)
        capacity = 40 if both_gw else 20
    else:
        hours = km / ROAD_SPEED_KMH + ROAD_FIXED_H
        cost = ROAD_COST_BASE + km * ROAD_COST_PER_KM
        co2 = km * ROAD_CO2_PER_KM
        headway = 4.0
        capacity = 60
    lane_id = f"{a.code}>{b.code}"
    # Stable pseudo-random phase so departures across the network are not all aligned at t=0.
    offset = (zlib.crc32(lane_id.encode()) % int(headway * 4)) / 4.0
    return Lane(lane_id, a.code, b.code, mode, km, hours, cost, co2, headway, offset, capacity)


@lru_cache(maxsize=1)
def default_network() -> Network:
    hubs = [Hub(*row, port=row[0] in PORTS) for row in _HUBS]
    by = {h.code: h for h in hubs}
    dist = {(a.code, b.code): great_circle_km(a.lat, a.lon, b.lat, b.lon) for a in hubs for b in hubs if a is not b}

    pairs: set[tuple[str, str]] = set()

    def add(a: str, b: str) -> None:
        pairs.add((a, b) if a < b else (b, a))

    # 1. every hub links to its 3 nearest neighbours
    for h in hubs:
        near = sorted((c for c in by if c != h.code), key=lambda c: (dist[(h.code, c)], c))[:3]
        for c in near:
            add(h.code, c)
    # 2. the gateways form a full mesh (the trunk network)
    gateways = [h.code for h in hubs if h.tier == "gateway"]
    for i, a in enumerate(gateways):
        for b in gateways[i + 1:]:
            add(a, b)
    # 3. every regional hub feeds its nearest gateway
    for h in hubs:
        if h.tier == "regional":
            gw = min(gateways, key=lambda c: (dist[(h.code, c)], c))
            add(h.code, gw)
    # 4. guarantee connectivity by bridging the closest pair of components
    comp = {c: c for c in by}

    def find(x: str) -> str:
        while comp[x] != x:
            comp[x] = comp[comp[x]]
            x = comp[x]
        return x

    for a, b in pairs:
        comp[find(a)] = find(b)
    while len({find(c) for c in by}) > 1:
        best = min(
            ((dist[(a, b)], a, b) for a in by for b in by if a < b and find(a) != find(b)),
        )
        add(best[1], best[2])
        comp[find(best[1])] = find(best[2])

    # 5. ocean links, only where no air or road lane already joins the pair
    sea_pairs = {(a, b) if a < b else (b, a) for a, b in _SEA_PAIRS} - pairs
    lanes: list[Lane] = []
    for a, b in sorted(pairs):
        km = dist[(a, b)]
        lanes.append(_make_lane(by[a], by[b], km))
        lanes.append(_make_lane(by[b], by[a], km))
    for a, b in sorted(sea_pairs):
        km = dist[(a, b)]
        lanes.append(_make_lane(by[a], by[b], km, sea=True))
        lanes.append(_make_lane(by[b], by[a], km, sea=True))
    return Network(hubs, lanes)
