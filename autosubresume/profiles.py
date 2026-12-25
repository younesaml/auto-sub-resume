"""Profiles: what you paste once, check, and reuse for every resume.

A profile is only ever built from what YOU give it. The AI just sorts your text
into fields; you then check it on screen before anything is saved.
You can keep several profiles (e.g. "IT" and "Electrical").
"""

from __future__ import annotations

import json
import re
from datetime import datetime

from . import schemas
from .settings import data_dir

# The prompt users paste into ChatGPT (or any AI that knows them) to get their profile.
PROFILE_PROMPT = """Using everything you know about me from our conversations, write my professional profile in exactly this format. Only include facts you actually know about me. If you don't know something, write "unknown" instead of guessing. Do not exaggerate or invent anything.

NAME:
EMAIL:
PHONE:
LOCATION (city, state/country):
LINKS (LinkedIn, GitHub, portfolio):
HEADLINE (my current or target job title):
SHORT SUMMARY (2–3 sentences):

SKILLS (comma-separated):

EXPERIENCE (repeat for each job/internship, newest first):
- Title:
  Organization:
  Location:
  Dates (start – end, or "Present"):
  What I did and achieved (bullet points, with numbers if known):

EDUCATION (repeat for each):
- Degree / program:
  Institution:
  Location:
  Dates:
  Details (GPA, honors, relevant courses):

CERTIFICATES (name – issuer – date):

PROJECTS (name – what it is – link – key results):

LANGUAGES:"""

PARSE_SYSTEM = """You turn a person's pasted career information into a structured profile.

RULES:
- Copy facts exactly as given. Never invent, guess, embellish or add anything.
- Anything marked "unknown", "n/a", "none", "not provided" or left blank becomes an empty string or empty list.
- Experience: one entry per job, newest first. Keep titles, organizations, locations and dates exactly as written. One achievement per bullet, worded as given.
- Education: one entry per degree/program/diploma.
- Skills and languages: one item each.
- headline: their current or target job title if stated, otherwise empty.
- summary: their summary if given, otherwise empty.

Answer with JSON only, in exactly this shape:
"""

_EMPTY_WORDS = {"unknown", "n/a", "na", "none", "not provided", "not specified", "-", "—", "null", "..."}


def _s(v) -> str:
    v = "" if v is None else str(v).strip()
    return "" if v.lower() in _EMPTY_WORDS else v


def _list(v) -> list:
    if isinstance(v, str):
        v = [p for p in re.split(r"[\n,;•]", v)]
    if not isinstance(v, list):
        return []
    out, seen = [], set()
    for item in v:
        item = _s(item)
        if item and item.lower() not in seen:
            seen.add(item.lower())
            out.append(item)
    return out


def _entries(v, fields: dict) -> list:
    """Clean a list of entries. `fields` maps field name -> 'str' or 'list'."""
    out = []
    for e in v if isinstance(v, list) else []:
        if not isinstance(e, dict):
            continue
        clean = {k: (_list(e.get(k)) if kind == "list" else _s(e.get(k))) for k, kind in fields.items()}
        if any(clean.values()):
            out.append(clean)
    return out


EXPERIENCE_FIELDS = {"title": "str", "organization": "str", "location": "str", "start": "str", "end": "str",
                     "bullets": "list"}
EDUCATION_FIELDS = {"degree": "str", "institution": "str", "location": "str", "start": "str", "end": "str",
                    "details": "list"}
CERTIFICATE_FIELDS = {"name": "str", "issuer": "str", "date": "str"}
PROJECT_FIELDS = {"name": "str", "description": "str", "link": "str", "bullets": "list"}


