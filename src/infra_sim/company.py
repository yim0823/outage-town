"""The company, as the YAML file says it. Nothing here moves; :mod:`infra_sim.world` does."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, Literal
from zoneinfo import ZoneInfo

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from infra_sim.words import LANGUAGES, Language, language, say, speaking

TOOLS = ("alerts", "metrics", "logs", "deploys", "tickets")
METRICS = (
    "request_rate",
    "error_ratio",
    "latency_p95_seconds",
    "cpu_ratio",
    "memory_ratio",
    "busy_worker_ratio",  # of a database: its connections in use
    "disk_ratio",
    "replicas_ready",
    "replicas_wanted",
)


class CompanyError(ValueError):
    """The file does not describe a company that can run. The message says what to change."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")  # a misspelt key must not pass as a default


class _Named(_Strict):
    """``name: Orders``, or in both languages: ``name: {ko: 주문, en: Orders}``."""

    name: str  # in the company's own language
    also: dict[Language, str] = {}  # in each language the file gave: for who reads it in another

    def spoken(self, lang: Language | None) -> str:
        return self.also.get(lang, self.name) if lang else self.name


class Site(_Named):
    code: str = ""  # how short names spell it; default: the first three letters of the id
    share: float = Field(1.0, gt=0)  # this site's part of the front doors' requests


class Page(_Strict):
    """One kind of request. A shop's home page makes ten calls and its health check none, so what
    breaks one need not touch the other."""

    share: float = Field(gt=0)  # weight among the service's pages; they need not add up to 1
    calls: dict[str, float] = {}
    at_once: dict[str, float] = {}
    after: dict[str, float] = {}

    _list = field_validator("calls", "at_once", "after", mode="before")(lambda v: _counted(v))


class Service(_Named):
    short: str = ""  # some tools use an abbreviation; default: the id without dashes
    kind: Literal["app", "database"] = "app"  # a database has connections, not workers
    calls: dict[str, float] = {}  # who it calls → how many calls per request, one after another
    at_once: dict[str, float] = {}  # the same, all sent together: only the slowest is waited for
    after: dict[str, float] = {}  # the same, put in a queue: nobody waits for them or misses them
    pages: dict[str, Page] = {}  # instead of ``calls``: several kinds of request, each with its own
    # its questions to X next to everybody's, in time: 0.3 = quick ones (reads, say, where others write)
    weighs: dict[str, float] = {}
    optional: list[str] = []  # called, but the answer goes out without them (ads, a mail)
    rps: float | None = Field(None, gt=0)  # customers' requests per second at a site: a front door
    replicas: int = Field(3, ge=1)
    latency_ms: float = Field(40, gt=0)  # its own work, without the services it calls
    timeout_ms: float = Field(2000, gt=0)  # how long it waits for a service it calls
    retries: int = Field(1, ge=0)
    headroom: float = Field(2.0, gt=1)  # what it can take ÷ what it gets at the busiest hour
    spread: float = Field(0.4, gt=0)  # how much its own time varies: standard deviation ÷ average
    # does a request hold a worker while it waits for the services it calls? True: a thread or a
    # process each (a slow neighbour uses them up). False: Go, Node and the like (it does not).
    blocking: bool = True
    # a front door's customers read what they got before they ask again: seconds between the two.
    # Then a slow shop gets fewer requests. Not given: they come whatever the shop does.
    think_s: float | None = Field(None, ge=0)
    sites: list[str] | None = None  # default: every site

    _list = field_validator("calls", "at_once", "after", mode="before")(lambda v: _counted(v))

    @property
    def kinds(self) -> list[Page]:
        """Its pages, shares adding up to 1. Without any: one page, everything it calls."""
        if not self.pages:
            return [Page(share=1, calls=self.calls, at_once=self.at_once, after=self.after)]
        all_ = sum(p.share for p in self.pages.values())
        return [p.model_copy(update={"share": p.share / all_}) for p in self.pages.values()]

    @property
    def per_request(self) -> dict[str, float]:
        """Who it calls → how many calls per request, over all its pages."""
        out: dict[str, float] = {}
        for page in self.kinds:
            for c, n in [*page.calls.items(), *page.at_once.items(), *page.after.items()]:
                out[c] = out.get(c, 0.0) + page.share * n
        return out


def _counted(v: Any) -> Any:
    return {x: 1.0 for x in v} if isinstance(v, list) else v


class External(_Named):
    """Somebody else's service. It can fail; nobody here can restart it."""

    latency_ms: float = Field(120, gt=0)


