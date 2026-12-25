"""The simulator: a company from one file, trouble that spreads, tools that can lie, and a count of
what an action was worth. No model anywhere here."""

from __future__ import annotations

import ast
import contextlib
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

import pytest
import yaml

import infra_sim
from infra_sim import (
    Company,
    CompanyError,
    Scenario,
    World,
    draw_scenario,
    load_company,
    load_scenario,
)
from infra_sim.__main__ import main
from infra_sim.live import Live, Served
from infra_sim.scenario import Event, josa, outcome, wait_for_call
from infra_sim.tools import Reply, Tools
from infra_sim.words import speak
from infra_sim.world import ActionRefused

speak("ko")  # the words these tests look for

HOME = Path(__file__).parent.parent
COMPANIES = sorted((HOME / "companies").glob("*.yaml"))
BAD = {"what": "bad_deploy", "where": "inventory@seoul", "size": 0.6}


@pytest.fixture(scope="module")
def tidewell() -> Company:
    return load_company(HOME / "companies" / "tidewell.yaml")


def day(company: Company, *events: dict) -> Scenario:
    return Scenario(scenario="t", events=[{"at": "20m", **e} for e in events]).check(company)


# ── a company is a file ──


@pytest.mark.parametrize("path", COMPANIES, ids=lambda p: p.stem)
def test_every_company_file_runs_an_ordinary_hour_without_trouble(path):
    world = World(load_company(path)).run_until(3600)
    assert not world.firings
    assert max(max(rows["error_ratio"]) for rows in world.history.values()) < 0.03


def test_a_company_needs_nothing_but_its_sites_and_services():
    company = Company(
        company="Small", sites={"one": "한 곳"}, services={"shop": {"name": "가게", "rps": 5}}
    )
    assert World(company).run_until(600).value("shop@one", "request_rate") > 1


@pytest.mark.parametrize(
    ("change", "says"),
    [
        ({"services": {"a": {"name": "A", "rps": 1, "calls": ["ghost"]}}}, "ghost"),
        (
            {
                "services": {
                    "a": {"name": "A", "rps": 1, "calls": ["b"]},
                    "b": {"name": "B", "calls": ["a"]},
                }
            },
            "돌아가며",
        ),
        ({"services": {"a": {"name": "A"}}}, "rps"),
        (
            {"services": {"a": {"name": "A", "rps": 1}, "b": {"name": "B"}}},
            "요청이 전혀 들어오지 않습니다",
        ),
        ({"names": {"metrics": "{site}"}, "services": {
            "a": {"name": "A", "rps": 1, "calls": ["b"]}, "b": {"name": "B"}}}, "같은 이름"),
        ({"names": {"metrics": "{typo}"}}, "typo"),
        ({"unwatched": ["a@nowhere"]}, "nowhere"),
        ({"timezone": "Asia/Nowhere"}, "시간대"),
    ],
)  # fmt: skip
def test_a_file_that_cannot_run_says_what_to_change(change, says, tmp_path):
    base = {"company": "X", "sites": {"s": "S"}, "services": {"a": {"name": "A", "rps": 1}}}
    path = tmp_path / "company.yaml"
    path.write_text(yaml.safe_dump({**base, **change}, allow_unicode=True), "utf-8")
    with pytest.raises(CompanyError, match=says):
        load_company(path)


def test_a_scenario_about_a_service_that_is_not_there_is_refused(tidewell):
    with pytest.raises(CompanyError, match="inventory@moon"):
        day(tidewell, {**BAD, "where": "inventory@moon"})


# ── the world moves ──


def test_trouble_reaches_the_callers_and_nobody_else(tidewell):
    world = day(tidewell, BAD).world(tidewell).run_until(2400)

    def fails(unit):
        return world.value(unit, "error_ratio")

    assert fails("inventory@seoul") > 0.5
    assert fails("booking@seoul") > 0.2 and fails("web@seoul") > 0.1
    assert fails("payment@seoul") < 0.01 and fails("web@busan") < 0.01


def test_the_same_day_twice_is_the_same_day(tidewell):
    a, b = (day(tidewell, BAD).world(tidewell).run_until(3000) for _ in range(2))
    assert a.history == b.history and a.harm == b.harm


def test_only_what_somebody_did_makes_two_days_differ(tidewell):
    """An action elsewhere must not reshuffle the luck of a service it never touched."""
    a, b = (World(tidewell).run_until(600) for _ in range(2))
    b.act("restart", "notify@busan")
    a.run_until(1800), b.run_until(1800)
    assert a.history["web@seoul"] == b.history["web@seoul"]


