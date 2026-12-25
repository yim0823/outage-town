"""How close the simulator is to something that really broke, how it learns, and how a company file is
made from what a company already has. "Reality" here is another run of the simulator whose settings
the test hides: then what should come out is known. No downloaded data, no model."""

from __future__ import annotations

import json
import math
import random
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from infra_sim import Company, CompanyError, Scenario, World, draw_scenario, load_company
from infra_sim.__main__ import main
from infra_sim.answers import Answers, Part
from infra_sim.build import from_kubernetes, from_seen
from infra_sim.compare import Known, Reader, learn, predict, read_off
from infra_sim.likeness import LATENCY, OK, RATE, Record, another_day, nothing, score
from infra_sim.live import Live, Served, tell
from infra_sim.scenario import CURE, wait_for_call
from infra_sim.tools import plug_in
from infra_sim.words import speak

speak("ko")  # the words these tests look for

HOME = Path(__file__).parent.parent
ONE = {"one": "한 곳"}


@pytest.fixture(scope="module")
def marlow() -> Company:
    return load_company(HOME / "companies" / "marlow.yaml")


def shop(**services) -> Company:
    rows = {k: {"name": k, "retries": 0, "blocking": False, **v} for k, v in services.items()}
    return Company(company="Shop", sites=ONE, services=rows)


def after(company: Company, minutes: int = 40, **event) -> World:
    scenario = Scenario(scenario="t", events=[{"at": "20m", **event}]).check(company)
    return scenario.world(company).run_until(minutes * 60)


# ── an answer's time is a spread ──


def test_the_quantiles_are_those_of_the_same_thing_drawn_a_hundred_thousand_times():
    rnd = random.Random(3)
    mean, var, stalls, stall = 0.05, 0.02**2, 0.3, 0.2
    s2 = math.log(1 + var / mean**2)

    def once() -> float:
        n, left = 0, rnd.random()
        while (left := left - math.exp(-stalls) * stalls**n / math.factorial(n)) > 0:
            n += 1
        return rnd.lognormvariate(math.log(mean) - s2 / 2, math.sqrt(s2)) + n * stall

    drawn = sorted(once() for _ in range(100_000))
    ours = Answers([Part(1.0, mean, var, stalls)], stall)
    for q in (0.5, 0.7, 0.95, 0.99):
        assert ours.quantile(q) == pytest.approx(drawn[int(q * 100_000)], rel=0.06)


def test_a_tool_that_counts_between_edges_is_wrong_the_way_the_real_one_is():
    ours = Answers([Part(1.0, 0.030, 0.003**2)])
    assert ours.quantile(0.9) == pytest.approx(0.034, abs=0.001)
    assert ours.quantile(0.9, [0.025, 0.05, 0.1]) == pytest.approx(0.047, abs=0.002)


# ── what waits for what ──


def test_only_the_slowest_of_those_asked_together_is_waited_for():
    legs = {"a": {"latency_ms": 100}, "b": {"latency_ms": 80}}
    one_by_one = World(shop(web={"rps": 5, "latency_ms": 1, "calls": ["a", "b"]}, **legs))
    together = World(shop(web={"rps": 5, "latency_ms": 1, "at_once": ["a", "b"]}, **legs))
    queued = World(shop(web={"rps": 5, "latency_ms": 1, "after": ["a", "b"]}, **legs))
    assert one_by_one.units["web@one"].usually == pytest.approx(0.182, abs=0.003)
    assert together.units["web@one"].usually == pytest.approx(0.101, abs=0.003)
    assert queued.units["web@one"].usually == pytest.approx(0.001, abs=0.001)


def test_what_is_optional_or_queued_can_fail_and_nobody_upstream_does():
    for how in ({"calls": ["ads"], "optional": ["ads"]}, {"after": ["ads"]}):
        w = after(
            shop(web={"rps": 20, **how}, ads={}), what="bad_deploy", where="ads@one", size=0.9
        )
        assert w.value("ads@one", "error_ratio") > 0.8
        assert w.value("web@one", "error_ratio") < 0.01


