"""The company running in front of you: a clock, five tools on local ports, and a control room.

The control room is the operator's side. It knows everything (what really happened, what it cost)
and can make things happen. The tools are the agent's side, and know only what tools know.
"""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from pydantic import ValidationError

from infra_sim.company import AlertRule, Company, explain
from infra_sim.scenario import USUAL, Call, Event, Scenario, josa, wait_for_call
from infra_sim.tools import FACES, Reply, Tools
from infra_sim.words import LANGUAGES, Language, say
from infra_sim.world import DT, ActionRefused, World

PAGE = Path(__file__).with_name("page.html")
TRAIL = 240  # ticks of history the control room draws: an hour
A_PERSON = "a person"  # who answered in the control room; the name is said in the reader's language


class Live:
    """A world with a clock. Beside it runs its twin: the same company, the same bad luck, and
    nobody lifting a finger — so what the actions were worth is a number, not an opinion."""

    def __init__(
        self,
        company: Company,
        scenario: Scenario | None = None,
        speed: float = 1.0,
        more: dict[str, Any] | None = None,
    ) -> None:
        """``more``: tools of the company's own, name → :func:`infra_sim.tools.plug_in`."""
        self.company, self.scenario, self.more = company, scenario, more or {}
        self.lock = threading.RLock()
        self.speed = speed
        self.reset()

    def reset(self) -> None:
        with self.lock:
            make = self.scenario.world if self.scenario else World
            self.world, self.untouched = make(self.company), make(self.company)
            self.company = self.world.company  # a scenario may bring its own seed
            self.tools = Tools(self.world, self.more)
            self.notes: list[dict[str, Any]] = []
            self.asked: list[dict[str, Any]] = []
            self._from, self._at = time.monotonic(), 0.0

    # ── time ──

    def catch_up(self) -> float:
        """Bring both worlds to the clock."""
        with self.lock:
            now = self._at + (time.monotonic() - self._from) * self.speed
            self.world.run_until(now)
            self.untouched.run_until(now)
            return now

    def set_speed(self, speed: float) -> None:
        with self.lock:
            self._at, self._from = self.catch_up(), time.monotonic()
            self.speed = min(max(speed, 0.0), 600.0)

    def jump(self, seconds: float) -> None:
        with self.lock:
            self._at, self._from = (
                self.catch_up() + min(max(seconds, 0.0), 86400.0),
                time.monotonic(),
            )
            self.catch_up()

    def until_call(self) -> Call | None:
        """Skip to the moment somebody is called, and stay there."""
        with self.lock:
            call = wait_for_call(self.world)
            self._at, self._from = self.world.t, time.monotonic()
            self.catch_up()
            return call

    # ── what the operator can do ──

    def strike(self, event: Event) -> None:
        with self.lock:
            self.catch_up()
            if why := event.problem(self.company):
                raise ValueError(why)
            self.world.strike(event)
            self.untouched.strike(event)

    def act(self, operation: str, unit: str, replicas: int | None = None) -> None:
        with self.lock:
            self.catch_up()
            self.world.act(operation, unit, replicas)

    def note(self, who: str, text: str) -> None:
        with self.lock:
            self.catch_up()
            self.notes.append({"t": self.world.t, "who": who, "text": text})

    def question(self, who: str, text: str, choices: list[str]) -> int:
        """Something in here needs a person's word before it goes on."""
        with self.lock:
            row = {
                "id": len(self.asked),
                "who": who,
                "text": text,
                "choices": choices,
                "answer": None,
            }
            self.asked.append(row)
            return row["id"]

    def reply(self, id_: int, answer: str) -> None:
        with self.lock:
            row = self.asked[id_]
            if row["answer"] is not None or answer not in row["choices"]:
                raise ValueError(
                    say(
                        "이미 답했거나, 고를 수 없는 답입니다",
                        "already answered, or not one of the choices",
                        self.company.language,
                    )
                )
            row["answer"] = answer
            self.note(A_PERSON, answer)

    def ask(self, face: str, method: str, path: str, query: dict, body: Any) -> Any:
        with self.lock:
            self.catch_up()
            return self.tools.answer(face, method, path, query, body)

    def state(self, lang: Language | None = None) -> dict[str, Any]:
        """Everything the control room draws, for somebody who reads ``lang``. What an agent or a
        ticket said stays in the words it was said in."""
        lang = lang or self.company.language
        with self.lock:
            self.catch_up()
            w, c, idle = self.world, self.company, self.untouched
            first = max(0, len(w.harm) - TRAIL)
            firing = {f.unit for f in w.firing()}
            log = [
                {"t": t, "kind": "event", "text": tell(c, e, lang), "unit": e.where}
                for t, e in w.happened
            ]
            log += [
                {"t": a.at, "kind": "act", "text": did(c, a, lang), "unit": a.unit}
                for a in w.actions
            ]
            log += [
                {
                    "t": f.since,
                    "kind": "alert",
                    "text": f"{c.say(f.unit, lang)}{say(' 알림', '', lang)}: {_alarm(f.rule, lang)}",
                    "unit": f.unit,
                }
                for f in w.firings
            ]
            log += [
                {
                    "t": n["t"],
                    "kind": "note",
                    "text": n["text"],
                    "who": say("사람", "A person", lang) if n["who"] is A_PERSON else n["who"],
                }
                for n in self.notes
            ]
            return {
                "company": c.company,
                "about": c.about,
                "language": lang,
                "t": w.t,
                "clock": w.now.strftime("%H:%M:%S"),
                "zone": w.now.strftime("%Z"),
                "date": w.now.strftime("%Y-%m-%d"),
                "speed": self.speed,
                "tick": DT,
                "sites": [{"id": k, "name": v.spoken(lang)} for k, v in c.sites.items()],
                "units": [
                    {
                        "id": u,
                        "name": c.services[u.split("@")[0]].spoken(lang),
                        "site": u.split("@")[1],
                        "front": u in c.fronts,
                        "database": w.units[u].database,
                        "uses_database": any(w._is_database(x) for x, _ in c.calls(u)),
                        "disk": w.value(u, "disk_ratio") or 0.0,
                        "watched": w.watched(u),
                        "calls": [x for x, _ in c.calls(u)],
                        "alarm": u in firing,
                        "copies": [int(w.value(u, "replicas_ready") or 0), w.units[u].wanted(w.t)],
                        "version": w.units[u].releases[-1].version,
                        "rps": w.value(u, "request_rate") or 0.0,
                        "p95": w.value(u, "latency_p95_seconds") or 0.0,
                        "errors": w.value(u, "error_ratio") or 0.0,
                        "trail": [round(v, 4) for v in w.history[u]["error_ratio"][first:]],
                    }
                    for u in w.units
                ],
                "externals": [
                    {"id": x, "name": e.spoken(lang), "errors": w.outside[x][0]}
                    for x, e in c.externals.items()
                ],
                "tools": {t: (w.tool_fault(t) or [None])[0] for t in FACES.values()},
                "asked": self.asked,
                "harm": round(sum(w.harm)),
                "harm_untouched": round(sum(idle.harm)),
                "harm_trail": [round(v / DT, 2) for v in w.harm[first:]],
                "untouched_trail": [round(v / DT, 2) for v in idle.harm[first:]],
                "log": [
                    {**row, "clock": w.when(row["t"]).strftime("%H:%M")}
                    for row in sorted(log, key=lambda r: r["t"])
                ],
            }


