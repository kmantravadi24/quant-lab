"""Ask Quant Lab: a question in plain English, answered by a model on this computer."""

import streamlit as st
from components.assistant import headlines, inputs_line, safe_text, start_answer
from components.common import header, load_data, public_demo

from quantlab.copilot import assistant, ollama
from quantlab.portfolio.compare import data_fingerprint

header("Ask Quant Lab", "Ask about a savings plan. Quant Lab calculates, a model on this computer explains.")
if public_demo():
    st.info("This page is not available on the public site.")
    st.stop()
data = load_data()

# One entry per question: what was asked, about which data, and the answer once there is one.
turns = st.session_state.setdefault("ask_turns", [])
working = any(turn["answer"] is None for turn in turns)

model = assistant.model_name()
problem = None if working else {
    "not_running": "Ollama is not running. Open the Ollama app, then reload this page.",
    "busy": "Ollama is busy or short of memory. Close other apps, then reload this page.",
    "model_missing": f"The model {model} is not installed. Run `ollama pull {model}` in a terminal, "
    "then reload this page.",
    "cloud_model": f"{model} runs in Ollama's cloud, so your questions would leave this computer. "
    "Set QUANTLAB_ASSISTANT_MODEL to a model that runs here.",
}.get(ollama.status(model))  # fmt: skip


def show_answer(answer: assistant.Answer, label: str) -> None:
    for result in answer.results:
        rows = headlines(result)
        width = 2 if result["tool"] == "compare_plan_variants" else 3
        for i in range(0, len(rows), width):
            for col, (name, value) in zip(st.columns(width), rows[i : i + width], strict=False):
                col.metric(safe_text(name), value)
        if line := inputs_line(result):
            st.caption(safe_text(f"Calculated for: {line}"))
    if answer.text:
        st.markdown(safe_text(answer.text))
    if answer.unverified:
        st.warning("Quant Lab did not calculate these numbers, so do not rely on them: "
                   + safe_text(", ".join(answer.unverified)))  # fmt: skip
    if answer.reused:
        st.warning("No new calculation was run for this answer. Its figures come from earlier ones.")
    if answer.stopped:
        st.warning(safe_text(answer.stopped))
    st.caption(label)
    if answer.results:
        with st.expander("Show the calculation"):
            for result in answer.results:
                st.json(result, expanded=1)


question = None if problem else st.chat_input("Ask about a savings plan", max_chars=2000)
if question:
    meta = data.metadata
    turns.append({
        "question": question, "data": data, "fingerprint": data_fingerprint(data), "answer": None,
        "label": safe_text(f"Data: {st.session_state['p_source']}, {', '.join(data.tickers)}, "
                           f"{meta.start} to {meta.end}. A simulation, not a forecast or advice."),
    })  # fmt: skip

if problem:
    st.info(problem)
elif not turns:
    st.caption("Say what you invest in, how much you pay in and for how long. For example: "
               + safe_text(f"$500 a month for 10 years, all in {data.tickers[0]}. "
                           "What is the chance of reaching $100,000?"))  # fmt: skip

for i, turn in enumerate(turns):
    with st.chat_message("user"):
        st.markdown(safe_text(turn["question"]))
    with st.chat_message("assistant"):
        if turn["answer"] is None:
            if "thread" not in turn:
                history = []
                for earlier in turns[:i]:
                    history.append({"role": "user", "content": earlier["question"]})
                    # Figures for other prices would be wrong here, so only the question is kept.
                    if earlier["answer"].text and earlier["fingerprint"] == turn["fingerprint"]:
                        history.append({"role": "assistant", "content": earlier["answer"].text,
                                        "results": earlier["answer"].results})  # fmt: skip
                start_answer(turn, history)
            with st.spinner("Working on it. This can take a minute or two..."):
                # Reading session_state is what lets Streamlit stop or rerun the page meanwhile.
                while st.session_state["ask_turns"][i]["answer"] is None:
                    turn["thread"].join(0.3)
        show_answer(turn["answer"], turn["label"])
