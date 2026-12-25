"""The company in motion: fifteen seconds at a time.

Each tick, customers ask the front doors for something, services call the services they need, and
every service answers as well as its workers, its release and its neighbours let it. Trouble spreads
by itself: a slow service holds its callers' workers, a failing one is asked again, a full queue
turns people away, and customers who keep failing stop coming. How long an answer takes is a spread,
not a number (:mod:`infra_sim.answers`); how close all this comes to a real shop breaking is measured,
not claimed (:mod:`infra_sim.likeness`, ``docs/LIKENESS.md``).

Everything random is drawn per service, the same number of draws every tick, whatever anybody does.
So the same company and events give the same numbers, and two runs that differ in one action differ
*because of* that action.
"""

from __future__ import annotations

import hashlib
import math
import random
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from infra_sim.answers import Answers, Part
from infra_sim.company import METRICS, AlertRule, Company

DT = 15.0  # seconds per tick
ROLL = 30.0  # seconds to replace one copy
SWITCH = 120.0  # seconds for a release (or a rollback) to reach every copy
GROW = 60.0  # seconds until added copies take requests
MOST = 4  # scaling stops at this many times the usual number of copies
OPERATIONS = ("restart", "rollback", "scale", "stop")
RESEND = 0.2  # seconds before a lost packet is sent again (Linux: at least 200 ms)
RESOLVE = 5.0  # seconds a name lookup waits before it gives up (resolv.conf's default)


@dataclass
class Flaw:
    """What is wrong with a release."""

    errors: float = 0.0  # part of the requests it fails
    slow: float = 1.0  # times slower
    pause: float = 0.0  # milliseconds more for every answer
    leak: float = 0.0  # part of its memory lost to a leak, per minute
    connections: float = 0.0  # part of its database's connections it takes and keeps, per minute
    queries: float = 1.0  # times more questions to its database for the same work
    says: str = ""  # the line it writes when it fails


@dataclass
class Release:
    version: str
    at: float
    flaw: Flaw = field(default_factory=Flaw)

    def revision(self, unit: str) -> str:
        return hashlib.sha1(f"{unit}{self.version}".encode()).hexdigest()


@dataclass
class Firing:
    rule: AlertRule
    unit: str
    since: float
    until: float | None = None


@dataclass
class Action:
    at: float
    operation: str
    unit: str
    detail: str
    undo: dict[str, Any]


@dataclass(slots=True)
class _Seen:
    """One call as its caller lives it."""

    fail: float  # of one try
    lost: float  # after every retry
    tries: float
    seconds: float  # of one try, all in
    mean: float  # the same as a spread: body, its variance, stalls
    var: float
    stalls: float
    stall: float
    why: str  # what the caller writes when it fails


class ActionRefused(ValueError):
    """The company cannot do that. Nothing was changed."""


