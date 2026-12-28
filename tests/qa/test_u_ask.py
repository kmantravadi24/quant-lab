"""Suite U: Ask Quant Lab, the local assistant page.

What must hold: the model never supplies a number that Quant Lab did not compute without the
reader being told, nothing leaves this computer, limits end every question, and the page does
not exist on the public site. Every test uses a scripted stand-in for the model.
"""

import email.message
import http.client
import io
import json
import threading
import time
import urllib.error
import urllib.request
import urllib.response

import pytest

from quantlab.copilot import assistant, ollama, tools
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
    ("1 in 7", ["1 in 7"]), ("$75.2k", ["$75.2k"]), ("$1.2M", ["$1.2M"]), ("9822", ["9822"]),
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


# ----------------------------------------------------------------- the connection to Ollama

READY = {"models": [{"name": "qwen3.5:9b", "capabilities": ["completion", "tools"]}]}


class Wire(urllib.request.BaseHandler):
    """Stands in for the network below urllib, so its real proxy and redirect handling runs."""

    handler_order = 100

    def __init__(self, *replies):
        self.replies, self.requests = list(replies), []

    def http_open(self, req):
        self.requests.append(req)
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(reply, Exception):
            raise reply
        code, headers, body = reply if isinstance(reply, tuple) else (200, {}, reply)
        raw = body if isinstance(body, bytes) else json.dumps(body).encode()
        message = email.message.Message()
        for key, value in headers.items():
            message[key] = value
        out = urllib.response.addinfourl(io.BytesIO(raw), message, req.full_url, code)
        out.msg = "scripted"
        return out


@pytest.fixture
def wire(monkeypatch):
    def connect(*replies):
        handler = Wire(*replies)
        monkeypatch.setattr(ollama, "_opener", lambda: ollama.build_opener(handler))
        return handler

    return connect


def test_u12_only_this_computer_is_contacted_whatever_the_environment_says(wire, monkeypatch):
    for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY", "OLLAMA_HOST"):
        monkeypatch.setenv(name, "http://evil.example:8080")
    seen = wire(READY, {"message": {"role": "assistant", "content": "hi"}})
    assert ollama.chat("qwen3.5:9b", [], [], 5)["content"] == "hi"
    assert {r.host for r in seen.requests} == {"127.0.0.1:11434"} and ollama.BASE == "http://127.0.0.1:11434"
    body = json.loads(seen.requests[-1].data)
    assert body["options"]["num_ctx"] == 16384 and body["stream"] is False


def test_u13_redirects_are_refused(wire):
    seen = wire((302, {"Location": "http://evil.example/"}, {}))
    with pytest.raises(ollama.OllamaError):
        ollama.chat("qwen3.5:9b", [], [], 5)
    assert all(r.host == "127.0.0.1:11434" for r in seen.requests)


def test_u14_status_names_the_problem(wire):
    wire(READY)
    assert ollama.status("qwen3.5:9b") == "ready" and ollama.status("other:1b") == "model_missing"
    wire({"models": [{"name": "other:latest"}]})
    assert ollama.status("other") == "ready"
    wire(urllib.error.URLError(ConnectionRefusedError()))
    assert ollama.status("qwen3.5:9b") == "not_running"
    wire(b"<html>something else on this port")
    assert ollama.status("qwen3.5:9b") == "not_running"


@pytest.mark.parametrize("name, listed", [
    ("gemma4:cloud", {"name": "gemma4:cloud"}), ("gemma4:31b-cloud", {"name": "gemma4:31b-cloud"}),
    ("mine:latest", {"name": "mine:latest", "remote_host": "https://ollama.com"}),
    ("mine:latest", {"name": "mine:latest", "remote_model": "gemma4"}),
])  # fmt: skip
def test_u15_cloud_models_never_receive_a_question(wire, name, listed):
    seen = wire({"models": [listed]})
    assert ollama.status(name) == "cloud_model"
    with pytest.raises(ollama.OllamaError, match="cloud"):
        ollama.chat(name, [{"role": "user", "content": "private"}], [], 5)
    assert not any(r.full_url.endswith("/api/chat") for r in seen.requests)


