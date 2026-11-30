"""Delay-risk model: will this parcel miss its deadline?

Training data comes from the simulator itself. Each parcel is sampled when it is created and again at
every hub it reaches, with only what was knowable at that moment (queues, disruptions, time left, the
remaining plan). The label is whether it finally arrived after its deadline.

Evaluation holds out whole simulation seeds, so no parcel and no world state leaks from train to test.
"""

from __future__ import annotations

import json
import pickle
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import brier_score_loss, roc_auc_score

from .sim import FEATURES, Simulator

ARTIFACTS = Path(__file__).resolve().parent.parent / "artifacts"
MODEL_PATH = ARTIFACTS / "risk_model.pkl"
METRICS_PATH = ARTIFACTS / "risk_metrics.json"

DRAIN_H = 1400.0

IDX = {n: i for i, n in enumerate(FEATURES)}


def generate_dataset(seeds, hours: float = 144.0, demand: float = 60.0, chaos_per_day: float = 2.5):
    xs, ys, groups = [], [], []
    for seed in seeds:
        sim = Simulator(seed=seed, demand_per_h=demand, chaos_per_day=chaos_per_day, keep_events=False, collect=True)
        sim.run_until(hours)
        sim.stop_generating()
        sim.run_until(hours + DRAIN_H)  # let every parcel finish, so slow ones are not silently dropped
        for feats, late, _sid, grp in sim.rows:
            xs.append(feats)
            ys.append(late)
            groups.append(grp)
    return np.asarray(xs, dtype=np.float64), np.asarray(ys, dtype=np.int8), np.asarray(groups)


def _calibration(y, p, bins: int = 10) -> list[dict]:
    edges = np.quantile(p, np.linspace(0, 1, bins + 1))
    out = []
    for lo, hi in zip(edges[:-1], edges[1:]):
        m = (p >= lo) & (p <= hi) if hi == edges[-1] else (p >= lo) & (p < hi)
        if m.sum() >= 20:
            out.append({"predicted": round(float(p[m].mean()), 4), "actual": round(float(y[m].mean()), 4), "n": int(m.sum())})
    return out


@dataclass
class RiskModel:
    clf: HistGradientBoostingClassifier
    medians: np.ndarray
    metrics: dict

    def predict(self, feats: list[float]) -> float:
        return float(self.clf.predict_proba(np.asarray([feats]))[0, 1])

    def explain(self, feats: list[float], top: int = 4) -> list[dict]:
        """Occlusion: swap each feature for its typical value and see how far the risk moves."""
        base = self.predict(feats)
        x = np.tile(np.asarray(feats, dtype=np.float64), (len(FEATURES), 1))
        for i in range(len(FEATURES)):
            x[i, i] = self.medians[i]
        alt = self.clf.predict_proba(x)[:, 1]
        deltas = base - alt
        order = np.argsort(-np.abs(deltas))[:top]
        return [
            {"feature": FEATURES[i], "value": round(float(feats[i]), 3), "effect": round(float(deltas[i]), 4),
             "text": describe(FEATURES[i], feats[i])}
            for i in order if abs(deltas[i]) > 0.004
        ]


def describe(name: str, v: float) -> str:
    t = {
        "slack_ratio": f"{v:.2f}× the planned travel time is left before the deadline",
        "time_left_h": f"{v:.0f} h left until the deadline",
        "max_util": f"busiest hub ahead is {v:.0%} loaded",
        "backlog_sum_h": f"{v:.1f} h of queues on the remaining route",
        "disrupted_touch": f"{v:.0f} disrupted hub{'s' if v > 1.5 else ''} or lane{'s' if v > 1.5 else ''} on the route",
        "remaining_hops": "its next hub is the destination" if v < 0.5 else f"{v:.0f} hub{'s' if v > 1.5 else ''} still to pass",
        "remaining_planned_h": f"{v:.0f} h of travel still planned",
        "sea_share": f"{v:.0%} of the remaining distance goes by sea",
        "air_share": f"{v:.0%} of the remaining distance goes by air",
        "elapsed_frac": f"{v:.0%} of the allowed time is already used",
        "reroutes": f"re-routed {v:.0f} time(s)",
        "total_km": f"{v:,.0f} km still to go",
        "weight_kg": f"{v:.1f} kg",
        "is_express": "express service", "is_economy": "economy service", "is_freight": "sea freight service",
        "hod_sin": "time of day", "hod_cos": "time of day",
    }
    return t.get(name, name)


def train(seeds=range(1, 15), holdout=2, hours=144.0, demand=60.0, chaos_per_day=2.5, verbose=True) -> RiskModel:
    seeds = list(seeds)
    t0 = time.time()
    X, y, g = generate_dataset(seeds, hours, demand, chaos_per_day)
    test_seeds = set(seeds[-holdout:])
    te = np.isin(g, list(test_seeds))
    Xtr, ytr, Xte, yte = X[~te], y[~te], X[te], y[te]
    clf = HistGradientBoostingClassifier(
        max_depth=5, learning_rate=0.08, max_iter=250, l2_regularization=1.0, early_stopping=True,
        validation_fraction=0.1, n_iter_no_change=15, random_state=0,
    )
    clf.fit(Xtr, ytr)
    p = clf.predict_proba(Xte)[:, 1]
    # honest baseline: the one number a human would eyeball, slack against the deadline
    slack = Xte[:, IDX["slack_ratio"]]
    base_auc = roc_auc_score(yte, -slack)
    metrics = {
        "rows_train": int(len(ytr)), "rows_test": int(len(yte)), "seeds_train": len(seeds) - holdout,
        "seeds_test": holdout, "late_rate_train": round(float(ytr.mean()), 4), "late_rate_test": round(float(yte.mean()), 4),
        "auc": round(float(roc_auc_score(yte, p)), 4), "auc_slack_only": round(float(base_auc), 4),
        "brier": round(float(brier_score_loss(yte, p)), 4),
        "brier_constant": round(float(brier_score_loss(yte, np.full_like(p, ytr.mean()))), 4),
        "calibration": _calibration(yte, p), "trained_seconds": round(time.time() - t0, 1),
        "features": list(FEATURES),
    }
    model = RiskModel(clf, np.median(Xtr, axis=0), metrics)
    if verbose:
        print(json.dumps({k: v for k, v in metrics.items() if k not in ("calibration", "features")}, indent=2))
    return model


def save(model: RiskModel) -> None:
    ARTIFACTS.mkdir(exist_ok=True)
    with open(MODEL_PATH, "wb") as f:
        pickle.dump(model, f)
    METRICS_PATH.write_text(json.dumps(model.metrics, indent=2))


def load() -> RiskModel | None:
    if MODEL_PATH.exists():
        with open(MODEL_PATH, "rb") as f:
            return pickle.load(f)  # trusted: written by save() from this project's own training run
    return None


def main() -> None:
    import argparse

    ap = argparse.ArgumentParser(description="Train the delay-risk model on simulated history.")
    ap.add_argument("--seeds", type=int, default=16)
    ap.add_argument("--hours", type=float, default=144.0)
    args = ap.parse_args()
    save(train(range(1, args.seeds + 1), hours=args.hours))
    print("saved", MODEL_PATH)


if __name__ == "__main__":
    # Re-enter through the package so pickled classes get the importable name linehaul.predict.RiskModel,
    # not __main__.RiskModel (which nothing else could load).
    from linehaul.predict import main as _main

    _main()
