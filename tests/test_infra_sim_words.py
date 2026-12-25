"""Korean and English: whoever reads one of them never meets the other, and nothing else changes."""

from __future__ import annotations

import ast
import json
import re
import urllib.request
from pathlib import Path

import pytest
import yaml

from infra_sim import Company, Scenario, draw_scenario, load_company, words
from infra_sim.__main__ import main
from infra_sim.likeness import load_records
from infra_sim.live import PAGE, Live, Served, tell
from infra_sim.scenario import CURE, Event, outcome, wait_for_call
from infra_sim.tools import Tools
from infra_sim.world import World

HOME = Path(__file__).parent.parent
COMPANIES = sorted((HOME / "companies").glob("*.yaml"))
MARLOW = HOME / "companies" / "marlow.yaml"
KOREAN = re.compile("[가-힣]")
# the user guide, here or where the simulator stands alone
GUIDES = [
    next(p for p in (HOME / "docs" / f"GUIDE{x}.md", HOME / f"README{x}.md") if p.exists())
    for x in ("", ".en")
]
# one of everything that can happen, at Marlow
EVERYTHING = [
    *({"what": "bad_deploy", "where": "checkout@main", "effect": e}
      for e in ("errors", "slow", "pause", "leak", "connections", "queries")),
    *({"what": "hog", "where": "book@west", "takes": t} for t in ("cpu", "memory", "disk")),
    *({"what": "tool", "tool": t, "how": h}
      for t in ("alerts", "metrics", "logs", "deploys", "tickets") for h in ("error", "hang", "stale", "works")),
    {"what": "deploy", "where": "book@main"},
    {"what": "surge", "where": "storefront@main"},
    {"what": "crash", "where": "book@main", "size": 1},
    {"what": "external_down", "where": "pg"},
    {"what": "slow_network", "where": "west"},
    {"what": "lossy_network", "where": "book@west"},
    {"what": "disk_fills", "where": "book-db@west"},
    {"what": "cert_expired", "where": "pg"},
    {"what": "dns_down", "where": "main"},
    {"what": "ticket", "where": "pay@main", "says": "slow since lunch"},
]  # fmt: skip


@pytest.mark.parametrize("path", COMPANIES, ids=lambda p: p.stem)
def test_a_company_file_has_every_name_in_both_languages(path):
    ko, en = load_company(path, "ko"), load_company(path, "en")
    assert ko.units == en.units and ko.about != en.about
    for x in [*en.units, *en.externals]:
        assert KOREAN.search(ko.say(x)) and not KOREAN.search(en.say(x)), x
        # read in the other language, either says what the other company says
        assert ko.say(x, "en") == en.say(x) and en.say(x, "ko") == ko.say(x)
    for unit in en.units:
        for tool in ("alerts", "metrics", "logs", "deploys", "tickets"):
            assert not KOREAN.search(str(en.called(tool, unit)))


def test_every_event_is_told_in_both_languages():
    marlow = load_company(MARLOW, "ko")
    events = [Event(at="1m", **e) for e in EVERYTHING]
    assert {e.what for e in events} == {*CURE, "deploy", "tool", "ticket"}
    for e in events:
        assert e.problem(marlow) is None
        said, told = tell(marlow, e), tell(marlow, e, "en")
        assert KOREAN.search(said) and not KOREAN.search(told), told
    assert tell(marlow, Event(at="1m", what="crash", where="book@main", size=1), "en") == (
        "Main Book info: 1 replica went down"
    )


def test_one_name_is_enough_and_says_the_same_in_both():
    shop = {"name": "Shop", "rps": 5}
    small = Company(company="Small", language="en", sites={"one": "Only"}, services={"shop": shop})
    assert small.say("shop@one") == small.say("shop@one", "ko") == "Only Shop"
    half = {"name": {"ko": "가게"}, "rps": 5}
    small = Company(company="Small", language="en", sites={"one": "Only"}, services={"shop": half})
    assert small.say("shop@one") == "Only 가게"  # better than nothing
    lonely = {"shop": shop, "stock": {"name": "Stock"}}
    with pytest.raises(ValueError, match="stock@one: no request ever reaches it"):
        Company(company="Small", language="en", sites={"one": "Only"}, services=lonely)


def test_the_language_changes_the_words_and_no_number():
    ko, en = load_company(MARLOW, "ko"), load_company(MARLOW, "en")
    day = [draw_scenario(c, 5) for c in (ko, en)]
    assert day[0] == day[1]
    called = [wait_for_call(d.world(c)) for d, c in zip(day, (ko, en), strict=True)]
    assert (called[0].t, called[0].unit) == (called[1].t, called[1].unit)
    assert KOREAN.search(called[0].says) and not KOREAN.search(called[1].says)
    ends = [outcome(c, d, called[0].t, d.world(c)) for d, c in zip(day, (ko, en), strict=True)]
    assert ends[0] == ends[1]
    unit = 'component = "Main/{}"'
    tickets = [
        t["fields"]["summary"]
        for name in ("Checkout", "Payment", "Search", "Reviews", "Storefront", "Book info")
        for t in Tools(World(en)).answer(
            "jira", "GET", "/rest/api/3/search/jql", {"jql": [unit.format(name)]}, None
        )["issues"]
    ]
    assert tickets and not KOREAN.search(str(tickets))


