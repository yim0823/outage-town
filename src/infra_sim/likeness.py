"""How much the simulator resembles something that really happened.

A *record* is one real failure, boiled down: what each service's numbers were before it, and what
they were while it lasted. The simulator is told the numbers from before, and what broke. It says
what the others will do. This module compares the two — changes with changes (3 times slower, 15%
fewer requests), because nobody's absolute numbers are the point.

Three marks to read a score by: *nothing changes* (0), *another day of the same failure* (what the
real world scores against itself), and the simulator in between. A simulator cannot be asked to be
closer to reality than reality is to itself.
"""

from __future__ import annotations

import json
import math
import statistics
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path

from infra_sim.words import say

LATENCY, RATE, OK = "latency", "request_rate", "ok"  # ok: the part of its requests it answered
# (which way is worse, what somebody looking at the graph sees, what nobody would call a change):
# half again as slow, one request in a hundred failing
FELT = {LATENCY: (1, math.log(1.5), math.log(1.2)), OK: (-1, 0.01, 0.003)}
Changes = dict[tuple[str, str], float]  # (service, metric) → ln(during ÷ before)


@dataclass
class Record:
    """One real failure. ``where``: the service it was done to. ``kind``: what was done to it."""

    id: str
    kind: str
    where: str
    before: dict[str, dict[str, float]]  # service → metric → value
    during: dict[str, dict[str, float]]
    source: str = ""
    notes: dict[str, str] = field(default_factory=dict)

    @property
    def changes(self) -> Changes:
        out = {}
        for s, row in self.before.items():
            for m, a in row.items():
                b = self.during.get(s, {}).get(m)
                if b is not None and a > 0 and b > 0:
                    out[s, m] = math.log(b / a)
        return out


def load_records(path: str | Path) -> list[Record]:
    return [Record(**r) for r in json.loads(Path(path).read_text(encoding="utf-8"))]


@dataclass
class Score:
    """``skill``: 0 = as good as saying nothing changes, 1 = every change exactly right."""

    records: int
    skill: float
    found: tuple[int, int]  # services that really got worse: (it also said so, all of them)
    false: tuple[int, int]  # services it said got worse: (they did not, all of them)
    within2: tuple[int, int]  # of those that really did: (within a factor of two, all of them)
    rate_off: float  # request counts: how far off, as a part of the count (0.05 = 5%)

    def __str__(self) -> str:
        found, false, within = (f"{a}/{b}" for a, b in (self.found, self.false, self.within2))
        return say(
            f"{self.records:3d}건 · 닮은 정도 {self.skill:6.1%} · 나빠진 서비스 찾음 {found} · "
            f"헛짚음 {false} · 크기 2배 안 {within} · 요청 수 오차 {self.rate_off:.1%}",
            f"{self.records:3d} incidents · likeness {self.skill:6.1%} · services that got worse, found "
            f"{found} · false alarms {false} · within 2x {within} · requests off by {self.rate_off:.1%}",
        )


def score(
    pairs: Iterable[tuple[Record, Changes]], struck: bool | None = False, metric: str = LATENCY
) -> Score:
    """``metric``: what is scored, latency or ok. ``struck``: False = only the services it spread to
    (the point of a simulator), True = only the one it was done to, None = both."""
    way, felt, calm = FELT[metric]
    n, off, all_, rates = 0, 0.0, 0.0, []
    found, false, close = [0, 0], [0, 0], [0, 0]
    for record, said in pairs:
        n += 1
        for (s, m), real in record.changes.items():
            if (s, m) not in said or (struck is not None and (s == record.where) != struck):
                continue
            guess = said[s, m]
            if m == RATE:
                rates.append(abs(math.exp(guess) - math.exp(real)))
                continue
            if m != metric:
                continue
            off += abs(guess - real)
            all_ += abs(real)
            guess, real = way * guess, way * real
            if real >= felt:
                found[1] += 1
                found[0] += guess >= felt
                close[1] += 1
                close[0] += (
                    abs(guess - real) <= math.log(2)
                    if metric == LATENCY
                    else real / 2 <= guess <= real * 2
                )
            if guess >= felt:
                false[1] += 1
                false[0] += real < calm  # between the two marks nobody could say
    return Score(
        n,
        1 - off / all_ if all_ else 0.0,
        (found[0], found[1]),
        (false[0], false[1]),
        (close[0], close[1]),
        statistics.fmean(rates) if rates else 0.0,
    )


def nothing(record: Record) -> Changes:
    return dict.fromkeys(record.changes, 0.0)


def another_day(records: list[Record]) -> Callable[[Record], Changes]:
    """What the same failure on the same service did the other times: the best there is to ask for."""

    def said(record: Record) -> Changes:
        others = [
            r.changes
            for r in records
            if (r.kind, r.where) == (record.kind, record.where) and r.id != record.id
        ]
        return {
            k: statistics.median(o[k] for o in others if k in o)
            for k in record.changes
            if any(k in o for o in others)
        }

    return said
