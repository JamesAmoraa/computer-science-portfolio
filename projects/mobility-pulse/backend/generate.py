"""Generate repeatable synthetic fleet telemetry. No external services or data."""
import argparse
import json
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

def generate(seed: int) -> dict:
    rng = random.Random(seed)
    start = datetime(2026, 11, 30, 15, 0, tzinfo=timezone.utc)
    routes = [
        ("D01", "Uptown Loop", 47), ("D02", "Arts District", 58),
        ("D03", "Deep Ellum", 52), ("D04", "Knox–Henderson", 62),
        ("D05", "SMU Express", 42),
    ]
    events = []
    def event(t, route, i, latency, outcome):
        return dict(id=f"{route}-{i:03}", route=route,
                    at=t.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
                    latency=latency, outcome=outcome)
    for route, _, baseline in routes:
        for i in range(120):
            t = start + timedelta(seconds=i * 30)
            if (route == "D04" and i >= 108) or (route == "D03" and 65 <= i <= 71):
                continue
            incident = route == "D02" and i >= 99
            failed = (incident and i % 4 != 0) or rng.random() < 0.013
            e = event(t, route, i, baseline + rng.randrange(2, 50) + (285 if incident else 0),
                      "timeout" if failed else "ok")
            events.append(e)
    events.extend([events[7], events[140], events[267]])
    rng.shuffle(events)
    return dict(
        schema=1, dataset="synthetic", anchor="2026-11-30T16:00:00.000Z",
        routes=[dict(id=key, name=name) for key, name, _ in routes], events=events)

if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--seed", type=int, default=42)
    cli.add_argument("--output", type=Path,
                     default=Path(__file__).resolve().parents[1] / "public" / "telemetry.json")
    args = cli.parse_args()
    args.output.write_text(json.dumps(generate(args.seed), ensure_ascii=False, separators=(",", ":")) + "\n",
                           encoding="utf-8")