def test_one_page_in_ten_breaks_one_request_in_ten():
    pages = {"보기": {"share": 9}, "사기": {"share": 1, "calls": ["pay"]}}
    w = after(shop(web={"rps": 50, "pages": pages}, pay={}), what="crash", where="pay@one", size=3)
    assert w.value("web@one", "error_ratio") == pytest.approx(0.1, abs=0.01)


def test_people_who_wait_for_an_answer_ask_less_when_it_is_slow():
    def asked(**more) -> float:
        company = shop(
            web={"rps": 50, "latency_ms": 50, "timeout_ms": 30000, "headroom": 200, **more}
        )
        slow = after(company, what="bad_deploy", where="web@one", effect="pause", size=4000)
        return slow.value("web@one", RATE) / World(company).run_until(2400).value("web@one", RATE)

    assert asked() == pytest.approx(1.0, abs=0.01)
    assert asked(think_s=2) == pytest.approx(2.05 / 6.05, abs=0.03)


def test_waiting_uses_up_the_threads_of_a_service_that_has_one_for_each_request():
    def web(blocking: bool) -> World:
        company = shop(
            web={"rps": 50, "calls": ["db"], "timeout_ms": 5000, "blocking": blocking},
            db={"latency_ms": 5},
        )
        return after(company, what="slow_network", where="db@one", size=2000)

    assert web(True).value("web@one", "error_ratio") > 0.5
    assert web(False).value("web@one", "error_ratio") < 0.01


def test_an_answer_does_not_take_longer_than_everybody_was_willing_to_wait():
    company = shop(
        web={"rps": 50, "calls": ["db"], "blocking": True}, db={"latency_ms": 5, "blocking": True}
    )
    w = after(company, what="slow_network", where="db@one", size=60000)
    # its own line (2 s), then one call it gives up on (2 s), and the spread of both
    assert max(w.history["web@one"]["latency_p95_seconds"]) < 6


def test_a_lost_packet_is_felt_at_the_slow_end_and_not_in_the_middle():
    company = shop(web={"rps": 20, "calls": ["api"], "latency_ms": 10}, api={"latency_ms": 10})
    w = after(company, what="lossy_network", where="api@one", size=0.08)
    spread = w.units["web@one"].answers
    assert spread.quantile(0.5) < 0.05 and spread.quantile(0.95) > 0.2


# ── every kind of trouble reaches a customer, and what mends it does ──

KINDS = [
    dict(what="bad_deploy", effect="connections", where="checkout@main", size=0.08),
    dict(what="bad_deploy", effect="queries", where="book@main", size=14),
    dict(what="bad_deploy", effect="pause", where="search@main", size=3000),
    dict(what="hog", takes="memory", where="book-db@main", size=5),
    dict(what="disk_fills", where="order-db@main", size=0.05),
    dict(what="slow_network", where="book-db@main", size=1000),
    dict(what="lossy_network", where="book-db@main", size=0.3),
    dict(what="cert_expired", where="pg"),
    dict(what="dns_down", where="west", size=0.5),
]


@pytest.mark.parametrize("event", KINDS, ids=lambda e: e.get("effect") or e["what"])
def test_trouble_is_noticed_is_told_in_words_and_ends_with_its_cure(marlow, event):
    scenario = Scenario(scenario="t", events=[{"at": "20m", **event}]).check(marlow)
    world = scenario.world(marlow)
    call = wait_for_call(world, limit=3 * 3600)
    assert call is not None
    assert tell(marlow, scenario.events[0])
    hurt = world.run_until(max(world.t, 3000)).value(call.unit, "error_ratio")
    assert hurt > 0.03
    if cure := CURE[event["what"]]:
        world.act(cure, event["where"])
        world.run_until(world.t + 1800)
        assert world.value(call.unit, "error_ratio") < 0.01
    elsewhere = "west" if "main" in event["where"] else "main"
    if event["where"] != "pg":
        assert max(world.history[f"storefront@{elsewhere}"]["error_ratio"]) < 0.01


