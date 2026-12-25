"""A company file out of what a company already has: who calls whom, and its ordinary numbers.

Two ways in. *Seen*: a service map (from tracing) and a while of ordinary metrics — requests and
latency per service. How many times one service calls another is worked out from how their request
counts move together. *Declared*: Kubernetes manifests, where a service that calls another has that
other's name in its environment.

What comes out is a first draft to read, not the truth, and :attr:`Draft.notes` says what was guessed.
"""

from __future__ import annotations

import math
import re
import statistics
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import yaml

from infra_sim.words import say

RARE = 0.005  # a service with less than this part of the busiest one's requests is left out
_STORE = re.compile(
    r"(?i)(^|[^a-z])(db|sql|pgsql|postgres|mysql|mongo|dynamodb|redis)([^a-z]|$)|database|-db\b"
)


@dataclass
class Draft:
    company: dict[str, Any]
    ids: dict[str, str]  # what the source calls a service → its id in the file
    notes: list[str] = field(default_factory=list)

    def yaml(self) -> str:
        said = "".join(f"# - {n}\n" for n in self.notes)
        body = yaml.safe_dump(self.company, allow_unicode=True, sort_keys=False, width=110)
        head = say(
            "자동으로 만든 초안입니다. 추정한 값:", "Generated draft. Values that were guessed:"
        )
        return f"# {head}\n{said}{body}"


def an_id(name: str, taken: Iterable[str]) -> str:
    short = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40].strip("-") or "service"
    out, n, taken = short, 2, set(taken)
    while out in taken:
        out, n = f"{short}-{n}", n + 1
    return out


def from_seen(
    name: str,
    calls: Sequence[Sequence[str]],
    numbers: Mapping[str, Mapping[str, Sequence[float | None]]],
    per: float = 1.0,
) -> Draft:
    """``calls``: ``(caller, called)``. ``numbers``: service → ``request_rate`` and ``latency``
    (average, seconds), one value per interval, the same intervals for all. ``per``: seconds the
    request counts are over (1 = they are already per second)."""
    rate = {s: [x or 0.0 for x in row["request_rate"]] for s, row in numbers.items()}
    usual = {s: statistics.fmean(v) / per for s, v in rate.items() if v}
    # ``rps`` is an average here, and it did serve its busiest moments (bar the odd 1%): room for those
    peaks = {s: sorted(v)[math.ceil(0.99 * len(v)) - 1] / per for s, v in rate.items() if v}
    busiest = max(usual.values(), default=0.0)
    kept = {s for s, r in usual.items() if r > busiest * RARE}
    notes = []
    if gone := sorted(set(numbers) - kept):
        why = say(
            f"요청이 거의 없어 제외한 서비스 {len(gone)}개",
            f"services left out because they get almost no requests ({len(gone)})",
        )
        notes.append(f"{why}: {', '.join(gone)}")
    edges = list(dict.fromkeys((a, b) for a, b in calls if a in kept and b in kept and a != b))
    edges, looped = _no_loops(edges)
    notes += _cut(looped)

    times: dict[tuple[str, str], float] = {}
    for b in kept:
        callers = [a for a, x in edges if x == b]
        if callers:
            for a, n in zip(callers, _together(rate[b], [rate[a] for a in callers]), strict=True):
                if n * usual[a] > usual[b] * 0.02:
                    times[a, b] = n
    ids: dict[str, str] = {}
    for s in numbers:
        if s in kept:
            ids[s] = an_id(s, ids.values())
    takes = {
        s: statistics.fmean(v) if (v := [x for x in numbers[s].get("latency", []) if x]) else None
        for s in kept
    }
    heavy = _weights(times, usual, takes)
    services: dict[str, Any] = {}
    for s in [s for s in numbers if s in kept]:
        row: dict[str, Any] = {"name": s, "timeout_ms": 60000, "retries": 0, "blocking": False}
        if _STORE.search(s):
            row["kind"] = "database"
        if peaks[s] > usual[s] * 1.05:
            row["headroom"] = round(2 * peaks[s] / usual[s], 2)
        waits = {b: n for (a, b), n in times.items() if a == s}
        weighs = {b: heavy.get((s, b), 1.0) for b in waits}
        left = usual[s] - sum(n * usual[a] for (a, b), n in times.items() if b == s)
        if not any(b == s for _, b in times) or left > usual[s] * 0.25:
            row["rps"] = round(max(left, usual[s] * 0.01), 3)
        # a service cannot answer sooner than what it waits for
        after: dict[str, float] = {}

        def costs(b: str) -> float:
            return waits[b] * weighs[b] * (takes[b] or 0)

        for b in [b for b in waits if takes[s] and costs(b) > takes[s] * 1.5]:
            after[b] = waits.pop(b)
            notes.append(
                say(
                    f"{s}는 {b}를 비동기로 호출한다고 추정 (응답을 기다린다면 실제보다 느려야 함)",
                    f"{s} is assumed to call {b} asynchronously (waiting would make it slower than measured)",
                )
            )
        rest = sum(costs(b) for b in waits)
        if takes[s] and rest > takes[s] * 0.95:
            part = takes[s] * 0.95 / rest
            weighs = {b: w * part for b, w in weighs.items()}
            notes.append(
                say(
                    f"{s}의 호출은 다른 서비스의 호출보다 가볍다고 추정 (아니면 실제보다 느려야 함)",
                    f"calls from {s} are assumed to be cheaper than calls from others (otherwise it would be slower than measured)",
                )
            )
            rest = takes[s] * 0.95
        row["latency_ms"] = round(max(0.05, ((takes[s] or 0.005) - rest) * 1000), 3)
        for key, some in (("calls", waits), ("after", after)):
            if some:
                row[key] = {ids[b]: round(n, 4) for b, n in some.items()}
        if light := {ids[b]: round(weighs[b], 3) for b in waits if abs(weighs[b] - 1) > 0.02}:
            row["weighs"] = light
        services[ids[s]] = row
    notes.append(
        say(
            "타임아웃은 60초, 재시도는 0번, 레플리카 수와 알림 규칙은 기본값으로 설정",
            "timeouts set to 60 s, no retries; replica counts and alert rules left at their defaults",
        )
    )
    notes.append(
        say(
            "처리 용량(headroom)은 기록에서 가장 바빴던 때의 2배로 설정",
            "capacity (headroom) set to twice the busiest moment in the metrics",
        )
    )
    notes.append(
        say(
            "호출 횟수는 두 서비스의 요청 수를 비교해 추정",
            "calls per request worked out from the request counts of the two services",
        )
    )
    notes += _stores([s for s, row in services.items() if row.get("kind") == "database"])
    company = {
        "company": name,
        "sites": {"one": "one"},
        "hop_ms": 0,
        "services": services,
    }
    return Draft(_reached(company, notes), ids, notes)


