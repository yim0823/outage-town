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
from infra_sim.world import OPERATIONS


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="python -m infra_sim", description="가상 회사를 세우고 돌립니다"
    )
    sub = ap.add_subparsers(dest="do", required=True)
    for name, about in (
        ("check", "회사 설정이 돌 수 있는지 봅니다"),
        ("play", "장면 하나를 끝까지 돌려 글로 보여 줍니다"),
        ("serve", "도구 다섯 개와 관제 화면을 이 컴퓨터에 띄웁니다"),
    ):
        p = sub.add_parser(name, help=about)
        p.add_argument("company")
        if name != "check":
            p.add_argument("scenario", nargs="?", help="장면 파일 (없으면 평범한 날)")
            p.add_argument("--draw", type=int, metavar="N", help="파일 대신 N번으로 뽑은 장면")
        if name == "play":
            p.add_argument(
                "--act", nargs=2, metavar=("조치", "서비스@지점"), help=f"{'·'.join(OPERATIONS)}"
            )
        if name == "serve":
            p.add_argument("--port", type=int, default=9300, help="첫 포트. 여섯 개를 씁니다")
            p.add_argument("--tool", action="append", default=[], metavar="이름=파일.py",
                           help="회사가 쓰는 다른 도구를 끼웁니다 (여러 번 적을 수 있음)")  # fmt: skip
            p.add_argument("--speed", type=float, default=1.0, help="몇 배로 빨리 흐를지")
            p.add_argument(
                "--from", dest="start", default="65m", help="문을 연 지 얼마 뒤부터 볼지"
            )
    p = sub.add_parser(
        "build", help="회사가 이미 가진 것(매니페스트, 추적과 지표)으로 회사 파일 초안을 씁니다"
    )
    p.add_argument("--kubernetes", metavar="파일", help="쿠버네티스 매니페스트 (여러 문서 YAML)")
    p.add_argument("--front", help="고객이 부르는 서비스 (안 적으면 아무도 부르지 않는 것)")
    p.add_argument("--seen", metavar="파일", help="누가 누구를 부르나 + 평소 지표 (JSON)")
    p.add_argument("--name", default="company")
    p = sub.add_parser("compare", help="지난 장애를 다시 내 보고, 진짜와 얼마나 닮았는지 잽니다")
    p.add_argument("company")
    p.add_argument("records", help="지난 장애 기록 (JSON)")
    p.add_argument(
        "--learn",
        default="",
        metavar="서비스,…",
        help="이 서비스들의 장애로 배우고, 나머지로 잽니다",
    )
    p.add_argument(
        "--average", action="store_true", help="기록의 응답 시간이 p90이 아니라 평균일 때"
    )
    args = ap.parse_args(argv)
    try:
        if args.do == "build":
            return _build(args)
        company = load_company(args.company)
        if args.do == "check":
            print(f"{company.company}: 지점 {len(company.sites)}개, 서비스 {len(company.units)}개, "
                  f"외부 업체 {len(company.externals)}개. 돌 수 있습니다.")  # fmt: skip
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
        print("--kubernetes와 --seen 가운데 하나를 적으세요", file=sys.stderr)
        return 2
    text = Path(args.kubernetes or args.seen).read_text(encoding="utf-8")
    if args.kubernetes:
        draft = build.from_kubernetes(args.name, text, args.front)
    else:
        seen = json.loads(text)
        draft = build.from_seen(args.name, seen["calls"], seen["numbers"], seen.get("per", 1.0))
    print(draft.yaml(), end="")
    return 0


def _compare(args, company) -> int:
    records, read = load_records(args.records), compare.Reader(None if args.average else 0.9)
    from_ = {x for x in args.learn.split(",") if x}
    if unknown := from_ - {r.where for r in records}:
        print(f"기록에 없는 서비스입니다: {', '.join(sorted(unknown))}", file=sys.stderr)
        return 2
    past, new = (
        [r for r in records if r.where in from_],
        [r for r in records if r.where not in from_],
    )
    known = compare.learn(company, past, read) if past else compare.Known()
    if past:
        print(f"배운 것 ({len(past)}건에서): {known}")
    real = another_day(records)
    for title, metric, kinds in (
        ("응답 시간", LATENCY, {k for k in compare.EVENTS if k != "errors"}),
        ("요청 성공", OK, {"errors"}),
    ):
        rows = [r for r in new if r.kind in kinds]
        if not rows:
            continue
        pairs = compare.predict(company, rows, known, read)
        print(f"\n{title} — 장애가 난 서비스는 빼고, 번진 서비스만")
        print(f"  시뮬레이터      {score(pairs, metric=metric)}")
        again = [(r, real(r)) for r in rows if real(r)]
        print(
            f"  다른 날의 현실  {score(again, metric=metric) if again else '같은 장애를 두 번 낸 기록이 없음'}"
        )
        for kind in sorted({r.kind for r in rows}) if len({r.kind for r in rows}) > 1 else []:
            print(f"    {kind:6s} {score([p for p in pairs if p[0].kind == kind], metric=metric)}")
    return 0


def _serve(args, company, scenario) -> int:
    live = Live(company, scenario, args.speed, dict(plug_in(x) for x in args.tool))
    live.jump(seconds(args.start))
    with Served(live, args.port) as served:
        print(f"관제 화면   {served.room}")
        for face, url in served.urls.items():
            print(f"{face:13}{url}")
        try:
            threading.Event().wait()
        except KeyboardInterrupt:
            return 0
    return 0


def _play(args, company, scenario) -> int:
    if scenario is None:
        print("play에는 장면 파일이나 --draw가 필요합니다", file=sys.stderr)
        return 2
    world = scenario.world(company)
    call = wait_for_call(world)
    for t, e in world.happened:
        print(f"{world.when(t):%H:%M}  {tell(company, e)}")
    if call is None:
        print("아무도 알아채지 못했습니다: 알림도 문의도 없었습니다.")
        return 0
    who = "알림" if call.by == "alert" else "고객 문의"
    print(f"{world.when(call.t):%H:%M}  당직자가 불려 옴 ({who}): {call.says}")
    if args.act:
        done = world.act(*args.act)
        print(f"{world.now:%H:%M}  {company.say(done.unit)}: {done.operation} ({done.detail})")
    result = outcome(company, scenario, call.t, world)
    print(f"\n실패한 고객 요청   이대로 {result.acted:,.0f} · 손대지 않음 {result.nothing:,.0f}"
          f" · 바로 고쳤다면 {result.best:,.0f}")  # fmt: skip
    print("끝에는 " + ("고객 화면이 정상입니다." if result.fixed else "고객 화면이 아직 아픕니다."))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
