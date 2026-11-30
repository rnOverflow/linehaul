from hypothesis import given, strategies as st

from linehaul.network import default_network, great_circle_km


def test_network_is_connected_and_sized():
    net = default_network()
    assert len(net.hubs) == 37
    assert net.is_connected()


def test_every_lane_has_a_reverse_with_same_distance():
    net = default_network()
    for ln in net.lanes.values():
        rev = net.reverse(ln)
        assert rev.km == ln.km and rev.mode == ln.mode


def test_network_is_deterministic():
    from linehaul import network
    a = network.default_network()
    network.default_network.cache_clear()
    b = network.default_network()
    assert [(l.id, l.offset_h, l.headway_h) for l in a.lanes.values()] == [
        (l.id, l.offset_h, l.headway_h) for l in b.lanes.values()
    ]


def test_modes_follow_geography():
    net = default_network()
    # Mumbai-Indore is a same-country road hop; Sydney-Singapore must fly
    assert net.lane("BOM", "IDR").mode == "road"
    assert net.lane("SIN", "SYD") is None or net.lane("SIN", "SYD").mode == "air"
    for ln in net.lanes.values():
        if ln.mode == "road":
            assert net.hubs[ln.a].region == net.hubs[ln.b].region and ln.km <= 2300


def test_great_circle_known_distance():
    # Frankfurt-ish to New York-ish sanity: Leipzig to Cincinnati is about 7,000 km
    d = great_circle_km(51.42, 12.24, 39.05, -84.66)
    assert 6800 < d < 7300


@given(st.floats(0, 500, allow_nan=False), st.sampled_from(["LEJ>CVG", "BOM>IDR", "SIN>HKG"]))
def test_next_departure_is_on_schedule_and_not_earlier(t, lane_id):
    ln = default_network().lanes[lane_id]
    d = ln.next_departure(t)
    assert d >= t - 1e-9
    assert d - t < ln.headway_h + 1e-9 or d == ln.offset_h
    k = (d - ln.offset_h) / ln.headway_h
    assert abs(k - round(k)) < 1e-9 and round(k) >= 0


def test_sea_lanes_trade_speed_for_cost_and_carbon():
    net = default_network()
    sea = [l for l in net.lanes.values() if l.mode == "sea"]
    assert len(sea) // 2 >= 15
    for ln in sea:
        assert net.hubs[ln.a].port and net.hubs[ln.b].port
        per_km_air_cost = 0.55 / ln.km + 0.00085
        assert ln.cost_per_kg / ln.km < per_km_air_cost
        assert ln.co2_per_kg / ln.km < 0.00060
        assert ln.hours > ln.km / 820 + 1.5  # slower than flying the same distance