def test_a_release_that_keeps_its_connections_is_eased_by_a_restart_and_comes_back(marlow):
    w = after(marlow, 32, what="bad_deploy", effect="connections", where="checkout@main", size=0.08)
    full = w.value("order-db@main", "busy_worker_ratio")
    w.act("restart", "checkout@main")
    eased = w.run_until(w.t + 180).value("order-db@main", "busy_worker_ratio")
    again = w.run_until(w.t + 1200).value("order-db@main", "busy_worker_ratio")
    assert full > 0.8 and eased < 0.5 and again > 0.8


def test_a_full_disk_shows_in_the_graphs_and_in_what_the_database_writes(marlow):
    w = after(marlow, 45, what="disk_fills", where="order-db@main", size=0.05)
    assert w.value("order-db@main", "disk_ratio") == 1.0
    assert any("No space left" in says for says, _ in w.errors["order-db@main"][-1])
    assert ("DiskAlmostFull", "order-db@main") in {(f.rule.name, f.unit) for f in w.firing()}


def test_a_neighbour_on_the_same_machine_suffers_and_its_own_graphs_do_not_say_why(marlow):
    w = after(marlow, what="hog", takes="memory", where="book-db@main", size=8)
    near = [u for u in w.units if u.endswith("@main") and w._together("book-db@main", u) > 0]
    beside = next(u for u in near if u not in ("book-db@main",) and not marlow.calls(u))
    calm = World(marlow).run_until(w.t)
    assert w.units[beside].answers.mean > calm.units[beside].answers.mean * 1.5
    assert w.value(beside, "memory_ratio") == pytest.approx(calm.value(beside, "memory_ratio"))


def test_drawn_days_at_a_company_with_databases_have_their_troubles_too(marlow):
    seen = {(e := draw_scenario(marlow, n).cause).what + e.effect * (e.what == "bad_deploy") for n in range(1, 13)}  # fmt: skip
    assert seen & {
        "disk_fills",
        "hog",
        "slow_network",
        "bad_deployconnections",
        "bad_deployqueries",
    }
    assert len(seen) >= 5


def test_a_database_trouble_where_there_is_no_database_is_refused():
    with pytest.raises(CompanyError, match="kind: database"):
        after(shop(web={"rps": 5}), what="bad_deploy", effect="queries", where="web@one")


# ── likeness ──


def record(n: int, kind="delay", where="b", **changes) -> Record:
    calm = {s: {LATENCY: 0.1, RATE: 10.0} for s in changes}
    hurt = {s: {LATENCY: 0.1 * x, RATE: 9.0} for s, x in changes.items()}
    return Record(str(n), kind, where, calm, hurt)


def test_nothing_changes_scores_zero_and_the_truth_scores_one():
    r = record(1, a=4.0, b=50.0, c=1.0)
    right = score([(r, r.changes)])
    assert right.skill == pytest.approx(1) and right.found == (1, 1) and right.false == (0, 1)
    assert right.rate_off == pytest.approx(0)
    assert score([(r, nothing(r))]).skill == 0
    assert score([(r, {**r.changes, ("b", LATENCY): 0.0})]).skill == pytest.approx(
        1
    )  # struck: not counted
    assert score([(r, {**r.changes, ("c", LATENCY): 2.0})]).false == (1, 2)


def test_reality_is_scored_by_its_other_days_and_not_by_itself():
    rows = [record(1, a=4.0), record(2, a=4.0), record(3, a=2.0), record(4, where="z", a=9.0)]
    said = another_day(rows)
    assert said(rows[2])["a", LATENCY] == pytest.approx(math.log(4))
    assert said(rows[3]) == {}


def reality(company: Company, event: dict, n: int, kind: str, notes: dict | None = None) -> Record:
    """Somebody else's shop, as a monitoring tool would have seen it break."""
    calm = World(company).run_until(1800)
    hurt = after(company, 30, **event)

    def see(w: World) -> dict:
        return {
            u.split("@")[0]: {
                LATENCY: read_off(w, u),
                RATE: w.value(u, RATE),
                OK: 1 - w.value(u, "error_ratio"),
            }
            for u in w.units
        }

    return Record(
        f"r{n}", kind, event["where"].split("@")[0], see(calm), see(hurt), notes=notes or {}
    )