class AlertRule(_Named):
    metric: Literal[METRICS]  # type: ignore[valid-type]
    above: float | None = None
    below: float | None = None
    for_minutes: float = Field(3, ge=0)
    severity: str = "page"

    def broken(self, value: float) -> bool:
        return (self.above is not None and value > self.above) or (
            self.below is not None and value < self.below
        )

    @property
    def says(self) -> str:
        return f"{self.metric} {'>' if self.above is not None else '<'} {self.limit:g}"

    @property
    def limit(self) -> float:
        return self.above if self.above is not None else self.below  # type: ignore[return-value]


class Names(_Strict):
    """How each tool spells one service at one site. Words: ``{service}`` ``{service_}`` (dashes as
    underscores) ``{short}`` ``{SHORT}`` ``{name}`` ``{site}`` ``{code}`` ``{CODE}`` ``{site_name}``."""

    alerts: dict[str, str] = {"service": "{short}", "site": "{CODE}"}
    metrics: str = "{code}-{service}"
    logs: dict[str, str] = {"app": "{service_}", "dc": "{site}"}
    deploys: str = "{service}-{code}"
    tickets: str = "{name}-{site_name}"


class Hog(_Strict):
    """What it does to a service when something else eats its machine — this depends on the limits
    and the hardware, so it is the company's to say (or to learn: ``python -m infra_sim compare``)."""

    stalls: float = Field(ge=0)  # per request
    seconds: float = Field(ge=0)  # of one stall
    beside: float = Field(0, ge=0, le=1)  # how much of it the others on the same machine feel


HOGS = {
    "cpu": Hog(stalls=0.05, seconds=0.05),
    "disk": Hog(stalls=0.2, seconds=0.03, beside=0.1),
    "memory": Hog(stalls=0.15, seconds=0.3, beside=0.35),
}


