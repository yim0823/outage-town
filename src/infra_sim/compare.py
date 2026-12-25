"""Break the simulated company the way the real one was broken, and see what each says.

The simulator is given three things: how the company is built (its file), what its numbers were
*before* the failure (so it can set its own by them), and what was done to which service. Never what
came of it. :func:`learn` is the one exception, and says so: it looks at how some past failures went
to find what no file knows — how badly this company takes a starved machine, how long its customers
think. Whoever uses it scores on *other* failures.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

from infra_sim.answers import bucketed
from infra_sim.company import Company, Hog
from infra_sim.likeness import LATENCY, OK, RATE, Changes, Record, score
from infra_sim.scenario import Scenario
from infra_sim.world import DT, RESEND, World

CALM, HURT = 300, 900  # seconds: when it breaks, and when it is looked at
# what records call a fault → the event that does it. A record that knows the size says so in notes.
EVENTS: dict[str, dict[str, Any]] = {
    "delay": {"what": "slow_network"},
    "loss": {"what": "lossy_network"},
    "cpu": {"what": "hog", "takes": "cpu"},
    "mem": {"what": "hog", "takes": "memory"},
    "disk": {"what": "hog", "takes": "disk"},
    "errors": {"what": "bad_deploy", "effect": "errors"},
    "slow": {"what": "bad_deploy", "effect": "pause"},
}


@dataclass
class Known:
    """What a company's past taught: sizes the records do not state, and settings of its own."""

    sizes: dict[str, float] = field(default_factory=dict)
    company: dict[str, Any] = field(default_factory=dict)  # think_s, hogs

    def on(self, company: Company) -> Company:
        company = company.model_copy(deep=True)
        company.hogs.update(self.company.get("hogs", {}))
        if "think_s" in self.company:
            for spec in company.services.values():
                if spec.rps:
                    spec.think_s = self.company["think_s"]
        return company


def unit_of(company: Company, name: str) -> str:
    """A record may call a service by its id, by its name in the file, or ``id@site``."""
    if name not in company.services:
        name = next((s for s, spec in company.services.items() if spec.name == name), name)
    return name if "@" in name else f"{name}@{next(iter(company.sites))}"


def read_off(world: World, unit: str, q: float = 0.9, mesh: bool = True) -> float:
    """The latency a monitoring tool reports. ``mesh``: half of its samples come from the service's
    own side and half from its callers' (Istio's two reporters); a front door's customers have none."""
    one = world.units[unit]
    edges = [x / 1000 for x in world.company.latency_buckets_ms]
    if one.demand or not mesh or not edges:
        return one.answers.quantile(q, edges)
    delay, loss = world.network(unit)
    far = delay + world.company.hop_ms / 1000

    def within(x: float) -> float:
        return (one.answers.within(x) + one.answers.within(x, far, loss, RESEND)) / 2

    return bucketed(within, q, edges)


@dataclass
class Reader:
    """How the records' numbers were taken: which latency, seen from where."""

    q: float | None = 0.9  # None: the average
    mesh: bool = True

    def __call__(self, world: World, unit: str) -> float:
        if self.q is None:
            return world.units[unit].answers.mean
        return read_off(world, unit, self.q, self.mesh)


def fitted(company: Company, before: dict[str, dict[str, float]], read: Reader) -> Company:
    """The same company with each service's own time set so that an ordinary day reads as it did."""
    company = company.model_copy(deep=True)
    rows = {unit_of(company, name): row for name, row in before.items()}
    called = {c for u in company.units for c, _ in company.calls(u)}
    for unit in company.fronts:  # one that others call too: which part is its customers', unknown
        if rows.get(unit, {}).get(RATE) and unit not in called:
            company.services[unit.split("@")[0]].rps = rows[unit][RATE]
    for unit in reversed(company.units):
        want = rows.get(unit, {}).get(LATENCY)
        if not want:
            continue
        spec = company.services[unit.split("@")[0]]
        low, high = 0.01, max(want * 1000, 0.02)
        for _ in range(12):  # callees are set already, so more own time only means more
            mid = spec.latency_ms = math.sqrt(low * high)
            low, high = (mid, high) if read(World(company), unit) < want else (low, mid)
    return company


