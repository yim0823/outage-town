"""Break the simulated company the way the real one was broken, and see what each says.

The simulator is given three things: how the company is built (its file), what its numbers were
*before* the failure (so it can set its own by them), and what was done to which service. Never what
came of it. A surge is done to no service: there it is told how many customers came, and is scored
at the front door too. :func:`learn` is the one exception, and says so: it looks at how some past
failures went to find what no file knows — how badly this company takes a starved machine, how long
its customers think, how many it can take. Whoever uses it scores on *other* failures.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

from infra_sim.answers import bucketed
from infra_sim.company import Company, CompanyError, Hog
from infra_sim.likeness import FELT, LATENCY, OK, RATE, SURGE, Changes, Record, score
from infra_sim.scenario import Scenario
from infra_sim.words import say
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
    SURGE: {"what": "surge"},
}


@dataclass
class Known:
    """What a company's past taught: sizes the records do not state, and settings of its own."""

    sizes: dict[str, float] = field(default_factory=dict)
    company: dict[str, Any] = field(default_factory=dict)  # think_s, hogs, capacity (× the file's)

    def on(self, company: Company, surge: bool = False) -> Company:
        """``capacity`` is × what the file says, and only a surge goes by that: see :func:`fitted`."""
        company = company.model_copy(deep=True)
        company.hogs.update(self.company.get("hogs", {}))
        for spec in company.services.values() if surge else ():
            spec.headroom *= self.company.get("capacity", 1.0)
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


def fitted(
    company: Company, before: dict[str, dict[str, float]], read: Reader, surge: bool = False
) -> Company:
    """The same company with each service's own time set so that an ordinary day reads as it did.
    ``surge``: what every service can take stays what the file says, however quiet that day was."""
    file, company = company, company.model_copy(deep=True)
    rows = {unit_of(company, name): row for name, row in before.items()}
    called = {c for u in company.units for c, _ in company.calls(u)}
    # one that others call too: which part is its customers', unknown
    doors = [u for u in company.fronts if rows.get(u, {}).get(RATE) and u not in called]
    for unit in doors:
        company.services[unit.split("@")[0]].rps = rows[unit][RATE]
    if surge:
        _as_big(file, company, {u: rows[u][RATE] for u in doors})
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


def _as_big(file: Company, company: Company, came: dict[str, float]) -> None:
    """A surge asks how much each service can take. So here the requests are the record's to the
    number (``rps`` is the busiest hour's, at a site of share 1), and the limits are the file's."""
    then = World(file)
    part = then.crowd(HURT)  # this hour ÷ the busiest one
    for s in {u.split("@")[0] for u in came}:
        units = [u for u in came if u.split("@")[0] == s]
        share = sum(company.sites[u.split("@")[1]].share for u in units)
        company.services[s].rps = sum(came[u] for u in units) / share / part
    now = World(company)
    for s, spec in company.services.items():
        at = [f"{s}@{site}" for site in company.sites if f"{s}@{site}" in now.units]
        peaks = [sum(w.units[u].peak for u in at) for w in (then, now)]
        if all(peaks):  # that day was an ordinary one: it could take at least that much
            spec.headroom = max(1.1 * part, spec.headroom * peaks[0] / peaks[1])


def _rate(world: World, unit: str) -> float:
    """Requests a second over the last three minutes."""
    last = int(180 / DT)
    return sum(world.history[unit][RATE][-last:]) / last


def unusable(company: Company, record: Record) -> str | None:
    """Why this one cannot be done again, or None."""
    size = record.notes.get("size")
    if size is not None and (isinstance(size, bool) or not isinstance(size, int | float)):
        return say(
            f"notes.size는 숫자여야 합니다 ({size!r})", f"notes.size has to be a number ({size!r})"
        )
    if record.kind != SURGE:
        return None
    if size is not None:
        return (
            None
            if size > 0
            else say("notes.size는 0보다 커야 합니다", "notes.size has to be above 0")
        )
    where = unit_of(company, record.where)
    if where in company.fronts and _came(company, record).get(where, 0) <= BUSIER:
        return say(
            f"'{record.where}'의 요청 수(request_rate)가 before보다 during에서 10% 넘게 늘지 않았습니다. "
            "요청 수를 모르거나 서비스가 완전히 멈췄다면 notes.size에 트래픽이 몇 배로 늘었는지 적으세요",
            f"the request_rate of '{record.where}' is not more than 10% higher in during than in before. "
            "If you don't know it, or the service had stopped completely, write how many times traffic "
            "rose in notes.size",
        )
    return None


BUSIER = 1.1  # times the requests: below that, an ordinary day


def _came(company: Company, record: Record) -> dict[str, float]:
    """Service → times the requests, as the record counted them."""
    return {unit_of(company, s): math.exp(x) for (s, m), x in record.changes.items() if m == RATE}


