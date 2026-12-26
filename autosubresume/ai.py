"""The AI connector: the ONLY file that talks to an AI.

Every provider is a small class with the same three methods:
    ask_json(system, user, schema)  -> dict   (the AI writes; Python checks it afterwards)
    list_models()                   -> list   (for the Settings dropdown)
    status()                        -> dict   (is it reachable? which models?)

Providers:
    ollama  Local AI on your own computer (free, private, offline). No key.
    gemini  Google Gemini API (free tier).
    claude  Claude API by Anthropic (paid).
    openai  OpenAI API (paid).

Adding another one later (e.g. LM Studio) = one more small class + one PROVIDERS entry.
Nothing else in the app changes. We use plain HTTP (Python's urllib), so the app runs on
Python 3.9+ with nothing extra to install.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

PROVIDERS = {
    "ollama": {
        "label": "Local AI with Ollama (free, private)",
        "default_model": "",
        "key_url": "https://ollama.com/download",
        "needs_key": False,
        "local": True,
    },
    "gemini": {
        "label": "Google Gemini (free tier)",
        "default_model": "gemini-flash-latest",
        "key_url": "https://aistudio.google.com/apikey",
        "needs_key": True,
        "local": False,
    },
    "claude": {
        "label": "Claude by Anthropic (paid)",
        "default_model": "claude-haiku-5-5",
        "key_url": "https://console.anthropic.com/settings/keys",
        "needs_key": True,
        "local": False,
    },
    "openai": {
        "label": "ChatGPT by OpenAI (paid)",
        "default_model": "gpt-5.4-mini",
        "key_url": "https://platform.openai.com/api-keys",
        "needs_key": True,
        "local": False,
    },
}

ANTHROPIC_VERSION = "2026-10-21"
TIMEOUT = 90         # cloud AI: a normal request takes 5–30s, longer means something is wrong
LOCAL_TIMEOUT = 240  # local AI runs on your computer and is slower, especially the first time a model loads
MAX_WAIT = 20        # seconds we'll wait when a cloud AI says "slow down, try again shortly"
OLLAMA_URL = "http://localhost:11434"


class AIError(Exception):
    """A problem talking to the AI, with a message written for the user."""


# ---------- HTTP plumbing shared by every provider ----------

def _ssl_context():
    try:
        import certifi  # up-to-date certificates, if installed

        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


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


class HTTPFailure(Exception):
    """Internal: an HTTP error with its status and parsed body, for providers to explain."""

    def __init__(self, code: int, detail: dict):
        super().__init__(code)
        self.code, self.detail = code, detail


def _http(method: str, url: str, headers: dict, body: dict | None, timeout: float, retry: bool = True) -> dict:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    for attempt in range(2 if retry else 1):
        req = urllib.request.Request(url, data=data, method=method,
                                     headers={"Content-Type": "application/json", **headers})
        ctx = _ssl_context() if url.startswith("https") else None
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
                return json.loads(resp.read().decode("utf-8") or "{}")
        except urllib.error.HTTPError as e:
            try:
                detail = json.loads(e.read().decode("utf-8") or "{}")
            except ValueError:
                detail = {}
            wait = _retry_delay(e, detail) if e.code in (429, 503, 529) else 0
            if retry and attempt == 0 and e.code in (429, 503, 529) and (
                    0 < wait <= MAX_WAIT or (wait == 0 and e.code != 429)):
                time.sleep(wait or 5)
                continue
            raise HTTPFailure(e.code, detail if isinstance(detail, dict) else {}) from None
    raise HTTPFailure(503, {})


def _message(detail: dict) -> str:
    err = detail.get("error", detail) if isinstance(detail, dict) else {}
    msg = err.get("message", "") if isinstance(err, dict) else str(err)
    return str(msg).strip().split("\n")[0][:300]


def extract_json(text: str) -> dict:
    """Pull the JSON object out of an AI answer, even if wrapped in ```json fences or <think> notes."""
    text = (text or "").strip()
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise AIError("The AI's answer wasn't in the expected format. Please try again.")
    try:
        value = json.loads(text[start:end + 1])
    except ValueError:
        raise AIError("The AI's answer wasn't in the expected format. Please try again, "
                      "or choose a bigger model.") from None
    if not isinstance(value, dict):
        raise AIError("The AI's answer wasn't in the expected format. Please try again.")
    return value


# ---------- providers ----------

class Provider:
    name = ""
    needs_key = True

    def __init__(self, key: str = "", model: str = "", base_url: str = ""):
        meta = PROVIDERS[self.name]
        if self.needs_key and not key:
            raise AIError(f"Add your {meta['label'].split(' (')[0]} key in Settings first.")
        self.key, self.base_url = key, base_url
        self.model = model or meta["default_model"]
        self.label = meta["label"].split(" (")[0]

    def call(self, method: str, url: str, headers: dict, body: dict | None = None, timeout: float = TIMEOUT) -> dict:
        try:
            return _http(method, url, headers, body, timeout)
        except HTTPFailure as f:
            raise AIError(self.explain(f.code, f.detail)) from None
        except urllib.error.URLError as e:
            raise AIError(self.unreachable(e)) from None
        except (TimeoutError, socket.timeout):  # socket.timeout is separate on Python 3.9
            raise AIError(f"{self.label} didn't answer within {int(timeout)} seconds. "
                          f"Try again, or pick another model in Settings.") from None
        except ValueError:
            raise AIError(f"{self.label} sent back something unreadable. Please try again.") from None

    def unreachable(self, e) -> str:
        return f"Couldn't reach {self.label}. Check your internet connection. ({getattr(e, 'reason', e)})"

    def explain(self, code: int, detail: dict) -> str:
        short = _message(detail)
        if code in (401, 403):
            return f"{self.label} didn't accept your key. Check it in Settings (copy it again, or create a new one)."
        if code == 404:
            return f"{self.label} doesn't know that model. In Settings, click “Check” and pick a model from the list."
        if code == 429:
            return (f"You've reached {self.label}'s usage limit for this model. Try another model in Settings, "
                    f"or try again later." + (f" ({short})" if short else ""))
        if code >= 500:
            return f"{self.label} is having problems right now. Please try again in a minute."
        return f"{self.label} rejected the request ({code}). {short}".strip()

    def status(self) -> dict:
        models = self.list_models()
        return {"ok": True, "models": models, "message": f"✓ Key works. {len(models)} models available."}

    def ask_json(self, system: str, user: str, schema: dict, max_tokens: int = 8000) -> dict:
        raise NotImplementedError

    def list_models(self) -> list:
        raise NotImplementedError


def _stable_first(names) -> list:
    unstable = lambda n: any(w in n for w in ("preview", "exp", "beta"))
    return sorted(sorted(set(names), reverse=True), key=unstable)


class GeminiProvider(Provider):
    name = "gemini"
    API = "https://generativelanguage.googleapis.com/v1beta"

    def ask_json(self, system, user, schema, max_tokens=8000):
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {"responseMimeType": "application/json", "maxOutputTokens": max_tokens},
        }
        data = self.call("POST", f"{self.API}/models/{urllib.parse.quote(self.model)}:generateContent",
                         {"x-goog-api-key": self.key}, body)
        candidates = data.get("candidates") or []
        if not candidates:
            reason = (data.get("promptFeedback") or {}).get("blockReason", "")
            raise AIError(f"Gemini didn't answer{f' ({reason})' if reason else ''}. Try again or edit the text.")
        cand = candidates[0]
        if cand.get("finishReason") == "MAX_TOKENS":
            raise AIError("The AI's answer was cut off because it was too long. Please try again.")
        if cand.get("finishReason") in ("SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "RECITATION"):
            raise AIError("Gemini declined to answer this request. Try editing the job description.")
        parts = (cand.get("content") or {}).get("parts") or []
        return extract_json("".join(p.get("text", "") for p in parts if not p.get("thought")))

    def list_models(self):
        data = self.call("GET", f"{self.API}/models?pageSize=1000", {"x-goog-api-key": self.key})
        names = [m["name"].split("/", 1)[-1] for m in data.get("models", [])
                 if "generateContent" in m.get("supportedGenerationMethods", [])]
        return _stable_first(n for n in names if n.startswith("gemini") and not any(
            w in n for w in ("image", "tts", "audio", "live", "embedding", "robotics", "computer-use", "transcribe")))


class ClaudeProvider(Provider):
    name = "claude"

    def _headers(self):
        return {"x-api-key": self.key, "anthropic-version": ANTHROPIC_VERSION}

    def ask_json(self, system, user, schema, max_tokens=8000):
        body = {"model": self.model, "max_tokens": max_tokens, "system": system,
                "messages": [{"role": "user", "content": user}],
                "output_config": {"format": {"type": "json_schema", "schema": schema}}}
        data = self.call("POST", "https://api.anthropic.com/v1/messages", self._headers(), body)
        if data.get("stop_reason") == "refusal":
            raise AIError("Claude declined to answer this request. Try editing the job description.")
        if data.get("stop_reason") == "max_tokens":
            raise AIError("The AI's answer was cut off because it was too long. Please try again.")
        return extract_json(next((b.get("text", "") for b in data.get("content", []) if b.get("type") == "text"), ""))

    def list_models(self):
        data = self.call("GET", "https://api.anthropic.com/v1/models?limit=100", self._headers())
        return _stable_first(m["id"] for m in data.get("data", []))


class OpenAIProvider(Provider):
    name = "openai"

    def ask_json(self, system, user, schema, max_tokens=8000):
        body = {"model": self.model,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                "max_completion_tokens": max_tokens,
                "response_format": {"type": "json_schema",
                                    "json_schema": {"name": "answer", "strict": True, "schema": schema}}}
        data = self.call("POST", "https://api.openai.com/v1/chat/completions",
                         {"Authorization": f"Bearer {self.key}"}, body)
        choice = (data.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        if message.get("refusal"):
            raise AIError("ChatGPT declined to answer this request. Try editing the job description.")
        if choice.get("finish_reason") == "length":
            raise AIError("The AI's answer was cut off because it was too long. Please try again.")
        return extract_json(message.get("content") or "")

    def list_models(self):
        data = self.call("GET", "https://api.openai.com/v1/models", {"Authorization": f"Bearer {self.key}"})
        return _stable_first(m["id"] for m in data.get("data", []) if m.get("id", "").startswith("gpt-") and not any(
            w in m["id"] for w in ("audio", "realtime", "image", "tts", "transcribe", "search", "instruct")))


def local_url(url: str) -> str:
    """Only allow AI servers on this computer, so your data never leaves it by accident."""
    url = (url or OLLAMA_URL).strip().rstrip("/")
    if "://" not in url:
        url = "http://" + url
    host = urllib.parse.urlparse(url).hostname or ""
    if host not in ("localhost", "127.0.0.1", "::1"):
        raise AIError("The local AI address must be on this computer (localhost).")
    return url


def ollama_installed() -> bool:
    if shutil.which("ollama"):
        return True
    candidates = [Path("/Applications/Ollama.app"), Path.home() / "Applications/Ollama.app",
                  Path("/usr/local/bin/ollama"), Path("/usr/bin/ollama")]
    if sys.platform.startswith("win"):
        candidates.append(Path(os.environ.get("LOCALAPPDATA", "")) / "Programs/Ollama/ollama.exe")
    return any(p.exists() for p in candidates)


class OllamaProvider(Provider):
    """Local AI through Ollama's HTTP API (default http://localhost:11434). Free, private, offline."""
    name = "ollama"
    needs_key = False
    NOT_CHAT = ("embed", "bge-", "all-minilm", "nomic-bert", "rerank")

    def __init__(self, key: str = "", model: str = "", base_url: str = ""):
        super().__init__(key, model, local_url(base_url or OLLAMA_URL))

    def unreachable(self, e) -> str:
        if not ollama_installed():
            return "Ollama isn't installed. Install it from ollama.com/download, or choose another AI in Settings."
        return "Ollama isn't running. Open the Ollama app (or run “ollama serve” in Terminal), then try again."

    def explain(self, code, detail):
        msg = str(detail.get("error", "")) if isinstance(detail, dict) else ""
        if code == 404 or "not found" in msg:
            return (f"The model “{self.model}” isn't installed. In Terminal run:  ollama pull {self.model}  "
                    f"(or pick an installed model in Settings).")
        if "does not support" in msg:
            return f"The model “{self.model}” can't write text (it may be an embedding model). Pick another model in Settings."
        if code >= 500 and ("memory" in msg or "resources" in msg):
            return f"Not enough memory to run “{self.model}”. Close other apps or choose a smaller model."
        return f"Ollama couldn't run the request ({code}). {msg[:200]}".strip()

    def ask_json(self, system, user, schema, max_tokens=8000):
        if not self.model:
            raise AIError("Choose a local model in Settings first (click “Check” to see your installed models).")
        body = {
            "model": self.model, "stream": False, "format": schema, "think": False,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "options": {"temperature": 0.3, "num_ctx": 10240, "num_predict": max_tokens},
            "keep_alive": "10m",
        }
        try:
            data = _http("POST", f"{self.base_url}/api/chat", {}, body, LOCAL_TIMEOUT, retry=False)
        except HTTPFailure as f:
            if f.code == 400 and "think" in str(f.detail.get("error", "")):
                body.pop("think")  # older models/versions don't know the "think" switch
                return self._chat(body)
            raise AIError(self.explain(f.code, f.detail)) from None
        except urllib.error.URLError as e:
            raise AIError(self.unreachable(e)) from None
        except (TimeoutError, socket.timeout):
            raise AIError(f"The local model didn't finish within {LOCAL_TIMEOUT} seconds. "
                          f"Try a smaller model, or close other apps.") from None
        return self._parse(data)

    def _chat(self, body):
        data = self.call("POST", f"{self.base_url}/api/chat", {}, body, LOCAL_TIMEOUT)
        return self._parse(data)

    def _parse(self, data):
        if data.get("done_reason") == "length":
            raise AIError("The local model's answer was cut off. Try again, or choose a bigger model.")
        return extract_json((data.get("message") or {}).get("content", ""))

    def models_detail(self) -> list:
        data = self.call("GET", f"{self.base_url}/api/tags", {}, None, 5)
        out = []
        for m in data.get("models", []):
            name = m.get("name") or m.get("model") or ""
            details = m.get("details") or {}
            fam = " ".join([details.get("family", "")] + (details.get("families") or []))
            usable = not any(w in name.lower() or w in fam.lower() for w in self.NOT_CHAT)
            out.append({"name": name, "size_gb": round((m.get("size") or 0) / 1e9, 1),
                        "parameters": details.get("parameter_size", ""), "usable": usable})
        return out

    def list_models(self):
        return [m["name"] for m in self.models_detail() if m["usable"]]

    def status(self) -> dict:
        installed = ollama_installed()
        try:
            version = self.call("GET", f"{self.base_url}/api/version", {}, None, 3).get("version", "")
        except AIError:
            return {"ok": False, "installed": installed, "running": False, "models": [], "detail": [],
                    "message": ("Ollama is installed but not running. Open the Ollama app, then click Check again."
                                if installed else "Ollama isn't installed on this computer.")}
        detail = self.models_detail()
        usable = [m["name"] for m in detail if m["usable"]]
        msg = (f"✓ Ollama {version} is running. {len(usable)} model(s) installed." if usable else
               f"Ollama {version} is running, but no models are installed yet.")
        return {"ok": bool(usable), "installed": True, "running": True, "version": version,
                "models": usable, "detail": detail, "message": msg}


CLASSES = {c.name: c for c in (OllamaProvider, GeminiProvider, ClaudeProvider, OpenAIProvider)}


def AIClient(provider: str, key: str = "", model: str = "", base_url: str = "") -> Provider:
    """Create the provider the user picked."""
    if provider not in CLASSES:
        raise AIError(f"Unknown AI provider: {provider}")
    return CLASSES[provider](key, model, base_url)


def list_models(provider: str, key: str = "", base_url: str = "") -> list:
    return AIClient(provider, key, "", base_url).list_models()


def check(provider: str, key: str = "", base_url: str = "") -> dict:
    """The Settings page's “Check” button: is this provider reachable, and which models can it use?"""
    if provider in CLASSES and PROVIDERS[provider]["needs_key"] and not key:
        raise AIError("Paste your key first.")
    return AIClient(provider, key, "", base_url).status()


def from_settings(settings: dict) -> Provider:
    provider = settings.get("provider", "gemini")
    return AIClient(provider, settings["keys"].get(provider, ""), settings["models"].get(provider, ""),
                    settings.get("ollama_url", ""))