CALLS = dict(web=["api", "ads"], api=["db"], pay=["db"])
TIMES = dict(web=9, api=25, ads=14, db=6)


def built(**times) -> Company:
    rest = {"timeout_ms": 60000, "headroom": 5000}
    return shop(
        web={"rps": 40, "latency_ms": times["web"], "calls": CALLS["web"], **rest},
        api={"latency_ms": times["api"], "calls": {"db": 3}, **rest},
        ads={"latency_ms": times["ads"], **rest},
        db={"latency_ms": times["db"], **rest},
    )


def test_it_learns_how_bad_a_fault_is_from_one_service_and_foretells_the_others():
    truth, file = built(**TIMES), built(web=1, api=1, ads=1, db=1)  # the file has no times in it
    lossy = [
        reality(truth, dict(what="lossy_network", where=f"{s}@one", size=0.13), i, "loss")
        for i, s in enumerate(("ads", "db", "api"))
    ]
    slow = [
        reality(truth, dict(what="slow_network", where=f"{s}@one", size=400), i + 9, "delay")
        for i, s in enumerate(("ads", "db", "api"))
    ]
    past = [r for r in lossy + slow if r.where == "ads"]
    known = learn(file, past, Reader())
    assert known.sizes == {"loss": 0.13, "delay": 400}
    unseen = [r for r in lossy + slow if r.where != "ads"]
    assert score(predict(file, unseen, known, Reader())).skill > 0.9
    wrong = Known({"loss": 0.02, "delay": 50})
    assert score(predict(file, unseen, wrong, Reader())).skill < 0.7


def test_failures_are_scored_too_when_the_record_says_how_many():
    truth = built(**TIMES)
    event = dict(what="bad_deploy", effect="errors", where="db@one", size=0.05)
    r = reality(truth, event, 1, "errors", {"size": 0.05})
    got = score(predict(truth, [r], Known(), Reader()), metric=OK)
    assert got.skill > 0.9 and got.found == (2, 2)


# ── a file nobody wrote ──


def watched(company: Company, hours: int = 24) -> tuple[list, dict]:
    """What tracing and metrics would show of a company: who calls whom, and numbers every 5 minutes."""
    w = World(company).run_until(hours * 3600)
    calls = [(u.split("@")[0], c.split("@")[0]) for u in w.units for c, _ in company.calls(u)]
    numbers = {}
    for u, rows in w.history.items():
        every = [rows[RATE][i : i + 20] for i in range(0, len(rows[RATE]), 20)]
        rate = [sum(x) / len(x) for x in every]
        numbers[u.split("@")[0]] = {RATE: rate, LATENCY: [w.units[u].usually] * len(rate)}
    return calls, numbers


def test_a_company_is_drawn_from_its_traces_and_ordinary_numbers():
    truth = shop(
        web={"rps": 40, "latency_ms": 9, "calls": {"api": 2, "ads": 0.5}},
        batch={"rps": 6, "latency_ms": 30, "calls": {"api": 5}},
        api={"latency_ms": 20, "calls": {"db": 3}},
        ads={"latency_ms": 14},
        db={"latency_ms": 5},
    )
    calls, numbers = watched(truth)
    draft = from_seen("Drawn", calls, {**numbers, "ghost": {RATE: [0.0], LATENCY: [0.1]}})
    drawn = Company(**draft.company)
    assert set(drawn.services) == {"web", "batch", "api", "ads", "db"}
    assert drawn.services["db"].kind == "database"
    assert drawn.services["web"].per_request == pytest.approx({"api": 2, "ads": 0.5}, rel=0.25)
    assert drawn.services["batch"].per_request == pytest.approx({"api": 5}, rel=0.6)
    assert drawn.services["api"].per_request == pytest.approx({"db": 3}, rel=0.05)
    assert "ghost" in draft.yaml()
    # and it breaks as the one it was drawn from does
    event = dict(what="bad_deploy", effect="pause", where="db@one", size=200)
    a, b = after(truth, **event), after(drawn, **event)
    for u in ("web@one", "api@one"):
        assert b.units[u].answers.mean == pytest.approx(a.units[u].answers.mean, rel=0.3)


