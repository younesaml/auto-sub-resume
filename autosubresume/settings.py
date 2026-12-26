"""Your settings (AI provider, keys, save folder), stored only on this computer.

Everything lives in the `data/` folder next to the app. It's listed in .gitignore,
so it's never uploaded anywhere.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

DEFAULTS = {
    "provider": "ollama",
    "keys": {"ollama": "", "gemini": "", "claude": "", "openai": ""},
    "models": {"ollama": "", "gemini": "", "claude": "", "openai": ""},  # empty = provider default
    "ollama_url": "http://localhost:11434",
    "output_dir": "",
    "github_token": "",
    "github_repo": "auto-sub-resume-history",
}


def data_dir() -> Path:
    """Where profiles and settings are kept. Tests point this somewhere temporary."""
    return Path(os.environ.get("AUTOSUBRESUME_DATA", str(ROOT / "data")))


def _settings_path() -> Path:
    return data_dir() / "settings.json"


def load_settings() -> dict:
    s = json.loads(json.dumps(DEFAULTS))  # deep copy
    path = _settings_path()
    if path.exists():
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            saved = {}
        for k, v in saved.items():
            if isinstance(s.get(k), dict) and isinstance(v, dict):
                s[k].update(v)
            elif k in s:
                s[k] = v
    return s


def save_settings(updates: dict) -> dict:
    s = load_settings()
    for k, v in updates.items():
        if k not in DEFAULTS:
            continue
        if isinstance(DEFAULTS[k], dict) and isinstance(v, dict):
            s[k].update({kk: str(vv).strip() for kk, vv in v.items() if kk in DEFAULTS[k]})
        elif not isinstance(DEFAULTS[k], dict):
            s[k] = str(v).strip()
    path = _settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(s, indent=2), encoding="utf-8")
    try:
        os.chmod(path, 0o600)  # keys: readable only by you
    except OSError:
        pass
    return s


def hint(secret: str) -> str:
    """Show only the last 4 characters of a key, never the whole thing."""
    return f"••••{secret[-4:]}" if secret else ""