# in Korean and in English; after each metric, its unit
_METRIC = {
    "request_rate": ("초당 요청", "requests a second", "건", ""),
    "error_ratio": ("에러율", "error rate", "%", "%"),
    "latency_p95_seconds": ("p95 응답", "p95 response", "초", " s"),
    "cpu_ratio": ("CPU", "CPU", "%", "%"),
    "memory_ratio": ("메모리", "memory", "%", "%"),
    "busy_worker_ratio": ("사용 중인 워커", "busy workers", "%", "%"),
    "disk_ratio": ("디스크", "disk", "%", "%"),
    "replicas_ready": ("정상 레플리카", "ready replicas", "대", ""),
    "replicas_wanted": ("목표 레플리카", "desired replicas", "대", ""),
}


def _alarm(rule: AlertRule, lang: Language) -> str:
    ko, en, ko_unit, en_unit = _METRIC[rule.metric]
    limit, over = rule.limit * 100 if en_unit == "%" else rule.limit, rule.above is not None
    return say(
        f"{ko} {limit:g}{ko_unit} {'초과' if over else '미만'}",
        f"{en} {'above' if over else 'below'} {limit:g}{en_unit}",
        lang,
    )


_BAD = {
    "errors": ("요청이 실패하는", "requests failing"),
    "slow": ("처리 속도가 느린", "slow processing"),
    "pause": ("응답마다 일정하게 지연되는", "a fixed delay on every response"),
    "leak": ("메모리 누수가 있는", "memory leak"),
    "connections": (
        "DB 커넥션 누수가 있는",
        "DB connection leak",
    ),
    "queries": ("DB 쿼리를 지나치게 많이 보내는", "DB query surge"),
}
_EATS = {
    "cpu": ("CPU를 점유함", "hogs the CPU"),
    "memory": ("메모리를 점유함", "hogs the memory"),
    "disk": ("디스크에 부하를 줌", "puts heavy load on the disk"),
}
_TOOL = {
    "alerts": ("알림", "alert"),
    "metrics": ("지표", "metrics"),
    "logs": ("로그", "log"),
    "deploys": ("배포", "deployment"),
    "tickets": ("티켓", "ticket"),
}
_HOW = {
    "error": ("오류를 반환함", "returns errors"),
    "hang": ("응답하지 않음", "does not respond"),
    "stale": ("오래된 값만 보여 줌", "shows only stale values"),
    "works": ("복구됨", "works again"),
}
_DID = {
    "restart": ("재시작", "restarted"),
    "rollback": ("롤백", "rolled back"),
    "scale": ("스케일", "scaled"),
    "stop": ("중지", "stopped"),
    "undo": ("원상 복구", "undone"),
}


