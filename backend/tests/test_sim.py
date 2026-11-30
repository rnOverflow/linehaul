from collections import Counter

import pytest

from linehaul import events as ev
from linehaul.events import EventStore, fold
from linehaul.network import default_network
from linehaul.sim import SCENARIOS, Simulator


def run(seed=1, hours=72, demand=40.0, scenario=None, at=24.0, **kw):
    sim = Simulator(seed=seed, demand_per_h=demand, **kw)
    if scenario:
        sim.run_until(at)
        sim.apply_scenario(scenario)
    sim.run_until(hours)
    return sim


def test_same_seed_gives_identical_event_log():
    a, b = run(seed=7, scenario="typhoon_hkg"), run(seed=7, scenario="typhoon_hkg")
    assert a.store.count == b.store.count > 1000
    assert a.store.digest() == b.store.digest()


def test_different_seed_differs():
    assert run(seed=1).store.digest() != run(seed=2).store.digest()


def test_time_never_goes_backwards():
    sim = run(seed=3, scenario="leipzig_strike")
    times = [e.t for e in sim.store.all()]
    assert times == sorted(times)
    with pytest.raises(ValueError):
        sim.store.append(0.0, ev.SORTED)


def test_parcel_conservation():
    sim = run(seed=4, scenario="gulf_airspace")
    k = sim.kpis()
    in_queues = sum(len(h.queue) + (1 if h.busy else 0) for h in sim.hubs.values())
    waiting = sum(1 for s in sim.ships.values() if s.status in (ev.WAITING, ev.STUCK_S))
    assert k["created"] == k["delivered"] + k["in_transit"] + k["in_hubs"]
    # every parcel not delivered or flying is either in a sorter queue or sorted and waiting to depart
    assert k["in_hubs"] == in_queues + waiting
    assert len(sim.ships) == k["created"]


def test_live_state_equals_event_fold_for_every_parcel():
    sim = run(seed=5, hours=96, scenario="typhoon_hkg", chaos_per_day=2.0)
    assert sim.stats["reroutes"] > 0, "scenario should force at least one re-route"
    for sid, ship in sim.ships.items():
        v = fold(sim.store.for_shipment(sid))
        assert v.status == ship.status, sid
        assert v.plan == ship.plan, sid
        assert v.reroutes == ship.reroutes, sid
        assert v.delivered_t == ship.delivered_t, sid
        assert v.location == ship.location, sid
        assert v.lane == ship.lane, sid


def test_delivered_parcels_flew_a_connected_route():
    sim = run(seed=6, scenario="monsoon_india")
    checked = 0
    for sid, ship in sim.ships.items():
        if ship.delivered_t is None:
            continue
        evs = sim.store.for_shipment(sid)
        deps = [e for e in evs if e.kind == ev.DEPARTED]
        pos = ship.origin
        for d in deps:
            assert d.hub == pos, f"{sid} departed from {d.hub} but was at {pos}"
            pos = d.data["to"]
        assert pos == ship.dest
        assert all(a.t <= b.t for a, b in zip(evs, evs[1:]))
        checked += 1
    assert checked > 500


def test_lane_capacity_is_never_exceeded():
    sim = run(seed=8, demand=90.0, hours=96)
    load = Counter((e.lane, e.t) for e in sim.store.all() if e.kind == ev.DEPARTED)
    assert load
    assert all(n <= sim.net.lanes[lane].capacity for (lane, _), n in load.items())
    assert sim.stats["held"] > 0, "demand is high enough that some departures must fill"


def test_departures_happen_on_the_lane_schedule():
    sim = run(seed=9, hours=48)
    for e in sim.store.all():
        if e.kind == ev.DEPARTED:
            ln = sim.net.lanes[e.lane]
            k = (e.t - ln.offset_h) / ln.headway_h
            assert abs(k - round(k)) < 1e-6


def test_hub_closure_stops_sorting_and_reopening_resumes_it():
    sim = Simulator(seed=11, demand_per_h=50.0)
    sim.run_until(30.0)
    d = sim.add_disruption("hub_outage", "LEJ", duration_h=24.0, severity=1.0, label="strike")
    sim.run_until(40.0)
    sorted_during = [e for e in sim.store.all() if e.kind == ev.SORTED and e.hub == "LEJ" and 30.0 < e.t < 52.0]
    # at most the one parcel that was already on the sorter when the strike began
    assert len(sorted_during) <= 1
    assert sim.hubs["LEJ"].mult == 0.0 and "LEJ" in sim.conditions().closed_hubs
    sim.run_until(54.0 + 1)
    assert not d.active and sim.hubs["LEJ"].mult == 1.0
    assert [e for e in sim.store.all() if e.kind == ev.SORTED and e.hub == "LEJ" and e.t > 54.0]