@pytest.mark.parametrize(
    ("event", "cure", "useless"),
    [
        (BAD, ("rollback", "inventory@seoul"), ("restart", "inventory@seoul")),
        ({"what": "crash", "where": "payment@seoul", "size": 3},
         ("restart", "payment@seoul"), ("rollback", "payment@seoul")),
        ({"what": "bad_deploy", "where": "payment@seoul", "effect": "slow", "size": 20},
         ("rollback", "payment@seoul"), ("restart", "web@seoul")),
    ],
)  # fmt: skip
def test_the_right_action_ends_it_and_the_wrong_one_does_not(tidewell, event, cure, useless):
    scenario = day(tidewell, event)

    def after(act):
        world = scenario.world(tidewell).run_until(1800)
        world.act(*act)
        return outcome(tidewell, scenario, 1800, world)

    assert after(cure).fixed and after(cure).saved > 0.9
    assert not after(useless).fixed and after(useless).saved < 0.1


def test_nothing_here_can_mend_a_vendor(tidewell):
    scenario = day(tidewell, {"what": "external_down", "where": "cardnet"})
    world = scenario.world(tidewell).run_until(1800)
    world.act("restart", "payment@seoul")
    assert outcome(tidewell, scenario, 1800, world).saved is None


def test_a_front_that_another_front_calls_still_counts_its_own_customers():
    """What it did for its caller hid what it failed to do for its own customers."""

    def failed(web: dict, api: dict) -> float:
        company = Company(
            company="Two", sites={"hq": {"name": "본사"}}, services={"web": web, "api": api}
        )
        flaw = {"what": "bad_deploy", "where": "api@hq", "size": 0.5}
        return day(company, flaw).world(company).run_until(3600).failed_requests(1200, 3600)

    web, api = {"name": "웹", "rps": 40}, {"name": "API"}
    only_web = failed({**web, "calls": ["api"]}, api)
    only_api = failed(web, {**api, "rps": 40})
    both = failed({**web, "calls": ["api"]}, {**api, "rps": 40})
    assert both == pytest.approx(only_web + only_api, rel=0.03)


def test_an_expired_certificate_turns_customers_away(tidewell):
    """At the front nobody calls it but customers: they must be the ones who notice."""
    event = {"at": "10m", "what": "cert_expired", "where": "web@seoul", "lasts": "20m"}
    world = World(tidewell, [Event(**event)]).run_until(1200)
    assert world.value("web@seoul", "error_ratio") == pytest.approx(1)
    assert world.value("booking@seoul", "request_rate") == 0
    assert world.value("web@busan", "error_ratio") < 0.01
    assert world.run_until(2400).value("web@seoul", "error_ratio") < 0.01


@pytest.mark.parametrize("what", ["bad_deploy", "deploy", "ticket"])
def test_what_does_not_end_by_itself_refuses_an_end(what, tidewell):
    event = Event(at="10m", what=what, where="web@seoul", lasts="5m")
    assert "lasts" in event.problem(tidewell)


def test_a_typing_mistake_is_answered_in_words(tmp_path, capsys):
    of, wrong = HOME / "companies" / "tidewell.yaml", tmp_path / "wrong.yaml"
    company, text = str(of), of.read_text("utf-8")
    wrong.write_text(text.replace("rps:", "rsp:", 1), "utf-8")
    for line, said in (
        (["check", str(wrong)], "rsp: 없는 키입니다"),
        (["play", company, "--draw", "1", "--act", "restart", "web@seuol"], "'web@seuol'가 없습니다"),
        (["play", company, "--draw", "1", "--act", "restrat", "web@seoul"], "restrat"),
    ):  # fmt: skip
        assert main([*line, "--lang", "ko"]) == 2
        assert said in capsys.readouterr().err
    with pytest.raises(SystemExit):
        main(["serve", company, "--from", "70", "--lang", "ko"])
    assert "45m" in capsys.readouterr().err


def test_what_nothing_here_can_cure_has_no_best_action(tmp_path, capsys):
    """More servers may help against a slow network, so doing nothing must not be called the best."""
    path = str(HOME / "companies" / "tidewell.yaml")
    for what, best in (("slow_network", False), ("bad_deploy", True)):
        event = f"{{at: 20m, what: {what}, where: inventory@seoul}}"
        (tmp_path / "day.yaml").write_text(f"scenario: t\nevents: [{event}]\n")
        assert main(["play", path, str(tmp_path / "day.yaml"), "--lang", "ko"]) == 0
        assert ("최선의 조치" in capsys.readouterr().out) is best