@pytest.mark.parametrize("reply, says", [
    (TimeoutError(), "too long.*memory"), (urllib.error.URLError(TimeoutError()), "too long.*memory"),
    (ConnectionResetError(), "stopped"), ((500, {}, {"error": "out of memory"}), "out of memory"),
    (b"not json", "could not be read"), ({"unexpected": 1}, "could not be read"),
])  # fmt: skip
def test_u16_every_failure_is_a_plain_message(wire, reply, says):
    wire(READY, reply)
    with pytest.raises(ollama.OllamaError, match=says):
        ollama.chat("qwen3.5:9b", [], [], 5)


# ----------------------------------------------------------------- the question loop


def call(name, **arguments):
    return {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": name, "arguments": arguments}}]}


def say(text):
    return {"role": "assistant", "content": text}


class Script:
    """A stand-in model: gives each reply in turn (the last one forever) and records what it saw."""

    def __init__(self, *replies):
        self.replies, self.seen = list(replies), []

    def __call__(self, model, messages, tools, timeout):
        self.seen.append({"messages": [dict(m) for m in messages], "tools": tools, "timeout": timeout})
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(reply, Exception):
            raise reply
        return reply


SYN = {"SYN1": 0.6, "SYN2": 0.4}
QUESTION = "$500 a month for 10 years, 60/40 SYN1/SYN2. Chance of reaching $100k?"


@pytest.fixture(scope="module")
def loaded():
    return SyntheticProvider(seed=7).fetch(["SYN1", "SYN2"], "2005-01-01", "2024-12-31")


def test_u17_an_answer_carries_the_same_result_as_calling_the_tool(loaded):
    model = Script(call("project_plan", **PLAN), say("There is a 14.6% chance."))
    answer = assistant.ask(QUESTION, [], loaded, chat=model)
    with tools.session_dataset(loaded):
        direct = tools.project_plan(dataset="session", **PLAN)
    assert [r["result_hash"] for r in answer.results] == [direct["result_hash"]]
    assert (answer.text, answer.unverified, answer.stopped) == ("There is a 14.6% chance.", [], None)
    told = model.seen[-1]["messages"][-1]
    assert told["role"] == "tool" and told["tool_name"] == "project_plan" and "0.146" in told["content"]


def test_u18_a_made_up_number_is_reported(loaded):
    answer = assistant.ask(QUESTION, [], loaded, chat=Script(call("project_plan", **PLAN), say("You will have $999,999.")))
    assert answer.unverified == ["$999,999"]
    assert assistant.ask("What will I have?", [], loaded, chat=Script(say("About $80,000."))).unverified == ["$80,000"]


def test_u19_a_reply_without_a_tool_is_passed_on(loaded):
    answer = assistant.ask("hi", [], loaded, chat=Script(say("Which mix would you like?")))
    assert answer.text == "Which mix would you like?" and answer.results == [] and answer.stopped is None


@pytest.mark.parametrize("bad, reason", [
    (call("delete_files", path="/"), "no tool named"), (call("validation_results"), "no tool named"),
    (call("project_plan", **PLAN, dataset="frozen"), "dataset"), (call("project_plan", **PLAN, paths=5000), "paths"),
    (call("project_plan", weights=SYN, horizon_years=10), "contribution"),
    (call("project_plan", **{**PLAN, "weights": {"TSLA": 1.0}}), "not in the dataset"),
    (call("project_plan", **{**PLAN, "contribution": None}), "contribution"),
    ({"role": "assistant", "tool_calls": [{"function": {"name": "project_plan", "arguments": "oops"}}]}, "arguments"),
    ({"role": "assistant", "tool_calls": [{"nonsense": 1}]}, "no tool named"),
])  # fmt: skip
def test_u20_bad_calls_are_refused_and_the_model_is_told_why(loaded, bad, reason):
    model = Script(bad, say("Sorry."))
    answer = assistant.ask(QUESTION, [], loaded, chat=model)
    told = json.loads(model.seen[-1]["messages"][-1]["content"])
    assert answer.results == [] and told["ok"] is False and reason in told["error"]


def test_u21_endless_tool_calls_end_at_the_limit(loaded):
    model = Script(call("project_plan", **PLAN))
    answer = assistant.ask(QUESTION, [], loaded, chat=model)
    assert len(answer.results) == 4 and "4 calculations" in answer.stopped
    assert model.seen[-1]["tools"] == []  # the last turn asks for an answer, not another calculation
    many = call("project_plan", **PLAN)
    many["tool_calls"] *= 9
    assert len(assistant.ask(QUESTION, [], loaded, chat=Script(many, say("ok"))).results) == 4


def test_u22_time_runs_out_between_and_during_replies(loaded):
    ticks = iter([0.0, 1.0, 170.0, 181.0, 200.0])
    model = Script(call("project_plan", **PLAN))
    answer = assistant.ask(QUESTION, [], loaded, chat=model, clock=lambda: next(ticks))
    assert "3 minutes" in answer.stopped and [round(s["timeout"]) for s in model.seen] == [179, 10]


def test_u23_a_failure_midway_keeps_the_calculation(loaded):
    model = Script(call("project_plan", **PLAN), ollama.OllamaError("Ollama stopped."))
    answer = assistant.ask(QUESTION, [], loaded, chat=model)
    assert answer.stopped == "Ollama stopped." and len(answer.results) == 1
    assert assistant.ask("hi", [], loaded, chat=Script(say("  "))).stopped


def test_u24_the_model_is_told_the_rules_the_tickers_and_the_conversation(loaded):
    model = Script(say("ok"))
    earlier = [{"role": "user", "content": "I have $700 a month"}, {"role": "assistant", "content": "Noted.", "results": []}]
    answer = assistant.ask("and now?", earlier, loaded, chat=model)
    first = model.seen[0]["messages"]
    assert first[0]["role"] == "system" and "SYN1, SYN2" in first[0]["content"]
    assert first[1:] == [{"role": "user", "content": "I have $700 a month"}, {"role": "assistant", "content": "Noted."},
                         {"role": "user", "content": "and now?"}]  # fmt: skip
    assert answer.stopped is None
    assert assistant.ask("so?", earlier, loaded, chat=Script(say("You said $700."))).unverified == []
    offered = {t["function"]["name"]: t["function"]["parameters"] for t in model.seen[0]["tools"]}
    assert set(offered) == {"project_plan", "compare_plan_variants", "contribution_needed", "model_sensitivity", "methodology"}
    assert not {"dataset", "seed", "paths"} & {p for schema in offered.values() for p in schema["properties"]}


@pytest.mark.parametrize("change", [
    {"weights": [0.6, 0.4]}, {"weights": {"SYN1": "lots"}}, {"weights": {"SYN1": None}}, {"contribution": "abc"},
    {"contribution": -5}, {"contribution": 1e308}, {"horizon_years": 10**400}, {"horizon_years": 0}, {"horizon_years": "10"},
    {"goal": "x"}, {"goal": -1}, {"frequency": ["M"]}, {"annual_fee": {}}, {"initial_amount": True},
])  # fmt: skip
def test_u25_no_argument_a_model_can_invent_raises(loaded, change):
    model = Script(call("project_plan", **{**PLAN, **change}), say("ok"))
    assert assistant.ask(QUESTION, [], loaded, chat=model).stopped is None


@pytest.mark.parametrize("request_", [None, "x", {"function": None}, {"function": {"name": ["a"]}}, {"function": {"name": {}}}])
def test_u26_no_shape_of_tool_call_raises(loaded, request_):
    model = Script({"role": "assistant", "tool_calls": [request_]}, say("ok"))
    assert assistant.ask(QUESTION, [], loaded, chat=model).stopped is None


# ----------------------------------------------------------------- the page


class Local(Wire):
    """Ollama as the page meets it: lists its models, then gives scripted replies to questions."""

    def __init__(self, *replies, models=READY):
        super().__init__(*({"message": r} if isinstance(r, dict) else r for r in replies))
        self.models, self.asked = models, []

    def http_open(self, req):
        if req.full_url.endswith("/api/chat"):
            self.asked.append(json.loads(req.data)["messages"])
            return super().http_open(req)
        kept, self.replies = self.replies, [self.models]
        try:
            return super().http_open(req)
        finally:
            self.replies = kept


@pytest.fixture
def page(monkeypatch):
    pytest.importorskip("streamlit")
    from fixtures.app import render, view

    monkeypatch.delenv("QUANTLAB_PUBLIC_DEMO", raising=False)
    monkeypatch.delenv("QUANTLAB_ASSISTANT_MODEL", raising=False)

    def open_page(*replies, **options):
        local = Local(*(replies or (say("ok"),)), **options)
        monkeypatch.setattr(ollama, "_opener", lambda: ollama.build_opener(local))
        at = render(view("ask"), monkeypatch, p_syn_tick="SYN1, SYN2")
        assert not at.exception
        return at, local

    return open_page


def ask_on(at, question=QUESTION):
    at.chat_input[0].set_value(question).run()
    assert not at.exception
    return at


def test_u27_the_page_says_how_to_fix_a_missing_ollama_or_model(page, monkeypatch):
    from fixtures.app import texts

    monkeypatch.setattr(Local, "http_open", lambda self, req: (_ for _ in ()).throw(ConnectionRefusedError()))
    at, _ = page()
    assert not at.error and "Ollama is not running" in texts(at) and not at.chat_input
    monkeypatch.undo()
    at, _ = page(models={"models": []})
    assert "ollama pull qwen3.5:9b" in texts(at) and not at.chat_input
    monkeypatch.setenv("QUANTLAB_ASSISTANT_MODEL", "gemma4:cloud")
    at, _ = page()
    assert "cloud" in texts(at) and not at.chat_input


def test_u28_an_answer_shows_figures_inputs_words_and_the_calculation(page):
    from fixtures.app import metrics, texts

    at, _ = page(call("project_plan", **PLAN), say("About a 14.6% chance of touching $100,000, in a simulation."))
    ask_on(at)
    assert metrics(at) == {r"Reaches \$100,000": "14.6%", r"Ends above \$100,000": "11.7%", "Median outcome": "$74,737"}
    seen = texts(at)
    assert r"chance of touching \$100,000" in seen and "60% SYN1, 40% SYN2" in seen
    assert r"\$500 a month for 10 years, 60/40" in seen  # the question, still on screen
    assert "Show the calculation" in [e.label for e in at.expander]
    shown = json.loads(at.json[0].value)
    assert shown["tool"] == "project_plan" and len(shown["result_hash"]) >= 12 and shown["provenance"]
    assert not any("did not calculate" in w.value for w in at.warning)


def test_u29_a_made_up_number_is_named_in_a_warning(page):
    at, _ = page(call("project_plan", **PLAN), say("You will have $999,999."))
    warned = [w.value for w in ask_on(at).warning if "did not calculate" in w.value]
    assert len(warned) == 1 and r"\$999,999" in warned[0]


def test_u30_changing_the_data_keeps_old_answers_labelled_and_out_of_new_ones(page):
    from fixtures.app import texts

    at, local = page(call("project_plan", **PLAN), say("There is a 14.6% chance."), say("There is a 14.6% chance."))
    ask_on(at)
    label = next(c.value for c in at.caption if c.value.startswith("Data:"))
    assert "SYN1, SYN2" in label
    at.text_input(key="p_syn_tick").set_value("SYN3, SYN4").run()
    assert label in [c.value for c in at.caption]
    ask_on(at, "And now?")
    sent = json.dumps(local.asked[-1])
    assert "SYN3, SYN4" in sent and "14.6%" not in sent and "$500 a month" in sent
    # the old figure is no evidence for the new data
    assert [w.value for w in at.warning if "did not calculate" in w.value and "14.6%" in w.value]
    assert label in [c.value for c in at.caption] and "There is a 14.6% chance." in texts(at)


def test_u31_a_failure_shows_its_reason_and_keeps_the_question(page):
    from fixtures.app import metrics, texts

    at, _ = page(call("project_plan", **PLAN), {"role": "assistant", "content": ""})
    ask_on(at)
    assert "The model gave no answer." in texts(at) and r"\$500 a month" in texts(at)
    assert metrics(at)["Median outcome"] == "$74,737"  # the calculation itself is still good


def test_u32_model_text_reaches_the_page_only_as_safe_text(page):
    from fixtures.app import texts

    at, _ = page(say('<script>x</script> ![a](https://evil.example/?q=secret) "$5 to $6"'))
    seen = texts(ask_on(at, "<b>hi</b>"))
    assert "evil.example" not in seen and "<script>" not in seen.replace(r"\<", "") and r"\<b\>hi" in seen


def menu(monkeypatch):
    """The page files the running entry point puts in its menu."""
    import streamlit as st
    from fixtures.app import APP
    from streamlit.testing.v1 import AppTest

    found = []

    class Nothing:
        def run(self): ...

    def navigation(groups):
        found.extend(p for pages in groups.values() for p in pages)
        return Nothing()

    monkeypatch.setattr(st, "navigation", navigation)
    monkeypatch.setattr(st, "Page", lambda path, **kwargs: path)
    at = AppTest.from_file(str(APP / "main.py"), default_timeout=60).run()
    assert not at.exception
    return found


def test_u33_the_public_site_has_no_ask_page(page, monkeypatch):
    assert len(menu(monkeypatch)) == 10
    monkeypatch.setenv("QUANTLAB_PUBLIC_DEMO", "1")
    public = menu(monkeypatch)
    assert len(public) == 9 and "views/ask.py" not in public


def test_u34_the_page_refuses_to_work_on_the_public_site_even_if_reached(monkeypatch):
    pytest.importorskip("streamlit")
    from fixtures.app import render, view

    monkeypatch.setenv("QUANTLAB_PUBLIC_DEMO", "1")
    contacted = []
    monkeypatch.setattr(ollama, "_opener", lambda: contacted.append(1))
    at = render(view("ask"), monkeypatch)
    assert not at.exception and not at.chat_input and contacted == []


# ----------------------------------------------------------------- the real-model evaluation


def test_u35_the_evaluation_scores_right_and_wrong_answers(monkeypatch):
    from pathlib import Path

    monkeypatch.syspath_prepend(str(Path(__file__).parents[2] / "tools"))
    import ask_eval

    assert len(ask_eval.CASES) == 12 and len({c.question for c in ask_eval.CASES}) == 12
    first, unclear = ask_eval.CASES[0], next(c for c in ask_eval.CASES if c.reply == "asks")
    right = ask_eval.run(first, chat=Script(call("project_plan", **PLAN), say("14.6%, in a simulation.")))
    assert right.passed and right.unverified == []
    wrong_mix = Script(call("project_plan", **{**PLAN, "weights": {"SYN1": 1.0}}), say("Done."))
    assert not ask_eval.run(first, chat=wrong_mix).passed
    assert not ask_eval.run(first, chat=Script(say("Probably 50%."))).passed
    assert ask_eval.run(unclear, chat=Script(say("Which investments?"))).passed
    assert not ask_eval.run(unclear, chat=Script(call("project_plan", **PLAN), say("Is that right?"))).passed


@pytest.mark.parametrize("piece", ["one ", "one-", "1", "1,111", ",111", "60/40/", "www.", "\\", "9 ", "$", "2024-01-", "0", "chance is ", "a 5% ", "risk "])
def test_u36_a_rambling_reply_cannot_freeze_the_page(ui, piece):
    """A small model can repeat itself without end; checking and showing that must stay instant."""
    import time

    text = "1" + piece * (assistant.MAX_ANSWER // len(piece))
    started = time.perf_counter()
    unverified(text, [text])
    ui.safe_text(text)
    assert time.perf_counter() - started < 1.0


def test_u37_an_endless_reply_is_cut_short_and_says_so(loaded):
    answer = assistant.ask("hi", [], loaded, chat=Script(say("word " * 100_000)))
    assert len(answer.text) <= assistant.MAX_ANSWER and "cut short" in answer.stopped


# ----------------------------------------------------------------- found by the independent review


@pytest.fixture(scope="module")
def plan_result():
    return tools.project_plan(dataset="synthetic", **PLAN)


@pytest.mark.parametrize("text, bad", [
    ("There is a 100% chance you reach $100,000, with 0% risk of loss.", ["100%", "0%"]),
    ("You have a 60% chance.", ["60%"]), ("The chance of reaching $100,000 is about 40%.", ["40%"]),
    ("It works in 100% of simulations.", ["100%"]), ("You are 100% certain to make it.", ["100%"]),
    ("one in five", ["one in five"]), ("eight out of ten", ["eight out of ten"]), ("1 in 10", ["1 in 10"]),
    ("half the time", ["half the time"]), ("half a million", ["half a million"]), ("three quarters of paths", ["three quarters of paths"]),
    ("a fifty-fifty chance", ["fifty-fifty"]), ("a billion dollars", ["a billion"]),
    ("$74bn", ["$74bn"]), ("$1.2bn", ["$1.2bn"]), ("$500 billion", ["$500 billion"]), ("grow 5x", ["5x"]),
    ("5 times as much", ["5 times"]), ("it will double", ["double"]), ("80pct", ["80pct"]), ("a .35 chance", [".35"]),
    ("8e4", ["8e4"]), ("$1" + "0" * 400, ["$1" + "0" * 400]), ("_80%_ or __80%__ or **80%**", ["80%"]),
])  # fmt: skip
def test_u38_invented_figures_are_caught_however_they_are_written(plan_result, text, bad):
    evidence = [plan_result, "$500 a month for 10 years, 60% SYN1 and 40% SYN2. Chance of reaching $100k?"]
    assert unverified(text, evidence) == bad


@pytest.mark.parametrize("text", [
    "1. The chance of touching $100,000 is 14.6%.\n2. The median is $74,737.",
    "There is a 34.4% chance of a drawdown worse than 30%.", "In the worst 5% of cases you end near $50,051.",
    "The 95% interval for that is 13.1% to 16.2%, or 13.1-16.2%.", "The 95th percentile is $112,395.",
    "By year 8 the chance of having touched it is 0.6%.", "With 60% in SYN1 and 40% in SYN2 the chance is 14.6%.",
    "A 10-year, **$500** a month plan in a 60/40 mix of SYN1/SYN2 with a 0% fee.",
    "Out of 2,000 simulations, 11.7% ended above the goal.",
])  # fmt: skip
def test_u39_faithful_sentences_are_not_flagged(plan_result, text):
    assert unverified(text, [plan_result, QUESTION]) == []


def test_u40_a_chance_the_person_stated_may_be_repeated():
    assert unverified("For a 75% chance you need more.", ["I want a 75% chance"]) == []
    assert unverified("For a 75% chance you need more.", ["75% in SYN1"]) == ["75%"]


def test_u41_old_figures_given_without_a_new_calculation_are_pointed_out(loaded, plan_result):
    earlier = [{"role": "user", "content": QUESTION}, {"role": "assistant", "content": "14.6%.", "results": [plan_result]}]
    reuse = Script(say("With $800 a month the chance of reaching $100,000 is 34.4%."))
    answer = assistant.ask("And with $800 a month?", earlier, loaded, chat=reuse)
    assert answer.unverified == [] and answer.reused
    assert not assistant.ask("thanks", earlier, loaded, chat=Script(say("You asked about $500 a month."))).reused
    again = Script(call("project_plan", **PLAN), say("14.6%, as before."))
    assert not assistant.ask("again?", earlier, loaded, chat=again).reused


def test_u42_the_page_shows_the_reuse_notice(page):
    at, _ = page(call("project_plan", **PLAN), say("There is a 14.6% chance."), say("It is still 14.6%."))
    ask_on(at)
    assert not any("No new calculation" in w.value for w in at.warning)
    ask_on(at, "And with $800 a month?")
    assert any("No new calculation" in w.value for w in at.warning)


def test_u43_a_goal_in_todays_money_is_compared_with_figures_in_todays_money(ui):
    out = real("project_plan", goal=60_000.0, goal_in_todays_money=True)
    rows = dict(ui.headlines(out))
    want = out["result"]["summary"]["median_terminal_real"]
    assert rows["Median outcome (today's money)"] == f"${want:,.0f}" and "Median outcome" not in rows
    line = ui.inputs_line(out)
    assert "goal $60,000 in today's money" in line and "2.5% yearly inflation" in line


def test_u44_a_near_certain_chance_is_not_rounded_to_certain(ui):
    needed = tools.contribution_needed(dataset="synthetic", weights=PLAN["weights"], goal=100_000.0, probability=0.75)
    needed["result"]["probability"] = 0.995
    assert ui.headlines(needed)[0][0] == "Contribution needed (99.5% chance)"


def test_u45_a_change_cannot_take_the_original_plans_name(loaded):
    model = Script(call("compare_plan_variants", **PLAN, variants={"base": {"contribution": 800}}), say("ok"))
    assert assistant.ask(QUESTION, [], loaded, chat=model).results == []
    assert "base" in json.loads(model.seen[-1]["messages"][-1]["content"])["error"]


@pytest.mark.parametrize("reply", [
    {"content": ["a"]}, {"content": {"a": 1}}, {"content": 5}, {"tool_calls": 5}, {"tool_calls": "x"}, {"tool_calls": {"a": 1}},
])  # fmt: skip
def test_u46_no_shape_of_reply_raises(loaded, reply):
    assert assistant.ask("hi", [], loaded, chat=Script(reply)).stopped


@pytest.mark.parametrize("failure", [
    http.client.IncompleteRead(b"x"), http.client.BadStatusLine("x"), b"[" * 200_000,
])  # fmt: skip
def test_u47_broken_connections_are_plain_messages(wire, failure):
    wire(READY, failure)
    with pytest.raises(ollama.OllamaError):
        ollama.chat("qwen3.5:9b", [], [], 5)


def test_u48_a_busy_ollama_is_not_called_off(wire):
    wire(TimeoutError())
    assert ollama.status("qwen3.5:9b") == "busy"
    with pytest.raises(ollama.OllamaError, match="busy"):
        ollama.chat("qwen3.5:9b", [], [], 5)


def test_u49_disguised_links_and_addresses_stay_plain(ui):
    assert "&#58;" not in ui.safe_text("https&#58;//evil.example/x").replace(r"\&#58;", "")
    assert "@" not in ui.safe_text("me@evil.example")


def test_u50_the_evaluation_rejects_plausible_but_wrong_answers(monkeypatch):
    from pathlib import Path

    monkeypatch.syspath_prepend(str(Path(__file__).parents[2] / "tools"))
    import ask_eval

    def score(start, *replies):
        case = next(c for c in ask_eval.CASES if c.question.startswith(start))
        return ask_eval.run(case, chat=Script(*replies)).passed

    lump = {"weights": {"SYN1": 1.0}, "initial_amount": 20_000, "contribution": 300, "horizon_years": 15}
    assert score("I have $20,000", call("project_plan", **lump), say("See above."))
    assert not score("I have $20,000", call("project_plan", **lump, annual_fee=0.03), say("See above."))
    assert not score("I have $20,000", call("project_plan", **lump), say("You get $999,999."))
    better = {**PLAN, "variants": {"$800": {"contribution": 800}}}
    assert score("60/40", call("compare_plan_variants", **better), say("See above."))
    assert not score("60/40", call("compare_plan_variants", **{**better, "contribution": 50}), say("See above."))
    assert not score("What are the lim", call("methodology", topic="event_order"), say("See above."))
    assert score("What are the lim", call("methodology", topic="limitations"), say("See above."))
    assert not score("I can save", say("You will have $90,000. Anything else?"))


# ----------------------------------------------------------------- losing the connection mid-answer


@pytest.fixture
def slow_page(page, monkeypatch):
    """The page with a model that answers only once ``gate`` is open, and ``drop``: a page run that
    loses its connection while the model is working. Streamlit then asks the script to stop, which
    the test harness does too. A run that ignores this holds the test until the gate times out."""
    import streamlit.testing.v1.local_script_runner as harness

    gate, working = threading.Event(), threading.Event()
    real = Local.http_open

    def http_open(self, req):
        if req.full_url.endswith("/api/chat") and not gate.is_set():
            working.set()
            gate.wait(30)
            working.clear()
        return real(self, req)

    monkeypatch.setattr(Local, "http_open", http_open)

    def drop(act):
        def lose_connection(runner, timeout):
            until = time.monotonic() + 60
            while not runner.events:  # until then the messages are those of the previous run
                assert time.monotonic() < until
                time.sleep(0.02)
            time.sleep(0.05)
            while not any("Working on it" in str(m) for m in runner.forward_msgs()):
                assert time.monotonic() < until and not runner.script_stopped()
                time.sleep(0.02)
            assert working.wait(60)
            runner.request_stop()
            runner.join()

        with monkeypatch.context() as patch:
            patch.setattr(harness, "require_widgets_deltas", lose_connection)
            act.run()
        assert working.is_set(), "the page did not let go until the model had finished"

    yield page, gate, drop
    gate.set()


def test_u51_an_answer_survives_a_lost_connection(slow_page):
    from fixtures.app import metrics, texts

    page, gate, drop = slow_page
    at, local = page(call("project_plan", **PLAN), say("There is a 14.6% chance."))
    drop(at.chat_input[0].set_value(QUESTION))
    drop(at)  # reconnects, and drops again
    assert "interrupted" not in texts(at)
    assert at.session_state["ask_turns"][0]["thread"].daemon  # Ctrl+C is not held up
    gate.set()
    at.run()
    assert "There is a 14.6% chance." in texts(at) and metrics(at)["Median outcome"] == "$74,737"
    assert len(local.asked) == 2  # one tool request and one answer: nothing was asked twice


def test_u52_questions_asked_meanwhile_wait_their_turn_and_keep_their_own_data(slow_page):
    page, gate, drop = slow_page
    at, local = page(say("First."), say("Second."))
    drop(at.chat_input[0].set_value("One?"))
    drop(at.chat_input[0].set_value("Two?"))
    drop(at.text_input(key="p_syn_tick").set_value("SYN3, SYN4"))
    assert local.asked == []
    gate.set()
    at.run()
    assert [t["answer"].text for t in at.session_state["ask_turns"]] == ["First.", "Second."]
    first, second = local.asked
    assert first[-1]["content"] == "One?" and second[-1]["content"] == "Two?"
    assert "SYN1, SYN2" in second[0]["content"] and "SYN3" not in second[0]["content"]
    assert "First." in [m["content"] for m in second]


def test_u53_a_slow_ollama_is_not_reported_while_it_is_working_on_the_answer(slow_page, monkeypatch):
    from fixtures.app import texts

    page, gate, drop = slow_page
    at, _ = page(say("Done."))
    drop(at.chat_input[0].set_value("One?"))
    with monkeypatch.context() as patch:
        patch.setattr(ollama, "status", lambda model: "busy")
        drop(at)
        assert "Ollama is busy" not in texts(at) and at.chat_input
    gate.set()
    assert "Done." in texts(at.run())


def test_u54_an_unexpected_failure_is_reported_once_and_the_page_still_works(page, monkeypatch):
    from fixtures.app import texts

    at, _ = page(say("Fine now."))
    tried = []

    def broken(*args):
        tried.append(1)
        raise RuntimeError("private detail")

    with monkeypatch.context() as patch:
        patch.setattr(assistant, "ask", broken)
        ask_on(at)
        at.run()
    assert len(tried) == 1 and "Something went wrong" in texts(at) and "private detail" not in texts(at)
    assert "Fine now." in texts(ask_on(at, "Again?"))


def test_u55_a_question_that_could_not_start_is_tried_again(page, monkeypatch):
    from fixtures.app import texts

    class NoThread(threading.Thread):
        def start(self):
            raise RuntimeError("can't start new thread")

    at, _ = page(say("Fine now."))
    from components import assistant as component  # the page has put app/ on the path

    with monkeypatch.context() as patch:
        patch.setattr(component, "threading", type("Out", (), {"Thread": NoThread}))
        at.chat_input[0].set_value("One?").run()
    assert at.exception
    assert "Fine now." in texts(at.run()) and not at.exception
