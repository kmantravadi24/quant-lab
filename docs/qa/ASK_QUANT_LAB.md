# Ask Quant Lab with the real model

Status on 2026-12-27: **not scored yet.**

| | |
|---|---|
| Computer | Apple M2, 16 GB memory |
| Model | `qwen3.5:9b` in Ollama 0.40.22, 7.6 GB |
| First question, through the page | No answer within the 3-minute limit; the page said so and stayed usable |
| "Say hello", sent straight to Ollama | No answer after about 2 minutes; cancelled |
| Load at the time | With other apps open, loading the model made macOS swap heavily (load average 265 on 8 cores). It recovered once the model was unloaded. |
| "Say hello" again, other apps closed | No answer in 75 seconds, nor in 60 more once the model was loaded and the load average had fallen to 16 |
| Cause | Not settled. Memory was short the first time; the second time Ollama itself may also have been stuck. |

To score it, first get a reply to a one-line prompt in Ollama, then run `python tools/ask_eval.py`, then again with `--think`.
Target: at least 10 of 12 right, and every made-up number flagged.
