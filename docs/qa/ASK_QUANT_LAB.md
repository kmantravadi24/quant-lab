# Ask Quant Lab with the real model

Status on 2026-12-27: **works; not scored yet.** Apple M2, 16 GB memory, `qwen3.5:9b` (7.6 GB) in
Ollama 0.40.22.

| Try | Result |
|---|---|
| First question, many apps open | No answer within the 3-minute limit; the page said so and stayed usable. macOS was swapping heavily (load average 265 on 8 cores). |
| "Say hello", other apps closed, tests and a review still running | No answer in 75 seconds, nor in 60 more |
| "Say hello", other apps closed, nothing else running | Answered in 62 seconds: 20 to load the model, 40 to read the prompt, 2 to write |
| "$500 a month for 10 years, 60/40 SPY/TLT. Chance of reaching $100k?" on the page, model already loaded | Right calculation, right inputs, faithful explanation, nothing flagged; between 50 seconds and 2 minutes |

The model needs most of this computer's memory, so close other apps first.

To score it, run `python tools/ask_eval.py`, then again with `--think`. Target: at least 10 of 12
right, and every made-up number flagged.