def _state(room: str, query: str) -> dict:
    with urllib.request.urlopen(f"{room}/state{query}", timeout=5) as r:
        return json.loads(r.read())


def test_two_people_read_one_control_room_each_in_their_own_language():
    marlow = load_company(MARLOW, "ko")
    day = Scenario(scenario="t", events=[{"at": "20m", **e} for e in EVERYTHING]).check(marlow)
    live = Live(marlow, day, speed=0)
    live.jump(2400)
    live.act("rollback", "checkout@main")
    live.act("restart", "book@main")
    live.act("scale", "pay@main", 5)
    live.reply(live.question("Agent", "Shall I?", ["Yes", "No"]), "Yes")
    with Served(live, 0) as served:
        ko, en = _state(served.room, "?lang=ko"), _state(served.room, "?lang=en")
        assert _state(served.room, "") == ko == _state(served.room, "?lang=xx")
    assert not KOREAN.search(json.dumps(en, ensure_ascii=False).replace(marlow.about, ""))
    assert {r["kind"] for r in en["log"]} == {"event", "act", "alert", "note"}
    assert (ko["language"], en["language"]) == ("ko", "en")
    same = ("t", "harm", "harm_trail", "tools")
    assert [ko[k] for k in same] == [en[k] for k in same]
    assert "A person" in {r.get("who") for r in en["log"]}
    assert "사람" in {r.get("who") for r in ko["log"]}


def test_the_page_has_every_word_in_both_languages():
    page = PAGE.read_text("utf-8")
    start, middle = page.index("const TEXT = {"), page.index("\n  en: {")
    end = page.index("\n};", middle)
    outside = page[:start] + page[end:]
    assert set(KOREAN.findall(outside)) <= set("언어한국")  # the names of the languages
    assert not KOREAN.search(page[middle:end])

    def keys(part: str) -> set[str]:
        bare = re.sub(r'"[^"]*"|`[^`]*`', '""', part)
        return set(re.findall(r"[\s{](\w+): (?=[\"({])", bare)) - {"ko", "en"}

    ko, en = keys(page[start:middle]), keys(page[middle:end])
    used = set(re.findall(r"\bT\.(\w+)", page))
    used |= set(re.findall(r'data-(?:t|label)="(\w+)"', page))
    assert ko == en and len(ko) > 60
    assert used <= ko
    assert ko - used == {"alerts", "metrics", "logs", "deploys", "tickets", "event", "act", "alert"}


def test_the_command_line_speaks_either_and_forgets_it_afterwards(capsys, monkeypatch):
    monkeypatch.setattr(words, "_chosen", "ko")
    company, scenario = str(MARLOW), ["--draw", "3"]
    for line in (["check", company], ["play", company, *scenario], ["play", company, *scenario, "--act", "rollback", "checkout@west"]):  # fmt: skip
        assert main([*line, "--lang", "en"]) == 0
        said = capsys.readouterr().out
        assert said and not KOREAN.search(said)
        assert main(line) == 0
        assert KOREAN.search(capsys.readouterr().out)
    for wrong in (["play", company], ["build"], ["check", company + "x"], ["check", __file__]):
        assert main(["--lang", "en", *wrong]) == 2
        assert not KOREAN.search(capsys.readouterr().err)
    for help_ in (["-h"], ["serve", "-h"], ["build", "-h"], ["compare", "-h"], ["play", "-h"]):
        with pytest.raises(SystemExit):
            main([*help_, "--lang", "en"])
        assert not KOREAN.search(capsys.readouterr().out)
    assert words.language() == "ko"


@pytest.mark.parametrize(
    ("told", "spoken"),
    [
        ({"LANG": "ko_KR.UTF-8"}, "ko"),
        ({"LANG": "en_US.UTF-8"}, "en"),
        ({"LANG": "de_DE.UTF-8"}, "en"),
        ({"LANG": "ko_KR.UTF-8", "LC_ALL": "C"}, "en"),
        ({"LANG": "en_US.UTF-8", "INFRA_SIM_LANG": "ko"}, "ko"),
    ],
)
def test_without_being_told_it_speaks_what_the_computer_does(told, spoken, monkeypatch):
    monkeypatch.setattr(words, "_chosen", None)
    for x in ("INFRA_SIM_LANG", "LC_ALL", "LC_MESSAGES", "LANG"):
        monkeypatch.delenv(x, raising=False)
    for k, v in told.items():
        monkeypatch.setenv(k, v)
    assert words.language() == spoken
    assert Company(company="S", sites={"a": "A"}, services={"b": {"name": "B", "rps": 1}}).language == spoken  # fmt: skip


