"""HTTP and WebSocket surface for the simulator.

All endpoints are ``async def`` and the simulator is only touched from the event loop thread, so the
single shared ``Simulator`` needs no locks. CPU-heavy work (model training) runs in a worker thread and
never touches the simulator.

Environment
    LINEHAUL_AUTOSTART=0   do not run the real-time tick loop (tests drive time with /api/sim/step)
    LINEHAUL_MODEL=off     never load or train the delay-risk model
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import time
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import events as ev
from . import predict
from .network import default_network
from .routing import pareto_routes
from .sim import SCENARIOS, SERVICES, Shipment, Simulator

SVC_CODE = {"EXPRESS": "X", "ECONOMY": "E", "FREIGHT": "F"}  # one distinct letter per service on the wire

CLOCK_START_ISO = "2027-01-04T00:00:00Z"  # sim hour 0 is a Monday, so weekdays read naturally
TICK_S = 0.2
MAX_ACTIVE_DISRUPTIONS = 40

# --- request models ---------------------------------------------------------------------------


class RouteReq(BaseModel):
    origin: str = Field(min_length=3, max_length=3)
    dest: str = Field(min_length=3, max_length=3)
    weight_kg: float = Field(5.0, gt=0, le=70)
    deadline_h: float | None = Field(None, gt=0, le=2000, description="hours from now")


class ShipmentReq(BaseModel):
    origin: str = Field(min_length=3, max_length=3)
    dest: str = Field(min_length=3, max_length=3)
    service: Literal["EXPRESS", "ECONOMY", "FREIGHT"] = "EXPRESS"
    weight_kg: float = Field(5.0, gt=0, le=70)


class DisruptionReq(BaseModel):
    kind: Literal["hub_outage", "lane_closed", "lane_delay", "region_weather", "airspace"]
    target: str = Field(min_length=2, max_length=80)
    duration_h: float = Field(24.0, gt=0, le=336)
    severity: float = Field(1.0, ge=0, le=1)
    label: str = Field("", max_length=80)


class ControlReq(BaseModel):
    speed: float | None = Field(None, ge=0, le=24, description="simulated hours per real second")
    paused: bool | None = None


class StepReq(BaseModel):
    hours: float = Field(1.0, gt=0, le=48)


class ResetReq(BaseModel):
    seed: int = Field(1, ge=0, le=10_000)
    demand_per_h: float = Field(60.0, ge=0, le=150)
    chaos_per_day: float = Field(0.0, ge=0, le=6)


# --- runner -----------------------------------------------------------------------------------


class Runner:
    def __init__(self) -> None:
        self.net = default_network()
        self.sim = Simulator(self.net, seed=1, demand_per_h=60.0)
        self.speed = 2.0
        self.paused = False
        self.clients: set[WebSocket] = set()
        self.last_seq = 0
        self.model: predict.RiskModel | None = None
        self.model_status = "off" if os.environ.get("LINEHAUL_MODEL") == "off" else "loading"
        self.task: asyncio.Task | None = None
        self._ticks = 0

    # model ---------------------------------------------------------------------------------

    async def load_model(self) -> None:
        if self.model_status == "off":
            return
        model = await asyncio.to_thread(predict.load)
        if model is None:
            self.model_status = "training"
            model = await asyncio.to_thread(self._train_small)
        self.model, self.model_status = model, ("ready" if model else "unavailable")

    @staticmethod
    def _train_small() -> predict.RiskModel | None:
        try:
            m = predict.train(range(1, 9), holdout=1, hours=120.0, verbose=False)
            predict.save(m)
            return m
        except Exception:  # noqa: BLE001 - the tower works without the model
            return None

    # views ---------------------------------------------------------------------------------

    def state(self) -> dict:
        return {
            "clock_start": CLOCK_START_ISO, "speed": self.speed, "paused": self.paused,
            "model": self.model_status, "seed": self.sim.seed, "demand_per_h": self.sim.demand_per_h,
            "chaos_per_day": self.sim.chaos_per_day, **self.sim.snapshot(),
        }

    def ship_view(self, ship: Shipment) -> dict:
        sim, net = self.sim, self.net
        evs = sim.store.for_shipment(ship.id)
        created = next((e for e in evs if e.kind == ev.CREATED), None)
        flown = [
            {"a": e.hub, "b": e.data["to"], "dep": e.t, "arr": e.data["arr_t"], "mode": e.data["mode"], "lane": e.lane}
            for e in evs if e.kind == ev.DEPARTED
        ]
        risk = None
        if ship.delivered_t is None and self.model is not None:
            try:
                feats = sim.features(ship)
                risk = {"p": round(self.model.predict(feats), 4), "explain": self.model.explain(feats)}
            except Exception:  # noqa: BLE001 - never fail a tracking lookup over the model
                risk = None
        return {
            "id": ship.id, "origin": ship.origin, "dest": ship.dest, "service": ship.service,
            "weight_kg": ship.weight_kg, "status": ship.status, "location": ship.location, "lane": ship.lane,
            "created_t": ship.created_t, "deadline_t": round(ship.deadline_t, 3), "delivered_t": ship.delivered_t,
            "on_time": ship.on_time, "reroutes": ship.reroutes, "plan": ship.plan,
            "plan_original": created.data["plan"] if created else ship.plan,
            "planned_transit_h": round(ship.planned_transit_h, 2),
            "planned_cost": created.data.get("planned_cost") if created else None,
            "planned_co2": created.data.get("planned_co2") if created else None,
            "dep_t": ship.dep_t if ship.status == ev.IN_FLIGHT else None,
            "arr_t": ship.arr_t if ship.status == ev.IN_FLIGHT else None,
            "flown": flown, "risk": risk, "now": round(sim.now, 3),
            "names": {c: net.hubs[c].name for c in set(ship.plan) | {ship.origin, ship.dest}},
            "timeline": [_public_event(e) for e in evs],
        }

    # real-time loop -------------------------------------------------------------------------

    async def run(self) -> None:
        last = time.monotonic()
        while True:
            await asyncio.sleep(TICK_S)
            now = time.monotonic()
            dt, last = now - last, now
            if not self.paused and self.speed > 0:
                self.sim.run_until(self.sim.now + min(dt, 1.0) * self.speed)
            self._ticks += 1
            if self._ticks % 600 == 0:
                self.sim.prune(72.0)
            if self.clients:
                await self.broadcast(self.tick_message())

    def tick_message(self) -> dict:
        sim = self.sim
        evs = sim.store.since(self.last_seq)
        if evs:
            self.last_seq = evs[-1].seq
        flights = []
        ticker: list[dict] = []
        for e in evs:
            if e.kind == ev.DEPARTED:
                s = sim.ships.get(e.shipment)
                if s is not None:
                    flights.append(_flight(e, s))
            else:
                msg = _ticker(e, self.net)
                if msg:
                    ticker.append(msg)
        ticker.sort(key=lambda m: m["prio"])
        return {
            "type": "tick", "t": round(sim.now, 3), "kpis": sim.kpis(), "flights": flights,
            "hubs": [[c, len(h.queue) + (1 if h.busy else 0), round(sim.hub_util(c), 3), round(h.mult, 2)] for c, h in sim.hubs.items()],
            "disruptions": [d.to_json() for d in sim.disruptions.values() if d.active],
            "closed_lanes": sorted(sim._fx.closed_lanes), "delayed_lanes": sorted(sim._fx.lane_delay),
            "ticker": ticker[:8], "speed": self.speed, "paused": self.paused, "model": self.model_status,
        }

    def full_message(self) -> dict:
        snap = self.sim.snapshot()
        self.last_seq = self.sim.store.count
        return {"type": "full", "clock_start": CLOCK_START_ISO, "speed": self.speed, "paused": self.paused,
                "model": self.model_status, **snap}

    async def broadcast(self, msg: dict) -> None:
        dead = []
        for ws in list(self.clients):
            try:
                await ws.send_json(msg)
            except Exception:  # noqa: BLE001 - a dropped socket must not stop the loop
                dead.append(ws)
        for ws in dead:
            self.clients.discard(ws)


def _public_event(e: ev.Event) -> dict:
    d = e.to_json()
    d.pop("seq", None)
    return d


def _flight(e: ev.Event, s: Shipment) -> dict:
    return {
        "id": s.id, "lane": e.lane, "a": e.hub, "b": e.data["to"], "mode": e.data["mode"],
        "dep": round(e.t, 3), "arr": e.data["arr_t"], "svc": SVC_CODE[s.service], "rr": s.reroutes > 0,
    }


def _ticker(e: ev.Event, net) -> dict | None:
    name = lambda c: net.hubs[c].name if c in net.hubs else c  # noqa: E731
    k, d = e.kind, e.data
    if k == ev.DISRUPTION_START:
        return {"t": e.t, "kind": k, "prio": 0, "text": f"{d['label']}", "id": e.shipment}
    if k == ev.DISRUPTION_END:
        return {"t": e.t, "kind": k, "prio": 0, "text": f"Cleared: {d['label']}", "id": e.shipment}
    if k == ev.REROUTED:
        return {"t": e.t, "kind": k, "prio": 1, "id": e.shipment,
                "text": f"{e.shipment} re-routed at {name(e.hub)}, now via {' > '.join(d['new'][1:-1]) or 'direct'}"}
    if k == ev.STUCK:
        return {"t": e.t, "kind": k, "prio": 1, "id": e.shipment, "text": f"{e.shipment} held at {name(e.hub)}, no route open"}
    if k == ev.DELIVERED:
        return {"t": e.t, "kind": k, "prio": 1 if d.get("late") else 3, "id": e.shipment,
                "text": f"{e.shipment} delivered at {name(e.hub)}" + (", late" if d.get("late") else "")}
    if k == ev.SORTED and e.seq % 41 == 0:
        return {"t": e.t, "kind": k, "prio": 4, "id": e.shipment, "text": f"{e.shipment} sorted at {name(e.hub)}"}
    return None


# --- app --------------------------------------------------------------------------------------


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI):
    runner = Runner()
    app.state.runner = runner
    model_task = asyncio.create_task(runner.load_model())
    if os.environ.get("LINEHAUL_AUTOSTART", "1") != "0":
        runner.task = asyncio.create_task(runner.run())
    try:
        yield
    finally:
        for t in (runner.task, model_task):
            if t:
                t.cancel()
        for t in (runner.task, model_task):
            if t:
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await t


app = FastAPI(title="Linehaul", version="0.1.0", lifespan=lifespan)


def R(request: Request) -> Runner:
    return request.app.state.runner


def _hub(code: str, net) -> str:
    code = code.upper()
    if code not in net.hubs:
        raise HTTPException(422, f"Unknown hub '{code}'. Use a three-letter code such as IDR, LEJ or CVG.")
    return code


@app.get("/api/health")
async def health(request: Request):
    r = R(request)
    return {"ok": True, "t": r.sim.now, "model": r.model_status}


@app.get("/api/network")
async def network(request: Request):
    return {**R(request).net.to_json(), "services": list(SERVICES), "scenarios": [
        {"id": k, "title": v["title"], "duration_h": max(p[3] for p in v["parts"])} for k, v in SCENARIOS.items()
    ]}


@app.get("/api/state")
async def state(request: Request):
    return R(request).state()


@app.post("/api/sim/control")
async def control(body: ControlReq, request: Request):
    r = R(request)
    if body.speed is not None:
        r.speed = body.speed
    if body.paused is not None:
        r.paused = body.paused
    return {"speed": r.speed, "paused": r.paused}


@app.post("/api/sim/step")
async def step(body: StepReq, request: Request):
    r = R(request)
    r.sim.run_until(r.sim.now + body.hours)
    return {"t": r.sim.now, "kpis": r.sim.kpis()}


@app.post("/api/sim/reset")
async def reset(body: ResetReq, request: Request):
    r = R(request)
    r.sim = Simulator(r.net, seed=body.seed, demand_per_h=body.demand_per_h, chaos_per_day=body.chaos_per_day)
    r.last_seq = 0
    await r.broadcast(r.full_message())
    return r.state()


@app.post("/api/route")
async def route(body: RouteReq, request: Request):
    r = R(request)
    o, d = _hub(body.origin, r.net), _hub(body.dest, r.net)
    if o == d:
        raise HTTPException(422, "Origin and destination must be different hubs.")
    t0 = r.sim.now
    deadline = None if body.deadline_h is None else t0 + body.deadline_h
    opts = pareto_routes(r.net, o, d, t0, cond=r.sim.conditions(), weight_kg=body.weight_kg, deadline_t=deadline)
    return {
        "t0": t0, "origin": o, "dest": d, "weight_kg": body.weight_kg,
        "deadline_t": deadline, "options": [x.to_json() for x in opts],
    }


@app.get("/api/scenarios")
async def scenarios():
    return [{"id": k, "title": v["title"], "parts": [{"kind": p[0], "target": p[1], "label": p[4], "duration_h": p[3]} for p in v["parts"]]} for k, v in SCENARIOS.items()]


@app.post("/api/scenarios/{name}")
async def run_scenario(name: str, request: Request):
    r = R(request)
    if name not in SCENARIOS:
        raise HTTPException(404, f"No scenario called '{name}'.")
    if sum(1 for x in r.sim.disruptions.values() if x.active) >= MAX_ACTIVE_DISRUPTIONS:
        raise HTTPException(409, "Too many active disruptions. Clear some first.")
    return [d.to_json() for d in r.sim.apply_scenario(name)]


@app.get("/api/disruptions")
async def list_disruptions(request: Request):
    return [d.to_json() for d in R(request).sim.disruptions.values() if d.active]


@app.post("/api/disruptions")
async def add_disruption(body: DisruptionReq, request: Request):
    r = R(request)
    if sum(1 for x in r.sim.disruptions.values() if x.active) >= MAX_ACTIVE_DISRUPTIONS:
        raise HTTPException(409, "Too many active disruptions. Clear some first.")
    try:
        d = r.sim.add_disruption(body.kind, body.target.upper() if body.kind != "region_weather" else body.target.upper(), body.duration_h, body.severity, body.label)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return d.to_json()


@app.delete("/api/disruptions/{did}")
async def clear_disruption(did: int, request: Request):
    if not R(request).sim.end_disruption(did):
        raise HTTPException(404, "No active disruption with that id.")
    return {"cleared": did}


@app.post("/api/shipments")
async def create_shipment(body: ShipmentReq, request: Request):
    r = R(request)
    o, d = _hub(body.origin, r.net), _hub(body.dest, r.net)
    try:
        s = r.sim.create_shipment(o, d, body.service, body.weight_kg)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return r.ship_view(s)


@app.get("/api/shipments")
async def list_shipments(request: Request, filter: Literal["recent", "active", "rerouted", "stuck", "late_risk"] = "recent", limit: int = 12):
    r = R(request)
    limit = max(1, min(limit, 50))
    out: list[Shipment] = []
    for s in reversed(r.sim.ships.values()):
        if filter == "active" and s.delivered_t is not None:
            continue
        if filter == "rerouted" and s.reroutes == 0:
            continue
        if filter == "stuck" and s.status != ev.STUCK_S:
            continue
        if filter == "late_risk" and (s.delivered_t is not None or r.sim.now < s.deadline_t - 0.0 and False):
            continue
        out.append(s)
        if len(out) >= limit:
            break
    return [
        {"id": s.id, "origin": s.origin, "dest": s.dest, "service": s.service, "status": s.status,
         "reroutes": s.reroutes, "created_t": s.created_t, "deadline_t": round(s.deadline_t, 2)}
        for s in out
    ]


@app.get("/api/shipments/{sid}")
async def get_shipment(sid: str, request: Request):
    r = R(request)
    s = r.sim.ships.get(sid.upper())
    if s is None:
        raise HTTPException(404, f"No parcel with waybill {sid}. It may be older than the 72 hours the tower keeps.")
    return r.ship_view(s)


@app.get("/api/model")
async def model_info(request: Request):
    r = R(request)
    if r.model is None:
        return {"status": r.model_status}
    m = r.model.metrics
    return {"status": r.model_status, **{k: v for k, v in m.items() if k != "features"}}


@app.websocket("/ws/live")
async def live(ws: WebSocket):
    await ws.accept()
    r: Runner = ws.app.state.runner
    await ws.send_json(r.full_message())
    r.clients.add(ws)
    try:
        while True:
            await ws.receive_text()  # clients send nothing; this just notices a disconnect
    except WebSocketDisconnect:
        pass
    finally:
        r.clients.discard(ws)


_DIST = Path(__file__).resolve().parents[2] / "web" / "dist"
if _DIST.is_dir():
    app.mount("/", StaticFiles(directory=_DIST, html=True), name="web")
