"""RCAEval RE1 (Pham et al., CC BY 4.0, https://zenodo.org/records/14504481) → records.

Somebody ran two public demo shops on a real Kubernetes, broke one service at a time, and kept the
numbers. The data is not in this repository: download RE1.zip, unpack it, and point this at it.

    python likeness/re1.py <…/RE1/RE1-OB> records.json

Two things about the data that are ours to say, not the dataset's:

* In ``adservice_delay`` and ``adservice_loss`` the columns of the ad and the payment service are
  swapped: "adservice" takes 4 requests a second and "paymentservice" 60, the other way round from
  every other folder. They are swapped back here, so what was broken is the *payment* service.
* Some runs start while an earlier fault still shows (the shop's own page takes 2-5 s "normally").
  A before that is not normal says nothing about a change, so those runs are left out.
"""

from __future__ import annotations

import csv
import json
import re
import statistics
import sys
from pathlib import Path

COLUMN = re.compile(r"(.+)_(load|workload|latency-90|latency)$")
METRIC = {"load": "request_rate", "workload": "request_rate"}
BEFORE, DURING = (-300, 0), (120, 330)  # seconds around the moment it was broken
FRONTS = ("frontend", "front-end")


def read(folder: Path) -> dict[tuple[str, str], list[tuple[float, float]]]:
    struck = int((folder / "inject_time.txt").read_text())
    small = folder / "simple_data.csv"  # some shops: the same few columns, already picked out
    with open(small if small.exists() else folder / "data.csv", encoding="utf-8") as f:
        rows = csv.reader(f)
        head = next(rows)
        keys = [COLUMN.match(h) for h in head]
        clock, out, seen = head.index("time"), {}, set()
        for row in rows:
            if not row[clock]:
                continue
            t = float(row[clock]) - struck
            if t in seen:  # some files repeat every line
                continue
            seen.add(t)
            for m, v in zip(keys, row, strict=True):
                if m and v:
                    k = m[1], METRIC.get(m[2], "latency")
                    out.setdefault(k, []).append((t, float(v)))
    return out


def middle(rows: dict, span: tuple[int, int]) -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = {}
    for (service, metric), values in rows.items():
        v = [x for t, x in values if span[0] <= t < span[1] and x == x]
        if v:
            out.setdefault(service, {})[metric] = statistics.median(v)
    return out


def records(root: Path) -> tuple[list[dict], list[str]]:
    out, left = [], []
    for case in sorted(p for p in root.iterdir() if p.is_dir()):
        where, kind = case.name.rsplit("_", 1)
        for run in sorted(p for p in case.iterdir() if (p / "data.csv").exists()):
            rows = read(run)
            before, during = middle(rows, BEFORE), middle(rows, DURING)
            name, at = f"{case.name}/{run.name}", where
            pair = ("adservice", "paymentservice")
            if all(p in before for p in pair) and (
                before[pair[0]].get("request_rate", 0) < before[pair[1]].get("request_rate", 0)
            ):
                for side in (before, during):
                    side[pair[0]], side[pair[1]] = side[pair[1]], side[pair[0]]
                at = {pair[0]: pair[1], pair[1]: pair[0]}.get(where, where)
            front = next((before[f] for f in FRONTS if f in before), {})
            if front.get("latency", 0) >= 1:
                left.append(name)
                continue
            for side in (before, during):  # a handful of requests a second is mostly rounding
                for s in side:
                    if before.get(s, {}).get("request_rate", 0) < 20:
                        side[s].pop("request_rate", None)
            out.append({"id": name, "kind": kind, "where": at, "before": before, "during": during,
                        "source": "RCAEval RE1, CC BY 4.0"})  # fmt: skip
    return out, left


if __name__ == "__main__":
    rows, left = records(Path(sys.argv[1]))
    Path(sys.argv[2]).write_text(json.dumps(rows), encoding="utf-8")
    print(
        f"{len(rows)} incidents. Left out, not normal before it began: {', '.join(left) or 'none'}"
    )
