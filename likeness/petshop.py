"""PetShop (Hardt et al. 2024, github.com/amazon-science/petshop-root-cause-analysis, data CC BY 4.0) → what
``python -m infra_sim`` reads. The data itself is not kept here; get it from them.

    python petshop.py <dataset/low_traffic> <seen.json> <records.json>
    python -m infra_sim build --seen seen.json --name PetShop > petshop.yaml
    python -m infra_sim compare petshop.yaml records.json --average

python petshop.py <dataset/temporal_traffic1> <seen.json> <records.json> --surges takes the days
on which nothing broke and only the traffic rose.

``seen.json``: the tracing map and two ordinary days — nothing that broke. ``records.json``: the
injected failures. How big a failure was at the service it was done to is part of the question (their
command says "a delay of 500", not on which requests); how the others took it is the answer.
"""

from __future__ import annotations

import csv
import json
import statistics
import sys
from pathlib import Path

WANTED = {("latency", "Average"): "latency", ("requests", "Sum"): "request_rate", ("availability", "Average"): "ok"}  # fmt: skip
MINUTES5 = 300.0
FEWEST = 80  # requests in five minutes; the average of fewer is more noise than news


def read(path: Path) -> tuple[list[float], dict[str, dict[str, list[float | None]]]]:
    """Three header lines (service, metric, statistic), a blank one, then a line every five minutes."""
    with open(path, encoding="utf-8") as f:
        rows = list(csv.reader(f))
    names, metrics, stats = rows[:3]
    body = [r for r in rows[3:] if r[0] and r[0] != "unix_timestamp"]
    out: dict[str, dict[str, list[float | None]]] = {}
    for j in range(1, len(names)):
        if key := WANTED.get((metrics[j], stats[j])):
            out.setdefault(names[j], {})[key] = [float(r[j]) if r[j] else None for r in body]
    return [float(r[0]) for r in body], out


def _calls(folder: Path) -> list[tuple[str, str]]:
    with open(folder / "graph.csv", encoding="utf-8") as f:
        head, *rows = csv.reader(f)
    return [(r[0], head[j]) for r in rows for j in range(1, len(r)) if float(r[j] or 0) > 0]


def main(folder: Path, seen: Path, records: Path) -> None:
    calls = _calls(folder)
    _, usual = read(folder / "noissue" / "metrics.csv")
    seen.write_text(json.dumps({"calls": calls, "numbers": usual, "per": MINUTES5}))

    cases = []
    for path in sorted(folder.glob("t*/issue_*/target.json")):
        about = json.loads(path.read_text(encoding="utf-8"))
        at, numbers = read(path.with_name("metrics.csv"))
        start = about["target"]["timestamp"]
        during = {s: _over(row, [0 <= t - start < 600 for t in at]) for s, row in numbers.items()}
        calm = {s: _over(row, [i == 0 for i in range(len(at))]) for s, row in numbers.items()}
        cases.append((path, about, calm, during))
    # one five-minute reading is noisy; the first of every case, before anything was done, is not
    before: dict[str, dict[str, float]] = {}
    for s in usual:
        if (
            statistics.median(calm[s].get("request_rate", 0) for *_, calm, _ in cases) * MINUTES5
            < FEWEST
        ):
            continue
        for m in WANTED.values():
            if v := [calm[s][m] for *_, calm, _ in cases if calm.get(s, {}).get(m)]:
                before.setdefault(s, {})[m] = statistics.median(v)
    out = []
    for path, about, _, during in cases:
        where = about["root_cause"]["node"]
        slow = about["target"]["metric"] == "latency"
        size = (
            max(0.0, during[where]["latency"] - before[where]["latency"]) * 1000
            if slow
            else max(0.0, 1 - during[where]["ok"] / before[where]["ok"])
        )
        out.append({
            "id": "/".join(path.parts[-3:-1]), "kind": "slow" if slow else "errors", "where": where,
            "before": before, "during": during, "source": "PetShop",
            "notes": {"size": size, "done": about["metadata"]["reproducibility"]["command"][:160]},
        })  # fmt: skip
    records.write_text(json.dumps(out, ensure_ascii=False))
    print(f"{len(usual)} services, {len(calls)} calls between them, {len(out)} incidents")


def surges(folder: Path, seen: Path, records: Path) -> None:
    """Days on which nothing broke and the requests rose two and a half times all the same. The first
    day is what the company is made from; each day after it is a surge: its busiest half hour, and
    the quietest half hour of the six hours before."""
    _, usual = read(folder / "noissue" / "metrics.csv")
    day, half = 288, 6  # in fives of minutes
    calls = _calls(folder)
    first = {s: {m: v[:day] for m, v in row.items()} for s, row in usual.items()}
    seen.write_text(json.dumps({"calls": calls, "numbers": first, "per": MINUTES5}))
    front = [x or 0.0 for x in usual["PetSite"]["request_rate"]]
    out = []

    def busy(i: int) -> float:
        return sum(front[i : i + half])

    def over(i: int) -> dict[str, dict[str, float]]:
        on = [i <= j < i + half for j in range(len(front))]
        return {s: _over(row, on) for s, row in usual.items()}

    for start in range(day, len(front) - day // 2, day):
        top = max(range(start, min(start + day, len(front) - half)), key=busy)
        low = min(range(top - 72, top - half), key=busy)
        before, during = over(low), over(top)
        kept = [s for s in usual if before[s].get("request_rate", 0) * MINUTES5 >= FEWEST / 2]
        out.append({
            "id": f"day-{start // day + 1}", "kind": "surge", "where": "PetSite", "source": "PetShop",
            "before": {s: before[s] for s in kept}, "during": {s: during[s] for s in kept},
        })  # fmt: skip
        print(
            f"{out[-1]['id']}: {busy(top) / busy(low):.1f} times the requests, {len(kept)} services"
        )
    records.write_text(json.dumps(out, ensure_ascii=False))


def _over(row: dict[str, list[float | None]], when: list[bool]) -> dict[str, float]:
    """Averages over the marked five minutes, busy ones counting for more; requests per second."""
    n = [x or 0.0 for x in row.get("request_rate", [])]
    out = {}
    if rate := [x for x, on in zip(n, when, strict=True) if on]:
        out["request_rate"] = sum(rate) / len(rate) / MINUTES5
    for m, scale in (("latency", 1.0), ("ok", 0.01)):
        rows = [
            (x, k)
            for x, k, on in zip(row.get(m, []), n, when, strict=True)
            if on and x is not None and k
        ]
        if rows:
            out[m] = scale * sum(x * k for x, k in rows) / sum(k for _, k in rows)
    return out


if __name__ == "__main__":
    todo = surges if "--surges" in sys.argv else main
    todo(*(Path(a) for a in sys.argv[1:] if a != "--surges"))
