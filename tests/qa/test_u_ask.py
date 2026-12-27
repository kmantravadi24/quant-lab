"""Suite U: Ask Quant Lab, the local assistant page.

What must hold: the model never supplies a number that Quant Lab did not compute without the
reader being told, nothing leaves this computer, limits end every question, and the page does
not exist on the public site. Every test uses a scripted stand-in for the model.
"""

import threading

import pytest

from quantlab.copilot import tools
from quantlab.copilot.numbers import unverified
from quantlab.data import SyntheticProvider
from quantlab.portfolio.compare import data_fingerprint

PLAN = {"weights": {"SYN1": 0.6, "SYN2": 0.4}, "contribution": 500.0, "horizon_years": 10.0, "goal": 100_000.0}  # fmt: skip


def prices(seed, names=("AAA", "BBB")):
    return SyntheticProvider(seed=seed).fetch(list(names), "2010-01-01", "2024-12-31")


# ----------------------------------------------------------------- the loaded dataset


def test_u01_session_dataset_is_used_only_inside_the_block():
    data = prices(3)
    call = {**PLAN, "dataset": "session", "weights": {"AAA": 0.6, "BBB": 0.4}}
    with tools.session_dataset(data):
        out = tools.project_plan(**call)
    assert out["ok"] and out["provenance"]["dataset_fingerprint"] == data_fingerprint(data)
    after = tools.project_plan(**call)
    assert not after["ok"] and "Unknown dataset" in after["error"]