class _Unit:
    """One service at one site."""

    def __init__(self, company: Company, uid: str) -> None:
        service, site = uid.split("@")
        self.id, self.spec = uid, company.services[service]
        self.calls = company.calls(uid)
        self.pages = [
            (
                p.share,
                [(_at(company, c, site), n, c in self.spec.optional) for c, n in p.calls.items()],
                [(_at(company, c, site), n, c in self.spec.optional) for c, n in p.at_once.items()],
            )
            for p in self.spec.kinds
        ]
        self.database = self.spec.kind == "database"
        self.rnd = random.Random(f"{company.seed}/{uid}")
        self.demand = (self.spec.rps or 0.0) * company.sites[site].share
        major, minor = self.rnd.randint(1, 6), self.rnd.randint(2, 9)
        aged = self.rnd.uniform(9, 20) * 86400, self.rnd.uniform(2, 8) * 86400
        self.releases = [
            Release(f"{major}.{minor - 1}.{self.rnd.randint(0, 9)}", -aged[0]),
            Release(f"{major}.{minor}.0", -aged[1]),
        ]
        self.before = self.releases[-1]  # what the switch is moving away from
        self.switch = (-SWITCH, -SWITCH / 2)
        self.copies = [(-1.0, self.spec.replicas)]  # (from when, how many wanted)
        self.lost: list[tuple[int, float]] = []  # (copies, until)
        self.rolling = (-1.0, -1.0)
        self.idle_memory = self.rnd.uniform(0.38, 0.55)
        self.memory = self.idle_memory
        self.backlog = 0.0
        self.stay = 1.0  # part of the customers who still come
        self.fail, self.latency = 0.0, 0.0
        self.answers = Answers([Part(1.0, 0.001, 0.0)])
        self.seen: dict[str, _Seen] = {}
        self.below = 0.0  # seconds a request waits for the services it calls
        self.peak = 0.0  # requests a second at the busiest hour, when all is well
        self.workers = 1.0
        self.usual = 1.0  # its own work ÷ the whole time a request holds a worker, on a good day
        self.asks = 1.0  # times the usual number of questions to its databases
        self.usually = 0.0  # seconds a customer waits, on a good day
        self.taken: dict[str, float] = {}  # a database: who sits on which part of its connections
        first = random.Random(f"{company.seed}/{uid}/machine").randrange(max(1, company.machines))
        self.machines = [
            (first + i) % max(1, company.machines) for i in range(self.spec.replicas)
        ]  # one copy each, as schedulers like it
        self.disk = random.Random(f"{company.seed}/{uid}/disk").uniform(0.35, 0.6)

    def wanted(self, t: float) -> int:
        return [n for at, n in self.copies if at <= t][-1]

    def ready(self, t: float) -> int:
        out = sum(n for n, until in self.lost if t < until)
        wanted = self.wanted(t)
        if wanted and self.rolling[0] <= t < self.rolling[1]:
            out += 1
        return max(0, wanted - out)

    def flaw(self, t: float) -> Flaw:
        """The two releases mixed, while one replaces the other copy by copy."""
        a, b = self.switch
        part = 1.0 if t >= b else max(0.0, (t - a) / (b - a))
        old, new = self.before.flaw, self.releases[-1].flaw
        return Flaw(
            errors=old.errors * (1 - part) + new.errors * part,
            slow=old.slow * (1 - part) + new.slow * part,
            pause=old.pause * (1 - part) + new.pause * part,
            leak=old.leak * (1 - part) + new.leak * part,
            connections=old.connections * (1 - part) + new.connections * part,
            queries=old.queries * (1 - part) + new.queries * part,
            says=(new.says if part > 0.5 else old.says) or new.says or old.says,
        )

    def release(self, version: str, t: float, flaw: Flaw) -> None:
        self.before = self.releases[-1]
        self.releases.append(Release(version, t, flaw))
        self.switch = (t, t + SWITCH)


def _at(company: Company, called: str, site: str) -> str:
    return called if called in company.externals else f"{called}@{site}"


