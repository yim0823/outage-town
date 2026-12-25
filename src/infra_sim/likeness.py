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
SURGE = "surge"  # the one kind that is done to no service: more customers came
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
                if b is not None and m == OK:
                    b = max(b, 1e-3)  # nothing answered at all is the worst there is, not no record
                if b is not None and a > 0 and b > 0:
                    out[s, m] = math.log(b / a)
        return out

    def struck(self, service: str) -> bool:
        """Something was done to it. A surge breaks nobody: how its front door took it counts too."""
        return service == self.where and self.kind != SURGE

    def again(self, other: Record) -> bool:
        """The same failure on another day. Two surges are the same only when as many came."""
        if self.id == other.id or (self.kind, self.where) != (other.kind, other.where):
            return False
        if self.kind != SURGE:
            return True
        for a, b in (
            [r.notes.get("size") for r in (self, other)],
            [math.exp(r.changes.get((r._door, RATE), -math.inf)) for r in (self, other)],
        ):
            if a and b:
                return abs(math.log(a / b)) < math.log(1.1)
        return False  # nobody knows

    @property
    def _door(self) -> str:
        """``where``, as the numbers call it: ``web@one`` may be plain ``web`` there."""
        return self.where if self.where in self.before else self.where.split("@")[0]


def load_records(path: str | Path) -> list[Record]:
    out = [Record(**r) for r in json.loads(Path(path).read_text(encoding="utf-8"))]
    for r in out:  # null: not measured
        r.notes = r.notes or {}
        for side in (r.before, r.during):
            side.update(
                {s: {m: x for m, x in row.items() if x is not None} for s, row in side.items()}
            )
    return out


@dataclass
class Score:
    """``skill``: 0 = as good as saying nothing changes, 1 = every change exactly right."""

    records: int
    skill: float
    found: tuple[int, int]  # services that really got worse: (it also said so, all of them)
    false: tuple[int, int]  # services it said got worse: (they did not, all of them)
    within2: tuple[int, int]  # of those that really did: (within a factor of two, all of them)
    # request counts: how far off, as a part of the count (0.05 = 5%): the one before, or in a surge
    # the one during, or else three times the requests would be three times the error
    rate_off: float

    def __str__(self) -> str:
        found, false, within = (f"{a}/{b}" for a, b in (self.found, self.false, self.within2))
        return say(
            f"{self.records:3d}건 · 점수 {self.skill:6.1%} · 악화된 서비스 탐지 {found} · "
            f"오탐 {false} · 오차 2배 이내 {within} · 요청 수 오차 {self.rate_off:.1%}",
            f"{self.records:3d} incidents · score {self.skill:6.1%} · degraded services found "
            f"{found} · false alarms {false} · within 2x {within} · request count off by {self.rate_off:.1%}",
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
            if (s, m) not in said or (struck is not None and record.struck(s) != struck):
                continue
            guess = said[s, m]
            if m == RATE:
                off_by = abs(math.exp(guess) - math.exp(real))
                rates.append(off_by / math.exp(real) if record.kind == SURGE else off_by)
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
        others = [r.changes for r in records if record.again(r)]
        return {
            k: statistics.median(o[k] for o in others if k in o)
            for k in record.changes
            if any(k in o for o in others)
        }

    return said