def test_u02_two_sessions_do_not_see_each_others_data():
    both_inside, got = threading.Barrier(2, timeout=30), {}

    def session(seed):
        data = prices(seed)
        with tools.session_dataset(data):
            both_inside.wait()
            out = tools.project_plan(**{**PLAN, "dataset": "session", "weights": {"AAA": 1.0}})
            both_inside.wait()
        got[seed] = (out["provenance"]["dataset_fingerprint"], data_fingerprint(data))

    threads = [threading.Thread(target=session, args=(seed,)) for seed in (3, 4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert got[3][0] == got[3][1] and got[4][0] == got[4][1] and got[3][0] != got[4][0]


# ----------------------------------------------------------------- made-up numbers

EVIDENCE = [{"p_reach": 0.146, "median": 74736.797, "worst": -0.2643, "weights": {"SYN1": 0.6},
             "years": 10, "window": "2005-01-03 to 2024-12-31", "hash": "9b822058be7b"},
            "I have $500 a month"]  # fmt: skip


@pytest.mark.parametrize("text, bad", [
    ("a 14.6% chance", []), ("about 15%", []), ("a median of $74,737", []), ("about $75,000", []),
    ("roughly $74.7k", []), ("$500 a month for 10 years", []), ("60% SYN1", []), ("a fall of -26.4%", []),
    ("from 2005 to 2024", []), ("SYN1 did better", []), ("no numbers here", []), ("0.146", []), ("15 percent", []),
    ("a 16% chance", ["16%"]), ("a median of $80,000", ["$80,000"]), ("$100,000", ["$100,000"]),
    ("a fifteen percent chance", ["fifteen percent"]), ("Two hundred thousand dollars", ["Two hundred thousand dollars"]),
    ("1 in 7", ["1", "7"]), ("$75.2k", ["$75.2k"]), ("$1.2M", ["$1.2M"]), ("9822", ["9822"]),
    ("16% and then 16% again", ["16%"]), ("a 60/40 mix", ["40"]),
])  # fmt: skip
def test_u03_only_numbers_quant_lab_computed_pass(text, bad):
    assert unverified(text, EVIDENCE) == bad


def test_u04_rounding_never_hides_a_large_difference():
    """$100,000 has one meaningful digit; it must not stand in for anything near $100k."""
    assert unverified("$100,000", [{"x": 104_000.0}]) == ["$100,000"]
    assert unverified("$100,000", [{"x": 100_400.0}]) == []
    assert unverified("50%", [{"x": 0.507}]) == ["50%"] and unverified("51%", [{"x": 0.507}]) == []


def test_u05_identifiers_and_year_tables_are_not_evidence():
    result = {"result_hash": "7777", "p_reached_by_year": {"7": 0.0}, "constant_return": {"0.0400": 512.3}}
    assert unverified("7777 or 7", [result]) == ["7777", "7"]
    assert unverified("at 4% you need $512", [result]) == []
    assert unverified("a 60/40 mix", ["60% SYN1 and 40% SYN2"]) == [] == unverified("60% SYN1", ["a 60/40 mix"])


def test_u06_dates_are_checked_whole():
    window = ["2005-01-03 to 2024-12-31"]
    assert unverified("from 2005-01-03, or since 2005", window) == []
    assert unverified("from 2005-01-04", window) == ["2005-01-04"] and unverified("31", window) == ["31"]


# ----------------------------------------------------------------- what the page shows


@pytest.fixture
def ui(monkeypatch):
    pytest.importorskip("streamlit")
    from fixtures.app import APP

    monkeypatch.syspath_prepend(str(APP))
    import components.assistant as module

    return module


def real(tool, **changes):
    out = getattr(tools, tool)(**{**PLAN, "dataset": "synthetic", **changes})
    assert out["ok"], out
    return out


def test_u07_model_text_cannot_become_maths_links_images_or_html(ui):
    import re

    assert ui.safe_text("from $500 to $100k") == r"from \$500 to \$100k"
    for hostile in ("<img src=x onerror=1>", "![a](http://x.com/y.png)", "![a](//x.com/y.png)", "[a](https://x.com)",
                    "see https://x.com/a?b=1", "www.x.com", "[a][1]\n\n[1]: http://x.com", r"\[a](//x.com)", r"\\<b>"):
        out = ui.safe_text(hostile)
        assert not re.search(r"https?:|www\.", out, re.I), out
        # every character that could open markup has an odd run of backslashes before it
        for m in re.finditer(r"(\\*)[<\[\]$]", out):
            assert len(m[1]) % 2 == 1, out
    assert ui.safe_text("**bold**\n\n- a\n- b") == "**bold**\n\n- a\n- b"


def test_u08_headline_figures_come_straight_from_the_result(ui):
    out = real("project_plan")
    assert ui.headlines(out) == [("Reaches $100,000", "14.6%"), ("Ends above $100,000", "11.7%"),
                                 ("Median outcome", "$74,737")]  # fmt: skip
    no_goal = dict(ui.headlines(real("project_plan", goal=None)))
    assert no_goal["Median outcome"] == "$74,737" and no_goal["Weak case (5th percentile)"] == "$50,051"
    assert all("today's money" in k for k, _ in ui.headlines(real("project_plan", goal_in_todays_money=True))[:2])


def test_u09_headlines_for_the_other_tools(ui):
    compared = real("compare_plan_variants", variants={"$800": {"contribution": 800}})
    got = dict(ui.headlines(compared))
    assert got["Original plan: ends above $100,000"] == "11.7%"
    chance = compared["result"]["$800"]["summary"]["goal"]["p_hold"]
    assert got["$800: ends above $100,000"] == f"{chance:.1%}" and "$800: median outcome" in got
    needed = tools.contribution_needed(dataset="synthetic", weights=PLAN["weights"], goal=100_000.0, probability=0.75)
    assert ui.headlines(needed) == [("Contribution needed (75% chance)", "$785 a month")]
    spread = real("model_sensitivity")
    lo, hi = spread["result"]["p_hold_goal_range"]
    assert ui.headlines(spread) == [("Lowest chance across models", f"{lo:.1%}"), ("Highest chance across models", f"{hi:.1%}")]
    assert ui.headlines(tools.methodology(topic="limitations")) == []


def test_u10_inputs_line_states_what_was_calculated(ui):
    line = ui.inputs_line(real("project_plan", annual_fee=0.01, weights={"SYN1": 0.6, "SYN2": 0.3}))
    for part in ("60% SYN1", "30% SYN2", "10% cash", "$500 a month", "10 years", "1% yearly fee"):
        assert part in line, line
    line = ui.inputs_line(real("compare_plan_variants", variants={"more": {"contribution": 800}}))
    assert "more: contribution 800" in line
    assert ui.inputs_line(tools.methodology(topic="limitations")) == ""


def test_u11_a_goal_beyond_the_search_is_not_shown_as_an_answer(ui):
    """The library says when no contribution in its range is enough; the page must not hide that."""
    needed = tools.contribution_needed(dataset="synthetic", weights=PLAN["weights"], goal=100_000.0, probability=0.75)
    needed["result"]["simulated"]["bracketed"] = False
    assert ui.headlines(needed) == [("Contribution needed (75% chance)", "Not found")]