def test_who_asks_a_database_quick_questions_is_told_by_how_fast_it_answers_itself():
    """Its average is 14 ms, and one caller answers in 6: that one's questions are the quick ones."""
    flat = [10.0, 12.0, 9.0, 11.0]
    numbers = {
        "read": {RATE: [x * 9 for x in flat], LATENCY: [0.006] * 4},
        "write": {RATE: flat[::-1], LATENCY: [0.090] * 4},
        "db": {
            RATE: [a * 9 + b for a, b in zip(flat, flat[::-1], strict=True)],
            LATENCY: [0.014] * 4,
        },
    }
    draft = from_seen("Reads", [("read", "db"), ("write", "db")], numbers)
    weighs = {
        s: row.get("weighs", {}).get("db", 1.0) for s, row in draft.company["services"].items()
    }
    assert weighs["read"] < 0.5 and weighs["write"] > 4
    w = after(Company(**draft.company), what="bad_deploy", effect="pause", where="db@one", size=200)
    for u in ("read@one", "write@one"):  # quick or not, what is wrong with it hits every question
        assert w.units[u].answers.mean - w.units[u].usually == pytest.approx(0.2, rel=0.15)


def test_a_service_that_calls_back_does_not_hang_the_builder():
    row = {RATE: [5.0, 6.0, 7.0], LATENCY: [0.02] * 3}
    draft = from_seen("Loop", [("a", "b"), ("b", "c"), ("c", "a")], {"a": row, "b": row, "c": row})
    assert "c → a" in draft.yaml()
    assert World(Company(**draft.company)).run_until(600)


MANIFESTS = """
apiVersion: apps/v1
kind: Deployment
metadata: {name: web}
spec:
  replicas: 4
  template:
    metadata: {labels: {app: web}}
    spec:
      containers:
      - name: c
        env:
        - {name: CART_ADDR, value: "cart-svc:7070"}
        - {name: NOTE, value: "not cart-svc-old, nor xcart-svc"}
---
apiVersion: v1
kind: List
items:
- apiVersion: apps/v1
  kind: Deployment
  metadata: {name: cart}
  spec:
    template:
      metadata: {labels: {app: cart}}
      spec: {containers: [{name: c, args: ["--store=redis-cart.shop:6379"]}]}
- apiVersion: apps/v1
  kind: StatefulSet
  metadata: {name: redis-cart}
  spec: {template: {metadata: {labels: {app: r}}, spec: {containers: [{name: c}]}}}
- {apiVersion: apps/v1, kind: Deployment, metadata: {name: idle}, spec: {template: {metadata: {labels: {app: i}}, spec: {containers: [{name: c}]}}}}
---
{apiVersion: v1, kind: Service, metadata: {name: cart-svc}, spec: {selector: {app: cart}}}
---
{apiVersion: v1, kind: Service, metadata: {name: redis-cart}, spec: {selector: {app: r}}}
"""


def test_manifests_say_who_calls_whom(tmp_path, capsys):
    services = from_kubernetes("Shop", MANIFESTS).company["services"]
    assert services["web"] | {"calls": ["cart"], "replicas": 4, "rps": 50} == services["web"]
    assert services["cart"]["calls"] == ["redis-cart"]
    assert services["redis-cart"]["kind"] == "database"
    assert "idle" not in services  # nobody calls it and it calls nobody
    (tmp_path / "all.yaml").write_text(MANIFESTS)
    assert main(["build", "--kubernetes", str(tmp_path / "all.yaml"), "--name", "Shop"]) == 0
    draft = capsys.readouterr().out
    assert "이름을 보고 데이터베이스로 정함: redis-cart" in draft
    (tmp_path / "shop.yaml").write_text(draft)
    assert main(["check", str(tmp_path / "shop.yaml")]) == 0


