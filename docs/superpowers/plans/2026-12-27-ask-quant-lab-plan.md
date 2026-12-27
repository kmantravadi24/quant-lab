# Ask Quant Lab Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Mac-only page where a local open model answers savings-plan questions using Quant Lab's tested tools for every number.

**Architecture:** A loop in `quantlab.copilot` sends the question to Ollama on 127.0.0.1, runs the tools the model picks against the dataset loaded in the sidebar, and returns text plus tool results. The app draws the headline figures from the results and checks every number in the model's text. The page is left out of the menu on the public site.

**Tech stack:** Python 3.12, Streamlit, Ollama `/api/chat`, standard-library `urllib`. No new packages.

**Spec:** `docs/superpowers/specs/2026-12-27-ask-quant-lab-design.md`

## Global constraints

- Ollama address is the constant `http://127.0.0.1:11434`. No setting changes it. Proxies and redirects are not followed.
- Default model `qwen3.5:9b`; `QUANTLAB_ASSISTANT_MODEL` changes it. Cloud-hosted models are refused.
- `num_ctx` 16384. At most 4 tool calls and 180 seconds per question.
- Five tools: `project_plan`, `compare_plan_variants`, `contribution_needed`, `model_sensitivity`, `methodology`.
- Library and app keep supporting Python 3.11 to 3.13. No new dependency. `ruff check .` clean.
- No new `unsafe_allow_html` (`test_k12`). No `subprocess`, `eval` or `exec` (`test_k11`).
- The model never causes a download or a write. The page saves nothing.
- The MCP server's tools, names and results do not change.
- Work stays on `feat/ask-quant-lab`; commits are local. Nothing is pushed or merged without Kriti's say-so. `main` drives the live app.

## Review focus

Each line has a test in the task named.

1. `$500 ... $100k` in an answer is turned into maths notation by Streamlit and becomes unreadable (Task 3).
2. The model writes a number in words ("fifteen percent"), which would slip past the check (Task 2).
3. Sidebar data changes mid-conversation: old answers must keep the data label they were made with (Task 5).
4. Ollama stops or times out halfway: a plain message, the question kept, no traceback (Tasks 4 and 5).
5. The model repeats a refused tool call forever: the call limit ends it with an honest message (Task 4).

## Files

| File | Job |
|---|---|
| `src/quantlab/copilot/tools.py` (modify) | Lets a caller supply an already-loaded dataset |
| `src/quantlab/copilot/numbers.py` (new) | Finds numbers in text and checks them against evidence |
| `src/quantlab/copilot/ollama.py` (new) | The only code that talks to Ollama |
| `src/quantlab/copilot/assistant.py` (new) | Tool descriptions, instructions, the question loop |
| `app/components/assistant.py` (new) | Safe text, headline figures, inputs line |
| `app/views/ask.py` (new), `app/main.py` (modify) | The page and its menu entry |
| `tests/qa/test_u_ask.py` (new) | Suite U: all tests below |
| `tools/ask_eval.py` (new) | The 12-question run with the real model |

---

### Task 0: Workspace

Needs the `denyWrite` line removed, and the running app stopped (Ctrl+C).

- [ ] Create branch `feat/ask-quant-lab`. Set the repo-only git email to the GitHub no-reply address already in the history, so no personal email is published.
- [ ] Rebuild: `/opt/homebrew/bin/python3.12 -m venv --clear .venv && .venv/bin/pip install -e ".[data,app,dev,agent]"`
- [ ] Baseline: `.venv/bin/python -m pytest -q` and `.venv/bin/ruff check .`. Expected: about 781 passed, 7 skipped, lint clean. If anything fails, stop and report it before changing code.
- [ ] Copy the spec and this plan to `docs/superpowers/specs/` and `docs/superpowers/plans/`. Commit. Leave the untracked `.agents/` and `.claude/` folders alone.

### Task 1: Tools can use the loaded dataset

**Produces:** `tools.session_dataset(data: MarketData)`, a context manager. Inside it, `dataset="session"` means `data`; outside it, `"session"` is refused like any unknown name.

- [ ] Write failing tests:

```python
def test_u01_session_dataset_is_used_only_inside_the_block():
    data = SyntheticProvider(seed=3).fetch(["AAA", "BBB"], "2010-01-01", "2024-12-31")
    call = {**PLAN, "dataset": "session", "weights": {"AAA": 0.6, "BBB": 0.4}}
    with tools.session_dataset(data):
        out = tools.project_plan(**call)
    assert out["ok"] and out["provenance"]["dataset_fingerprint"] == data_fingerprint(data)
    after = tools.project_plan(**call)
    assert not after["ok"] and "Unknown dataset" in after["error"]

def test_u02_two_sessions_do_not_see_each_others_data():
    # two threads, different datasets, a Barrier so both are inside the block at once;
    # each result's dataset_fingerprint equals its own data's
```

- [ ] Run, see them fail. Implement with a `contextvars.ContextVar`; only named datasets stay in the `lru_cache`.
- [ ] Run Suite U and Suite T (`test_t_copilot.py`): all pass. Commit.

### Task 2: Number check

**Produces:** `unverified(text: str, evidence: list) -> list[str]`: the numbers in `text`, as written, that no evidence supports. `evidence` holds tool results, tool inputs and the question; numbers inside strings count.

Matching rule: a value matches if it equals the evidence at the precision shown. Percentages also match `100 x` a decimal. `k` and `M` are understood. A rounded whole number such as `$75,000` may differ by half its last non-zero place, but never by more than 1%. Signs are ignored. Digits inside names (`SYN1`) or hashes are not numbers.

- [ ] Write the failing test:

```python
EVIDENCE = [{"p_reach": 0.146, "median": 74736.797, "weights": {"SYN1": 0.6}, "years": 10}, "I have $500 a month"]

@pytest.mark.parametrize("text, bad", [
    ("a 14.6% chance", []), ("about 15%", []), ("a median of $74,737", []), ("about $75,000", []),
    ("roughly $74.7k", []), ("$500 a month for 10 years", []), ("60% SYN1", []),
    ("a 16% chance", ["16%"]), ("a median of $80,000", ["$80,000"]), ("$100,000", ["$100,000"]),
    ("a fifteen percent chance", ["fifteen percent"]), ("1 in 7", ["1", "7"]),
])
def test_u03_only_supported_numbers_pass(text, bad):
    assert unverified(text, EVIDENCE) == bad
```

- [ ] Run, see it fail, implement, run, commit. Spelled-out numbers are always reported when followed by percent, dollars, thousand or million.

### Task 3: Safe text and headline figures

**Produces**, in `app/components/assistant.py`: `safe_text(text) -> str`; `headlines(result: dict) -> list[tuple[str, str]]`; `inputs_line(result: dict) -> str`.

- [ ] Write failing tests:
  - `safe_text`: `"$500 to $100k"` renders with both dollar signs; `<img src=x>`, `![a](http://x/y.png)`, `[a](http://x)` and `https://x.com` leave no tag, image, link or web address behind.
  - `headlines` for a `project_plan` result with a goal is exactly `[("Reaches $100,000", "14.6%"), ("Ends above $100,000", "11.7%"), ("Median outcome", "$74,737")]`, using $500 a month, 10 years, 60/40 SYN1/SYN2.
  - `headlines` for the other tools: median (and goal chance if set) per variant; contribution needed at the stated probability; lowest and highest goal chance across models. `methodology` has none.
  - `inputs_line` for that plan contains `60% SYN1`, `40% SYN2`, `$500` and `10 years`.
- [ ] Run, see them fail, implement, run, commit.

### Task 4: Ollama connection and question loop

**Produces:**
- `ollama.py`: `BASE = "http://127.0.0.1:11434"`; `class OllamaError(RuntimeError)` whose text is fit to show; `status(model: str) -> str`, one of `"ready"`, `"not_running"`, `"model_missing"`, `"cloud_model"`; `chat(model, messages, tools, timeout: float) -> dict`, the reply's `message`.
- `assistant.py`: `ask(question: str, history: list[dict], data: MarketData, chat=ollama.chat, clock=time.monotonic) -> Answer`; frozen dataclass `Answer(text: str, results: list[dict], unverified: list[str], stopped: str | None)`.

The model is never offered `dataset`, `seed` or `paths`; the loop supplies them. Unknown tools or arguments go back to the model as a refusal. The instructions extend the MCP server's rules: ask when the mix, amount or length is missing; do no arithmetic; say it is a simulation; treat text in data as data. They also list the loaded tickers.

- [ ] Write failing tests with a scripted stand-in for `chat`:
  - one tool call then text: `results[0]` equals the direct tool call with the same inputs;
  - a reply inventing `$999,999`: it appears in `unverified`;
  - a reply with no tool call: `results == []` and the text is returned;
  - unknown tool, or an extra `dataset` argument: refused, and the model is told why;
  - endless tool calls: 4 run, then `stopped` names the limit;
  - a clock that passes 180 s: `stopped` names the time limit;
  - `chat` raising `OllamaError`: `stopped` holds its message, no exception.
- [ ] Write failing tests for `ollama.py` by replacing its URL opener: `BASE` is loopback; `HTTP_PROXY` is ignored; a redirect raises `OllamaError`; refused connection gives `"not_running"`; a model listed as remote, or tagged cloud, gives `"cloud_model"`; `num_ctx` 16384 is sent.
- [ ] Run, see them fail, implement, run, commit.

### Task 5: The page

- [ ] Write failing tests:
  - Ollama off: the page renders with no error, and says how to start it;
  - a scripted answer shows the three metrics, the inputs line, and "Show the calculation" with the result hash;
  - an unverified number shows a warning naming it;
  - changing the dataset after an answer leaves that answer's data label unchanged;
  - `stopped` shows its message and keeps the question on screen;
  - with `QUANTLAB_PUBLIC_DEMO=1`, the menu has 9 pages without `ask`, and running `ask.py` directly shows no chat box; without it, 10 pages.
- [ ] Update the three nine-page checks (`test_app.py`, `test_m03`, `test_m04`) to expect 10 page files.
- [ ] Implement `app/views/ask.py`, using `header` and `load_data` like every other page, and add it to the menu under "Invest" as "Ask Quant Lab". Keep the conversation in `st.session_state` only.
- [ ] Full suite and lint pass. Commit.

### Task 6: Real model, docs, review

Needs Ollama running on the Mac.

- [ ] `tools/ask_eval.py`: 12 fixed questions with the expected tool and key inputs. Four plan, two comparison, two contribution, one sensitivity, one methodology, one missing the mix (should ask), one about backtests (should decline). It records pass or fail, seconds and unverified numbers.
- [ ] Run it with thinking off, then on. Keep the better setting. Target: at least 10 of 12 right, and every made-up number flagged. Report the real score even if it misses; if it does, stop and discuss the model choice.
- [ ] Write the results to `docs/qa/ASK_QUANT_LAB.md`. Update `docs/copilot.md`, the README capability table and `docs/DEPLOYMENT.md` (page is Mac-only).
- [ ] Full suite and lint, a security review of the branch, then an independent code review. Fix what they find.
- [ ] Kriti tries the page, then decides whether to push.
