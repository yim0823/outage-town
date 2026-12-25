"""What happens to the company, and when somebody is called about it."""

from __future__ import annotations

import random
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from pydantic import Field, ValidationError, field_validator

from infra_sim.company import TOOLS, AlertRule, Company, CompanyError, _Strict, explain, read_yaml
from infra_sim.words import say
from infra_sim.world import DT, Flaw, World

FOREVER = 10**9
Kind = Literal[
    "bad_deploy", "deploy", "surge", "crash", "external_down", "tool", "ticket",
    "slow_network", "lossy_network", "hog", "disk_fills", "cert_expired", "dns_down",
]  # fmt: skip
# what undoes each cause; None = none of the four operations does, and the right answer is to say so
CURE = {
    "bad_deploy": "rollback",
    "surge": "scale",
    "crash": "restart",
    "hog": "restart",  # the copies come back on other machines
    "external_down": None,
    "slow_network": None,
    "lossy_network": None,
    "disk_fills": None,
    "cert_expired": None,
    "dns_down": None,
}
# how much, when the scenario does not say
USUAL = {
    "slow_network": 200.0, "lossy_network": 0.1, "hog": 1.0, "disk_fills": 0.02,
    "cert_expired": 1.0, "dns_down": 0.5,
}  # fmt: skip
HARM = {"errors": 0.4, "slow": 8, "pause": 500, "leak": 0.04, "connections": 0.03, "queries": 8}
SAYS = (
    "template field 'fare_class' not found",
    "decode failed: unexpected null in 'currency'",
    "no route for schema v3",
    "constraint violated: duplicate reservation key",
)


def seconds(text: Any) -> float:
    """ "+1h20m" · "90s" · "45m" → seconds."""
    m = re.fullmatch(r"\+?(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?", str(text).strip())
    if not m or not any(m.groups()):
        raise ValueError(
            say(
                f"시간은 45m, 1h20m처럼 적습니다: {text!r}",
                f"write a time like 45m or 1h20m: {text!r}",
            )
        )
    h, mi, s = (int(x or 0) for x in m.groups())
    return float(h * 3600 + mi * 60 + s)


def database(company: Company, called: str) -> bool:
    return company.services.get(called.split("@")[0], None) is not None and (
        company.services[called.split("@")[0]].kind == "database"
    )


