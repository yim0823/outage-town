"""``python -m infra_sim check | play | serve | build | compare`` — see the package docstring."""

from __future__ import annotations

import argparse
import json
import sys
import threading
from pathlib import Path

from infra_sim import build, compare
from infra_sim.company import CompanyError, load_company
from infra_sim.likeness import LATENCY, OK, SURGE, another_day, load_records, score
from infra_sim.live import Live, Served, did, tell
from infra_sim.scenario import (
    CURE,
    draw_scenario,
    load_scenario,
    outcome,
    seconds,
    wait_for_call,
)
from infra_sim.tools import plug_in
from infra_sim.words import LANGUAGES, Language, say, speak, speaking
from infra_sim.world import OPERATIONS, ActionRefused


PROG = "python -m infra_sim"


def main(argv: list[str] | None = None) -> int:
    # which language comes first: the help is written in it. It may stand anywhere in the line.
    first = argparse.ArgumentParser(prog=PROG, add_help=False, allow_abbrev=False)
    first.add_argument("--lang", choices=LANGUAGES)
    chosen, rest = first.parse_known_args(argv)
    with speaking(chosen.lang):
        return _run(rest, chosen.lang)


def _a_time(text: str) -> float:
    try:
        return seconds(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def _run(argv: list[str], lang: Language | None) -> int:
    ap = argparse.ArgumentParser(
        prog=PROG,
        description=say(
            "가상 회사의 인프라를 시뮬레이션합니다", "Simulates a made-up company's infrastructure"
        ),
        epilog=say(
            "언어는 --lang ko 또는 --lang en으로 정합니다 (위치 무관)",
            "set the language with --lang ko or --lang en, anywhere on the line",
        ),
    )
    sub = ap.add_subparsers(dest="do", required=True)
    for name, about in (
        (
            "check",
            say("회사 파일에 틀린 곳이 없는지 검사합니다", "check a company file for mistakes"),
        ),
        (
            "play",
            say(
                "시나리오 하나를 화면 없이 끝까지 실행합니다",
                "run one scenario to the end without the control room",
            ),
        ),
        (
            "serve",
            say(
                "도구 API 다섯 개와 관제 화면을 로컬에서 실행합니다",
                "start the five tool APIs and the control room on this machine",
            ),
        ),
    ):
        p = sub.add_parser(name, help=about)
        p.add_argument("company")
        if name != "check":
            p.add_argument(
                "scenario",
                nargs="?",
                help=say(
                    "시나리오 파일 (없으면 장애 없이 시작)",
                    "a scenario file (omit it to start with no incident)",
                ),
            )
            p.add_argument(
                "--draw",
                type=int,
                metavar="N",
                help=say(
                    "파일 대신 시드 N으로 만든 시나리오",
                    "instead of a file: a scenario generated from seed N",
                ),
            )
        if name == "play":
            p.add_argument(
                "--act",
                nargs=2,
                metavar=(say("조치", "ACTION"), say("서비스@사이트", "SERVICE@SITE")),
                help=" · ".join(OPERATIONS),
            )
        if name == "serve":
            p.add_argument(
                "--port",
                type=int,
                default=9300,
                help=say(
                    "시작 포트. 연속으로 여섯 개를 씁니다", "the first port; six in a row are used"
                ),
            )
            p.add_argument("--tool", action="append", default=[], metavar=say("이름=파일.py", "NAME=FILE.py"),
                           help=say("다른 도구를 플러그인으로 추가합니다 (여러 번 쓸 수 있음)",
                                    "add another tool as a plugin (may be repeated)"))  # fmt: skip
            p.add_argument(
                "--speed",
                type=float,
                default=1.0,
                help=say(
                    "배속 (10이면 실제보다 10배 빠름)",
                    "speed-up (10 = ten times faster than real time)",
                ),
            )
            p.add_argument(
                "--from",
                dest="start",
                type=_a_time,
                default="65m",
                help=say(
                    "시뮬레이션 시작 후 몇 분 시점부터 볼지 (예: 70m)",
                    "simulated time to start watching from (e.g. 70m)",
                ),
            )
    a_file = say("파일", "FILE")
    p = sub.add_parser(
        "build",
        help=say(
            "쿠버네티스 매니페스트나 트레이싱·지표 데이터로 회사 파일 초안을 만듭니다",
            "draft a company file from Kubernetes manifests, or from traces and metrics",
        ),
    )
    p.add_argument(
        "--kubernetes",
        metavar=a_file,
        help=say(
            "쿠버네티스 매니페스트 (여러 문서 YAML)", "Kubernetes manifests (multi-document YAML)"
        ),
    )
    p.add_argument(
        "--front",
        help=say(
            "고객 요청이 처음 들어오는 서비스 (없으면 호출하는 서비스가 없는 것을 고름)",
            "the service customers hit first (default: the one no other service calls)",
        ),
    )
    p.add_argument(
        "--seen",
        metavar=a_file,
        help=say("호출 관계와 평소 지표 (JSON)", "call graph and baseline metrics (JSON)"),
    )
    p.add_argument("--name", default="company")
    p = sub.add_parser(
        "compare",
        help=say(
            "과거 장애를 재현하고 실제 기록과 비교해 점수를 냅니다",
            "reproduce past incidents and score them against the recordings",
        ),
    )
    p.add_argument("company")
    p.add_argument(
        "records", help=say("과거 장애 기록 (JSON)", "recordings of past incidents (JSON)")
    )
    p.add_argument(
        "--learn",
        default="",
        metavar=say("서비스,…", "SERVICE,…"),
        help=say(
            "이 서비스들의 장애로 보정하고, 나머지 장애로 점수를 냅니다 (기록의 id도 가능)",
            "calibrate on these services' incidents, score on the rest (ids of recordings work too)",
        ),
    )
    p.add_argument(
        "--average",
        action="store_true",
        help=say(
            "기록의 응답 시간이 p90이 아니라 평균일 때",
            "recorded response times are averages, not p90",
        ),
    )
    args = ap.parse_args(argv)
    try:
        if args.do == "build":
            return _build(args)
        company = load_company(args.company, lang)
        speak(company.language)  # one run, one language
        if args.do == "check":
            sites, units, vendors = len(company.sites), len(company.units), len(company.externals)
            print(f"{company.company}: " + say(
                f"사이트 {sites}개, 서비스 {units}개, 외부 업체 {vendors}개. 실행할 수 있습니다.",
                f"{units} services at {sites} site(s), {vendors} outside vendor(s). Ready to run.",
            ))  # fmt: skip
            return 0
        if args.do == "compare":
            return _compare(args, company)
        scenario = None
        if args.draw is not None:
            scenario = draw_scenario(company, args.draw)
        elif args.scenario:
            scenario = load_scenario(args.scenario, company)
        return (
            _serve(args, company, scenario)
            if args.do == "serve"
            else _play(args, company, scenario)
        )
    except (CompanyError, ActionRefused, OSError) as exc:
        print(exc, file=sys.stderr)
        return 2


def _build(args) -> int:
    if bool(args.kubernetes) == bool(args.seen):
        print(
            say(
                "--kubernetes와 --seen 가운데 하나를 적으세요",
                "give --kubernetes or --seen, one of them",
            ),
            file=sys.stderr,
        )
        return 2
    text = Path(args.kubernetes or args.seen).read_text(encoding="utf-8")
    if args.kubernetes:
        draft = build.from_kubernetes(args.name, text, args.front)
    else:
        seen = json.loads(text)
        draft = build.from_seen(args.name, seen["calls"], seen["numbers"], seen.get("per", 1.0))
    if not draft.company["services"]:  # an empty company would only fail later, and say less
        print(
            say(
                "고객 요청이 처음 들어오는 서비스를 찾지 못했습니다. 매니페스트를 쓴다면 Service도 함께 넣으세요. "
                "호출 관계는 환경 변수나 인자에 적힌 Service 이름으로 찾습니다. "
                "그래도 찾지 못하면 --front로 직접 지정하세요",
                "found no service that customer requests enter through. With manifests, include the Services too: "
                "calls are detected from Service names in environment variables or arguments. "
                "If that is not enough, name the entry service with --front",
            ),
            file=sys.stderr,
        )
        return 2
    print(draft.yaml(), end="")
    return 0


def _compare(args, company) -> int:
    records, read = load_records(args.records), compare.Reader(None if args.average else 0.9)
    from_ = {x for x in args.learn.split(",") if x}
    if unknown := from_ - {r.where for r in records} - {r.id for r in records}:
        why = say("기록에 없는 서비스나 id입니다", "not in the recordings")
        print(f"{why}: {', '.join(sorted(unknown))}", file=sys.stderr)
        return 2
    past, new = (
        [r for r in records if from_ & {r.where, r.id}],
        [r for r in records if not from_ & {r.where, r.id}],
    )
    if odd := [r for r in records if r.kind not in compare.EVENTS]:
        why = say(
            f"채점할 수 없는 종류라 뺀 기록 {len(odd)}건",
            f"{len(odd)} skipped, of a kind that cannot be scored",
        )
        print(f"{why}: {', '.join(sorted({r.kind for r in odd}))}", file=sys.stderr)
    out = {r.id for r in odd}
    for r in records:
        if r.id not in out and (why := compare.unusable(company, r)):
            print(f"{say('뺀 기록', 'skipped')} {r.id}: {why}", file=sys.stderr)
            out.add(r.id)
    past, new = ([r for r in x if r.id not in out] for x in (past, new))
    known = compare.learn(company, past, read) if past else compare.Known()
    if past:
        print(say(f"보정한 값 ({len(past)}건 사용)", f"Calibrated on {len(past)}") + f": {known}")
    real, every = another_day(records), compare.predict(company, new, known, read)
    twice = {r.id: compare.sizes(company, r, known, read) for r in new if r.kind == SURGE}
    if twice := {i: x for i, x in twice.items() if len(x) > 1}:
        rows = [f"{i} ({' / '.join(f'{n:.1f}' for n in x)})" for i, x in twice.items()]
        why = say(
            "요청 수만으로는 몇 배였는지 정할 수 없는 급증 (서비스가 무너지면 고객이 떠나 요청 수가 줄어듭니다). "
            "가장 작은 값으로 계산했으니, 실제 크기를 알면 notes.size에 적으세요",
            "Surges whose size the request count alone does not settle (when a service breaks down, customers "
            "leave and the count drops). The smallest was used. If you know the real size, write it in notes.size",
        )
        print(f"{why}: {', '.join(rows)}", file=sys.stderr)
    scored = set()
    for title, metric, kinds in (
        (say("응답 시간", "Response time"), LATENCY, {k for k in compare.EVENTS if k != "errors"}),
        (say("요청 성공", "Requests answered"), OK, {"errors", SURGE}),
    ):
        pairs = [
            (r, x) for r, x in every if r.kind in kinds and any(m == metric for _, m in r.changes)
        ]
        if not pairs:
            continue
        rows = [r for r, _ in pairs]
        scored |= {r.id for r in rows}
        only = say(
            "장애를 일으킨 서비스는 빼고 채점",
            "the service that was broken is not scored",
        )
        if any(r.kind == SURGE for r in rows):
            only += say(
                " (surge는 고객 요청을 받는 서비스도 채점)",
                " (for a surge, the entry service is scored too)",
            )
        print(f"\n{title} — {only}")
        print(f"  {say('시뮬레이터      ', 'simulator           ')} {score(pairs, metric=metric)}")
        # what the simulator was told, the ceiling is not scored on either
        again = [
            (r, {k: v for k, v in real(r).items() if r.kind != SURGE or k in x})
            for r, x in pairs
            if real(r)
        ]
        none = say("같은 장애를 반복한 기록이 없음", "no incident was recorded twice")
        said = score(again, metric=metric) if again else none
        print(f"  {say('반복 실험(상한)', 'repeat run (ceiling)')} {said}")
        for kind in sorted({r.kind for r in rows}) if len({r.kind for r in rows}) > 1 else []:
            print(f"    {kind:6s} {score([p for p in pairs if p[0].kind == kind], metric=metric)}")
    if left := [r.id for r in new if r.id not in scored]:
        why = say(
            f"before와 during에 채점할 지표(latency, ok)가 없는 기록 {len(left)}건",
            f"{len(left)} without a metric to score (latency, ok) in both before and during",
        )
        print(f"{why}: {', '.join(left)}", file=sys.stderr)
    if scored:
        return 0
    print(
        say(
            "채점할 기록이 없습니다. 보정에 쓴 기록과 뺀 기록은 채점하지 않습니다",
            "Nothing left to score. Recordings that were calibrated on or skipped are not scored",
        ),
        file=sys.stderr,
    )
    return 0 if past else 2


def _serve(args, company, scenario) -> int:
    live = Live(company, scenario, args.speed, dict(plug_in(x) for x in args.tool))
    live.jump(args.start)
    with Served(live, args.port) as served:
        print(say("관제 화면   ", "control room ") + served.room)
        for face, url in served.urls.items():
            print(f"{face:13}{url}")
        sys.stdout.flush()  # nobody sees it otherwise when it goes to a file: it runs until stopped
        try:
            threading.Event().wait()
        except KeyboardInterrupt:
            return 0
    return 0


def _play(args, company, scenario) -> int:
    if scenario is None:
        print(
            say(
                "play에는 시나리오 파일이나 --draw가 필요합니다",
                "play needs a scenario file or --draw",
            ),
            file=sys.stderr,
        )
        return 2
    world = scenario.world(company)
    call = wait_for_call(world)
    for t, e in world.happened:
        print(f"{world.when(t):%H:%M}  {tell(company, e)}")
    if call is None:
        print(
            say(
                "알림도 고객 문의도 없어 온콜 호출이 없었습니다.",
                "Nobody was paged: no alert fired and no customer complained.",
            )
        )
        return 0
    print(f"{world.when(call.t):%H:%M}  {call.says}")
    if args.act:
        operation, unit = args.act
        if unit not in company.units:
            raise CompanyError(
                say(
                    f"--act: '{unit}'가 없습니다 (서비스@사이트로 적으세요)",
                    f"--act: there is no '{unit}' (write service@site)",
                )
            )
        done = world.act(operation, unit)
        print(f"{world.now:%H:%M}  {did(company, done, company.language)}")
    result = outcome(company, scenario, call.t, world)
    acted, nothing, best = (f"{x:,.0f}" for x in (result.acted, result.nothing, result.best))
    print("\n" + say(
        f"실패한 고객 요청   이번 실행 {acted} · 조치 없음 {nothing}",
        f"Failed customer requests   this run {acted} · no action {nothing}",
    ), end="")  # fmt: skip
    # nothing here takes away a cut cable: then there is no best action to be measured against
    curable = scenario.cause and CURE.get(scenario.cause.what)
    print(say(f" · 최선의 조치 {best}", f" · best action {best}") if curable else "")
    if result.fixed:
        print(
            say(
                "종료 시점에 고객 요청이 정상으로 돌아왔습니다.",
                "Service was back to normal at the end.",
            )
        )
    else:
        print(
            say(
                "종료 시점에도 고객 요청이 실패하고 있습니다.",
                "Customer requests were still failing at the end.",
            )
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
