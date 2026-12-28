"""Ask Quant Lab: how an answer is worked out and shown.

Figures come from tool results, never from the model.
"""

from __future__ import annotations

import logging
import re
import threading

from quantlab.copilot import assistant

_WEB = re.compile(r"(?:https?:|ftp:|www\.)\S*", re.I)
_EVERY = {"M": "month", "Q": "quarter", "A": "year"}


def start_answer(turn: dict, history: list[dict]) -> None:
    """Work out ``turn["answer"]`` in a thread of its own.

    Streamlit stops and reruns a page whenever its connection drops. The thread carries on, and
    the rerun finds it, or its answer, in ``turn``.
    """
    question, data = turn["question"], turn["data"]

    def work() -> None:
        try:
            answer = assistant.ask(question, history, data)
        except Exception:
            logging.getLogger(__name__).exception("Ask Quant Lab could not answer")
            answer = assistant.Answer(
                "", stopped="Something went wrong. The terminal running Quant Lab has the details."
            )
        turn["answer"] = answer

    thread = threading.Thread(target=work, daemon=True)  # a daemon never delays Ctrl+C
    thread.start()
    turn["thread"] = thread  # only once it runs, so a failed start is tried again
    del turn["data"]


def safe_text(text: str) -> str:
    """Model text as plain Markdown: bold and lists work; links, images, HTML and maths do not.

    Without this an answer could load a picture from the internet, and "$500 to $100k" would be
    typeset as a formula.
    """
    text = _WEB.sub("(web address removed)", text).replace("`", "'").replace("@", " at ")
    return re.sub(r"([\\<>\[\]$&])", r"\\\1", text)


def _money(value: float | None) -> str:
    if value is None:
        return "n/a"
    return f"{'-' if round(value) < 0 else ''}${abs(value):,.0f}"


def _goal(summary: dict, prefix: str = "") -> list[tuple[str, str]]:
    goal = summary.get("goal")
    if not goal:
        return []
    amount = _money(goal["goal"]) + (" (today's money)" if goal["real"] else "")
    names = ("Reaches", "Ends above") if not prefix else (f"{prefix}reaches", f"{prefix}ends above")
    return [(f"{names[0]} {amount}", f"{goal['p_reach']:.1%}"),
            (f"{names[1]} {amount}", f"{goal['p_hold']:.1%}")]  # fmt: skip


def headlines(result: dict) -> list[tuple[str, str]]:
    """(label, value) pairs for the figures that answer the question, read from the tool result."""
    tool, body = result["tool"], result["result"]
    if tool == "project_plan":
        s = body["summary"]
        # A goal in today's money next to a median in future money would look contradictory.
        real = "_real" if (s.get("goal") or {}).get("real") else ""
        note = " (today's money)" if real else ""
        rows = [*_goal(s), (f"Median outcome{note}", _money(s[f"median_terminal{real}"]))]
        if not s.get("goal"):
            rows += [("Weak case (5th percentile)", _money(s["p5_terminal"])),
                     ("Strong case (95th percentile)", _money(s["p95_terminal"]))]  # fmt: skip
        return rows
    if tool == "compare_plan_variants":
        rows = []
        for name, plan in body.items():
            prefix = "Original plan: " if name == "base" else f"{name}: "
            rows += [(f"{prefix}median outcome", _money(plan["summary"]["median_terminal"])),
                     *_goal(plan["summary"], prefix)[1:]]  # fmt: skip
        return rows
    if tool == "contribution_needed":
        found = body["simulated"]
        every = _EVERY[result["call"].get("frequency", "M")]
        amount = f"{_money(found['contribution'])} a {every}" if found["bracketed"] else "Not found"
        return [(f"Contribution needed ({100 * body['probability']:.4g}% chance)", amount)]
    if tool == "model_sensitivity":
        lo, hi = body["p_hold_goal_range"]
        return [("Lowest chance across models", f"{lo:.1%}"), ("Highest chance across models", f"{hi:.1%}")]
    return []


def inputs_line(result: dict) -> str:
    """What was calculated, in words, so a misread question is visible at a glance."""
    call = result["call"]
    if "weights" not in call:
        return ""
    weights = {k: float(v) for k, v in call["weights"].items()}
    cash = 1 - sum(weights.values())
    mix = [f"{w:.4g}% {name}" for name, w in ((k, 100 * v) for k, v in weights.items())]
    parts = [", ".join(mix + ([f"{100 * cash:.4g}% cash"] if cash > 1e-6 else []))]
    if call.get("initial_amount"):
        parts.append(f"{_money(call['initial_amount'])} to start")
    if "contribution" in call:
        parts.append(f"{_money(call['contribution'])} a {_EVERY[call.get('frequency', 'M')]}")
    parts.append(f"{call['horizon_years']:g} years")
    if call.get("goal"):
        real = call.get("goal_in_todays_money")
        parts.append(f"goal {_money(call['goal'])}" + (" in today's money" if real else ""))
        if real:
            parts.append(f"{100 * result['result']['plan']['inflation']:.4g}% yearly inflation")
    for field, name in (("annual_fee", "yearly fee"), ("contribution_growth", "contribution growth")):
        if call.get(field):
            parts.append(f"{100 * call[field]:.4g}% {name}")
    for name, changes in call.get("variants", {}).items():
        parts.append(f"{name}: " + ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in changes.items()))
    return " · ".join(parts)