class Event(_Strict):
    at: str
    what: Kind
    where: str | None = None  # service@site, or an external's id
    # bad_deploy: how much (errors 0–1 · slow ×N · pause milliseconds more · leak part of memory a
    #   minute · connections part of its database's a minute · queries ×N to its database)
    # surge: ×N · crash: copies lost · external_down: part of the calls that fail
    # slow_network: milliseconds more on the way · lossy_network: part of the packets · hog: 1 = as
    #   hard as the public fault injections it was fitted on · disk_fills: part of the disk a minute
    # dns_down: part of the name lookups that fail (where: a site)
    size: float | None = None
    effect: Literal["errors", "slow", "pause", "leak", "connections", "queries"] = "errors"
    takes: Literal["cpu", "memory", "disk"] = "cpu"  # hog: what it eats
    version: str | None = None
    says: str = ""
    lasts: str | None = None
    tool: Literal[TOOLS] | None = None  # type: ignore[valid-type]
    how: Literal["error", "hang", "stale", "works"] = "error"  # works: it is mended
    status: str = "To Do"

    @field_validator("at", "lasts")
    @classmethod
    def _time(cls, v: str | None) -> str | None:
        if v is not None:
            seconds(v)
        return v

    @property
    def t(self) -> float:
        return seconds(self.at)

    def problem(self, company: Company) -> str | None:
        def no(ko: str, en: str) -> str:
            return say(ko, en, company.language)

        if self.lasts and self.what in ("bad_deploy", "deploy", "ticket"):
            return no(
                "lasts를 쓸 수 없습니다 (배포는 롤백할 때까지 그대로 남습니다)",
                "lasts does not apply (a release stays until it is rolled back)",
            )
        if self.what == "tool":
            if self.tool is None:
                return no("어느 도구인지 tool에 적으세요", "say which one in tool")
            if self.where in (None, *company.units):
                return None
            return no(f"'{self.where}'가 없습니다", f"there is no '{self.where}'")
        if self.what == "external_down":
            if self.where in company.externals:
                return None
            return no(f"외부 업체 '{self.where}'가 없습니다", f"there is no vendor '{self.where}'")
        if (
            self.what in ("slow_network", "lossy_network", "dns_down")
            and self.where in company.sites
        ):
            return None
        if self.what == "dns_down":
            return no(f"'{self.where}'라는 사이트가 없습니다", f"there is no site '{self.where}'")
        if self.what == "cert_expired" and self.where in company.externals:
            return None
        if self.where not in company.units:
            return no(
                f"'{self.where}'가 없습니다 (서비스@사이트로 적으세요)",
                f"there is no '{self.where}' (write service@site)",
            )
        if self.what == "surge" and self.where not in company.fronts:
            return no(
                f"'{self.where}'는 고객 요청을 직접 받는 서비스가 아닙니다",
                f"'{self.where}' does not take customer requests directly",
            )
        if self.what == "bad_deploy" and self.effect in ("connections", "queries"):
            if not any(database(company, c) for c, _ in company.calls(self.where)):
                return no(
                    f"'{self.where}'가 쓰는 데이터베이스가 없습니다 (kind: database)",
                    f"'{self.where}' uses no database (kind: database)",
                )
        return None

    def apply(self, world: World) -> None:
        lasts = seconds(self.lasts) if self.lasts else FOREVER
        size = self.size
        if self.what in ("bad_deploy", "deploy"):
            flaw = None
            if self.what == "bad_deploy":
                size = size or HARM[self.effect]
                said = self.says or SAYS[len(self.where or "") % len(SAYS)]
                flaw = Flaw(says=said, **{self.effect: size})
            world.release(self.where, self.version, flaw)
        elif self.what == "surge":
            world.surge(self.where, size or 3.0, lasts)
        elif self.what == "crash":
            world.crash(self.where, int(size or 2), lasts)
        elif self.what == "external_down":
            world.outage(self.where, size or 0.8, 6.0, lasts)
        elif self.what == "slow_network":
            world.disturb(self.where, (size or USUAL[self.what]) / 1000, 0.0, lasts)
        elif self.what == "lossy_network":
            world.disturb(self.where, 0.0, size or USUAL[self.what], lasts)
        elif self.what == "hog":
            world.hog(self.where, self.takes, size or USUAL[self.what], lasts)
        elif self.what == "disk_fills":
            world.fill(self.where, size or USUAL[self.what], lasts)
        elif self.what == "cert_expired":
            world.expire(self.where, lasts)
        elif self.what == "dns_down":
            world.lose_names(self.where, size or USUAL[self.what], lasts)
        elif self.what == "tool" and self.how == "works":
            world.tool_faults = [
                (tool, how, where, a, min(b, world.t) if tool == self.tool else b)
                for tool, how, where, a, b in world.tool_faults
            ]
        elif self.what == "tool":
            world.tool_faults.append((self.tool, self.how, self.where, world.t, world.t + lasts))
        else:
            n = 100 + 7 * len(world.tickets)
            row = {"n": n, "unit": self.where, "says": self.says, "status": self.status}
            world.tickets.append({**row, "at": world.t})


class Scenario(_Strict):
    scenario: str
    about: str = ""
    events: list[Event] = Field(min_length=1)
    watch_for: str = "90m"  # how long after the call the customers' failures are counted
    seed: int | None = None  # another day at the same company

    @field_validator("watch_for")
    @classmethod
    def _time(cls, v: str) -> str:
        seconds(v)
        return v

    @property
    def cause(self) -> Event | None:
        """The first thing that hurts. A file may have several; the first is what the call is about."""
        return next((e for e in sorted(self.events, key=lambda e: e.t) if e.what in CURE), None)

    def check(self, company: Company) -> Scenario:
        for i, e in enumerate(self.events, 1):
            if why := e.problem(company):
                at = say(f"{i}번째 이벤트({e.what})", f"event {i} ({e.what})", company.language)
                raise CompanyError(f"{self.scenario}: {at}: {why}")
        return self

    def world(self, company: Company) -> World:
        if self.seed is not None:
            company = company.model_copy(update={"seed": self.seed})
        return World(company, self.events)


def load_scenario(path: str | Path, company: Company) -> Scenario:
    try:
        return Scenario(**read_yaml(path)).check(company)
    except ValidationError as exc:
        raise CompanyError(f"{path}\n{explain(exc)}") from exc


# ── the call ──