def _crowds(company: Company, record: Record) -> list[list[dict[str, Any]]]:
    """The events of a surge: its size, or else as many customers as make the front door count the
    requests the record counted. Those who are turned away leave, so more came than were counted.
    And so one count may have two sizes: a crowd it took, and a larger one that broke it and left.
    All of them, the smallest first. Other front doors that got busier at the same time had the
    crowd too, and are told as well: but not one that others call, whose requests may be theirs."""
    if why := unusable(company, record):
        raise CompanyError(f"{record.id}: {why}")
    where, size = unit_of(company, record.where), record.notes.get("size")
    called = {c for u in company.units for c, _ in company.calls(u)}
    want = {
        u: x
        for u, x in _came(company, record).items()
        if x > BUSIER and u in company.fronts and (u == where or u not in called)
    }
    if size is not None:
        want.pop(where, None)
    given = {} if where in want else {where: float(size or 1)}  # not a front: check() says so

    def events(times: dict[str, float]) -> list[dict[str, Any]]:
        return [
            {"at": f"{CALM}s", "what": SURGE, "where": u, "size": x}
            for u, x in {**given, **times}.items()
        ]

    if not want:
        return [events({})]
    calm = World(company).run_until(HURT)

    def short(times: dict[str, float]) -> dict[str, float]:
        """How many times too few it counts."""
        hurt = Scenario(scenario=record.id, events=events(times)).check(company).world(company)
        hurt.run_until(HURT)
        return {u: want[u] * _rate(calm, u) / _rate(hurt, u) for u in want}

    times = dict(want)
    for _ in range(12):
        off = short(times)
        if all(abs(x - 1) < 0.01 for x in off.values()):
            break
        times = {u: min(20 * want[u], times[u] * off[u]) for u in want}
    out, door = [events(times)], where if where in want else next(iter(want))

    def few(k: float) -> float:
        return short({u: k * x for u, x in times.items()})[door]

    was, under = 1.0, False
    for k in (1.08**n for n in range(1, 15)):  # at worst six in ten leave: 1 / 0.4 is the most
        if (few(k) > 1) != under:
            low, high, under = was, k, not under
            for _ in range(8):
                mid = (low + high) / 2
                low, high = (low, mid) if (few(mid) > 1) == under else (mid, high)
            if abs(few(high) - 1) < 0.03 and high > 1.04:  # or else it jumped over it
                out.append(events({u: high * x for u, x in times.items()}))
        was = k
    return out


def sizes(company: Company, record: Record, known: Known, read: Reader) -> list[float]:
    """Every size of this surge that its request count allows."""
    company = known.on(company, surge=True)
    where = unit_of(company, record.where)
    crowds = _crowds(fitted(company, record.before, read, surge=True), record)
    return [e["size"] for crowd in crowds for e in crowd if e["where"] == where]


def _event(company: Company, record: Record, known: Known) -> dict[str, Any]:
    what = dict(EVENTS[record.kind])
    size = record.notes.get("size", known.sizes.get(record.kind))
    if size is not None:
        size = max(size, 1e-6)  # nothing at all is a size too
    where = record.where if record.where in company.externals else unit_of(company, record.where)
    return {"at": f"{CALM}s", "where": where, "size": size, **what}


def said(
    company: Company, record: Record, known: Known, read: Reader, crowd: list | None = None
) -> Changes:
    """What the simulator says that failure would do. ``company``: already :func:`fitted`.
    ``crowd``: which of :func:`_crowds`; not said, the smallest."""
    surge = record.kind == SURGE
    if surge:
        events = crowd or _crowds(company, record)[0]
    else:
        events = [_event(company, record, known)]
    told = {e["where"] for e in events if surge}  # how many came was the question, not the answer
    scenario = Scenario(scenario=record.id, events=events).check(company)
    # the same minute of the same day, with and without: what differs is the failure's doing
    calm, hurt = World(company).run_until(HURT), scenario.world(company).run_until(HURT)
    out: Changes = {}
    last = int(180 / DT)
    for name in record.before:
        unit = unit_of(company, name)
        if unit not in calm.units:
            continue
        a, b = read(calm, unit), read(hurt, unit)
        x, y = _rate(calm, unit), _rate(hurt, unit)
        e, f = (sum(w.history[unit]["error_ratio"][-last:]) / last for w in (calm, hurt))
        out[name, LATENCY] = math.log(b / a) if a > 0 and b > 0 else 0.0
        if unit not in told:
            out[name, RATE] = math.log(y / x) if x > 0 and y > 0 else 0.0
        out[name, OK] = math.log(max(1 - f, 1e-3) / max(1 - e, 1e-3))
    return out


Pairs = list[tuple[Record, Changes]]


def predict(company: Company, records: Iterable[Record], known: Known, read: Reader) -> Pairs:
    out = []
    for r in records:
        surge = r.kind == SURGE
        its = fitted(known.on(company, surge), r.before, read, surge)
        out.append((r, said(its, r, known, read)))
    return out


def _missed(record: Record, said: Changes) -> float:
    """How far off, not counting what nobody looking at the graph would call a change."""
    return sum(
        max(0.0, abs(said[k] - real) - FELT[k[1]][2])
        for k, real in record.changes.items()
        if k in said and k[1] in FELT
    )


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
    if surges := by_kind.get(SURGE, []):  # one number for them all: how much more it can take

        def missed(times: float) -> float:
            known.company["capacity"] = times
            its, off = known.on(company, surge=True), 0.0
            for r in surges:
                then = fitted(its, r.before, read, surge=True)
                # what came of it is known here: of two sizes with one count, the one that fits
                off += min(_missed(r, said(then, r, known, read, x)) for x in _crowds(then, r))
            return off

        # nearest to the file first: where several do about as well, the file is believed
        off = {x: missed(x) for x in (1.0, 1.5, 0.7, 2.0, 0.5, 3.0, 5.0)}
        best = min(off.values())
        known.company["capacity"] = next(x for x in off if off[x] <= 1.25 * best + 0.05)
    slow = [r for r in records if r.kind in ("delay", "slow", "mem")]
    if slow and any(s.rps for s in company.services.values()):  # only slowness makes people wait

        def off(think: float) -> float:
            known.company["think_s"] = think
            return score(predict(company, slow, known, read), None).rate_off

        known.company["think_s"] = min((0.0, 0.5, 1, 2, 4, 8, 16, 32), key=off)
    return known