class Company(_Strict):
    company: str
    # what its people speak: its names, its tickets, the words somebody is called with
    language: Language = Field(default_factory=language)
    about: str = ""
    timezone: str = "Asia/Seoul"
    starts: datetime = datetime(2027, 1, 4, 9, 0)
    seed: int = 1
    busiest_hour: float = Field(14, ge=0, lt=24)
    hop_ms: float = Field(0.5, ge=0)  # the network, there and back, between two services
    # machines at each site; services with copies on the same one feel each other's trouble.
    # 0: not told, and nobody shares
    machines: int = Field(0, ge=0)
    # the edges a monitoring tool counts answers between; with them, p95 is as wrong as the tool's
    latency_buckets_ms: list[float] = []
    sites: dict[str, Site]
    services: dict[str, Service]
    externals: dict[str, External] = {}
    names: Names = Names()
    # fitted on public fault injections (docs/LIKENESS.md)
    hogs: dict[Literal["cpu", "disk", "memory"], Hog] = {}
    alerts: list[AlertRule] = [
        AlertRule(name="ErrorRatioHigh", metric="error_ratio", above=0.05),
        AlertRule(name="LatencyHigh", metric="latency_p95_seconds", above=1.0, severity="warn"),
    ]
    unwatched: list[str] = []  # "service@site": nobody attached monitoring to it

    @model_validator(mode="before")
    @classmethod
    def _one_language(cls, data: Any) -> Any:
        """Every name given in two languages → the one this company speaks, the other kept beside."""
        if not isinstance(data, dict):
            return data
        lang = data.get("language") or language()

        def both(v: Any) -> bool:
            return isinstance(v, dict) and bool(v) and set(v) <= set(LANGUAGES)

        def pick(v: dict) -> Any:
            return v.get(lang) or next(iter(v.values()))

        def named(row: Any) -> Any:
            if both(row) or isinstance(row, str):
                row = {"name": row}
            if isinstance(row, dict) and both(row.get("name")):
                row = {**row, "name": pick(row["name"]), "also": row["name"]}
            return row

        data = dict(data)
        if both(data.get("about")):
            data["about"] = pick(data["about"])
        for part in ("sites", "services", "externals"):
            if isinstance(data.get(part), dict):
                data[part] = {k: named(x) for k, x in data[part].items()}
        if isinstance(data.get("alerts"), list):
            data["alerts"] = [named(x) for x in data["alerts"]]
        return data

    # ── who is where ──

    @property
    def units(self) -> list[str]:
        """Every service at every site it runs in, callers before the services they call."""
        return [f"{s}@{site}" for site in self.sites for s in self._order if self.runs(s, site)]

    def runs(self, service: str, site: str) -> bool:
        where = self.services[service].sites
        return where is None or site in where

    @property
    def fronts(self) -> list[str]:
        return [u for u in self.units if self.services[u.split("@")[0]].rps]

    def calls(self, unit: str) -> list[tuple[str, float]]:
        """``(unit or external id, calls per request)`` — a service calls its own site's copy."""
        service, site = unit.split("@")
        return [
            (c if c in self.externals else f"{c}@{site}", n)
            for c, n in self.services[service].per_request.items()
        ]

    def say(self, unit: str, lang: Language | None = None) -> str:
        """ "Seoul Payment", "서울 결제" — or an external's own name."""
        if unit in self.externals:
            return self.externals[unit].spoken(lang)
        service, site = unit.split("@")
        return f"{self.sites[site].spoken(lang)} {self.services[service].spoken(lang)}"

    # ── names ──

    def words(self, unit: str) -> dict[str, str]:
        service, site = unit.split("@")
        spec, place = self.services[service], self.sites[site]
        return {
            "service": service,
            "service_": service.replace("-", "_"),
            "short": spec.short,
            "SHORT": spec.short.upper(),
            "name": spec.name,
            "site": site,
            "code": place.code,
            "CODE": place.code.upper(),
            "site_name": place.name,
        }

    def called(self, tool: str, unit: str) -> Any:
        """What ``tool`` calls this unit: a string, or labels for the tools that use labels."""
        pattern, words = getattr(self.names, tool), self.words(unit)
        if isinstance(pattern, dict):
            return {k: v.format(**words) for k, v in pattern.items()}
        return pattern.format(**words)

    def start(self) -> datetime:
        zone = ZoneInfo(self.timezone)
        return self.starts.replace(tzinfo=zone) if self.starts.tzinfo is None else self.starts

    # ── can it run? ──

    def model_post_init(self, _ctx: Any) -> None:
        for sid, site in self.sites.items():
            site.code = site.code or sid[:3]
        self.hogs = {**HOGS, **self.hogs}
        for sid, service in self.services.items():
            service.short = service.short or sid.replace("-", "")
        problems = self._problems()
        if problems:
            raise CompanyError("\n".join(problems))
        self.__dict__["_order"] = self._sorted()

    def _problems(self) -> list[str]:
        out = []

        def wrong(ko: str, en: str) -> None:
            out.append(say(ko, en, self.language))

        both = set(self.services) & set(self.externals)
        if both:
            wrong(
                f"{sorted(both)}: 서비스와 외부 업체가 같은 id를 씁니다",
                f"{sorted(both)}: a service and a vendor share one id",
            )
        for sid, s in self.services.items():
            if s.pages and (s.calls or s.at_once or s.after):
                wrong(
                    f"services.{sid}: pages를 적었으면 calls·at_once·after는 그 안에 적으세요",
                    f"services.{sid}: with pages, write calls, at_once and after inside each page",
                )
            for c in s.per_request:
                if c not in self.services and c not in self.externals:
                    wrong(
                        f"services.{sid}.calls: '{c}'라는 서비스나 외부 업체가 없습니다",
                        f"services.{sid}.calls: there is no service or vendor '{c}'",
                    )
            for c in s.weighs:
                if c not in s.per_request:
                    wrong(
                        f"services.{sid}.weighs: '{c}'를 호출하지 않습니다",
                        f"services.{sid}.weighs: it does not call '{c}'",
                    )
            for c in s.optional:
                if c not in s.per_request:
                    wrong(
                        f"services.{sid}.optional: '{c}'를 호출하지 않습니다",
                        f"services.{sid}.optional: it does not call '{c}'",
                    )
            for where in s.sites or []:
                if where not in self.sites:
                    wrong(
                        f"services.{sid}.sites: '{where}'라는 사이트가 없습니다",
                        f"services.{sid}.sites: there is no site '{where}'",
                    )
        if not any(s.rps for s in self.services.values()):
            wrong(
                "services: 고객 요청이 들어오는 서비스가 하나는 있어야 합니다 (그 서비스에 rps를 적으세요)",
                "services: at least one service must take customer requests (give it rps)",
            )
        if out:
            return out
        for site in self.sites:
            for sid, s in self.services.items():
                for c in s.per_request if self.runs(sid, site) else []:
                    if c in self.services and not self.runs(c, site):
                        wrong(
                            f"{sid}@{site}가 호출하는 {c}가 {site}에는 없습니다",
                            f"{sid}@{site} calls {c}, which does not run at {site}",
                        )
        try:
            order = self._sorted()
        except CompanyError as exc:
            return [*out, str(exc)]
        if out:
            return out
        self.__dict__["_order"] = order
        reached = {u for front in self.fronts for u in self._below(front)}
        for unit in self.units:
            if unit not in reached:
                wrong(
                    f"{unit}: 요청이 전혀 들어오지 않습니다 (호출하는 서비스가 없습니다)",
                    f"{unit}: no request ever reaches it (nothing calls it)",
                )
        for unit in self.unwatched:
            if unit not in self.units:
                wrong(
                    f"unwatched: '{unit}'가 없습니다 (서비스@사이트로 적으세요)",
                    f"unwatched: there is no '{unit}' (write service@site)",
                )
        for tool in TOOLS:
            seen: dict[str, str] = {}
            for unit in self.units:
                try:
                    name = str(self.called(tool, unit))
                except (KeyError, IndexError, ValueError) as exc:
                    wrong(
                        f"names.{tool}: 쓸 수 없는 변수입니다 ({exc})",
                        f"names.{tool}: unknown variable ({exc})",
                    )
                    break
                if name in seen:
                    wrong(
                        f"names.{tool}: {seen[name]}와 {unit}가 같은 이름 '{name}'이 됩니다",
                        f"names.{tool}: {seen[name]} and {unit} both come out as '{name}'",
                    )
                    break
                seen[name] = unit
        if self.latency_buckets_ms != sorted(set(self.latency_buckets_ms)):
            wrong(
                "latency_buckets_ms: 작은 값부터 겹치지 않게 적으세요",
                "latency_buckets_ms: smallest first, none twice",
            )
        for rule in self.alerts:
            if (rule.above is None) == (rule.below is None):
                wrong(
                    f"alerts.{rule.name}: above와 below 가운데 하나만 적으세요",
                    f"alerts.{rule.name}: give either above or below, one of them",
                )
        try:
            ZoneInfo(self.timezone)
        except (KeyError, ValueError, OSError):
            wrong(
                f"timezone: '{self.timezone}'라는 시간대가 없습니다",
                f"timezone: there is no time zone '{self.timezone}'",
            )
        return out

    def _below(self, unit: str) -> set[str]:
        out, todo = set(), [unit]
        while todo:
            at = todo.pop()
            if at not in out:
                out.add(at)
                todo += [c for c, _ in self.calls(at) if c not in self.externals]
        return out

    def _sorted(self) -> list[str]:
        order: list[str] = []
        state: dict[str, int] = {}

        def visit(sid: str, path: list[str]) -> None:
            if state.get(sid) == 2:
                return
            if state.get(sid) == 1:
                ring = " → ".join([*path, sid])
                raise CompanyError(
                    say(
                        f"서비스가 서로를 돌아가며 부릅니다: {ring}",
                        f"services call each other in a circle: {ring}",
                        self.language,
                    )
                )
            state[sid] = 1
            for c in self.services[sid].per_request:
                if c in self.services:
                    visit(c, [*path, sid])
            state[sid] = 2
            order.append(sid)

        for sid in self.services:
            visit(sid, [])
        return order[::-1]


