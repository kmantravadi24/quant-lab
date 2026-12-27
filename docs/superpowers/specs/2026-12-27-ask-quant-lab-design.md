# Ask Quant Lab: design

Status: **approved by Kriti on 2026-12-27**. Nothing is built yet.

## Intent

A page where you ask a savings-plan question in plain English and an open model running on
your own Mac answers it, using Quant Lab's tested tools for every number.

Assumed purpose (correct if wrong): a stronger portfolio piece that is also useful day to day.

## Goals

- Free and private: no paid service, no API key, questions never leave the Mac.
- The model chooses the tool and explains; Quant Lab does the maths.
- Every answer can be traced to the calculation behind it.

## Not in this version

- The public site. The page is hidden there.
- Backtest, risk and stress-test questions. The tools for them do not exist yet.
- Letting the AI download data, save forecasts, change settings or run code.

**It has failed if** it states a made-up number as fact, or sends anything off the Mac.

## What you see

    Ask Quant Lab
    [data badge: which prices are in use]

    You:   $500 a month for 10 years, 60/40 SYN1/SYN2. Chance of reaching $100k?

    +-----------------+------------------+------------------+
    | Reaches $100k   | Ends above $100k | Median outcome   |   <- drawn by the app from
    | 14.6%           | 11.7%            | $74,737          |      the tool result
    +-----------------+------------------+------------------+
    Quant Lab:  a short explanation in plain English, noting this is a
                simulation and not a forecast.
    > Show the calculation   (tool, inputs, data used, result hash)

(Those figures are a real tool result on the synthetic data.)

- If a needed detail is missing, such as the mix of investments, it asks instead of guessing.
- If Ollama is off or the model is missing, the page says so and shows how to fix it.
- The conversation lasts for the browser session. The page does not save it.

## Rules

1. **Data.** Answers use the dataset picked in the sidebar: live prices, your CSVs or
   synthetic. In this copy the tools can only use synthetic data today, which would make every
   answer about made-up prices. A person still loads the data; the AI only reads what is loaded.
2. **Tools.** Five of the seven: project a plan, compare plans, contribution needed, model
   sensitivity, methodology. Left out: the validation tool, because its record is not in this
   repository, and the dataset list, because the page already supplies the data.
3. **Numbers.** Headline figures are drawn by the app, not written by the model. Every number
   in the model's text is checked against the tool results and the question, allowing for
   rounding and percentages. Any that does not match is named in a warning on the answer.
4. **Staying on the Mac.** Only this Mac's own address is contacted, and Ollama's cloud-hosted
   models are refused.
5. **Safe display.** The model's text is shown without HTML, links or images, so an answer
   cannot load anything from the internet.
6. **Limits.** At most 4 tool calls and 3 minutes per question.
7. **Public site.** With `QUANTLAB_PUBLIC_DEMO` on, the page is not in the menu and its
   address does not work.

## Approaches

| Approach | For | Against |
|---|---|---|
| **A. A page in Quant Lab that talks to Ollama directly (recommended)** | One place; the app controls the number check and what is displayed; no new packages | We write the small question-tool-answer loop ourselves |
| B. The same page on an agent framework | Less loop code | Several new packages to trust, for a loop of a few steps |
| C. Connect LM Studio to the existing tools, no new code | Works soonest | Not part of Quant Lab; no number check; synthetic data only |

## How it gets made (builder's calls)

- **Model:** `qwen3.5:9b`, already installed (Apache 2.0, 7.6 GB). Changeable by a setting. If
  it proves too slow or heavy on 16 GB of memory, the fallback is the 4B version (about 3.3 to
  4 GB to download), which needs disk space cleared first.
- **Memory window:** 16k tokens. Ollama's default on a Mac this size is 4k, and one tool answer
  alone can take about 2.8k.
- **Speed:** the tools take under half a second each, so the wait is the model. Not yet measured.
- **Code:** the loop, Ollama connection and number check go in `src/quantlab/copilot/`; the page
  is `app/views/ask.py`. The existing Claude connection keeps working as it does now.
- **Python:** the project's `.venv` moves from 3.15 to 3.12, a version the project is tested on.
- **Where it lives:** branch `feat/ask-quant-lab`, with this file under
  `docs/superpowers/specs/`. The live app follows `main`, so it is unaffected.

## How we know it works

- Automatic tests with a stand-in model: tool choice, refusals, limits, invented numbers caught,
  off-Mac addresses and cloud models refused, page hidden on the public site.
- The existing test suite still passes. Two tests that expect exactly nine pages are updated:
  ten on the Mac, nine on the public site.
- A real run of 12 questions with the actual model on this Mac, with the score and the
  answer times written down, including any failures.

## Known limits

- The number check catches invented numbers, not a wrong explanation of a right number.
- A 9B model will sometimes pick the wrong tool or misread a question. That is why the
  inputs it used are always one click away.