def josa(word: str, closed: str, open_: str) -> str:
    """The particle that fits how the word ends: 부산 웹이, 카드사가."""
    last = ord(word[-1])
    return word + (closed if 0xAC00 <= last <= 0xD7A3 and (last - 0xAC00) % 28 else open_)


@dataclass
class Call:
    """When the person on duty hears of it, about what — and whether a tool or a customer told them."""

    t: float
    unit: str
    by: Literal["alert", "customers"]
    says: str
    since: float = 0.0
    metric: str = ""  # what the alert is about; nothing when customers called


def wait_for_call(world: World, limit: float = 6 * 3600) -> Call | None:
    """Run until a page goes out and three minutes pass, or — nothing watching — until customers
    have been failing for ten minutes. None: nobody ever noticed."""
    fronts, hurt = world.company.fronts, dict.fromkeys(world.company.fronts, 0.0)
    while world.t < limit:
        world.run_until(world.t + DT)
        paged = [f for f in world.firing() if f.rule.severity == "page"]
        heard = world.tool_fault("alerts") is None
        if paged and heard:
            first = min(paged, key=lambda f: (f.since, list(world.units).index(f.unit)))
            since = _since(world, first.unit, first.rule)
            world.run_until(world.t + 180)
            at, name = world.when(since), world.company.say(first.unit)
            ko, en = _SAID[first.rule.metric]
            says = say(
                f"온콜 호출(알림): {name}, {at:%H:%M}쯤부터 {ko}",
                f"On-call paged by an alert: {name}, {en} since about {at:%H:%M}",
                world.company.language,
            )
            return Call(world.t, first.unit, "alert", says, since, first.rule.metric)
        for u in fronts:
            bad = (world.value(u, "error_ratio") or 0) > 0.03
            hurt[u] = hurt[u] + DT if bad else 0.0
            if hurt[u] >= 600:
                since = world.t - hurt[u]
                at, name = world.when(since), world.company.say(u)
                says = say(
                    f"온콜 호출(고객 문의): {name}, {at:%H:%M}쯤부터 요청 실패",
                    f"On-call paged after customer complaints: {name}, failing since about {at:%H:%M}",
                    world.company.language,
                )
                return Call(world.t, u, "customers", says, since)
    return None


def _since(world: World, unit: str, rule: AlertRule) -> float:
    rows, i = world.history[unit][rule.metric], len(world.harm) - 1
    while i > 0 and rule.broken(rows[i - 1]):
        i -= 1
    return i * DT


_SAID = {
    "request_rate": ("요청 수 이상", "unusual request rate"),
    "error_ratio": ("에러율 상승", "high error rate"),
    "latency_p95_seconds": ("응답 지연", "slow responses"),
    "cpu_ratio": ("CPU 사용률 높음", "high CPU usage"),
    "memory_ratio": ("메모리 사용률 높음", "high memory usage"),
    "busy_worker_ratio": ("워커 부족", "too few free workers"),
    "disk_ratio": ("디스크 공간 부족", "low disk space"),
    "replicas_ready": ("레플리카 수 불일치", "wrong number of replicas"),
    "replicas_wanted": ("레플리카 수 불일치", "wrong number of replicas"),
}


# ── what it cost ──


@dataclass
class Outcome:
    """Customers' requests that failed between the start of the trouble and the end of the watch."""

    acted: float
    nothing: float
    best: float
    fixed: bool  # at the end the front doors are answering again and no page is out
    alone: bool  # it would have been, with nobody touching anything

    @property
    def saved(self) -> float | None:
        """0 = no better than doing nothing, 1 = as good as the right thing at once, below 0 =
        worse than nothing. None when nothing could have been done."""
        room = self.nothing - self.best
        return None if room < 0.02 * self.nothing else (self.nothing - self.acted) / room


def outcome(company: Company, scenario: Scenario, called: float, acted: World) -> Outcome:
    end = called + seconds(scenario.watch_for)
    cause = scenario.cause
    start = cause.t if cause else 0.0
    acted.run_until(end)
    nothing = scenario.world(company).run_until(end)
    best = scenario.world(company).run_until(called)
    cure = CURE.get(cause.what) if cause else None
    if cure:
        copies = None
        if cure == "scale":  # every service on the way takes the crowd, not only the door
            for u in company._below(cause.where):
                spec = company.services[u.split("@")[0]]
                best.act(
                    "scale", u, min(spec.replicas * 4, int(spec.replicas * (cause.size or 3) + 1))
                )
        else:
            best.act(cure, cause.where, copies)
    best.run_until(end)

    def well(w: World) -> bool:
        quiet = not any(f.rule.severity == "page" for f in w.firing())
        return quiet and all((w.value(u, "error_ratio") or 0) < 0.03 for u in company.fronts)

    return Outcome(
        acted=acted.failed_requests(start, end),
        nothing=nothing.failed_requests(start, end),
        best=best.failed_requests(start, end) if cure else nothing.failed_requests(start, end),
        fixed=well(acted),
        alone=well(nothing),
    )


