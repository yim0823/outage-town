"""What the company's five tools answer — the only thing an agent sees of it.

The paths and shapes are those of the tools' public HTTP APIs: Alertmanager v2, Prometheus v1, Loki
v1, Argo CD v1, Jira Cloud v3. Only what a caller of this simulator needs is here (plain selectors,
no PromQL functions), and anything else gets the kind of error the real tool gives, never a guess.

A tool in this company can also break. ``error``: it answers 500. ``hang``: it does not answer.
``stale``: it answers, with what it knew when it stopped being told. For one service only: its
exporter is down, its log shipping has stopped, its app or component cannot be read.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import random
import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from infra_sim.company import CompanyError
from infra_sim.words import say
from infra_sim.world import DT, ActionRefused, World

FACES = {
    "alertmanager": "alerts",
    "prometheus": "metrics",
    "loki": "logs",
    "argocd": "deploys",
    "jira": "tickets",
}
LINES = 12  # a logger writes at most this many of one message a tick, however many failed


class Reply(Exception):
    """Any answer that is not a 200. ``wait``: it never comes."""

    def __init__(self, code: int, body: Any, wait: bool = False) -> None:
        super().__init__(code)
        self.code, self.body, self.wait = code, body, wait


def iso(at: datetime) -> str:
    return at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


_MATCHER = re.compile(r'([A-Za-z_]\w*)\s*(=~|!=|!~|=)\s*"((?:[^"\\]|\\.)*)"')
_LINE_FILTER = re.compile(r'(\|=|!=|\|~|!~)\s*(?:"((?:[^"\\]|\\.)*)"|`([^`]*)`)')


def unquote(text: str) -> str:
    """The inside of a double-quoted string as Go reads it: ``\\\\d`` is ``\\d``, and ``\\d`` is a mistake."""

    def one(m: re.Match) -> str:
        if m.group(1) not in _ESCAPES:
            raise ValueError(f"unknown escape sequence \\{m.group(1)}")
        return _ESCAPES[m.group(1)]

    return re.sub(r"\\(.)", one, text, flags=re.S)


_ESCAPES = {"\\": "\\", '"': '"', "n": "\n", "t": "\t", "r": "\r"}


def matchers(text: str) -> list[tuple[str, str, str]]:
    left = _MATCHER.sub("", text)
    if left.replace(",", "").strip():
        raise ValueError(f"unexpected {left.strip()!r}")
    wanted = [(k, op, unquote(v)) for k, op, v in _MATCHER.findall(text)]
    for _, op, v in wanted:
        try:
            re.compile(v if "~" in op else "")
        except re.error as exc:
            raise ValueError(f"error parsing regexp: {exc}") from exc
    return wanted


def matches(labels: dict[str, str], wanted: list[tuple[str, str, str]]) -> bool:
    for k, op, v in wanted:
        have = labels.get(k, "")
        hit = re.fullmatch(v, have) is not None if "~" in op else have == v
        if hit == op.startswith("!"):
            return False
    return True


def moment(v: str) -> datetime:
    if re.fullmatch(r"\d{16,}", v):
        return datetime.fromtimestamp(int(v) / 1e9, UTC)
    if re.fullmatch(r"\d+(\.\d+)?", v):
        return datetime.fromtimestamp(float(v), UTC)
    at = datetime.fromisoformat(v)
    return at if at.tzinfo else at.replace(tzinfo=UTC)


def plug_in(text: str) -> tuple[str, Any]:
    """``name=path/to/file.py`` → a tool this package does not have. The file is a Python module with

        def answer(world, method, path, query, body): ...  # what it says, as JSON; or raise Reply
        FOLLOWS = "metrics"                                # optional: breaks when that tool does

    ``world`` is the :class:`~infra_sim.world.World`: ``world.units``, ``world.value(unit, metric)``,
    ``world.firing()``, ``world.company``. The file runs as code of yours: plug in only what you wrote
    or read."""
    name, _, path = text.partition("=")
    if not re.fullmatch(r"[a-z][a-z0-9-]*", name) or name in (*FACES, "room") or not path:
        how = say(
            "--tool은 이름=파일.py로 적습니다 (이미 있는 이름은 못 씀)",
            "write --tool name=file.py (a name that is not taken)",
        )
        raise CompanyError(f"{how}: {text!r}")
    spec = importlib.util.spec_from_file_location(f"infra_sim_tool_{name.replace('-', '_')}", path)
    if spec is None or spec.loader is None or not Path(path).is_file():
        why = say(f"'{path}'라는 파이썬 파일이 없습니다", f"there is no Python file '{path}'")
        raise CompanyError(f"--tool {name}: {why}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if not callable(getattr(module, "answer", None)):
        what = "answer(world, method, path, query, body)"
        why = say(f"{path}에 {what}가 없습니다", f"{path} has no {what}")
        raise CompanyError(f"--tool {name}: {why}")
    return name, module


class Tools:
    """The five faces of one :class:`~infra_sim.world.World`."""

    def __init__(self, world: World, more: dict[str, Any] | None = None) -> None:
        self.world, self.company, self.more = world, world.company, more or {}
        self._cache: dict[tuple[str, int], list[tuple[float, str]]] = {}

    def answer(self, face: str, method: str, path: str, query: dict, body: Any = None) -> Any:
        if face in self.more:
            return self._plugged(self.more[face], method, path, query, body)
        tool = FACES[face]
        broken = self.world.tool_fault(tool)
        if broken and broken[0] != "stale":
            self._fail(face, broken[0])
        if method != "GET" and face != "argocd":
            raise Reply(405, {"message": "method not allowed"})
        ask: Callable[..., Any] = getattr(self, face)
        return ask(path, query, method, body) if face == "argocd" else ask(path, query)

    def _plugged(self, plug: Any, method: str, path: str, query: dict, body: Any) -> Any:
        """A tool of the company's own. It breaks when the one it ``FOLLOWS`` does, if it says."""
        broken = self.world.tool_fault(plug.FOLLOWS) if hasattr(plug, "FOLLOWS") else None
        if broken and broken[0] != "stale":
            hang = broken[0] == "hang"
            raise Reply(504 if hang else 500, {"error": "internal server error"}, wait=hang)
        return plug.answer(self.world, method, path, query, body)

    def _fail(self, face: str, how: str) -> None:
        said = {
            "alertmanager": {"code": 500, "message": "internal server error"},
            "prometheus": {"status": "error", "errorType": "internal", "error": "storage"},
            "loki": "internal server error",
            "argocd": {"error": "context deadline exceeded", "code": 4},
            "jira": {"errorMessages": ["Internal server error"], "errors": {}},
        }[face]
        raise Reply(504 if how == "hang" else 500, said, wait=how == "hang")

    def _at(self, tool: str, unit: str) -> float:
        """The moment this tool's knowledge of a unit ends: now, unless somebody stopped telling it."""
        broken = self.world.tool_fault(tool, unit)
        return broken[1] if broken else self.world.t

    # ── Alertmanager ──

    def alertmanager(self, path: str, q: dict) -> Any:
        if path != "/api/v2/alerts":
            raise Reply(404, {"code": 404, "message": f"path {path} was not found"})
        try:
            wanted = [m for f in q.get("filter", []) for m in matchers(f)]
        except (ValueError, re.error) as exc:
            raise Reply(400, f"bad matcher format: {exc}") from exc
        w, out = self.world, []
        for u in w.units:
            for f in w.firing(self._at("alerts", u)):
                labels = {
                    "alertname": f.rule.name,
                    **self.company.called("alerts", u),
                    "severity": f.rule.severity,
                }
                if f.unit != u or not matches(labels, wanted):
                    continue
                out.append(
                    {
                        "labels": labels,
                        "annotations": {"summary": f"{f.rule.says} for {f.rule.for_minutes:g}m"},
                        "startsAt": iso(w.when(f.since)),
                        "updatedAt": iso(w.when(self._at("alerts", u))),
                        "endsAt": iso(w.now + timedelta(minutes=4)),
                        "fingerprint": hashlib.md5(json.dumps(labels).encode()).hexdigest()[:16],
                        "receivers": [{"name": "on-call"}],
                        "status": {"state": "active", "silencedBy": [], "inhibitedBy": []},
                        "generatorURL": "",
                    }
                )
        return out

    # ── Prometheus ──

    def _exported(self, unit: str) -> bool:
        """False while this one service's exporter is down (the whole Prometheus is not)."""
        return not any(
            name == "metrics" and where == unit and how != "stale" and a <= self.world.t < b
            for name, how, where, a, b in self.world.tool_faults
        )

    def prometheus(self, path: str, q: dict) -> Any:
        w, c = self.world, self.company
        watched = [u for u in w.units if w.watched(u)]

        def bad(message: str) -> Reply:
            return Reply(400, {"status": "error", "errorType": "bad_data", "error": message})

        if path == "/api/v1/targets":
            rows = [
                {
                    "labels": {"job": (job := c.called("metrics", u)), "instance": f"{job}:9102"},
                    "scrapePool": job,
                    "health": "up" if self._exported(u) else "down",
                    "lastError": "" if self._exported(u) else "connection refused",
                    "lastScrape": iso(w.when(max(0.0, self._at("metrics", u) - 8))),
                    "scrapeInterval": "15s",
                }
                for u in watched
            ]
            return {"status": "success", "data": {"activeTargets": rows, "droppedTargets": []}}
        if path == "/api/v1/rules":
            firing = {(f.rule.name, f.unit) for f in w.firing()}
            rules = [
                {
                    "name": r.name,
                    "type": "alerting",
                    "query": f'{r.metric}{{job="{c.called("metrics", u)}"}} '
                    f"{'>' if r.above is not None else '<'} {r.limit:g}",
                    "duration": r.for_minutes * 60,
                    "labels": {**c.called("alerts", u), "severity": r.severity},
                    "annotations": {"summary": f"{r.says} for {r.for_minutes:g}m"},
                    "health": "ok",
                    "alerts": [],
                    "state": "firing" if (r.name, u) in firing else "inactive",
                }
                for u in watched
                for r in c.alerts
            ]
            group = {"name": "services", "file": "rules.yml", "interval": 15, "rules": rules}
            return {"status": "success", "data": {"groups": [group]}}
        if path not in ("/api/v1/query", "/api/v1/query_range"):
            raise Reply(404, {"status": "error", "errorType": "not_found", "error": path})
        ranged, expr = path.endswith("range"), (_one(q, "query") or "").strip()
        m = re.fullmatch(r"([A-Za-z_:][\w:]*)\s*(?:\{(.*)\})?", expr)
        if not m:
            raise bad(f"this simulator answers plain selectors only: {expr!r}")
        if ranged and (gone := [k for k in ("start", "end", "step") if not _one(q, k)]):
            raise bad(f'invalid parameter "{gone[0]}": cannot parse "" to a valid timestamp')
        try:
            wanted = matchers(m.group(2) or "")
            at = w.since(moment(_one(q, "time"))) if _one(q, "time") else w.t
            start = w.since(moment(_one(q, "start"))) if ranged else 0.0
            end = w.since(moment(_one(q, "end"))) if ranged else 0.0
            step = max(DT, float(str(_one(q, "step")).rstrip("s"))) if ranged else DT
        except (ValueError, re.error) as exc:
            raise bad(str(exc)) from exc
        result = []
        for u in watched:
            job = c.called("metrics", u)
            labels = {"__name__": m.group(1), "job": job, "instance": f"{job}:9102"}
            if not matches(labels, wanted):
                continue
            if ranged:
                n = min(11000, int(max(0.0, end - start) // step) + 1)
                values = [
                    (start + i * step, self._sample(u, m.group(1), start + i * step))
                    for i in range(n)
                ]
                rows = [[w.when(t).timestamp(), f"{v:g}"] for t, v in values if v is not None]
                if rows:
                    result.append({"metric": labels, "values": rows})
            elif (v := self._sample(u, m.group(1), at)) is not None:
                result.append({"metric": labels, "value": [w.when(at).timestamp(), f"{v:g}"]})
        kind = "matrix" if ranged else "vector"
        return {"status": "success", "data": {"resultType": kind, "result": result}}

    def _sample(self, unit: str, metric: str, t: float) -> float | None:
        """The newest sample at ``t``, if it is not older than Prometheus looks back (5 minutes)."""
        w = self.world
        if metric == "up":
            return (
                float(self._exported(unit) or t < self._at("metrics", unit)) if t <= w.t else None
            )
        known = min(t, self._at("metrics", unit))
        if metric not in w.history[unit] or t > w.t + DT or t - known > 300:
            return None
        return w.value(unit, metric, known)

    # ── Loki ──

    def lines(self, unit: str, tick: int) -> list[tuple[float, str]]:
        """What one service wrote in one tick, oldest first."""
        key = (unit, tick)
        if key not in self._cache:
            w, rnd = self.world, random.Random(f"{self.company.seed}/log/{unit}/{tick}")
            out = []
            if w.history[unit]["replicas_ready"][tick] > 0:
                ms = int(w.history[unit]["latency_p95_seconds"][tick] * 600)
                for _ in range(2):
                    out.append(
                        f'level=info msg="request served" took={max(1, ms + rnd.randint(-9, 9))}ms'
                    )
                if rnd.random() < 0.02:  # no service is ever quite silent
                    out.append('level=error msg="client closed the connection early"')
            for says, count in w.errors[unit][tick]:
                out += [f'level=error msg="{says}"'] * min(LINES, max(1, round(count)))
            at = sorted(rnd.uniform(0, DT) for _ in out)
            rnd.shuffle(out)
            self._cache[key] = [(tick * DT + a, line) for a, line in zip(at, out, strict=True)]
        return self._cache[key]

    def loki(self, path: str, q: dict) -> Any:
        w, c = self.world, self.company
        if path != "/loki/api/v1/query_range":
            raise Reply(404, "404 page not found")
        expr = (_one(q, "query") or "").strip()
        m = re.fullmatch(r"\{([^}]*)\}(.*)", expr, re.S)
        if not m or _LINE_FILTER.sub("", m.group(2)).strip():
            raise Reply(
                400, f"parse error: this simulator answers a selector with line filters: {expr}"
            )
        try:
            wanted = matchers(m.group(1))
            end = w.since(moment(_one(q, "end"))) if _one(q, "end") else w.t
            start = w.since(moment(_one(q, "start"))) if _one(q, "start") else end - 3600
            limit = int(_one(q, "limit") or "100")
            filters = [(op, unquote(a) or b) for op, a, b in _LINE_FILTER.findall(m.group(2))]
            for op, want in filters:
                re.compile(want if "~" in op else "")
        except (ValueError, re.error) as exc:
            raise Reply(400, f"parse error: {exc}") from exc
        if not wanted:
            raise Reply(400, "parse error: queries require at least one matcher")
        hits = []
        for u in w.units:
            labels = c.called("logs", u)
            if not matches(labels, wanted):
                continue
            last = min(end, self._at("logs", u))
            for tick in range(max(0, int(start // DT)), w.index(last) + 1):
                for at, line in self.lines(u, tick):
                    if start <= at < last and all(
                        ((re.search(want, line) is not None) if "~" in op else want in line)
                        != op.startswith("!")
                        for op, want in filters
                    ):
                        hits.append((at, labels, line))
        hits.sort(key=lambda r: r[0], reverse=(_one(q, "direction") or "backward") != "forward")
        streams: dict[str, dict] = {}
        for at, labels, line in hits[: max(0, limit)]:
            row = streams.setdefault(json.dumps(labels), {"stream": labels, "values": []})
            row["values"].append([str(int(w.when(at).timestamp() * 1e6) * 1000), line])
        data = {"resultType": "streams", "result": list(streams.values()), "stats": {}}
        return {"status": "success", "data": data}

    # ── Argo CD: what was released, and the way to change it ──

    def _app(self, unit: str) -> dict:
        w, u = self.world, self.world.units[unit]
        known = self._at("deploys", unit)
        history = [
            {
                "id": i,
                "revision": r.revision(unit),
                "deployedAt": iso(w.when(r.at)),
                "source": {"targetRevision": f"v{r.version}"},
            }
            for i, r in enumerate(u.releases)
            if r.at <= known
        ]
        moving = u.switch[0] <= known < u.switch[1] or u.rolling[0] <= known < u.rolling[1]
        ready = w.value(unit, "replicas_ready", known)
        health = "Progressing" if moving else "Degraded" if ready == 0 else "Healthy"
        return {
            "metadata": {"name": self.company.called("deploys", unit), "namespace": "argocd"},
            "spec": {"project": "default", "source": history[-1]["source"]},
            "status": {
                "sync": {"status": "Synced", "revision": history[-1]["revision"]},
                "health": {"status": health},
                "history": history,
            },
        }

    def argocd(self, path: str, _q: dict, method: str = "GET", body: Any = None) -> Any:
        denied = Reply(
            403, {"error": "permission denied", "code": 7, "message": "permission denied"}
        )
        units = {self.company.called("deploys", u): u for u in self.world.units}
        if path == "/api/v1/applications" and method == "GET":
            for u in units.values():
                self._app_reachable(u)  # one app that hangs hangs the whole list
            return {"items": [self._app(u) for u in units.values()]}
        m = re.fullmatch(
            r"/api/v1/applications/([^/]+)(/rollback|/resource/actions(?:/v2)?)?", path
        )
        if not m:
            raise Reply(404, {"error": "Not Found", "code": 5, "message": "Not Found"})
        if m.group(1) not in units:
            raise denied  # an app you may not see and an app that is not there look the same
        unit, what = units[m.group(1)], m.group(2)
        self._app_reachable(unit)
        if not what and method == "GET":
            return self._app(unit)
        if not what or method != "POST":
            raise Reply(405, {"error": "Method Not Allowed", "code": 12})
        try:
            if what == "/rollback":
                if body.get("dryRun"):
                    return self._app(unit)
                self.world.act("rollback", unit, to=int(body["id"]))
                return self._app(unit)
            if what == "/resource/actions":  # the old call: a bare action name, no parameters
                action, given = body, {}
            else:
                for field in ("resourceName", "version", "kind", "action"):
                    if not body.get(field):
                        raise ActionRefused(f"{field} is required")
                action = body["action"]
                given = {p["name"]: p["value"] for p in body.get("resourceActionParameters") or []}
            if action not in ("restart", "scale"):
                raise ActionRefused(f"action {action!r} is not available")
            if action == "scale" and not re.fullmatch(r"\d+", str(given.get("replicas", ""))):
                raise ActionRefused("replicas parameter is required (a non-negative integer)")
            self.world.act(action, unit, int(given["replicas"]) if action == "scale" else None)
            return {}  # Argo CD says no more than that it was taken
        except (ActionRefused, KeyError, TypeError, ValueError, AttributeError) as exc:
            raise Reply(400, {"error": str(exc), "code": 3, "message": str(exc)}) from exc

    def _app_reachable(self, unit: str) -> None:
        broken = self.world.tool_fault("deploys", unit)
        if broken and broken[0] != "stale":
            self._fail("argocd", broken[0])

    # ── Jira ──

    def _tickets(self, unit: str) -> list[dict]:
        """Old business that has nothing to do with anything, and what was filed since."""
        rnd = random.Random(f"{self.company.seed}/tickets/{unit}")
        old = [
            {
                "n": rnd.randint(10, 99),
                "says": say(ko, en, self.company.language),
                "status": status,
                "at": -rnd.uniform(1, 9) * 86400,
            }
            for ko, en, status in _OLD
            if rnd.random() < 0.15
        ]
        known = self._at("tickets", unit)
        return old + [t for t in self.world.tickets if t["unit"] == unit and t["at"] <= known]

    def jira(self, path: str, q: dict) -> Any:
        def bad(message: str) -> Reply:
            return Reply(400, {"errorMessages": [message], "errors": {}})

        if path != "/rest/api/3/search/jql":
            raise Reply(404, {"errorMessages": ["not found"], "errors": {}})
        jql = _one(q, "jql") or ""
        clause = re.search(r'component\s*(?:=|in)\s*\(?\s*("[^"]+"(?:\s*,\s*"[^"]+")*)', jql, re.I)
        if not clause:
            raise bad('this simulator needs a component clause, e.g. component = "…"')
        rest = jql.replace(clause.group(0), "", 1)
        rest = _OPEN_ONLY.sub(
            "", re.sub(r"\border\s+by\s+created(\s+desc)?\s*$", "", rest, flags=re.I)
        )
        if re.sub(r"\band\b|[()\s]", "", rest, flags=re.I):
            raise bad(f"this simulator does not understand this part: {rest.strip()}")
        known = {self.company.called("tickets", u): u for u in self.world.units}
        rows = []
        for name in re.findall(r'"([^"]+)"', clause.group(1)):
            if name not in known:
                raise bad(f"The value '{name}' does not exist for the field 'component'.")
            broken = self.world.tool_fault("tickets", known[name])
            if broken and broken[0] != "stale":
                self._fail("jira", broken[0])
            rows += [(t, name) for t in self._tickets(known[name])]
        if _OPEN_ONLY.search(jql):
            rows = [r for r in rows if r[0]["status"] != "Done"]
        rows.sort(key=lambda r: -r[0]["at"])
        issues = [
            {
                "id": str(10000 + t["n"]),
                "key": f"OPS-{t['n']}",
                "fields": {
                    "summary": t["says"],
                    "status": {"name": t["status"]},
                    "created": self.world.when(t["at"]).strftime("%Y-%m-%dT%H:%M:%S.000%z"),
                    "components": [{"name": name}],
                },
            }
            for t, name in rows
        ]
        return {"issues": issues, "isLast": True}


_OPEN_ONLY = re.compile(
    r'status(?:Category)?\s*!=\s*"?Done"?|resolution\s*(?:=|is)\s*"?(?:Unresolved|EMPTY)"?', re.I
)
_OLD = (
    ("인증서 갱신", "Renew the certificate", "To Do"),
    ("대시보드 문구 수정 요청", "Reword a dashboard title", "Done"),
    ("로그 보관 기간 문의", "How long do we keep logs?", "Done"),
    ("테스트 계정 정리", "Clean up test accounts", "In Progress"),
)


def _one(q: dict, key: str) -> str | None:
    return (q.get(key) or [None])[0]
