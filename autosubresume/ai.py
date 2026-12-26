"""The AI connector: the ONLY file that talks to an AI company.

Supports Google Gemini (free tier), Claude (paid) and ChatGPT/OpenAI (paid).
Everything else in the app just calls `ask_json(...)` and gets a dict back, so
switching providers never touches the rest of the code.

We use plain HTTPS requests (Python's built-in urllib) instead of each company's
library, so the app runs on older Python versions (3.9+) with nothing extra to install.
"""

from __future__ import annotations

import json
import re
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request

PROVIDERS = {
    "gemini": {
        "label": "Google Gemini (free)",
        "default_model": "gemini-flash-latest",
        "key_url": "https://aistudio.google.com/apikey",
    },
    "claude": {
        "label": "Claude by Anthropic (paid)",
        "default_model": "claude-opus-5-5",
        "key_url": "https://console.anthropic.com/settings/keys",
    },
    "openai": {
        "label": "ChatGPT by OpenAI (paid)",
        "default_model": "gpt-5.4-mini",
        "key_url": "https://platform.openai.com/api-keys",
    },
}

ANTHROPIC_VERSION = "2026-10-21"
TIMEOUT = 90  # seconds per AI request; a normal one takes 5–30s, so longer means something is wrong


class AIError(Exception):
    """A problem talking to the AI, with a message written for the user."""


def _ssl_context():
    try:
        import certifi  # up-to-date certificates, if installed

        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


MAX_WAIT = 20  # seconds we're willing to wait when the AI says "slow down, try again shortly"


def _retry_delay(e: urllib.error.HTTPError, detail: dict) -> float:
    """How long the AI asked us to wait (Retry-After header, or Gemini's retryDelay). 0 = unknown."""
    header = e.headers.get("Retry-After") if e.headers else None
    if header and header.strip().isdigit():
        return float(header)
    err = detail.get("error") if isinstance(detail, dict) else None
    for d in (err or {}).get("details", []) if isinstance(err, dict) else []:
        delay = str(d.get("retryDelay", ""))
        if delay.endswith("s"):
            try:
                return float(delay[:-1])
            except ValueError:
                pass
    return 0


def _request(method: str, url: str, headers: dict, body: dict | None = None, label: str = "the AI") -> dict:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    for attempt in range(2):  # at most one quick retry
        req = urllib.request.Request(url, data=data, method=method,
                                     headers={"Content-Type": "application/json", **headers})
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT, context=_ssl_context()) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            try:
                detail = json.loads(e.read().decode("utf-8") or "{}")
            except ValueError:
                detail = {}
            # Free plans limit requests per minute. If asked to wait a short while, wait and retry.
            wait = _retry_delay(e, detail) if e.code in (429, 503, 529) else 0
            if e.code in (429, 503, 529) and attempt < 1 and (0 < wait <= MAX_WAIT or (wait == 0 and e.code != 429)):
                time.sleep(wait or 5)
                continue
            raise AIError(_friendly_http_error(e.code, detail, label)) from None
        except urllib.error.URLError as e:
            raise AIError(f"Couldn't reach {label}. Check your internet connection. ({e.reason})") from None
        except (TimeoutError, socket.timeout):  # socket.timeout is separate on Python 3.9
            raise AIError(f"{label} didn't answer within 90 seconds. Try again, or pick another model in Settings.") from None
        except ValueError:
            raise AIError(f"{label} sent back something unreadable. Please try again.") from None
    raise AIError(f"{label} is busy right now. Please try again in a minute.")


def _friendly_http_error(code: int, detail: dict, label: str) -> str:
    err = detail.get("error", detail) if isinstance(detail, dict) else {}
    message = (err.get("message", "") if isinstance(err, dict) else str(err)).strip()
    short = message.split("\n")[0][:300]
    if code in (401, 403):
        return f"{label} didn't accept your key. Check it in Settings (copy it again, or create a new one)."
    if code == 404:
        return f"{label} doesn't know that model. In Settings, click “Check key” and pick a model from the list."
    if code == 429:
        return (f"You've reached {label}'s usage limit for this model. Try the Recommended model in Settings, "
                f"or try again later. ({short})" if short else
                f"You've reached {label}'s usage limit for this model. Try the Recommended model in Settings, "
                f"or try again later.")
    if code >= 500:
        return f"{label} is having problems right now. Please try again in a minute."
    return f"{label} rejected the request ({code}). {short}".strip()


def extract_json(text: str) -> dict:
    """Pull the JSON object out of an AI answer, even if it's wrapped in ```json fences."""
    text = (text or "").strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise AIError("The AI's answer wasn't in the expected format. Please try again.")
    try:
        value = json.loads(text[start:end + 1])
    except ValueError:
        raise AIError("The AI's answer wasn't in the expected format. Please try again.") from None
    if not isinstance(value, dict):
        raise AIError("The AI's answer wasn't in the expected format. Please try again.")
    return value