def _weights(
    times: Mapping[tuple[str, str], float],
    usual: Mapping[str, float],
    takes: Mapping[str, float | None],
) -> dict[tuple[str, str], float]:
    """A service's average time is over all its callers, and one of them may answer sooner than that
    average: then its questions are the quick ones, and the others' the slow ones that make up for it."""
    out: dict[tuple[str, str], float] = {}
    for b in {b for _, b in times}:
        mine = takes[b]
        asks = {a: n * usual[a] for (a, x), n in times.items() if x == b}
        if not mine or len(asks) < 2:
            continue
        most = {a: 0.95 * takes[a] / times[a, b] if takes[a] else math.inf for a in asks}
        left, share = mine * sum(asks.values()), sum(asks.values())
        for a in sorted(asks, key=lambda a: most[a]):  # the tightest first; the rest share the rest
            each = min(most[a], left / share)
            out[a, b] = each / mine
            left, share = left - each * asks[a], share - asks[a]
            if share <= 1e-12:
                break
    return out


def _together(whole: Sequence[float], parts: Sequence[Sequence[float]]) -> list[float]:
    """``n ≥ 0`` so that ``whole ≈ Σ n·part``: how many calls one request of each caller makes.
    Least squares with a light pull toward "every caller alike", which is all there is to go by when
    the callers' requests rise and fall together."""
    size = sum(sum(p) for p in parts) or 1.0
    alike = sum(whole) / size
    pull = 0.02 * sum(sum(x * x for x in p) for p in parts) / len(parts)
    n = [alike] * len(parts)
    for _ in range(200):
        for i, p in enumerate(parts):
            rest = [w - sum(n[j] * parts[j][k] for j in range(len(parts)) if j != i) for k, w in enumerate(whole)] if len(parts) > 1 else whole  # fmt: skip
            up = sum(x * r for x, r in zip(p, rest, strict=True)) + pull * alike
            n[i] = max(0.0, up / (sum(x * x for x in p) + pull))
        if len(parts) == 1:
            break
    return n