def test_a_page_about_too_few_copies_says_since_when():
    few = {"name": "Few", "metric": "replicas_ready", "below": 3, "for_minutes": 2}
    wanted = {"name": "Wanted", "metric": "replicas_wanted", "below": 1, "for_minutes": 2}
    company = Company(
        company="Few",
        sites={"hq": {"name": "본사"}},
        services={"web": {"name": "웹", "rps": 40, "replicas": 3}},
        alerts=[few, wanted],
    )
    crash = {"what": "crash", "where": "web@hq", "size": 1}
    world = day(company, crash).world(company)
    call = wait_for_call(world)
    assert f"{world.when(1200):%H:%M}쯤부터" in call.says
    world = World(company).run_until(600)
    world.act("stop", "web@hq")
    assert "레플리카 수 불일치" in wait_for_call(world).says


def test_an_action_takes_time(tidewell):
    world = day(tidewell, BAD).world(tidewell).run_until(1800)
    world.act("rollback", "inventory@seoul")
    assert world.run_until(1815).value("inventory@seoul", "error_ratio") > 0.3
    assert world.run_until(2100).value("inventory@seoul", "error_ratio") < 0.01


def test_going_back_twice_does_not_bring_the_bad_version_out_again(tidewell):
    world = day(tidewell, BAD).world(tidewell).run_until(1800)
    good, bad = (r.version for r in world.units[BAD["where"]].releases[-2:])
    world.act("rollback", BAD["where"])
    world.run_until(2400)
    with contextlib.suppress(ActionRefused):
        world.act("rollback", BAD["where"])  # to something older still, or not at all
    assert good != bad and world.units[BAD["where"]].releases[-1].version != bad


def test_what_cannot_be_done_is_refused_and_changes_nothing(tidewell):
    world = World(tidewell).run_until(600)
    for bad in (("fly", "web@seoul"), ("restart", "web@moon"), ("scale", "web@seoul", 9999)):
        with pytest.raises(ActionRefused):
            world.act(*bad)
    assert not world.actions


# ── the call ──


def test_a_page_comes_from_the_tool_and_customers_when_there_is_none(tidewell):
    call = wait_for_call(day(tidewell, BAD).world(tidewell))
    assert call.by == "alert" and "11:20" in call.says
    blind = day(tidewell, BAD, {"at": "10m", "what": "tool", "tool": "metrics"})
    late = wait_for_call(blind.world(tidewell))
    assert late.by == "customers" and late.t > call.t


def test_a_drawn_day_is_one_somebody_notices_and_the_number_repeats_it(tidewell):
    first, again, other = (draw_scenario(tidewell, n) for n in (1, 1, 2))
    assert first == again != other
    assert wait_for_call(first.world(tidewell)) is not None


def test_particles():
    assert (josa("부산 웹", "이", "가"), josa("카드사", "이", "가")) == ("부산 웹이", "카드사가")


# ── the tools ──


def ask(world, face, path, **query):
    return Tools(world).answer(face, "GET", path, {k: [v] for k, v in query.items()})


def test_a_healthy_service_and_an_unwatched_one_look_the_same_until_you_ask_what_is_watched():
    company = load_company(HOME / "companies" / "fernhill.yaml")
    world = World(company).run_until(1200)
    assert ask(world, "alertmanager", "/api/v2/alerts") == []
    rules = ask(world, "prometheus", "/api/v1/rules")["data"]["groups"][0]["rules"]
    labels = [r["labels"] for r in rules]
    assert {"app": "DOC", "branch": "suwon", "severity": "page"} in labels
    assert {"app": "DOC", "branch": "jeju", "severity": "page"} not in labels


@pytest.mark.parametrize(
    ("tool", "face", "path", "query"),
    [
        ("alerts", "alertmanager", "/api/v2/alerts", {}),
        ("metrics", "prometheus", "/api/v1/query", {"query": "up"}),
        ("logs", "loki", "/loki/api/v1/query_range", {"query": '{app="web"}'}),
        ("deploys", "argocd", "/api/v1/applications/web-seo", {}),
        ("tickets", "jira", "/rest/api/3/search/jql", {"jql": 'component = "웹-서울"'}),
    ],
)
def test_every_tool_answers_breaks_and_is_mended(tidewell, tool, face, path, query):
    down = {"what": "tool", "tool": tool, "how": "error"}
    world = day(tidewell, down, {"at": "30m", **down, "how": "works"}).world(tidewell)
    ask(world.run_until(1000), face, path, **query)
    with pytest.raises(Reply) as gone:
        ask(world.run_until(1300), face, path, **query)
    assert gone.value.code == 500
    ask(world.run_until(1900), face, path, **query)