def test_nobody_is_routed_through_a_closed_hub():
    sim = Simulator(seed=12, demand_per_h=50.0)
    sim.run_until(20.0)
    sim.add_disruption("hub_outage", "DXB", duration_h=30.0, severity=1.0)
    start = sim.now
    sim.run_until(50.0)
    for e in sim.store.all():
        if e.kind == ev.DEPARTED and start < e.t < 50.0:
            assert e.data["to"] != "DXB"


def test_reroute_events_explain_themselves():
    sim = run(seed=5, hours=72, scenario="gulf_airspace")
    rr = [e for e in sim.store.all() if e.kind == ev.REROUTED]
    assert rr
    for e in rr:
        assert e.data["reason"] in ("blocked", "faster")
        assert e.data["old"][0] == e.data["new"][0] == e.hub
        assert e.data["old"][-1] == e.data["new"][-1]


def test_disruption_expires_by_itself_and_epoch_advances():
    sim = Simulator(seed=2, demand_per_h=0)
    e0 = sim.epoch
    d = sim.add_disruption("lane_delay", "LEJ>EMA", duration_h=10.0, severity=0.5)
    assert sim.epoch > e0 and d.active and sim._fx.lane_delay
    sim.run_until(11.0)
    assert not d.active and not sim._fx.lane_delay


def test_bad_inputs_are_rejected():
    sim = Simulator(seed=1, demand_per_h=0)
    for args in [("hub_outage", "XXX"), ("lane_closed", "NOPE>NOPE"), ("region_weather", "MARS"), ("airspace", "XXX"), ("???", "LEJ")]:
        with pytest.raises(ValueError):
            sim.add_disruption(*args)
    with pytest.raises(ValueError):
        sim.create_shipment("LEJ", "LEJ")
    with pytest.raises(ValueError):
        sim.create_shipment("LEJ", "XXX")
    with pytest.raises(ValueError):
        sim.create_shipment("LEJ", "CVG", service="TELEPORT")


def test_all_scenarios_run():
    for name in SCENARIOS:
        sim = run(seed=13, hours=60, scenario=name, demand=30.0)
        assert sim.kpis()["delivered"] > 100, name


def test_sqlite_roundtrip(tmp_path):
    sim = run(seed=14, hours=36, demand=20.0)
    p = str(tmp_path / "run.db")
    sim.store.dump_sqlite(p)
    loaded = EventStore.load_sqlite(p)
    assert [e.canonical() for e in loaded] == [e.canonical() for e in sim.store.all()]
    sid = next(s.id for s in sim.ships.values() if s.delivered_t is not None)
    replayed = fold(e for e in loaded if e.shipment == sid)
    assert replayed.plan == sim.ships[sid].plan and replayed.delivered_t == sim.ships[sid].delivered_t


def test_create_shipment_returns_planned_parcel_with_deadline():
    sim = Simulator(seed=1, demand_per_h=0)
    s = sim.create_shipment("IDR", "CVG", "EXPRESS", 10.0)
    assert s.plan[0] == "IDR" and s.plan[-1] == "CVG" and s.deadline_t > s.created_t
    sim.run_until(300.0)
    assert s.delivered_t is not None and s.delivered_t > s.created_t


def test_sim_throughput_is_sane_and_fast():
    import time
    t = time.time()
    sim = run(seed=21, hours=24 * 3, demand=60.0)
    assert time.time() - t < 10.0
    assert sim.kpis()["delivered"] > 1500
    assert max(sim.hub_util(c) for c in sim.hubs) < 1.0001


def test_parcel_for_a_closed_destination_waits_then_delivers():
    sim = Simulator(seed=3, demand_per_h=0)
    sim.add_disruption("hub_outage", "CVG", duration_h=20.0, severity=1.0)
    s = sim.create_shipment("LEJ", "CVG", "EXPRESS", 3.0)
    sim.run_until(15.0)
    assert s.delivered_t is None and not any(e.kind == ev.DEPARTED for e in sim.store.for_shipment(s.id))
    assert any(e.kind == ev.STUCK for e in sim.store.for_shipment(s.id))
    sim.run_until(200.0)
    assert s.delivered_t is not None and s.delivered_t > 20.0
    kinds = [e.kind for e in sim.store.for_shipment(s.id)]
    assert ev.RESUMED in kinds or ev.REROUTED in kinds
