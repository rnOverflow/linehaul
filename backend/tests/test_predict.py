import numpy as np
import pytest

from linehaul.predict import FEATURES, IDX, describe, generate_dataset, train
from linehaul.sim import Simulator


@pytest.fixture(scope="module")
def model():
    return train(range(1, 6), holdout=1, hours=72, verbose=False)


def test_dataset_has_all_features_no_nans_and_both_classes():
    X, y, g = generate_dataset([1, 2], hours=48)
    assert X.shape[1] == len(FEATURES)
    assert np.isfinite(X).all()
    assert set(np.unique(y)) == {0, 1}
    assert set(np.unique(g)) == {1, 2}


def test_model_generalises_to_unseen_seeds_and_beats_a_constant(model):
    m = model.metrics
    assert m["auc"] > 0.75
    assert m["brier"] < m["brier_constant"]
    assert m["seeds_test"] == 1 and m["seeds_train"] == 4  # holdout is by seed, never by row


def test_probability_is_in_range_and_less_slack_means_more_risk(model):
    sim = Simulator(seed=5, demand_per_h=30, chaos_per_day=0)
    sim.run_until(10)
    sim.apply_scenario("typhoon_hkg")
    s = sim.create_shipment("LEJ", "SYD", "EXPRESS", 4.0)
    f = sim.features(s)
    assert len(f) == len(FEATURES)
    p_base = model.predict(f)
    assert 0.0 <= p_base <= 1.0
    tight = list(f)
    tight[IDX["slack_ratio"]] = 0.6
    tight[IDX["time_left_h"]] = f[IDX["remaining_planned_h"]] * 0.6
    loose = list(f)
    loose[IDX["slack_ratio"]] = 3.0
    loose[IDX["time_left_h"]] = f[IDX["remaining_planned_h"]] * 3.0
    assert model.predict(tight) > model.predict(loose)


def test_explanations_are_ranked_and_human_readable(model):
    sim = Simulator(seed=6, demand_per_h=30, chaos_per_day=0)
    sim.run_until(10)
    s = sim.create_shipment("IDR", "CVG", "EXPRESS", 4.0)
    f = sim.features(s)
    f[IDX["slack_ratio"]] = 0.7
    exp = model.explain(f, top=3)
    assert 1 <= len(exp) <= 3
    assert [abs(e["effect"]) for e in exp] == sorted((abs(e["effect"]) for e in exp), reverse=True)
    assert all(isinstance(e["text"], str) and e["text"] for e in exp)


def test_every_feature_has_a_description():
    for name in FEATURES:
        assert describe(name, 1.0) != name