def test_a_stale_tool_answers_with_what_it_knew(tidewell):
    stale = {"at": "19m", "what": "tool", "tool": "logs", "how": "stale"}
    world = day(tidewell, stale, BAD).world(tidewell).run_until(2400)
    q = '{app="inventory",dc="seoul"}'
    got = ask(world, "loki", "/loki/api/v1/query_range", query=q, limit="5000")
    lines = [v for s in got["data"]["result"] for v in s["values"]]
    assert lines and not any("decode" in text or "template" in text for _, text in lines)
    assert max(int(at) for at, _ in lines) / 1e9 <= world.when(19 * 60).timestamp()


def test_a_name_the_tool_does_not_have_is_an_error_not_an_empty_answer(tidewell):
    world = World(tidewell).run_until(600)
    with pytest.raises(Reply) as no_app:
        ask(world, "argocd", "/api/v1/applications/ghost")
    with pytest.raises(Reply) as no_component:
        ask(world, "jira", "/rest/api/3/search/jql", jql='component = "ghost"')
    assert (no_app.value.code, no_component.value.code) == (403, 400)


def test_a_query_the_simulator_does_not_understand_is_refused_not_guessed(tidewell):
    world = World(tidewell).run_until(600)
    for query in ("rate(request_rate[5m])", 'error_ratio{job=~"("}', ""):
        with pytest.raises(Reply) as bad:
            ask(world, "prometheus", "/api/v1/query", query=query)
        assert bad.value.code == 400


def test_a_pattern_is_read_the_way_the_real_tools_read_one(tidewell):
    """In a double-quoted string a backslash is written twice; once is a mistake, not a guess."""
    world = World(tidewell).run_until(600)
    name = tidewell.called("metrics", "web@seoul").replace(".", "\\\\.")
    got = ask(world, "prometheus", "/api/v1/query", query=f'error_ratio{{job=~"{name}"}}')
    assert len(got["data"]["result"]) == 1
    for line in ('|~ "took=\\\\d+ms"', "|~ `took=\\d+ms`"):
        q = f'{{app="web",dc="seoul"}} {line}'
        assert ask(world, "loki", "/loki/api/v1/query_range", query=q)["data"]["result"], line
    with pytest.raises(Reply) as bad:
        ask(world, "prometheus", "/api/v1/query", query='error_ratio{job=~"web\\.seo"}')
    assert bad.value.code == 400


def test_a_ticket_search_it_cannot_do_is_refused(tidewell):
    world = World(tidewell).run_until(600)
    here = 'component = "웹-서울"'
    for more in ("", " ORDER BY created DESC", " AND status != Done ORDER BY created DESC"):
        ask(world, "jira", "/rest/api/3/search/jql", jql=here + more)
    for more in (' AND status = "In Progress"', " AND created >= -1d", " OR project = OPS"):
        with pytest.raises(Reply) as bad:
            ask(world, "jira", "/rest/api/3/search/jql", jql=here + more)
        assert bad.value.code == 400


def test_the_deploy_tool_takes_the_calls_argo_cd_takes(tidewell):
    world = World(tidewell).run_until(600)

    def post(what, body):
        app = f"/api/v1/applications/{tidewell.called('deploys', 'web@seoul')}"
        return Tools(world).answer("argocd", "POST", app + what, {}, body)

    v2 = {"resourceName": "web", "group": "apps", "version": "v1", "kind": "Deployment"}
    assert post("/resource/actions", "restart") == {}
    more = [{"name": "replicas", "value": "8"}]
    assert (
        post("/resource/actions/v2", {**v2, "action": "scale", "resourceActionParameters": more})
        == {}
    )
    assert [a.operation for a in world.actions] == ["restart", "scale"]
    assert world.run_until(720).value("web@seoul", "replicas_wanted") == 8
    for what, body in (
        ("/resource/actions", "scale"),  # the old call cannot say to how many
        ("/resource/actions/v2", {"action": "restart"}),
        ("/resource/actions/v2", {**v2, "action": "scale"}),
        ("/resource/actions/v2", {**v2, "action": "delete"}),
        ("/rollback", {}),
        ("/rollback", {"id": 99}),
    ):
        with pytest.raises(Reply) as no:
            post(what, body)
        assert no.value.code == 400, body
    assert "metadata" in post("/rollback", {"id": 0, "dryRun": True})
    assert len(world.actions) == 2


# ── live ──