def tell(company: Company, e: Event, lang: Language | None = None) -> str:
    """The event in words — the truth, for the operator."""
    return (_tell_ko if (lang or company.language) == "ko" else _tell_en)(company, e)


def _tell_ko(company: Company, e: Event) -> str:
    at = company.sites[e.where].spoken("ko") if e.where in company.sites else ""
    at = at or (company.say(e.where, "ko") if e.where else "")
    much = e.size or USUAL.get(e.what, 0.0)
    return {
        "bad_deploy": f"{at}에 {_BAD[e.effect][0]} 버전이 배포됨",
        "deploy": f"{at}에 문제없는 새 버전이 배포됨",
        "surge": f"{at} 트래픽이 평소의 {e.size or 3:g}배로 늘어남",
        "crash": f"{at} 레플리카 {int(e.size or 2)}대가 중단됨",
        "slow_network": f"{at} 네트워크 지연이 {much:g}ms 늘어남",
        "lossy_network": f"{at} 네트워크에서 패킷 {much * 100:g}%가 손실됨",
        "hog": f"{at} 서버에서 다른 프로그램이 {_EATS[e.takes][0]}",
        "disk_fills": f"{at} 디스크가 분당 {much * 100:g}%씩 차오름",
        "cert_expired": f"{at} 인증서가 만료됨",
        "dns_down": f"{at}에서 DNS 조회의 {much * 100:g}%가 실패함",
        "external_down": f"{josa(at or '업체', '이', '가')} 응답하지 않음 (외부 업체)",
        "tool": f"{_TOOL[e.tool or 'alerts'][0]} 도구가 {_HOW[e.how][0]}{f' ({at})' if at else ''}",
        "ticket": f"{at}에 티켓: {e.says}",
    }[e.what]


def _tell_en(company: Company, e: Event) -> str:
    at = company.sites[e.where].spoken("en") if e.where in company.sites else ""
    at = at or (company.say(e.where, "en") if e.where else "")
    much, lost = e.size or USUAL.get(e.what, 0.0), int(e.size or 2)
    return {
        "bad_deploy": f"{at}: bad release, {_BAD[e.effect][1]}",
        "deploy": f"{at}: harmless release",
        "surge": f"{at}: traffic rises to {e.size or 3:g}x the usual",
        "crash": f"{at}: {lost} replica{'s' if lost != 1 else ''} went down",
        "slow_network": f"{at}: network latency rises by {much:g} ms",
        "lossy_network": f"{at}: the network drops {much * 100:g}% of packets",
        "hog": f"{at}: another program on its nodes {_EATS[e.takes][1]}",
        "disk_fills": f"{at}: the disk fills up by {much * 100:g}% a minute",
        "cert_expired": f"{at}: the certificate expired",
        "dns_down": f"{at}: {much * 100:g}% of DNS lookups fail",
        "external_down": f"{at or 'A vendor'} is not responding (outside vendor)",
        "tool": f"The {_TOOL[e.tool or 'alerts'][1]} tool {_HOW[e.how][1]}{f' ({at})' if at else ''}",
        "ticket": f"{at}: ticket filed: {e.says}",
    }[e.what]


def did(company: Company, a: Any, lang: Language) -> str:
    ko, en = _DID[a.operation]
    one_by_one, some = " replicas, one at a time", " replicas"
    detail = a.detail.replace(one_by_one, say("대를 한 대씩", one_by_one, lang))
    detail = detail.replace(some, say("대", some, lang))
    who = company.say(a.unit, lang)
    return say(f"{who} {ko} ({detail})", f"{who}: {en} ({detail})", lang)


# ── HTTP ──