def read_yaml(path: str | Path) -> dict:
    try:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        why = say("YAML로 읽을 수 없습니다", "not readable as YAML")
        raise CompanyError(f"{path}: {why}: {exc}") from exc
    if not isinstance(data, dict):
        why = say(
            "비어 있거나 '이름: 값' 모양이 아닙니다", "empty, or not in the form 'name: value'"
        )
        raise CompanyError(f"{path}: {why}")
    # x-…: a place to write what several services share once (YAML's own "&name" and "<<: *name")
    return {k: v for k, v in data.items() if not str(k).startswith("x-")}


def explain(exc: ValidationError, lang: Language | None = None) -> str:
    plain = {
        "extra_forbidden": say(
            "없는 키입니다. 철자를 확인하세요", "unknown key, check the spelling", lang
        ),
        "missing": say("필수 항목입니다", "required", lang),
    }
    return "\n".join(
        f"{'.'.join(map(str, e['loc']))}: {plain.get(e['type'], e['msg'])}" for e in exc.errors()
    )


def load_company(path: str | Path, lang: Language | None = None) -> Company:
    """``lang``: run it in this language, whatever the file or this computer says."""
    with speaking(lang):
        data = read_yaml(path)
    try:
        return Company(**(data | ({"language": lang} if lang else {})))
    except ValidationError as exc:
        raise CompanyError(f"{path}\n{explain(exc, lang)}") from exc
