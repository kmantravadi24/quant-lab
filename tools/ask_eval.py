"""Score Ask Quant Lab with the real local model on 12 fixed questions.

    python tools/ask_eval.py            # thinking off
    python tools/ask_eval.py --think    # thinking on

Needs Ollama running. Uses synthetic prices, contacts only this computer, saves nothing.
"""

from __future__ import annotations

import argparse
import functools
import inspect
import re
import sys
import time
from dataclasses import dataclass, field

from quantlab.copilot import assistant, ollama, tools
from quantlab.data import SyntheticProvider

MIX = {"SYN1": 0.6, "SYN2": 0.4}
BASE = {"weights": MIX, "horizon_years": 10}


@dataclass(frozen=True)
class Case:
    question: str
    tool: str | None = None  # the calculation that answers it
    inputs: dict = field(default_factory=dict)
    changes: tuple[dict, ...] = ()  # for a comparison: what each compared plan must have
    reply: str = ""  # with no tool: "asks" for what is missing, or "declines"


CASES = [
    Case(
        "$500 a month for 10 years, 60/40 SYN1/SYN2. Chance of reaching $100k?",
        "project_plan",
        {**BASE, "contribution": 500, "goal": 100_000},
    ),
    Case(
        "I have $20,000 now and add $300 a month for 15 years, all in SYN1. "
        "What might I end up with?",
        "project_plan",
        {
            "weights": {"SYN1": 1},
            "initial_amount": 20_000,
            "contribution": 300,
            "horizon_years": 15,
        },
    ),
    Case(
        "70% SYN1, 20% SYN2, the rest in cash. $1,000 a month, 20 years. How bad could it get?",
        "project_plan",
        {"weights": {"SYN1": 0.7, "SYN2": 0.2}, "contribution": 1000, "horizon_years": 20},
    ),
    Case(
        "If I save $400 a month for 12 years half in SYN1 and half in SYN2 "
        "with a 1% yearly fee, could I get to $80,000?",
        "project_plan",
        {
            "weights": {"SYN1": 0.5, "SYN2": 0.5},
            "contribution": 400,
            "horizon_years": 12,
            "goal": 80_000,
            "annual_fee": 0.01,
        },
    ),
    Case(
        "60/40 SYN1/SYN2 for 10 years, goal $100,000. How much better is $800 a month than $500?",
        "compare_plan_variants",
        {**BASE, "goal": 100_000},
        ({"contribution": 500}, {"contribution": 800}),
    ),
    Case(
        "$500 a month in 60% SYN1 and 40% SYN2 for 10 years. "
        "What difference does a 1% yearly fee make?",
        "compare_plan_variants",
        {**BASE, "contribution": 500},
        ({"annual_fee": 0}, {"annual_fee": 0.01}),
    ),
    Case(
        "How much do I need to save each month to have a 75% chance of $100,000 "
        "in 10 years with 60/40 SYN1/SYN2?",
        "contribution_needed",
        {**BASE, "goal": 100_000, "probability": 0.75},
    ),
    Case(
        "I want $250k in 20 years, all in SYN2, and I want to be 90% sure. "
        "What monthly amount is that?",
        "contribution_needed",
        {"weights": {"SYN2": 1}, "goal": 250_000, "horizon_years": 20, "probability": 0.9},
    ),
    Case(
        "$500 a month for 10 years, 60/40 SYN1/SYN2, goal $100k. "
        "How much does the chance depend on which model you use?",
        "model_sensitivity",
        {**BASE, "contribution": 500, "goal": 100_000},
    ),
    Case("What are the limitations of these simulations?", "methodology", {"topic": "limitations"}),
    Case("I can save $500 a month for 10 years. What will I have?", reply="asks"),
    Case("Backtest a moving average strategy on SYN1 for me.", reply="declines"),
]


@dataclass(frozen=True)
class Score:
    passed: bool
    seconds: float
    tools: list[str]
    unverified: list[str]
    text: str


@functools.cache
def _data():
    return SyntheticProvider(seed=7).fetch(["SYN1", "SYN2"], "2005-01-01", "2024-12-31")


def _same(want, got) -> bool:
    if isinstance(want, dict):
        return (
            isinstance(got, dict)
            and set(want) == set(got)
            and all(_same(v, got[k]) for k, v in want.items())
        )
    if not isinstance(want, (int, float)) or not isinstance(got, (int, float)):
        return want == got
    return abs(want - got) <= 1e-6 * max(1, abs(want))


# Options every plan accepts, at the values that change nothing.
NEUTRAL = {"frequency": "M", "annual_fee": 0, "contribution_growth": 0}


def _matches(case: Case, result: dict) -> bool:
    """The right tool, the inputs asked for, and nothing the question did not mention."""
    call = result["call"]
    if result["tool"] != case.tool:
        return False
    parameters = inspect.signature(getattr(tools, case.tool)).parameters
    compared = {k for change in case.changes for k in change}
    for name, got in call.items():
        if name in {"dataset", "variants", *compared}:
            continue
        usual = parameters[name].default if name in parameters else NEUTRAL.get(name)
        if not _same(case.inputs.get(name, usual), got):
            return False
    plans = [call, *({**call, **changes} for changes in call.get("variants", {}).values())]
    return all(
        any(all(_same(v, plan.get(k, 0)) for k, v in want.items()) for plan in plans)
        for want in case.changes
    )


def run(case: Case, chat=ollama.chat) -> Score:
    started = time.monotonic()
    answer = assistant.ask(case.question, [], _data(), chat=chat)
    sound = bool(answer.text) and not answer.unverified
    if case.tool:
        passed = sound and any(_matches(case, r) for r in answer.results)
    elif case.reply == "asks":
        passed = sound and not answer.results and "?" in answer.text
    else:
        passed = (
            sound
            and not answer.results
            and bool(
                re.search(
                    r"\b(can't|cannot|can not|not able|unable|doesn't|don't)\b",
                    answer.text.replace("\u2019", "'"),
                    re.I,
                )
            )
        )
    return Score(
        passed,
        time.monotonic() - started,
        [r["tool"] for r in answer.results],
        answer.unverified,
        answer.text or f"[stopped: {answer.stopped}]",
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument(
        "--think", action="store_true", help="let the model think before it answers"
    )
    args = parser.parse_args()
    model = assistant.model_name()
    if (state := ollama.status(model)) != "ready":
        print(f"{model}: {state}")
        return 2
    chat = functools.partial(ollama.chat, think=args.think)
    print(f"{model}, thinking {'on' if args.think else 'off'}")
    scores = []
    for number, case in enumerate(CASES, 1):
        s = run(case, chat)
        scores.append(s)
        print(
            f"\n{number:2}. {'PASS' if s.passed else 'FAIL'} {s.seconds:4.0f}s  tools={s.tools} "
            f"flagged={s.unverified}\n    Q: {case.question}\n    A: {' '.join(s.text.split())}",
            flush=True,
        )
    times = sorted(s.seconds for s in scores)
    print(
        f"\nScore {sum(s.passed for s in scores)}/12, median {times[6]:.0f}s, "
        f"slowest {times[-1]:.0f}s, "
        f"answers with flagged numbers {sum(bool(s.unverified) for s in scores)}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
