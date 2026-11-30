"""A deterministic chronological benchmark for synthetic telemetry."""
import argparse
import json
import platform
import time
from pathlib import Path

import numpy as np
import sklearn
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import average_precision_score, confusion_matrix, f1_score, precision_score, recall_score
from threadpoolctl import threadpool_limits

FEATURES = ("latency_ms", "retry_rate", "cpu_fraction", "queue_depth", "missing_heartbeat_rate")
PROFILES = {"quick": 12_000, "workstation": 250_000}
THRESHOLDS = np.linspace(0.02, 0.98, 97)


def simulate(n, seed):
    """Create ordered, fully synthetic events; timestamps are never inputs."""
    if n < 1000:
        raise ValueError("At least 1,000 events are required.")
    rng = np.random.default_rng(seed)
    order = np.arange(n)
    elapsed = order / n
    congestion, service_health, noise = rng.normal(size=(3, n))
    drift = (elapsed >= 0.8) * 0.45
    latency = np.clip(44 + 17 * congestion + 12 * drift + rng.normal(0, 11, n), 1, None)
    retry = np.clip(0.028 + 0.022 * service_health + 0.01 * drift + rng.normal(0, 0.012, n), 0, 1)
    cpu = np.clip(0.47 + 0.13 * congestion + rng.normal(0, 0.15, n), 0, 1)
    queue = np.maximum(0, np.rint(3 + 2.5 * congestion + 1.8 * service_health + rng.normal(0, 2, n)))
    missing = np.clip(0.018 + 0.018 * service_health + rng.normal(0, 0.012, n), 0, 1)
    # Label depends on observed signals and hidden, stochastic causes.
    z = (-4.1 + 0.038 * (latency - 44) + 32 * retry + 1.5 * (cpu - 0.47)
         + 0.07 * queue + 30 * missing + 0.17 * queue * (retry > 0.05)
         + 0.6 * drift + 0.65 * noise)
    labels = (rng.random(n) < 1 / (1 + np.exp(-z))).astype(np.int8)
    return np.column_stack((latency, retry, cpu, queue, missing)), labels


def chronological(n):
    """60/20/20 in arrival order, with disjoint, half-open intervals."""
    a, b = int(0.6 * n), int(0.8 * n)
    return {"train": slice(0, a), "validation": slice(a, b), "test": slice(b, n)}


def select_threshold(y, scores):
    """Sweep cutoffs on validation only; ties prefer the higher cutoff."""
    return float(max(THRESHOLDS, key=lambda t: (f1_score(y, scores >= t, zero_division=0), t)))


def evaluate(y, scores, cutoff):
    decisions = scores >= cutoff
    tn, fp, fn, tp = confusion_matrix(y, decisions, labels=[0, 1]).ravel()
    return {
        "average_precision": float(average_precision_score(y, scores)),
        "precision": float(precision_score(y, decisions, zero_division=0)),
        "recall": float(recall_score(y, decisions, zero_division=0)),
        "f1": float(f1_score(y, decisions, zero_division=0)),
        "threshold": cutoff,
        "confusion": dict(tn=int(tn), fp=int(fp), fn=int(fn), tp=int(tp)),
    }


def run(n, seed, threads):
    if threads < 1:
        raise ValueError("Native thread count must be at least one.")
    wall_start = time.perf_counter()
    x, y = simulate(n, seed)
    parts = chronological(n)
    if any(np.unique(y[s]).size != 2 for s in parts.values()):
        raise ValueError("Each partition must contain both classes; increase events or change the seed.")
    train, val, test = (parts[k] for k in ("train", "validation", "test"))
    # Operational baseline: rank only by latency; monotonic transform bounds the scores.
    latency_score = 1 / (1 + np.exp(-(x[:, 0] - 54) / 16))
    latency_cut = select_threshold(y[val], latency_score[val])
    model = HistGradientBoostingClassifier(max_iter=90, learning_rate=0.08, max_leaf_nodes=15,
                                            early_stopping=False, random_state=seed)
    with threadpool_limits(limits=threads):
        fit_start = time.perf_counter()
        model.fit(x[train], y[train])
        fit_seconds = time.perf_counter() - fit_start
        val_score = model.predict_proba(x[val])[:, 1]
        cutoff = select_threshold(y[val], val_score)
        predict_start = time.perf_counter()
        test_score = model.predict_proba(x[test])[:, 1]
        predict_seconds = time.perf_counter() - predict_start
    metrics = {
        "latency_baseline": evaluate(y[test], latency_score[test], latency_cut),
        "gradient_boosting": evaluate(y[test], test_score, cutoff),
    }
    return {
        "schema_version": 1, "synthetic": True, "events": n, "seed": seed, "requested_threads": threads,
        "features": list(FEATURES), "threshold_selection": "validation F1, ties to higher cutoff",
        "software": dict(python=platform.python_version(), numpy=np.__version__, scikit_learn=sklearn.__version__,
                         system=platform.system(), machine=platform.machine()),
        "split": {name: {"first_index": s.start, "stop_index_exclusive": s.stop, "rows": s.stop - s.start,
                         "incident_rate": float(y[s].mean())} for name, s in parts.items()},
        "test_metrics": metrics,
        "timings_seconds": {"fit": fit_seconds, "test_inference": predict_seconds,
                            "workflow": time.perf_counter() - wall_start},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=PROFILES, default="quick")
    parser.add_argument("--events", type=int, help="Override the profile's event count (1,000–1,000,000).")
    parser.add_argument("--threads", type=int, default=1, help="Native compute thread limit (default: 1).")
    parser.add_argument("--seed", type=int, default=73)
    parser.add_argument("--out", type=Path, default=Path("results.json"))
    args = parser.parse_args()
    n = PROFILES[args.profile] if args.events is None else args.events
    if not 1000 <= n <= 1_000_000:
        parser.error("--events must be between 1,000 and 1,000,000.")
    if not 1 <= args.threads <= 64 or not 0 <= args.seed < 2**32:
        parser.error("Use 1–64 threads and a seed between 0 and 2^32-1.")
    report = run(n, args.seed, args.threads)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    for k, v in report["test_metrics"].items():
        print(f"{k:19} AP={v['average_precision']:.4f} F1={v['f1']:.4f} "
              f"recall={v['recall']:.4f} cutoff={v['threshold']:.2f}")
    print(f"Fit: {report['timings_seconds']['fit']:.3f}s | Wrote {args.out}")


if __name__ == "__main__":
    main()