class AIClient:
    def __init__(self, provider: str, key: str, model: str = ""):
        if provider not in PROVIDERS:
            raise AIError(f"Unknown AI provider: {provider}")
        if not key:
            raise AIError(f"Add your {PROVIDERS[provider]['label']} key in Settings first.")
        self.provider = provider
        self.key = key
        self.model = model or PROVIDERS[provider]["default_model"]
        self.label = PROVIDERS[provider]["label"].split(" (")[0]

    # ---- the one method the rest of the app uses ----
    def ask_json(self, system: str, user: str, schema: dict, max_tokens: int = 16000) -> dict:
        if self.provider == "gemini":
            return self._gemini(system, user, max_tokens)
        if self.provider == "claude":
            return self._claude(system, user, schema, max_tokens)
        return self._openai(system, user, schema, max_tokens)

    def _gemini(self, system: str, user: str, max_tokens: int) -> dict:
        url = ("https://generativelanguage.googleapis.com/v1beta/models/"
               f"{urllib.parse.quote(self.model)}:generateContent")
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {"responseMimeType": "application/json", "maxOutputTokens": max_tokens},
        }
        data = _request("POST", url, {"x-goog-api-key": self.key}, body, self.label)
        candidates = data.get("candidates") or []
        if not candidates:
            reason = (data.get("promptFeedback") or {}).get("blockReason", "")
            raise AIError(f"Gemini didn't answer{f' ({reason})' if reason else ''}. Try again or edit the text.")
        cand = candidates[0]
        finish = cand.get("finishReason", "")
        if finish == "MAX_TOKENS":
            raise AIError("The AI's answer was cut off because it was too long. Please try again.")
        if finish in ("SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "RECITATION"):
            raise AIError("Gemini declined to answer this request. Try editing the job description.")
        parts = (cand.get("content") or {}).get("parts") or []
        text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        return extract_json(text)

    def _claude(self, system: str, user: str, schema: dict, max_tokens: int) -> dict:
        body = {
            "model": self.model,
            "max_tokens": max_tokens,
            "system": system,
            "messages": [{"role": "user", "content": user}],
            "output_config": {"format": {"type": "json_schema", "schema": schema}},
        }
        headers = {"x-api-key": self.key, "anthropic-version": ANTHROPIC_VERSION}
        data = _request("POST", "https://api.anthropic.com/v1/messages", headers, body, self.label)
        stop = data.get("stop_reason")
        if stop == "refusal":
            raise AIError("Claude declined to answer this request. Try editing the job description.")
        if stop == "max_tokens":
            raise AIError("The AI's answer was cut off because it was too long. Please try again.")
        text = next((b.get("text", "") for b in data.get("content", []) if b.get("type") == "text"), "")
        return extract_json(text)

    def _openai(self, system: str, user: str, schema: dict, max_tokens: int) -> dict:
        body = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "max_completion_tokens": max_tokens,
            "response_format": {"type": "json_schema",
                                "json_schema": {"name": "answer", "strict": True, "schema": schema}},
        }
        data = _request("POST", "https://api.openai.com/v1/chat/completions",
                        {"Authorization": f"Bearer {self.key}"}, body, self.label)
        choice = (data.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        if message.get("refusal"):
            raise AIError("ChatGPT declined to answer this request. Try editing the job description.")
        if choice.get("finish_reason") == "length":
            raise AIError("The AI's answer was cut off because it was too long. Please try again.")
        return extract_json(message.get("content") or "")


def list_models(provider: str, key: str) -> list:
    """Check a key and list the text models it can use (for the Settings dropdown)."""
    label = PROVIDERS[provider]["label"].split(" (")[0]
    if not key:
        raise AIError("Paste your key first.")
    if provider == "gemini":
        data = _request("GET", "https://generativelanguage.googleapis.com/v1beta/models?pageSize=1000",
                        {"x-goog-api-key": key}, None, label)
        names = [m["name"].split("/", 1)[-1] for m in data.get("models", [])
                 if "generateContent" in m.get("supportedGenerationMethods", [])]
        names = [n for n in names if n.startswith("gemini") and not any(
            w in n for w in ("image", "tts", "audio", "live", "embedding", "robotics", "computer-use"))]
    elif provider == "claude":
        data = _request("GET", "https://api.anthropic.com/v1/models?limit=100",
                        {"x-api-key": key, "anthropic-version": ANTHROPIC_VERSION}, None, label)
        names = [m["id"] for m in data.get("data", [])]
    else:
        data = _request("GET", "https://api.openai.com/v1/models", {"Authorization": f"Bearer {key}"}, None, label)
        names = [m["id"] for m in data.get("data", []) if m.get("id", "").startswith("gpt-") and not any(
            w in m["id"] for w in ("audio", "realtime", "image", "tts", "transcribe", "search", "instruct"))]
    # Stable models first; "preview"/"experimental" ones (often tiny free limits) at the bottom.
    unstable = lambda n: any(w in n for w in ("preview", "exp", "beta"))
    return sorted(sorted(set(names), reverse=True), key=unstable)


def from_settings(settings: dict) -> AIClient:
    provider = settings.get("provider", "gemini")
    return AIClient(provider, settings["keys"].get(provider, ""), settings["models"].get(provider, ""))