def said(company: Company, record: Record, known: Known, read: Reader) -> Changes:
    """What the simulator says that failure would do. ``company``: already :func:`fitted`."""
    what = dict(EVENTS[record.kind])
    size = record.notes.get("size", known.sizes.get(record.kind))
    if size is not None:
        size = max(size, 1e-6)  # nothing at all is a size too
    where = record.where if record.where in company.externals else unit_of(company, record.where)
    event = {"at": f"{CALM}s", "where": where, "size": size, **what}
    scenario = Scenario(scenario=record.id, events=[event]).check(company)
    # the same minute of the same day, with and without: what differs is the failure's doing
    calm, hurt = World(company).run_until(HURT), scenario.world(company).run_until(HURT)
    out: Changes = {}
    last = int(180 / DT)
    for name in record.before:
        unit = unit_of(company, name)
        if unit not in calm.units:
            continue
        a, b = read(calm, unit), read(hurt, unit)
        x, y = (sum(w.history[unit][RATE][-last:]) / last for w in (calm, hurt))
        e, f = (sum(w.history[unit]["error_ratio"][-last:]) / last for w in (calm, hurt))
        out[name, LATENCY] = math.log(b / a) if a > 0 and b > 0 else 0.0
        out[name, RATE] = math.log(y / x) if x > 0 and y > 0 else 0.0
        out[name, OK] = math.log(max(1 - f, 1e-3) / max(1 - e, 1e-3))
    return out


Pairs = list[tuple[Record, Changes]]


def predict(company: Company, records: Iterable[Record], known: Known, read: Reader) -> Pairs:
    company = known.on(company)
    return [(r, said(fitted(company, r.before, read), r, known, read)) for r in records]


def learn(company: Company, records: Sequence[Record], read: Reader) -> Known:
    """Find what the file cannot know from failures that already happened. Coarse on purpose: one
    setting at a time over a short list, so a handful of failures cannot be learned by heart."""
    known = Known()
    by_kind = {
        k: [r for r in records if r.kind == k] for k in dict.fromkeys(r.kind for r in records)
    }

    def closest(rows: list[Record], options: Iterable[Any], set_: Callable[[Any], None]) -> Any:
        """The option whose latencies come closest; ``set_`` leaves the best one in place."""

        def off(option: Any) -> float:
            set_(option)
            return -score(predict(company, rows, known, read), None).skill

        best = min(options, key=off)
        set_(best)
        return best

    for kind, options in (
        ("delay", (50, 100, 200, 400, 800)),
        ("loss", (0.02, 0.04, 0.08, 0.13, 0.2, 0.3)),
    ):
        rows = [r for r in by_kind.get(kind, []) if "size" not in r.notes]
        if rows:
            closest(rows, options, lambda v, k=kind: known.sizes.__setitem__(k, v))
    for kind, what in (("cpu", "cpu"), ("disk", "disk"), ("mem", "memory")):
        rows = by_kind.get(kind, [])
        if not rows:
            continue
        hogs = known.company.setdefault("hogs", {})
        now = {"stalls": 0.2, "seconds": 0.1, "beside": 0.0}

        def set_(
            v: float, what: str = what, key: str = "", now: dict = now, hogs: dict = hogs
        ) -> None:
            now[key] = v
            hogs[what] = Hog(**now)

        for _ in range(2):
            for key, options in (
                ("seconds", (0.02, 0.05, 0.1, 0.2, 0.4)),
                ("stalls", (0.02, 0.05, 0.1, 0.2, 0.4, 0.8)),
                ("beside", (0.0, 0.1, 0.2, 0.4)),
            ):
                closest(rows, options, lambda v, key=key, set_=set_: set_(v, key=key))
    slow = [r for r in records if r.kind in ("delay", "slow", "mem")]
    if slow and any(s.rps for s in company.services.values()):  # only slowness makes people wait

        def off(think: float) -> float:
            known.company["think_s"] = think
            return score(predict(company, slow, known, read), None).rate_off

        known.company["think_s"] = min((0.0, 0.5, 1, 2, 4, 8, 16, 32), key=off)
    return known