def _no_loops(edges: list[tuple[str, str]]) -> tuple[list, list]:
    kept: list[tuple[str, str]] = []
    dropped = []
    for a, b in edges:
        seen, todo = set(), [b]
        while todo:
            at = todo.pop()
            if at not in seen:
                seen.add(at)
                todo += [y for x, y in kept if x == at]
        (dropped if a in seen else kept).append((a, b))
    return kept, dropped


def _cut(looped: Iterable[tuple[str, str]]) -> list[str]:
    why = say("순환 호출이라 제외한 호출", "call left out to break a cycle")
    return [f"{why}: {a} → {b}" for a, b in looped]


def _reached(company: dict[str, Any], notes: list[str]) -> dict[str, Any]:
    """Without the services no request ever gets to: they would only sit there."""
    services = company["services"]
    seen, todo = set(), [s for s, row in services.items() if row.get("rps")]
    while todo:
        at = todo.pop()
        if at not in seen:
            seen.add(at)
            todo += [*services[at].get("calls", {}), *services[at].get("after", {})]
    if gone := [s for s in services if s not in seen]:
        why = say(
            "요청이 들어오지 않아 제외한 서비스",
            "services left out because no request reaches them",
        )
        notes.append(f"{why}: {', '.join(gone)}")
    company["services"] = {s: row for s, row in services.items() if s in seen}
    return company


def _stores(found: list[str]) -> list[str]:
    names = ", ".join(found)
    return [
        say(f"이름을 보고 데이터베이스로 정함: {names}", f"taken for databases by name: {names}")
    ] * bool(found)


# ── Kubernetes manifests ──


def from_kubernetes(name: str, text: str, front: str | None = None, rps: float = 50) -> Draft:
    """Workloads become services; a caller is known by the called Service's name in its environment.
    How often it calls and how long anything takes, manifests do not say: once, and the defaults."""
    docs = [d for d in yaml.safe_load_all(text) if isinstance(d, dict)]
    docs = [x for d in docs for x in (d.get("items") or [d] if d.get("kind") == "List" else [d])]
    loads = {
        d["metadata"]["name"]: d
        for d in docs
        if d.get("kind") in ("Deployment", "StatefulSet", "DaemonSet") and d.get("metadata")
    }
    hosts: dict[str, str] = {}  # a Service's name → the workload behind it
    for d in docs:
        if d.get("kind") == "Service":
            want = (d.get("spec") or {}).get("selector") or {}
            for w, load in loads.items():
                labels = (load["spec"]["template"].get("metadata") or {}).get("labels") or {}
                if want and all(labels.get(k) == v for k, v in want.items()):
                    hosts[d["metadata"]["name"]] = w
    ids: dict[str, str] = {}
    for w in loads:
        ids[w] = an_id(w, ids.values())
    calls: dict[str, set[str]] = {w: set() for w in loads}
    for w, load in loads.items():
        pod = load["spec"]["template"]["spec"]
        for box in pod.get("containers") or []:
            words = [str(e.get("value") or "") for e in box.get("env") or []]
            words += [str(a) for a in [*(box.get("args") or []), *(box.get("command") or [])]]
            for host, to in hosts.items():
                if to != w and any(
                    re.search(rf"(?<![\w-]){re.escape(host)}(?![\w-])", x) for x in words
                ):
                    calls[w].add(to)
    kept, looped = _no_loops([(a, b) for a in calls for b in sorted(calls[a])])
    called = {b for _, b in kept}
    fronts = (
        [front] if front else [w for w in loads if w not in called and any(a == w for a, _ in kept)]
    )
    services = {}
    for w, load in loads.items():
        row: dict[str, Any] = {"name": w, "replicas": max(1, load["spec"].get("replicas") or 1)}
        if _STORE.search(w):
            row["kind"] = "database"
        if w in fronts:
            row["rps"] = rps
        if below := [ids[b] for a, b in kept if a == w]:
            row["calls"] = below
        services[ids[w]] = row
    notes = [
        say(
            "매니페스트에는 호출 횟수가 없어 요청당 1번으로 설정",
            "manifests do not say how often services call each other: set to once per request",
        ),
        say(
            f"처리 시간은 기본값(40ms), 고객 요청은 초당 {rps:g}건으로 설정",
            f"service times set to the default (40 ms), customer requests to {rps:g} per second",
        ),
    ]
    notes += _stores([s for s, row in services.items() if row.get("kind") == "database"])
    notes += _cut(looped)
    company = {"company": name, "sites": {"one": "one"}, "services": services}
    return Draft(_reached(company, notes), ids, notes)
