"""The only code that talks to a language model: Ollama, on this computer, and nowhere else.

The address is a constant. Proxies and redirects are not followed, and models that Ollama runs
in its cloud are refused before a question is sent, so a question cannot leave the machine.
"""

from __future__ import annotations

import http.client
import json
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:11434"
CONTEXT_TOKENS = 16_384  # Ollama's default of 4k is less than two of our longer tool results
MAX_REPLY_BYTES = 5_000_000


class OllamaError(RuntimeError):
    """A failure in words a person can act on."""


class OllamaBusy(OllamaError):
    """No reply in time, which is not the same as Ollama being off."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None  # urllib then raises HTTPError for the 3xx status


def build_opener(*extra) -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect, *extra)


def _opener() -> urllib.request.OpenerDirector:
    return build_opener()


def _request(path: str, body: dict | None, timeout: float) -> dict:
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(BASE + path, data, {"Content-Type": "application/json"})
    try:
        with _opener().open(request, timeout=timeout) as reply:
            parsed = json.loads(reply.read(MAX_REPLY_BYTES))
    except urllib.error.HTTPError as exc:
        try:
            detail = str(json.loads(exc.read(10_000))["error"])
        except (ValueError, KeyError, TypeError):
            detail = f"status {exc.code}"
        raise OllamaError(f"Ollama reported a problem: {detail}") from exc
    except (OSError, http.client.HTTPException) as exc:
        if isinstance(getattr(exc, "reason", exc), TimeoutError):
            raise OllamaBusy(
                "The model took too long to reply. It needs a lot of free memory: "
                "closing other apps can help."
            ) from exc
        raise OllamaError("Ollama stopped or could not be reached.") from exc
    except (ValueError, RecursionError) as exc:
        raise OllamaError("Ollama's reply could not be read.") from exc
    if not isinstance(parsed, dict):
        raise OllamaError("Ollama's reply could not be read.")
    return parsed


def status(model: str) -> str:
    """ready, busy, not_running, model_missing or cloud_model."""
    if model.endswith("cloud"):
        return "cloud_model"
    try:
        models = _request("/api/tags", None, 3.0)["models"]
        listed = {m["name"]: m for m in models}
    except OllamaBusy:
        return "busy"
    except (OllamaError, KeyError, TypeError):
        return "not_running"
    found = listed.get(model) or listed.get(f"{model}:latest")
    if found is None:
        return "model_missing"
    return "cloud_model" if found.get("remote_host") or found.get("remote_model") else "ready"


def chat(
    model: str, messages: list[dict], tools: list[dict], timeout: float, think: bool = False
) -> dict:
    """One reply: a message with ``content`` and perhaps ``tool_calls``."""
    problem = status(model)
    if problem == "cloud_model":
        raise OllamaError(
            f"{model} runs in Ollama's cloud, not on this computer, so it is not used."
        )
    if problem == "model_missing":
        raise OllamaError(f"The model {model} is not installed.")
    if problem == "busy":
        raise OllamaBusy("Ollama is busy or short of memory. Try again in a moment.")
    if problem == "not_running":
        raise OllamaError("Ollama stopped or could not be reached.")
    body = {
        "model": model,
        "messages": messages,
        "tools": tools,
        "stream": False,
        "think": think,
        "options": {"num_ctx": CONTEXT_TOKENS, "temperature": 0},
    }
    message = _request("/api/chat", body, timeout).get("message")
    if not isinstance(message, dict):
        raise OllamaError("Ollama's reply could not be read.")
    return message
