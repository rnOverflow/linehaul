import pytest
from fastapi.testclient import TestClient

from linehaul.api import app


@pytest.fixture()
def client():
    with TestClient(app) as c:
        yield c


def test_health_and_network(client):
    assert client.get("/api/health").json()["ok"] is True
    net = client.get("/api/network").json()
    assert len(net["hubs"]) == 37 and len(net["lanes"]) > 100
    assert {s["id"] for s in net["scenarios"]} >= {"typhoon_hkg", "leipzig_strike"}
    assert all(h["code"] == h["code"].upper() and len(h["code"]) == 3 for h in net["hubs"])


def test_route_returns_labelled_pareto_options(client):
    r = client.post("/api/route", json={"origin": "idr", "dest": "CVG", "weight_kg": 10})
    assert r.status_code == 200
    body = r.json()
    labels = {l for o in body["options"] for l in o["labels"]}
    assert {"fastest", "cheapest", "greenest"} <= labels
    fastest = next(o for o in body["options"] if "fastest" in o["labels"])
    greenest = next(o for o in body["options"] if "greenest" in o["labels"])
    assert fastest["transit_h"] < greenest["transit_h"] and greenest["co2"] < fastest["co2"]
    assert fastest["legs"][0]["a"] == "IDR" and fastest["legs"][-1]["b"] == "CVG"


def test_route_validation_errors_are_readable(client):
    assert client.post("/api/route", json={"origin": "XXX", "dest": "CVG"}).status_code == 422
    r = client.post("/api/route", json={"origin": "IDR", "dest": "IDR"})
    assert r.status_code == 422 and "different" in r.json()["detail"]
    assert client.post("/api/route", json={"origin": "IDR", "dest": "CVG", "weight_kg": -1}).status_code == 422
    assert client.post("/api/route", json={"origin": "IDR", "dest": "CVG", "weight_kg": 9999}).status_code == 422


def test_route_respects_a_live_disruption(client):
    base = client.post("/api/route", json={"origin": "IDR", "dest": "CVG"}).json()
    client.post("/api/scenarios/gulf_airspace")
    hit = client.post("/api/route", json={"origin": "IDR", "dest": "CVG"}).json()
    fast = lambda b: min(o["transit_h"] for o in b["options"])  # noqa: E731
    assert fast(hit) > fast(base)
    assert all("DXB" not in o["nodes"] for o in hit["options"])


def test_create_and_track_a_parcel_end_to_end(client):
    created = client.post("/api/shipments", json={"origin": "IDR", "dest": "SIN", "service": "EXPRESS", "weight_kg": 4}).json()
    sid = created["id"]
    assert sid.startswith("LH") and created["status"] in ("queued", "waiting")
    client.post("/api/sim/step", json={"hours": 48})
    done = client.get(f"/api/shipments/{sid.lower()}").json()
    assert done["status"] == "delivered" and done["delivered_t"] is not None
    kinds = [e["kind"] for e in done["timeline"]]
    assert kinds[0] == "CREATED" and kinds[-1] == "DELIVERED" and "DEPARTED" in kinds
    assert [leg["a"] for leg in done["flown"]][0] == "IDR" and done["flown"][-1]["b"] == "SIN"
    assert done["names"]["IDR"] == "Indore"


def test_unknown_parcel_is_404_with_guidance(client):
    r = client.get("/api/shipments/LH000000000")
    assert r.status_code == 404 and "72 hours" in r.json()["detail"]


def test_disruption_lifecycle_and_limits(client):
    d = client.post("/api/disruptions", json={"kind": "hub_outage", "target": "lej", "duration_h": 10, "severity": 1}).json()
    assert d["active"] and d["hubs"] == ["LEJ"]
    assert [x["id"] for x in client.get("/api/disruptions").json()] == [d["id"]]
    assert client.delete(f"/api/disruptions/{d['id']}").json() == {"cleared": d["id"]}
    assert client.delete(f"/api/disruptions/{d['id']}").status_code == 404
    assert client.post("/api/disruptions", json={"kind": "hub_outage", "target": "ZZZ"}).status_code == 422
    assert client.post("/api/disruptions", json={"kind": "bogus", "target": "LEJ"}).status_code == 422
    assert client.post("/api/disruptions", json={"kind": "hub_outage", "target": "LEJ", "duration_h": 99999}).status_code == 422
    assert client.post("/api/scenarios/nope").status_code == 404


def test_scenario_causes_reroutes_visible_through_the_api(client):
    client.post("/api/sim/step", json={"hours": 30})
    client.post("/api/scenarios/typhoon_hkg")
    client.post("/api/sim/step", json={"hours": 40})
    st = client.get("/api/state").json()
    assert st["kpis"]["reroutes"] > 0
    rr = client.get("/api/shipments", params={"filter": "rerouted", "limit": 5}).json()
    assert rr and all(x["reroutes"] > 0 for x in rr)
    one = client.get(f"/api/shipments/{rr[0]['id']}").json()
    assert any(e["kind"] == "REROUTED" for e in one["timeline"])
    assert one["plan"] != one["plan_original"] or one["reroutes"] > 0


def test_control_and_reset(client):
    assert client.post("/api/sim/control", json={"speed": 5, "paused": True}).json() == {"speed": 5.0, "paused": True}
    assert client.post("/api/sim/control", json={"speed": 999}).status_code == 422
    client.post("/api/sim/step", json={"hours": 5})
    st = client.post("/api/sim/reset", json={"seed": 3, "demand_per_h": 10}).json()
    assert st["t"] == 0 and st["seed"] == 3 and st["kpis"]["created"] == 0


def test_websocket_sends_full_state_then_ticks(client):
    runner = client.app.state.runner
    with client.websocket_connect("/ws/live") as ws:
        first = ws.receive_json()
        assert first["type"] == "full" and len(first["hubs"]) == 37 and first["clock_start"].startswith("2027")
        runner.sim.run_until(runner.sim.now + 6)
        msg = runner.tick_message()
        assert msg["type"] == "tick" and msg["flights"] and msg["hubs"][0][0] in runner.net.hubs
        f = msg["flights"][0]
        assert f["arr"] > f["dep"] and {"id", "lane", "a", "b", "mode", "svc"} <= set(f)