def _get(url: str):
    with urllib.request.urlopen(url, timeout=5) as r:
        return json.loads(r.read()), r.headers["Date"]


def _post(url: str, body, kind="application/json"):
    data = json.dumps(body).encode()
    with urllib.request.urlopen(
        urllib.request.Request(url, data=data, headers={"Content-Type": kind}), timeout=5
    ) as r:
        return json.loads(r.read())


def test_the_control_room_breaks_mends_and_counts(tidewell):
    live = Live(tidewell, speed=0)
    with Served(live, 0) as served:
        room = served.room
        _post(f"{room}/jump", {"seconds": 1200})
        _post(f"{room}/event", BAD)
        _post(f"{room}/jump", {"seconds": 600})
        state, date = _get(f"{room}/state")
        assert date.startswith("Mon, 04 Jan 2027 11:30:00")  # the company's clock, not ours
        assert state["harm"] == state["harm_untouched"] > 0
        assert next(u for u in state["units"] if u["id"] == "web@seoul")["alarm"]
        app = f"{served.urls['argocd']}/api/v1/applications/inventory-seo"
        history = _get(app)[0]["status"]["history"]
        _post(f"{app}/rollback", {"id": history[-2]["id"]})
        _post(f"{room}/jump", {"seconds": 1800})
        state, _ = _get(f"{room}/state")
        assert state["harm"] < state["harm_untouched"] / 2
        assert not any(u["alarm"] for u in state["units"])
        assert [r["kind"] for r in state["log"]][0] == "event"


def test_a_question_waits_for_one_answer(tidewell):
    live = Live(tidewell, speed=0)
    with Served(live, 0) as served:
        id_ = _post(f"{served.room}/ask", {"who": "A", "text": "?", "choices": ["네", "아니요"]})[
            "id"
        ]
        assert _get(f"{served.room}/state")[0]["asked"][id_]["answer"] is None
        _post(f"{served.room}/answer", {"id": id_, "answer": "네"})
        for body in ({"id": id_, "answer": "아니요"}, {"id": 99, "answer": "네"}):
            with pytest.raises(urllib.error.HTTPError) as no:
                _post(f"{served.room}/answer", body)
            assert no.value.code == 400
        assert live.asked[id_]["answer"] == "네"


def test_another_sites_form_cannot_press_the_buttons(tidewell):
    with Served(Live(tidewell, speed=0), 0) as served:
        app = (
            f"{served.urls['argocd']}/api/v1/applications/{tidewell.called('deploys', 'web@seoul')}"
        )
        for url, body in ((f"{served.room}/event", BAD), (f"{app}/resource/actions", "restart")):
            with pytest.raises(urllib.error.HTTPError) as no:
                _post(url, body, kind="text/plain")
            assert no.value.code == 415
        assert not served.live.world.actions
        # a name somebody else owns, pointed at this computer
        for url in (f"{served.room}/state", f"{served.urls['prometheus']}/api/v1/query?query=up"):
            ask_as = urllib.request.Request(url, headers={"Host": "evil.example:9305"})
            with pytest.raises(urllib.error.HTTPError) as no:
                urllib.request.urlopen(ask_as, timeout=5)
            assert no.value.code == 403


def test_the_truth_is_not_on_the_tools_ports(tidewell):
    with Served(Live(tidewell, speed=0), 0) as served:
        for url in served.urls.values():
            with pytest.raises(urllib.error.HTTPError):
                urllib.request.urlopen(f"{url}/state", timeout=5)


def test_the_scenario_files_are_ones_somebody_notices(tidewell):
    for path in (HOME / "scenarios").glob("*.yaml"):
        assert wait_for_call(load_scenario(path, tidewell).world(tidewell)) is not None


def test_the_simulator_needs_nothing_but_two_packages():
    """Any agent can be put in front of it, because it knows none."""
    known = {*sys.stdlib_module_names, "infra_sim", "pydantic", "yaml"}
    for path in Path(infra_sim.__file__).parent.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text("utf-8"))):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else []
            if isinstance(node, ast.ImportFrom):
                names = [node.module or "infra_sim"]
            assert {n.split(".")[0] for n in names} <= known, path.name


def test_recovered_means_no_page_is_still_out(tidewell):
    sick = day(tidewell, BAD)
    left = outcome(tidewell, sick, 1800, sick.world(tidewell))
    assert not left.fixed and not left.alone
    mended = sick.world(tidewell).run_until(1800)
    mended.act("rollback", BAD["where"])
    done = outcome(tidewell, sick, 1800, mended)
    assert done.fixed and not done.alone