def normalize_profile(d) -> dict:
    """Make any profile-like dict safe to use: every field present, right types, blanks removed."""
    d = d if isinstance(d, dict) else {}
    return {
        "name": _s(d.get("name")), "headline": _s(d.get("headline")), "email": _s(d.get("email")),
        "phone": _s(d.get("phone")), "location": _s(d.get("location")), "links": _list(d.get("links")),
        "summary": _s(d.get("summary")), "skills": _list(d.get("skills")),
        "experience": _entries(d.get("experience"), EXPERIENCE_FIELDS),
        "education": _entries(d.get("education"), EDUCATION_FIELDS),
        "certificates": _entries(d.get("certificates"), CERTIFICATE_FIELDS),
        "projects": _entries(d.get("projects"), PROJECT_FIELDS),
        "languages": _list(d.get("languages")),
        "extra_facts": _list(d.get("extra_facts")),  # facts you add later with "I have this"
    }


def parse_profile(ai, text: str) -> dict:
    """Pasted text -> structured profile (not saved yet; the user checks it first)."""
    if not text.strip():
        raise ValueError("Paste your profile text first.")
    system = PARSE_SYSTEM + schemas.shape(schemas.PROFILE)
    return normalize_profile(ai.ask_json(system, f"PASTED TEXT:\n{text.strip()}", schemas.PROFILE))


def merge_profiles(old: dict, new: dict) -> dict:
    """'Merge with existing': keep everything, add what's new, prefer new values for single fields."""
    old, new = normalize_profile(old), normalize_profile(new)
    out = dict(old)
    for k in ("name", "headline", "email", "phone", "location", "summary"):
        out[k] = new[k] or old[k]
    for k in ("links", "skills", "languages", "extra_facts"):
        out[k] = _list(old[k] + new[k])

    def merge_entries(a, b, key_fields, list_field):
        merged = [dict(e) for e in a]
        index = {tuple(e[f].lower() for f in key_fields): e for e in merged}
        for e in b:
            k = tuple(e[f].lower() for f in key_fields)
            if k in index:
                target = index[k]
                for f, v in e.items():
                    if f == list_field:
                        target[f] = _list(target[f] + v)
                    elif v and not target[f]:
                        target[f] = v
            else:
                merged.append(dict(e))
                index[k] = merged[-1]
        return merged

    out["experience"] = merge_entries(old["experience"], new["experience"], ("title", "organization"), "bullets")
    out["education"] = merge_entries(old["education"], new["education"], ("degree", "institution"), "details")
    out["certificates"] = merge_entries(old["certificates"], new["certificates"], ("name",), None)
    out["projects"] = merge_entries(old["projects"], new["projects"], ("name",), "bullets")
    return out


# ---------- storage: one JSON file per profile in data/profiles ----------

_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,60}$")


def _dir():
    d = data_dir() / "profiles"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40]
    return s or "profile"


def _path(profile_id: str):
    if not _ID_RE.match(profile_id or ""):
        raise ValueError("Unknown profile.")
    return _dir() / f"{profile_id}.json"


def list_profiles() -> list:
    out = []
    for p in sorted(_dir().glob("*.json")):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            out.append({"id": p.stem, "name": d.get("name", p.stem), "updated": d.get("updated", "")})
        except (OSError, ValueError):
            continue
    return sorted(out, key=lambda x: x["name"].lower())


def load_profile(profile_id: str) -> dict:
    path = _path(profile_id)
    if not path.exists():
        raise ValueError("That profile doesn't exist anymore.")
    d = json.loads(path.read_text(encoding="utf-8"))
    return {"id": profile_id, "name": d.get("name", profile_id), "profile": normalize_profile(d.get("profile"))}


def save_profile(name: str, profile: dict, profile_id: str = "") -> str:
    name = (name or "").strip() or "My profile"
    if not profile_id:
        base, profile_id, n = _slug(name), _slug(name), 2
        while _path(profile_id).exists():
            profile_id = f"{base}-{n}"
            n += 1
    data = {"name": name, "updated": datetime.now().isoformat(timespec="seconds"),
            "profile": normalize_profile(profile)}
    _path(profile_id).write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return profile_id


def delete_profile(profile_id: str) -> None:
    path = _path(profile_id)
    if path.exists():
        path.unlink()


def add_extra_facts(profile_id: str, facts: list) -> None:
    rec = load_profile(profile_id)
    prof = rec["profile"]
    prof["extra_facts"] = _list(prof["extra_facts"] + facts)
    save_profile(rec["name"], prof, profile_id)