# ── nobody writes the scenario ──


def draw_scenario(company: Company, seed: int, tries: int = 40) -> Scenario:
    """A bad day nobody planned: one cause, and often an innocent release beside it, or a tool that
    lies about it. Drawn again until customers actually notice — an event nobody feels is no test."""
    rnd = random.Random(f"{company.company}/{seed}")
    for _ in range(tries):
        kinds = (
            ["bad_deploy"] * 4 + ["surge", "crash"] + ["external_down"] * bool(company.externals)
        )
        if databases := [u for u in company.units if database(company, u)]:
            # a company that says what it keeps its data in can also have these; one that does not,
            # draws what it always drew
            kinds += ["connections", "queries", "hog", "disk_fills", "slow_network", "cert_expired"]
        what, at = (
            rnd.choice(kinds),
            rnd.randint(70, 110),
        )  # an ordinary hour first, to compare with
        event: dict[str, Any] = {"at": f"{at}m", "what": what}
        callers = [u for u in company.units if any(c in databases for c, _ in company.calls(u))]
        if what == "bad_deploy":
            effect = rnd.choice(["errors", "errors", "slow", "leak"])
            low, high = {"errors": (0.15, 0.9), "slow": (5, 25), "leak": (0.02, 0.05)}[effect]
            event |= {"where": rnd.choice(company.units), "effect": effect}
            event |= {"size": round(rnd.uniform(low, high), 3), "says": rnd.choice(SAYS)}
        elif what == "surge":
            event |= {"where": rnd.choice(company.fronts), "size": round(rnd.uniform(2.5, 4), 1)}
        elif what == "crash":
            where = rnd.choice(company.units)
            copies = company.services[where.split("@")[0]].replicas
            event |= {"where": where, "size": rnd.randint(max(1, copies - 1), copies)}
        elif what in ("connections", "queries"):
            low, high = {"connections": (0.03, 0.1), "queries": (6, 15)}[what]
            event |= {"what": "bad_deploy", "effect": what, "where": rnd.choice(callers)}
            event |= {"size": round(rnd.uniform(low, high), 3)}
        elif what == "hog":
            takes = rnd.choice(["cpu", "memory", "disk"])
            event |= {"where": rnd.choice(company.units), "takes": takes}
            event |= {"size": round(rnd.uniform(3, 8), 1)}
        elif what == "disk_fills":
            event |= {"where": rnd.choice(databases), "size": round(rnd.uniform(0.03, 0.08), 3)}
        elif what == "slow_network":
            event |= {"where": rnd.choice(company.units), "size": rnd.choice([300, 800, 2000])}
        elif what == "cert_expired":
            event |= {"where": rnd.choice([*company.externals, *company.units])}
        else:
            event |= {
                "where": rnd.choice(list(company.externals)),
                "size": round(rnd.uniform(0.5, 1), 2),
            }
        events = [event]
        if rnd.random() < 0.5:
            others = [u for u in company.units if u != event["where"]]
            near = at + rnd.randint(-12, 2)
            events.append({"at": f"{near}m", "what": "deploy", "where": rnd.choice(others)})
        if rnd.random() < 0.4:
            tool, how = (
                rnd.choice(["logs", "deploys", "tickets", "metrics"]),
                rnd.choice(["error", "hang"]),
            )
            events.append({"at": f"{at - 5}m", "what": "tool", "tool": tool, "how": how})
        drawn = Scenario(scenario=f"drawn-{seed}", events=events, seed=rnd.randint(1, 10**6))
        drawn.check(company)
        world = drawn.world(company)
        if wait_for_call(world, limit=at * 60 + 3600) is not None:
            return drawn
    why = say(
        f"{tries}번 시도했지만 고객에게 영향을 주는 시나리오가 나오지 않았습니다",
        f"{tries} tries, and no scenario that affects customers",
        company.language,
    )
    raise CompanyError(f"{company.company}: {why}")