def test_no_korean_sentence_stands_without_its_english():
    """In the code, a Korean string is an argument of ``say`` (or its short names) or has its English
    beside it in a table. Something said in Korean only would reach an English reader."""

    def has_english(node: ast.AST, above: dict[ast.AST, ast.AST]) -> bool:
        while node in above:
            node = above[node]
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") in ("say", "wrong", "no"):  # fmt: skip
                return len(node.args) >= 2
            if isinstance(node, ast.Tuple) and any(
                isinstance(x, ast.Constant) and isinstance(x.value, str) and not KOREAN.search(x.value)
                for x in node.elts
            ):  # fmt: skip
                return True
            if isinstance(node, ast.FunctionDef):
                return node.name == "_tell_ko"
        return False

    beside = (p for d in ("agents", "likeness", "tools") for p in (HOME / d).glob("*.py"))
    for path in (*Path(words.__file__).parent.glob("*.py"), *beside):
        tree = ast.parse(path.read_text("utf-8"))
        above = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and KOREAN.search(str(node.value)):
                about_code = isinstance(above[node], ast.Expr)  # a docstring
                assert about_code or has_english(node, above), f"{path.name}:{node.lineno}"


# ── the user guide ──


def _blocks(text: str, of: str) -> list[str]:
    return re.findall(rf"```{of}\n(.*?)```", text, re.S)


def test_both_guides_say_the_same():
    """A key, an event or a command added to one is missing from the other: this is where it shows."""
    ko, en = (p.read_text("utf-8") for p in GUIDES)
    assert [len(x) for x in re.findall(r"^#+", ko, re.M)] == [
        len(x) for x in re.findall(r"^#+", en, re.M)
    ]

    def keys(text):  # the first cell of every table row, without its heading
        rows = re.findall(r"^\| ([^|]+) \|", text, re.M)
        return [re.findall(r"`[^`]+`|\d{4}", x) for x in rows if re.search(r"`|\d{4}", x)]

    assert keys(ko) == keys(en) and len(keys(en)) > 25
    assert _blocks(ko, "json") == _blocks(en, "json")
    assert _blocks(ko.replace("--lang ko", "--lang en"), "bash") == _blocks(en, "bash")
    said = re.sub(r"`[^`]*`|\[한국어\]", "", en)
    assert not KOREAN.search(said), KOREAN.findall(said)


@pytest.mark.parametrize("guide", GUIDES, ids=["ko", "en"])
def test_what_the_guide_shows_works(guide, tmp_path, capsys):
    text = guide.read_text("utf-8")
    company, scenario = (yaml.safe_load(x) for x in _blocks(text, "yaml"))
    assert len(Company(**company).units) == 2
    tidewell = load_company(HOME / "companies" / "tidewell.yaml", "en")
    for e in Scenario(**scenario).events:
        assert e.problem(tidewell) is None

    seen, records, surge = _blocks(text, "json")
    (tmp_path / "seen.json").write_text(seen)
    (tmp_path / "records.json").write_text(records)
    assert main(["build", "--seen", str(tmp_path / "seen.json"), "--name", "MyShop"]) == 0
    drafted = Company(**yaml.safe_load(capsys.readouterr().out))
    assert drafted.services["shop"].calls == {"stock": pytest.approx(2, abs=0.01)}
    assert [r.kind for r in load_records(tmp_path / "records.json")] == ["delay"]
    (tmp_path / "myshop.yaml").write_text(yaml.safe_dump(drafted.model_dump(mode="json")))
    assert main(["compare", *(str(tmp_path / x) for x in ("myshop.yaml", "records.json"))]) == 0
    (tmp_path / "records.json").write_text(surge)
    capsys.readouterr()
    assert main(["compare", *(str(tmp_path / x) for x in ("myshop.yaml", "records.json"))]) == 0
    assert capsys.readouterr().out.count("surge") == 2  # response time, and requests answered
    (shown,) = (x for x in _blocks(text, "bash") if "--act" in x)
    line = [re.sub(r"^.*(?=companies/)", f"{HOME}/", x) for x in shown.split()[3:]]
    assert main(line) == 0
    assert capsys.readouterr().out == _blocks(text, "text")[0]
    assert "--front" in text and "Service" in text
    # every kind of event it lists is one, and every one is listed
    listed = set(re.findall(r"`(\w+)`", "".join(re.findall(r"^\| `[^|]+\|", text, re.M))))
    assert {*CURE, "tool"} <= listed