class _Handler(BaseHTTPRequestHandler):
    live: Live
    hang: float

    def _read(self) -> Any:
        """The body of a call that may change something. A page on some other site can make this
        computer's browser send a form here, but not this content type."""
        if not (self.headers.get("Content-Type") or "").startswith("application/json"):
            raise Reply(415, {"error": "send JSON"})
        n = int(self.headers.get("Content-Length") or 0)
        if n > 100_000:
            raise Reply(413, {"error": "too large"})
        try:
            return json.loads(self.rfile.read(n)) if n else None
        except ValueError as exc:
            raise Reply(400, {"error": "body is not JSON"}) from exc

    def _here(self) -> bool:
        """Asked for by this computer's own name — not by some site whose name was pointed at it."""
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
        if host in ("127.0.0.1", "localhost"):
            return True
        self._send(403, {"error": "this simulator answers only at 127.0.0.1 or localhost"})
        return False

    def _send(self, code: int, body: Any, kind: str = "") -> None:
        text = isinstance(body, str)
        raw = (body if text else json.dumps(body, ensure_ascii=False)).encode()
        try:
            self.send_response(code)
            self.send_header("Content-Type", kind or ("text/plain" if text else "application/json"))
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        except (BrokenPipeError, ConnectionResetError):
            pass  # the caller gave up first — which is what a hanging tool is for

    def date_time_string(self, timestamp: float | None = None) -> str:
        """The ``Date`` header is the company's clock, as a real tool's is: ask it for "now"."""
        return self.live.world.now.strftime("%a, %d %b %Y %H:%M:%S %z")

    def log_message(self, *_args: Any) -> None:
        pass


def _tool_handler(live: Live, face: str, hang: float) -> type[_Handler]:
    class Handler(_Handler):
        def _go(self) -> None:
            if not self._here():
                return
            url = urlparse(self.path)
            query, path = parse_qs(url.query, keep_blank_values=True), unquote(url.path)
            try:
                body = self._read() if self.command != "GET" else None
                self._send(200, self.live.ask(face, self.command, path, query, body))
            except Reply as r:
                if r.wait:
                    time.sleep(self.hang)
                self._send(r.code, r.body)

        do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = _go

    Handler.live, Handler.hang = live, hang
    return Handler


def _room_handler(live: Live, urls: dict[str, str]) -> type[_Handler]:
    class Handler(_Handler):
        def do_GET(self) -> None:
            if not self._here():
                return
            url = urlparse(self.path)
            path, lang = url.path, parse_qs(url.query).get("lang", [None])[0]
            if path == "/":
                self._send(200, PAGE.read_text(encoding="utf-8"), "text/html; charset=utf-8")
            elif path == "/state":
                state = self.live.state(lang if lang in LANGUAGES else None)
                self._send(200, {**state, "urls": urls})
            else:
                self._send(404, {"error": "not found"})

        def do_POST(self) -> None:
            if not self._here():
                return
            path = urlparse(self.path).path
            try:
                b = self._read() or {}
                if path == "/event":
                    self.live.strike(Event(**{"at": "0s", **b}))
                elif path == "/act":
                    self.live.act(str(b["operation"]), str(b["unit"]), b.get("replicas"))
                elif path == "/speed":
                    self.live.set_speed(float(b["speed"]))
                elif path == "/jump":
                    self.live.jump(float(b["seconds"]))
                elif path == "/note":
                    self.live.note(str(b["who"])[:40], str(b["text"])[:4000])
                elif path == "/ask":
                    choices = [str(x)[:40] for x in b["choices"]][:4]
                    id_ = self.live.question(str(b["who"])[:40], str(b["text"])[:4000], choices)
                    self._send(200, {"id": id_})
                    return
                elif path == "/answer":
                    self.live.reply(int(b["id"]), str(b["answer"]))
                elif path == "/reset":
                    self.live.reset()
                else:
                    raise Reply(404, {"error": "not found"})
            except Reply as r:
                self._send(r.code, r.body)
            except ValidationError as exc:
                self._send(400, {"error": explain(exc)})
            except (ActionRefused, LookupError, TypeError, ValueError, AttributeError) as exc:
                self._send(400, {"error": str(exc)})
            else:
                self._send(200, {"ok": True})

    Handler.live = live
    return Handler


class Served:
    """The six ports, and one more for each tool plugged in. ``urls`` by face, and ``room`` for the
    control room."""

    def __init__(self, live: Live, base_port: int = 9300, hang: float = 12.0) -> None:
        self.live, self._servers = live, []
        self.urls: dict[str, str] = {}
        handlers = {f: _tool_handler(live, f, hang) for f in FACES}
        handlers["room"] = _room_handler(live, self.urls)
        handlers |= {f: _tool_handler(live, f, hang) for f in live.more}
        for i, (face, handler) in enumerate(handlers.items()):
            # this machine only: nothing here asks who is calling
            server = ThreadingHTTPServer(("127.0.0.1", base_port + i if base_port else 0), handler)
            server.daemon_threads = True
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self._servers.append(server)
            self.urls[face] = f"http://127.0.0.1:{server.server_address[1]}"
        self.room = self.urls.pop("room")

    def close(self) -> None:
        for s in self._servers:
            s.shutdown()
            s.server_close()

    def __enter__(self) -> Served:
        return self

    def __exit__(self, *_exc: Any) -> None:
        self.close()