def test_manifests_without_their_services_make_no_empty_company(tmp_path, capsys):
    alone = "\n---\n".join(x for x in MANIFESTS.split("\n---\n") if "kind: Service," not in x)
    (tmp_path / "all.yaml").write_text(alone)
    ask = ["build", "--kubernetes", str(tmp_path / "all.yaml"), "--name", "Shop"]
    assert main(ask) == 2
    said = capsys.readouterr()
    assert not said.out and "Service" in said.err and "--front" in said.err
    assert main([*ask, "--front", "web"]) == 0
    assert "web" in capsys.readouterr().out


def test_the_command_line_compares_a_company_with_its_past(tmp_path, capsys):
    truth = built(**TIMES)
    rows = [
        reality(truth, dict(what="slow_network", where=f"{s}@one", size=200), i, "delay")
        for i, s in enumerate(("ads", "db", "db"))
    ]
    (tmp_path / "past.json").write_text(json.dumps([vars(r) for r in rows]))
    (tmp_path / "shop.yaml").write_text(
        json.dumps(truth.model_dump(mode="json", exclude_none=True))
    )
    argv = ["compare", str(tmp_path / "shop.yaml"), str(tmp_path / "past.json"), "--learn"]
    assert main([*argv, "ads"]) == 0
    out = capsys.readouterr().out
    assert "'delay': 200" in out and "2건" in out and "반복 실험(상한)   2건" in out
    assert main([*argv, "nobody"]) == 2


@pytest.mark.parametrize("name", ["boutique", "sockshop"])
def test_the_two_public_shops_run(name):
    world = World(load_company(HOME / "likeness" / f"{name}.yaml")).run_until(1800)
    assert max(max(r["error_ratio"]) for r in world.history.values()) < 0.03


# ── a tool of the company's own ──


def test_a_tool_is_plugged_in_without_touching_the_simulator(marlow):
    """Zabbix, from a file outside the package, asked over HTTP as its public API says to ask."""
    name, module = plug_in(f"zabbix={HOME / 'tools' / 'zabbix.py'}")
    live = Live(marlow, speed=0.0, more={name: module})

    def ask(url: str, method: str, **params) -> dict:
        body = json.dumps({"jsonrpc": "2.0", "method": method, "params": params, "id": 1}).encode()
        request = urllib.request.Request(
            f"{url}/api_jsonrpc.php", data=body, headers={"Content-Type": "application/json"}
        )
        with urllib.request.urlopen(request, timeout=5) as resp:
            return json.loads(resp.read())

    with Served(live, 0, hang=0.1) as served:
        url = served.urls["zabbix"]
        groups = {g["name"]: g["groupid"] for g in ask(url, "hostgroup.get")["result"]}
        assert "storefront-mn" in groups and "mailer-ws" not in groups  # nobody watches that one
        checkout = {"groupids": [groups["checkout-mn"]]}
        assert ask(url, "problem.get", **checkout)["result"] == []
        live.strike(Scenario(scenario="t", events=[dict(at="0s", what="crash", where="checkout@main", size=3)]).events[0])  # fmt: skip
        live.jump(600)
        assert ask(url, "problem.get", **checkout)["result"]
        assert "error" in ask(url, "user.get")
        live.strike(Scenario(scenario="t", events=[dict(at="0s", what="tool", tool="metrics")]).events[0])  # fmt: skip
        with pytest.raises(urllib.error.HTTPError):
            ask(url, "hostgroup.get")


@pytest.mark.parametrize("text", ["loki=x.py", "Zabbix", "cmdb=/no/such/file.py", "cmdb={empty}"])
def test_a_tool_that_cannot_be_plugged_in_says_why(text, tmp_path):
    (empty := tmp_path / "empty.py").write_text("x = 1\n")
    with pytest.raises(CompanyError, match="--tool"):
        plug_in(text.format(empty=empty))
