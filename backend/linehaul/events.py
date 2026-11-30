"""Append-only event ledger and the projections built from it.

Every change to a parcel is an ``Event``. A parcel's current state is never stored on its own; it is the
*fold* of its events (event sourcing). That gives three things for free: a full audit trail for the
Tracker, replay of any run from disk, and a strong test (the simulator's live state must equal the fold).
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections import deque
from dataclasses import dataclass, field
from typing import Iterable

# Parcel life cycle
CREATED = "CREATED"
ARRIVED_HUB = "ARRIVED_HUB"
SORTED = "SORTED"
HELD = "HELD"  # departure full, rolled to the next one
DEPARTED = "DEPARTED"
REROUTED = "REROUTED"
STUCK = "STUCK"  # no route exists right now
RESUMED = "RESUMED"  # a stuck parcel can move again
DELIVERED = "DELIVERED"
# World events
DISRUPTION_START = "DISRUPTION_START"
DISRUPTION_END = "DISRUPTION_END"


@dataclass(frozen=True, slots=True)
class Event:
    seq: int
    t: float
    kind: str
    shipment: str | None = None
    hub: str | None = None
    lane: str | None = None
    data: dict = field(default_factory=dict)

    def to_json(self) -> dict:
        return {
            "seq": self.seq, "t": round(self.t, 4), "kind": self.kind, "shipment": self.shipment,
            "hub": self.hub, "lane": self.lane, "data": self.data,
        }

    def canonical(self) -> str:
        return json.dumps(
            [self.seq, round(self.t, 6), self.kind, self.shipment, self.hub, self.lane, self.data],
            sort_keys=True, separators=(",", ":"),
        )


class EventStore:
    """In-memory ledger with a per-parcel index, a bounded global tail and a running digest."""

    def __init__(self, keep: bool = True, log_limit: int | None = 200_000):
        self.keep = keep
        self._log: deque[Event] = deque(maxlen=log_limit)
        self._by_shipment: dict[str, list[Event]] = {}
        self._delivered_at: dict[str, float] = {}
        self._hash = hashlib.sha256()
        self.count = 0
        self.last_t = 0.0

    def append(
        self, t: float, kind: str, shipment: str | None = None, hub: str | None = None,
        lane: str | None = None, **data,
    ) -> Event | None:
        if t < self.last_t - 1e-9:
            raise ValueError(f"time went backwards: {t} < {self.last_t} for {kind}")
        self.last_t = max(self.last_t, t)
        self.count += 1
        if not self.keep:
            return None
        ev = Event(self.count, t, kind, shipment, hub, lane, data)
        self._log.append(ev)
        if shipment is not None:
            self._by_shipment.setdefault(shipment, []).append(ev)
            if kind == DELIVERED:
                self._delivered_at[shipment] = t
        self._hash.update(ev.canonical().encode())
        return ev

    def for_shipment(self, shipment: str) -> list[Event]:
        return list(self._by_shipment.get(shipment, ()))

    def known(self, shipment: str) -> bool:
        return shipment in self._by_shipment

    def since(self, seq: int) -> list[Event]:
        """Events with ``seq`` greater than the given one, oldest first."""
        out: list[Event] = []
        for ev in reversed(self._log):
            if ev.seq <= seq:
                break
            out.append(ev)
        out.reverse()
        return out

    def all(self) -> list[Event]:
        return list(self._log)

    def digest(self) -> str:
        return self._hash.hexdigest()

    def forget_delivered_before(self, t: float) -> int:
        """Drop per-parcel history for parcels delivered before ``t``. Returns how many were dropped."""
        old = [s for s, dt in self._delivered_at.items() if dt < t]
        for s in old:
            self._by_shipment.pop(s, None)
            del self._delivered_at[s]
        return len(old)

    # --- persistence -------------------------------------------------------------------------

    def dump_sqlite(self, path: str) -> None:
        con = sqlite3.connect(path)
        try:
            con.execute("DROP TABLE IF EXISTS events")
            con.execute(
                "CREATE TABLE events (seq INTEGER PRIMARY KEY, t REAL NOT NULL, kind TEXT NOT NULL,"
                " shipment TEXT, hub TEXT, lane TEXT, data TEXT NOT NULL)"
            )
            con.execute("CREATE INDEX idx_events_shipment ON events(shipment, seq)")
            con.executemany(
                "INSERT INTO events VALUES (?,?,?,?,?,?,?)",
                [(e.seq, e.t, e.kind, e.shipment, e.hub, e.lane, json.dumps(e.data, sort_keys=True)) for e in self._log],
            )
            con.commit()
        finally:
            con.close()

    @staticmethod
    def load_sqlite(path: str) -> list[Event]:
        con = sqlite3.connect(path)
        try:
            rows = con.execute("SELECT seq,t,kind,shipment,hub,lane,data FROM events ORDER BY seq").fetchall()
        finally:
            con.close()
        return [Event(s, t, k, sh, h, ln, json.loads(d)) for s, t, k, sh, h, ln, d in rows]


# --- projection ---------------------------------------------------------------------------------

QUEUED, WAITING, IN_FLIGHT, DELIVERED_S, STUCK_S = "queued", "waiting", "in_flight", "delivered", "stuck"


@dataclass
class ShipmentView:
    id: str
    origin: str = ""
    dest: str = ""
    service: str = ""
    weight_kg: float = 0.0
    created_t: float = 0.0
    deadline_t: float = 0.0
    status: str = QUEUED
    location: str | None = None  # hub code while at a hub
    lane: str | None = None  # lane id while in flight
    plan: list[str] = field(default_factory=list)  # current planned hub sequence
    reroutes: int = 0
    delivered_t: float | None = None
    last_t: float = 0.0
    events: int = 0

    @property
    def on_time(self) -> bool | None:
        return None if self.delivered_t is None else self.delivered_t <= self.deadline_t + 1e-9


def fold(events: Iterable[Event]) -> ShipmentView:
    """Rebuild a parcel's state from its own events, in order."""
    view: ShipmentView | None = None
    for ev in events:
        if view is None:
            view = ShipmentView(id=ev.shipment or "")
        view.last_t = ev.t
        view.events += 1
        k, d = ev.kind, ev.data
        if k == CREATED:
            view.origin, view.dest, view.service = d["origin"], d["dest"], d["service"]
            view.weight_kg, view.created_t, view.deadline_t = d["weight_kg"], ev.t, d["deadline_t"]
            view.plan = list(d["plan"])
        elif k == ARRIVED_HUB:
            view.status, view.location, view.lane = QUEUED, ev.hub, None
        elif k == SORTED:
            view.status = WAITING
        elif k == DEPARTED:
            view.status, view.location, view.lane = IN_FLIGHT, None, ev.lane
        elif k == REROUTED:
            view.reroutes += 1
            # keep the hubs already passed (indices < at); the new plan starts at the current hub
            view.plan = view.plan[: d["at"]] + list(d["new"])
            if view.status == STUCK_S:
                view.status = WAITING
        elif k == STUCK:
            view.status = STUCK_S
        elif k == RESUMED:
            view.status = WAITING
        elif k == DELIVERED:
            view.status, view.location, view.lane, view.delivered_t = DELIVERED_S, ev.hub, None, ev.t
    if view is None:
        raise ValueError("no events")
    return view
