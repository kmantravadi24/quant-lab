"""Suite U: Ask Quant Lab, the local assistant page.

What must hold: the model never supplies a number that Quant Lab did not compute without the
reader being told, nothing leaves this computer, limits end every question, and the page does
not exist on the public site. Every test uses a scripted stand-in for the model.
"""

import threading

from quantlab.copilot import tools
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