class World:
    """``World(company, events)`` · :meth:`run_until` · :meth:`act` · and what the tools can read."""

    def __init__(self, company: Company, events: list[Any] = ()) -> None:
        self.company = company
        self.t = 0.0
        self.units = {u: _Unit(company, u) for u in company.units}
        self.events = sorted(events, key=lambda e: e.t)
        self._next = 0
        self.happened: list[tuple[float, Any]] = []
        self.outside = {x: (0.0, 1.0) for x in company.externals}  # id → (fails, times slower)
        self._surges: list[tuple[str, float, float, float]] = []
        self._outages: list[tuple[str, float, float, float]] = []
        self._networks: list[tuple[str, float, float, float]] = []  # unit/site, delay, loss, until
        self._hogs: list[tuple[str, str, float, float]] = []  # unit, what it eats, size, until
        self._fills: list[tuple[str, float, float]] = []  # unit, part of its disk a minute, until
        self._certs: list[tuple[str, float]] = []  # whose certificate ran out, until
        self._names: list[tuple[str, float, float]] = []  # site, part of the lookups lost, until
        self.tool_faults: list[tuple[str, str, str | None, float, float]] = []
        self.tickets: list[dict[str, Any]] = []
        self.actions: list[Action] = []
        self.firings: list[Firing] = []
        self._pending: dict[tuple[str, str], float] = {}
        self.history: dict[str, dict[str, list[float]]] = {
            u: {m: [] for m in METRICS} for u in self.units
        }
        self.errors: dict[str, list[list[tuple[str, float]]]] = {u: [] for u in self.units}
        self.harm: list[float] = []  # customers' requests that were not served, per tick
        self._size()

    # ── time ──

    @property
    def now(self) -> datetime:
        return self.when(self.t)

    def when(self, t: float) -> datetime:
        return self.company.start() + timedelta(seconds=t)

    def since(self, moment: datetime) -> float:
        return (moment - self.company.start()).total_seconds()

    def run_until(self, t: float) -> World:
        while self.t + DT <= t + 1e-6:
            self._tick()
        return self

    def index(self, t: float) -> int:
        """The last finished tick at ``t`` (−1 before the first)."""
        return min(int(t // DT), len(self.harm)) - 1

    # ── one tick ──

    def _size(self) -> None:
        """Workers for the busiest hour, from the calls themselves — so a file need not say it."""
        load = {u: unit.demand for u, unit in self.units.items()}
        for u, unit in self.units.items():
            for c, n in unit.calls:
                if c in load:
                    load[c] += load[u] * n
        for u in reversed(self.units):
            unit = self.units[u]
            own = unit.spec.latency_ms / 1000
            unit.seen = {c: self._call(u, c) for c, _ in unit.calls}
            self._answer(unit, own, (own * unit.spec.spread) ** 2)
            hold = unit.latency = unit.usually = unit.answers.mean
            hold = hold if unit.spec.blocking else own
            unit.usual = own / hold
            unit.workers = max(load[u] * hold * unit.spec.headroom / unit.spec.replicas, 1e-6)
            unit.peak = load[u]

    # ── what one service is to another ──

    def network(self, unit: str) -> tuple[float, float]:
        """``(seconds more, part of the packets lost)`` on this unit's way in and out, now."""
        site, delay, loss = unit.split("@")[-1], 0.0, 0.0
        for where, more, lost, until in self._networks:
            if where in (unit, site) and self.t < until:
                delay, loss = delay + more, 1 - (1 - loss) * (1 - lost)
        return delay, loss

    def _call(self, u: str, called: str) -> _Seen:
        """One call from ``u`` to ``called`` as things are: does it come back, and when."""
        unit = self.units[u]
        name, patience = called.split("@")[0], unit.spec.timeout_ms / 1000
        delay, loss = self.network(u)
        lighter = 0.0
        if called in self.units:
            callee = self.units[called]
            fail, answers = callee.fail, callee.answers
            lighter = (1 - unit.spec.weighs.get(name, 1.0)) * callee.usually
            why = f"{name}: 503 from upstream"
            if callee.database:
                why = f"{name}: could not get a connection"
            if len(self._networks):
                more, lost = self.network(called)
                delay, loss = delay + more, 1 - (1 - loss) * (1 - lost)
        else:
            (fail, slower), spec = self.outside[called], self.company.externals[called]
            mean = spec.latency_ms / 1000 * slower
            answers, why = (
                Answers([Part(1.0, mean, (mean * 0.4) ** 2)]),
                f"{name}: 503 from upstream",
            )
        delay += self.company.hop_ms / 1000
        if not (delay == loss == 0 and answers.surely_within(patience)):
            late = 1 - answers.within(patience, delay, loss, RESEND)
            if late > 1e-6:
                if late * (1 - fail) > fail:
                    why = f"{name}: no answer within {unit.spec.timeout_ms:g}ms"
                fail = 1 - (1 - fail) * (1 - late)
        # lighter questions are quicker by what they are on a good day; what is wrong hits them all
        seconds = min(patience, max(1e-6, answers.mean - lighter) + delay + loss * RESEND)
        if self._expired(called):
            fail, seconds = 1.0, delay + 0.005
            why = f"{name}: x509: certificate has expired or is not yet valid"
        for site, part, until in self._names:
            if site == u.split("@")[1] and self.t < until:
                fail = 1 - (1 - fail) * (1 - part)
                seconds = seconds * (1 - part) + min(patience, RESOLVE) * part
                why = f"{name}: lookup failed: i/o timeout"
        tries = 1.0 if fail < 1e-9 else sum(fail**k for k in range(unit.spec.retries + 1))
        stalls = answers.stalls + loss
        stall = (answers.stalls * answers.stall + loss * RESEND) / stalls if stalls > 1e-9 else 0.0
        # the body as this caller sees it: never longer than its patience, nor negative
        mean = max(1e-6, seconds - stalls * stall)
        if mean < 2e-6:
            mean, stalls = max(1e-6, seconds), 0.0
        return _Seen(
            fail,
            fail ** (1 + unit.spec.retries),
            tries,
            seconds,
            mean,
            answers.var * min(1.0, mean / max(1e-6, mean + lighter)) ** 2,
            stalls,
            stall,
            why,
        )

    def _expired(self, called: str) -> bool:
        return any(who == called and self.t < until for who, until in self._certs)

    def _answer(self, unit: _Unit, own: float, var: float, stalls: float = 0.0, stall: float = 0.0):
        """What the unit's callers will see: its own time, and that of everything it waits for."""
        parts, long, waits = [], stalls * stall, 0.0
        total = stalls
        for share, calls, at_once in unit.pages:
            m, v, k = own, var, stalls
            for c, n, _ in calls:
                seen = unit.seen[c]
                n = n * seen.tries * (unit.asks if self._is_database(c) else 1.0)
                m, v, k = m + n * seen.mean, v + n * seen.var, k + n * seen.stalls
                long, total = (
                    long + share * n * seen.stalls * seen.stall,
                    total + share * n * seen.stalls,
                )
            if at_once:
                last = max((unit.seen[c] for c, _, _ in at_once), key=lambda x: x.seconds * x.tries)
                m, v = m + last.mean * last.tries, v + last.var
                for c, n, _ in at_once:
                    x = unit.seen[c].stalls * n
                    k, long, total = k + x, long + share * x * unit.seen[c].stall, total + share * x
            parts.append(Part(share, m, v, k))
            waits += share * (m - own)
        unit.answers = Answers(parts, long / total if total > 1e-9 else 0.0)
        unit.below = waits + max(0.0, unit.answers.stalls * unit.answers.stall - stalls * stall)

    def _is_database(self, called: str) -> bool:
        return called in self.units and self.units[called].database

    def crowd(self, t: float) -> float:
        """The day's shape: 1 at the busiest hour, about a third of it twelve hours away."""
        at = self.when(t)
        hour = at.hour + at.minute / 60 + at.second / 3600
        return 0.66 + 0.34 * math.cos((hour - self.company.busiest_hour) / 24 * 2 * math.pi)

    def _tick(self) -> None:
        t = self.t
        while self._next < len(self.events) and self.events[self._next].t <= t:
            self.strike(self.events[self._next])
            self._next += 1
        for x in self.outside:
            on = [
                (size, slow) for who, size, slow, until in self._outages if who == x and t < until
            ]
            self.outside[x] = max(on, default=(0.0, 1.0))

        load = dict.fromkeys(self.units, 0.0)
        step: dict[str, dict[str, float]] = {}
        crowd, unserved = self.crowd(t), 0.0
        for u, unit in self.units.items():  # callers first: who asks whom for how much
            jitter, slower, stray = (
                unit.rnd.gauss(1, 0.03),
                unit.rnd.gauss(1, 0.04),
                unit.rnd.random(),
            )
            wish = unit.demand * crowd * max(0.5, jitter)
            for who, factor, start, end in self._surges:
                if who == u and start <= t < end:
                    wish *= factor
            if unit.spec.think_s is not None:  # the same people, each waiting for the last answer
                think = unit.spec.think_s
                wish *= (think + unit.usually) / max(1e-6, think + unit.latency)
            load[u] += wish * unit.stay
            flaw, ready = unit.flaw(t), unit.ready(t)
            unit.asks = flaw.queries
            wait_for = unit.spec.timeout_ms / 1000
            tight = 1 + 9 * max(0.0, unit.memory - 0.85) / 0.15  # nearly full: mostly collecting
            own = unit.spec.latency_ms / 1000 * flaw.slow * max(0.7, slower) * tight
            pause = flaw.pause / 1000  # sleeping is not work: it holds a thread, not a processor
            stalls, stall, eats = self._hogged(u, t)
            hold = own + (stalls * stall + unit.below + pause if unit.spec.blocking else 0.0)
            free = max(0.02, 1 - sum(unit.taken.values()))
            room = ready * unit.workers * free / hold
            want = load[u] + unit.backlog / DT
            done = min(want, room)
            line = (want - done) * DT
            longest = room * wait_for
            shed = max(0.0, line - longest) / DT
            unit.backlog = min(line, longest)
            full = 0.7 if unit.disk >= 1.0 else 0.0  # what writes, fails; what reads, goes on
            ours = wish * unit.stay / load[u] if load[u] else 1.0
            # customers turned away at the door; the services that call it find out in _call
            refused = ours if unit.demand and self._expired(u) else 0.0
            busy = min(1.0, want / room) if room else 1.0
            step[u] = {
                "wish": wish, "ours": ours, "refused": refused,
                "own": own, "pause": pause, "room": room, "done": done, "shed": shed, "ready": ready,
                "errors": min(
                    1.0, 1 - (1 - flaw.errors - 0.0004 - 0.0016 * stray) * (1 - full) * (1 - refused)
                ),
                "full": full, "busy": busy, "used": 1 - free * (1 - busy),
                "stalls": stalls, "stall": stall, "eats": eats,
            }  # fmt: skip
            for c, n in unit.calls:
                if c in load:
                    n *= unit.asks if self._is_database(c) else 1.0
                    load[c] += done * (1 - step[u]["errors"]) * n * unit.seen[c].tries

        for u in reversed(self.units):  # callees first: how each of them did
            unit, s = self.units[u], step[u]
            unit.seen = {c: self._call(u, c) for c, _ in unit.calls}
            fine, why = 0.0, dict.fromkeys(unit.seen, 0.0)
            for share, *groups in unit.pages:
                page = 1.0
                for c, n, optional in (row for group in groups for row in group):
                    kept = (1 - unit.seen[c].lost) ** n
                    why[c] += share * (1 - kept)
                    page *= 1.0 if optional else kept
                fine += share * page
            queue = unit.backlog / s["room"] if s["room"] else 0.0
            waits = unit.below + s["pause"] if unit.spec.blocking else 0.0
            crowding = (s["own"] + waits) * 0.2 * s["busy"] ** 8 / max(0.05, 1 - s["busy"])
            crowding = min(
                crowding, max(0.0, unit.spec.timeout_ms / 1000 - queue)
            )  # then turned away
            var = (s["own"] * unit.spec.spread) ** 2 + crowding**2 + (queue * 0.3) ** 2
            alone = s["own"] + s["pause"] + queue + crowding
            self._answer(unit, alone, var, s["stalls"], s["stall"])
            total = s["done"] + s["shed"]
            answered = 1 - (1 - s["errors"]) * fine
            if s["ready"]:
                unit.fail = (s["done"] * answered + s["shed"]) / total if total else 0.0
                unit.latency = unit.answers.mean
            else:
                unit.fail, unit.latency = 1.0, 0.01  # refused at once
                unit.answers = Answers([Part(1.0, 0.01, 0.0)])
            unit.stay += ((1 - 0.6 * unit.fail) - unit.stay) * DT / 600
            # a front that other fronts call too: only its own customers' share counts here
            served = s["done"] * (1 - answered) * s["ours"] if s["ready"] else 0.0
            if unit.demand:
                unserved += max(0.0, s["wish"] - served) * DT

            killed = self._remember(unit, t)
            effort = s["done"] * s["own"] / (max(1, s["ready"]) * unit.workers * unit.usual)
            row = {
                "request_rate": total,
                "error_ratio": unit.fail,
                "latency_p95_seconds": unit.answers.quantile(
                    0.95, [x / 1000 for x in self.company.latency_buckets_ms]
                ),
                "cpu_ratio": min(1.0, 0.05 + 0.9 * effort + s["eats"].get("cpu", 0.0))
                if s["ready"]
                else 0.0,
                "memory_ratio": min(0.99, unit.memory + s["eats"].get("memory", 0.0)),
                "busy_worker_ratio": s["used"],
                "disk_ratio": unit.disk,
                "replicas_ready": float(s["ready"]),
                "replicas_wanted": float(unit.wanted(t)),
            }
            for m, v in row.items():
                self.history[u][m].append(v)
            self.errors[u].append(self._causes(unit, s, why, killed, t))
            self._keep(u, unit, t)
        self.harm.append(unserved)
        self.t = t + DT
        self._watch()

    def _hogged(self, u: str, t: float) -> tuple[float, float, dict[str, float]]:
        """``(stalls per request, seconds of one, what the graphs show eaten)``."""
        stalls, long, eats = 0.0, 0.0, {}
        for who, what, size, until in self._hogs:
            if t >= until:
                continue
            hog = self.company.hogs[what]
            n = hog.stalls * size
            n *= 1.0 if who == u else hog.beside * self._together(who, u)
            stalls, long = stalls + n, long + n * hog.seconds
            if who == u:  # the neighbours are slow, and nothing in their own graphs says why
                eats[what] = eats.get(what, 0.0) + (0.9 if what == "cpu" else 0.5) * size
                eats["cpu"] = max(eats.get("cpu", 0.0), {"memory": 0.85, "disk": 0.2}.get(what, 0))
        return stalls, long / stalls if stalls else 0.0, eats

    def _together(self, a: str, b: str) -> float:
        """The part of ``b``'s copies on a machine that also has a copy of ``a``."""
        if not self.company.machines or a.split("@")[1] != b.split("@")[1]:
            return 0.0
        there = self.units[a].machines
        return sum(m in there for m in self.units[b].machines) / len(self.units[b].machines)

    def _keep(self, u: str, unit: _Unit, t: float) -> None:
        """What piles up: a disk that fills, connections a release takes and does not give back."""
        for who, much, until in self._fills:
            if who == u and t < until:
                unit.disk = min(1.0, unit.disk + much * DT / 60)
        leak = unit.flaw(t).connections
        for c, _ in unit.calls:
            if not self._is_database(c):
                continue
            taken = self.units[c].taken
            if t < unit.rolling[1] <= t + DT or (not leak and u in taken):
                taken.pop(u, None)  # a new process holds none of the old one's
            elif leak:
                others = sum(v for k, v in taken.items() if k != u)
                taken[u] = min(1 - others, taken.get(u, 0.0) + leak * DT / 60)

    def _remember(self, unit: _Unit, t: float) -> bool:
        """Memory: a leak fills it, a full one is killed and starts over."""
        leak = unit.flaw(t).leak
        if t < unit.rolling[1] <= t + DT:
            unit.memory = unit.idle_memory
        if not leak:
            unit.memory += (unit.idle_memory - unit.memory) * 0.1
            return False
        unit.memory += leak * DT / 60
        if unit.memory < 1.0:
            return False
        unit.memory = 0.72
        # its copies filled at the same pace, so they go together; one was started a little later
        unit.lost.append((max(1, unit.wanted(t) - 1), t + 90))
        return True

    def _causes(
        self, unit: _Unit, s: dict, why: dict[str, float], killed: bool, t: float
    ) -> list[tuple[str, float]]:
        """The error lines this tick: what the service itself would write, and how many."""
        if not s["ready"]:
            return []  # nothing is running to write anything
        n = s["done"] * DT
        out = []
        flaw = unit.flaw(t)
        if flaw.errors > 0.001:
            out.append((flaw.says, n * flaw.errors))
        if s["refused"]:
            out.append(("TLS handshake error: certificate has expired", n * s["refused"]))
        if s["full"]:
            out.append(("write failed: No space left on device", n * s["full"]))
        for c, lost in why.items():
            if lost > 0.001:
                out.append((unit.seen[c].why, n * lost))
        if s["shed"] > 0:
            said = (
                "too many clients already" if unit.database else "no free worker, request rejected"
            )
            out.append((said, s["shed"] * DT))
        if killed:
            out.append(("container restarted: OOMKilled (exit 137)", 1.0))
        return out

    # ── what watches it ──

    def tool_fault(self, tool: str, unit: str | None = None, t: float | None = None):
        """``(how, since when)`` the tool is broken for this unit, or None."""
        t = self.t if t is None else t
        for name, how, where, start, end in self.tool_faults:
            if name == tool and start <= t < end and where in (None, unit):
                return how, start
        return None

    def watched(self, unit: str) -> bool:
        return unit not in self.company.unwatched

    def _watch(self) -> None:
        for u in self.units:
            if not self.watched(u):
                continue
            blind = self.tool_fault("metrics", u)  # no values arrive: rules see nothing
            for rule in self.company.alerts:
                key = (rule.name, u)
                on = next((f for f in self.firings if f.until is None and _key(f) == key), None)
                bad = not blind and rule.broken(self.history[u][rule.metric][-1])
                if not bad:
                    self._pending.pop(key, None)
                    if on:
                        on.until = self.t
                    continue
                since = self._pending.setdefault(key, self.t)
                if not on and self.t - since >= rule.for_minutes * 60:
                    self.firings.append(Firing(rule, u, self.t))

    def firing(self, t: float | None = None) -> list[Firing]:
        t = self.t if t is None else t
        return [f for f in self.firings if f.since <= t and (f.until is None or t < f.until)]

    def value(self, unit: str, metric: str, t: float | None = None) -> float | None:
        i = self.index(self.t if t is None else t)
        return self.history[unit][metric][i] if i >= 0 else None

    # ── things that happen to it ──

    def strike(self, event: Any) -> None:
        """An event, now — from the scenario's list, or from somebody pressing a button."""
        event.apply(self)
        self.happened.append((self.t, event))

    def surge(self, unit: str, factor: float, lasts: float) -> None:
        self._surges.append((unit, factor, self.t, self.t + lasts))

    def outage(self, external: str, fails: float, slower: float, lasts: float) -> None:
        self._outages.append((external, fails, slower, self.t + lasts))

    def disturb(self, where: str, delay: float, loss: float, lasts: float) -> None:
        """A bad network around one service, or a whole site."""
        self._networks.append((where, delay, loss, self.t + lasts))

    def hog(self, unit: str, what: str, size: float, lasts: float) -> None:
        """Something else on its machines eats their cpu, memory or disk."""
        self._hogs.append((unit, what, size, self.t + lasts))

    def fill(self, unit: str, a_minute: float, lasts: float) -> None:
        self._fills.append((unit, a_minute, self.t + lasts))

    def expire(self, called: str, lasts: float) -> None:
        self._certs.append((called, self.t + lasts))

    def lose_names(self, site: str, part: float, lasts: float) -> None:
        self._names.append((site, part, self.t + lasts))

    def crash(self, unit: str, copies: int, lasts: float) -> None:
        self.units[unit].lost.append((copies, self.t + lasts))

    def release(self, unit: str, version: str | None, flaw: Flaw | None = None) -> None:
        u = self.units[unit]
        self.units[unit].release(version or _next(u.releases[-1].version), self.t, flaw or Flaw())

    # ── things somebody does to it ──

    def act(
        self, operation: str, unit: str, replicas: int | None = None, to: int | None = None
    ) -> Action:
        """Do it now; it takes effect as the company does — not at once. ``to``: which of the
        unit's releases to go back to (default: the version before the one that runs)."""
        u, t = self.units.get(unit), self.t
        if u is None:
            raise ActionRefused(f"no such service here: {unit}")
        undo: dict[str, Any] = {}
        if operation == "restart":
            u.rolling = (t, t + ROLL * max(1, u.wanted(t)))
            u.lost = [(n, min(until, t + ROLL)) for n, until in u.lost]
            self._hogs = [  # the new copies start on other machines
                (who, what, size, min(until, u.rolling[1]) if who == unit else until)
                for who, what, size, until in self._hogs
            ]
            detail = f"{u.wanted(t)} replicas, one at a time"
        elif operation == "rollback":
            now = u.releases[-1]
            # older than the first time this version ran: a second "go back" is not forward again
            first = next(i for i, r in enumerate(u.releases) if r.version == now.version)
            earlier = u.releases[:first]
            if to is not None:
                earlier = u.releases[to : to + 1] if 0 <= to < len(u.releases) else []
            if not earlier:
                raise ActionRefused(f"{unit} has no such earlier release")
            last = earlier[-1]
            u.release(last.version, t, last.flaw)
            undo, detail = {"release": now}, f"{now.version} -> {last.version}"
        elif operation in ("scale", "stop"):
            was = u.copies[-1][1]
            more = math.ceil(max(was, 1) * 1.5) if replicas is None else replicas
            want = 0 if operation == "stop" else more
            if not 0 <= want <= u.spec.replicas * MOST:
                raise ActionRefused(f"{unit} can have 0 to {u.spec.replicas * MOST} replicas")
            u.copies.append((t + (GROW if want > was else 0), want))
            undo, detail = {"copies": was}, f"{was} -> {want} replicas"
        else:
            raise ActionRefused(f"unknown operation {operation!r} (have: {', '.join(OPERATIONS)})")
        done = Action(t, operation, unit, detail, undo)
        self.actions.append(done)
        return done

    def undo(self, unit: str) -> Action:
        last = next((a for a in reversed(self.actions) if a.unit == unit and a.undo), None)
        if last is None:
            raise ActionRefused(f"nothing to undo on {unit}")
        u = self.units[unit]
        if "release" in last.undo:
            u.release(last.undo["release"].version, self.t, last.undo["release"].flaw)
        else:
            u.copies.append((self.t, last.undo["copies"]))
        done = Action(self.t, "undo", unit, f"undo {last.operation}", {})
        last.undo = {}
        self.actions.append(done)
        return done

    # ── the cost ──

    def failed_requests(self, start: float, end: float) -> float:
        a, b = int(start // DT), int(end // DT)
        return sum(self.harm[a:b])


def _key(f: Firing) -> tuple[str, str]:
    return f.rule.name, f.unit


def _next(version: str) -> str:
    major, minor, _ = version.split(".")
    return f"{major}.{int(minor) + 1}.0"
