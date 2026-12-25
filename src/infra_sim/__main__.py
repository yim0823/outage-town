"""``python -m infra_sim check | play | serve | build | compare`` — see the package docstring."""

from __future__ import annotations

import argparse
import json
import sys
import threading
from pathlib import Path

from infra_sim import build, compare
from infra_sim.company import CompanyError, load_company
from infra_sim.likeness import LATENCY, OK, another_day, load_records, score
from infra_sim.live import Live, Served, tell
from infra_sim.scenario import draw_scenario, load_scenario, outcome, seconds, wait_for_call
from infra_sim.tools import plug_in
from infra_sim.words import LANGUAGES, Language, say, speak, speaking
from infra_sim.world import OPERATIONS


PROG = "python -m infra_sim"


def main(argv: list[str] | None = None) -> int:
    # which language comes first: the help is written in it. It may stand anywhere in the line.
    first = argparse.ArgumentParser(prog=PROG, add_help=False, allow_abbrev=False)
    first.add_argument("--lang", choices=LANGUAGES)
    chosen, rest = first.parse_known_args(argv)
    with speaking(chosen.lang):
        return _run(rest, chosen.lang)


def _run(argv: list[str], lang: Language | None) -> int:
    ap = argparse.ArgumentParser(
        prog=PROG,
        description=say("가상 회사를 세우고 돌립니다", "Builds a pretend company and runs it"),
        epilog=say(
            "--lang ko|en 을 어디에나 붙여 말을 고릅니다",
            "--lang ko|en, anywhere, picks the language",
        ),
    )
    sub = ap.add_subparsers(dest="do", required=True)
    for name, about in (
        ("check", say("회사 설정이 돌 수 있는지 봅니다", "can this company file run?")),
        (
            "play",
            say("장면 하나를 끝까지 돌려 글로 보여 줍니다", "run one scenario to its end, as text"),
        ),
        (
            "serve",
            say(
                "도구 다섯 개와 관제 화면을 이 컴퓨터에 띄웁니다",
                "five tools and a control room, on this computer",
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
                    "장면 파일 (없으면 평범한 날)", "a scenario file (without: an ordinary day)"
                ),
            )
            p.add_argument(
                "--draw",
                type=int,
                metavar="N",
                help=say(
                    "파일 대신 N번으로 뽑은 장면", "instead of a file: scenario number N, drawn"
                ),
            )
        if name == "play":
            p.add_argument(
                "--act",
                nargs=2,
                metavar=(say("조치", "ACTION"), say("서비스@지점", "SERVICE@SITE")),
                help=" · ".join(OPERATIONS),
            )
        if name == "serve":
            p.add_argument(
                "--port",
                type=int,
                default=9300,
                help=say("첫 포트. 여섯 개를 씁니다", "the first port; it takes six"),
            )
            p.add_argument("--tool", action="append", default=[], metavar=say("이름=파일.py", "NAME=FILE.py"),
                           help=say("회사가 쓰는 다른 도구를 끼웁니다 (여러 번 적을 수 있음)",
                                    "plug in another tool the company uses (may be repeated)"))  # fmt: skip
            p.add_argument(
                "--speed",
                type=float,
                default=1.0,
                help=say("몇 배로 빨리 흐를지", "how many times faster than real time"),
            )
            p.add_argument(
                "--from",
                dest="start",
                default="65m",
                help=say("문을 연 지 얼마 뒤부터 볼지", "how long after opening to start"),
            )
    a_file = say("파일", "FILE")
    p = sub.add_parser(
        "build",
        help=say(
            "회사가 이미 가진 것(매니페스트, 추적과 지표)으로 회사 파일 초안을 씁니다",
            "draft a company file from what you have: manifests, or traces and metrics",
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
            "고객이 부르는 서비스 (안 적으면 아무도 부르지 않는 것)",
            "the service customers reach (without: the one nobody calls)",
        ),
    )
    p.add_argument(
        "--seen",
        metavar=a_file,
        help=say(
            "누가 누구를 부르나 + 평소 지표 (JSON)", "who calls whom + everyday metrics (JSON)"
        ),
    )
    p.add_argument("--name", default="company")
    p = sub.add_parser(
        "compare",
        help=say(
            "지난 장애를 다시 내 보고, 진짜와 얼마나 닮았는지 잽니다",
            "break it the way it once broke, and measure how close it comes",
        ),
    )
    p.add_argument("company")
    p.add_argument(
        "records", help=say("지난 장애 기록 (JSON)", "recordings of past incidents (JSON)")
    )
    p.add_argument(
        "--learn",
        default="",
        metavar=say("서비스,…", "SERVICE,…"),
        help=say(
            "이 서비스들의 장애로 배우고, 나머지로 잽니다",
            "learn from these services' incidents, measure on the rest",
        ),
    )
    p.add_argument(
        "--average",
        action="store_true",
        help=say(
            "기록의 응답 시간이 p90이 아니라 평균일 때",
            "the recorded response times are averages, not p90",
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
                f"지점 {sites}개, 서비스 {units}개, 외부 업체 {vendors}개. 돌 수 있습니다.",
                f"{units} services at {sites} site(s), {vendors} outside vendor(s). It can run.",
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
    except (CompanyError, OSError) as exc:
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
                "고객의 요청이 들어올 서비스를 찾지 못했습니다. 매니페스트라면 Service도 함께 넣으세요. "
                "부르는 쪽은 환경 변수나 인자에 적힌 Service 이름으로 찾습니다. "
                "그래도 모르면 --front로 고객이 닿는 서비스를 적으세요",
                "found no service that customers reach. With manifests, include the Services too: "
                "a caller is known by the name of a Service in its environment or arguments. "
                "If that is not enough, name the one customers reach with --front",
            ),
            file=sys.stderr,
        )
        return 2
    print(draft.yaml(), end="")
    return 0


def _compare(args, company) -> int:
    records, read = load_records(args.records), compare.Reader(None if args.average else 0.9)
    from_ = {x for x in args.learn.split(",") if x}
    if unknown := from_ - {r.where for r in records}:
        why = say("기록에 없는 서비스입니다", "not in the recordings")
        print(f"{why}: {', '.join(sorted(unknown))}", file=sys.stderr)
        return 2
    past, new = (
        [r for r in records if r.where in from_],
        [r for r in records if r.where not in from_],
    )
    known = compare.learn(company, past, read) if past else compare.Known()
    if past:
        print(say(f"배운 것 ({len(past)}건에서)", f"Learned from {len(past)}") + f": {known}")
    real = another_day(records)
    for title, metric, kinds in (
        (say("응답 시간", "Response time"), LATENCY, {k for k in compare.EVENTS if k != "errors"}),
        (say("요청 성공", "Requests answered"), OK, {"errors"}),
    ):
        rows = [r for r in new if r.kind in kinds]
        if not rows:
            continue
        pairs = compare.predict(company, rows, known, read)
        only = say(
            "장애가 난 서비스는 빼고, 번진 서비스만",
            "without the service that broke, only where it spread",
        )
        print(f"\n{title} — {only}")
        print(f"  {say('시뮬레이터     ', 'simulator    ')} {score(pairs, metric=metric)}")
        again = [(r, real(r)) for r in rows if real(r)]
        none = say("같은 장애를 두 번 낸 기록이 없음", "no incident was recorded twice")
        said = score(again, metric=metric) if again else none
        print(f"  {say('다른 날의 현실 ', 'reality again')} {said}")
        for kind in sorted({r.kind for r in rows}) if len({r.kind for r in rows}) > 1 else []:
            print(f"    {kind:6s} {score([p for p in pairs if p[0].kind == kind], metric=metric)}")
    return 0


def _serve(args, company, scenario) -> int:
    live = Live(company, scenario, args.speed, dict(plug_in(x) for x in args.tool))
    live.jump(seconds(args.start))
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
                "play에는 장면 파일이나 --draw가 필요합니다", "play needs a scenario file or --draw"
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
                "아무도 알아채지 못했습니다: 알림도 문의도 없었습니다.",
                "Nobody noticed: no alert, no complaint.",
            )
        )
        return 0
    who = say("알림", "an alert") if call.by == "alert" else say("고객 문의", "customers")
    called = say(f"당직자가 불려 옴 ({who})", f"Somebody is called ({who})")
    print(f"{world.when(call.t):%H:%M}  {called}: {call.says}")
    if args.act:
        done = world.act(*args.act)
        print(f"{world.now:%H:%M}  {company.say(done.unit)}: {done.operation} ({done.detail})")
    result = outcome(company, scenario, call.t, world)
    acted, nothing, best = (f"{x:,.0f}" for x in (result.acted, result.nothing, result.best))
    print("\n" + say(
        f"실패한 고객 요청   이대로 {acted} · 손대지 않음 {nothing} · 바로 고쳤다면 {best}",
        f"Customers' requests that failed   this way {acted} · untouched {nothing} · fixed at once {best}",
    ))  # fmt: skip
    if result.fixed:
        print(say("끝에는 고객 화면이 정상입니다.", "In the end customers are served again."))
    else:
        print(say("끝에는 고객 화면이 아직 아픕니다.", "In the end customers are still suffering."))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
