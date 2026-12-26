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
- extra_facts: anything else relevant that doesn't fit the other fields (volunteering, awards, licenses, availability), one short item each, e.g. "Driver's license: yes".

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


# ---------- reading the standard format WITHOUT AI ----------
# The profile prompt always produces "NAME: ...", "EXPERIENCE:" etc., so we can read it ourselves:
# free, instant, works offline, and can't invent anything.

_TOP_KEYS = {
    "NAME": "name", "EMAIL": "email", "PHONE": "phone", "LOCATION": "location", "LINKS": "links",
    "HEADLINE": "headline", "SHORT SUMMARY": "summary", "SUMMARY": "summary", "SKILLS": "skills",
    "EXPERIENCE": "experience", "EDUCATION": "education", "CERTIFICATES": "certificates",
    "CERTIFICATIONS": "certificates", "PROJECTS": "projects", "LANGUAGES": "languages",
}
_TOP_RE = re.compile(r"^([A-Z][A-Z /]*?[A-Z])\s*(\([^)]*\))?\s*:\s*(.*)$")
_SUB_RE = re.compile(r"^(?:[-•*]\s*)?([A-Za-z][A-Za-z /]*?)\s*(\([^)]*\))?\s*:\s*(.*)$")
_BULLET_RE = re.compile(r"^\s*[-•*▪◦]\s+(.*)$")
_LABEL_RE = re.compile(r"^([A-Za-z][A-Za-z'’ /&-]{1,40}?)\s*(\([^)]*\))?\s*:\s*(.*)$")  # "Driver's license: yes"
_SUB_FIELDS = {
    "experience": {"title": "title", "organization": "organization", "company": "organization",
                   "location": "location", "dates": "dates", "what i did": "bullets", "achievements": "bullets"},
    "education": {"degree": "degree", "degree / program": "degree", "program": "degree",
                  "institution": "institution", "school": "institution", "location": "location",
                  "dates": "dates", "details": "details"},
}
_FIRST_FIELD = {"experience": "title", "education": "degree"}


def _split_dates(text: str):
    parts = [p.strip() for p in re.split(r"\s+(?:–|—|-|to)\s+", text, maxsplit=1)]
    return (parts[0], parts[1]) if len(parts) == 2 else ("", parts[0])


def _dash_parts(text: str) -> list:
    return [p.strip() for p in re.split(r"\s+[–—-]\s+", text)]


def parse_standard_format(text: str):
    """Read text written in the profile prompt's format. Returns a profile, or None if it isn't that format."""
    lines = [ln.rstrip() for ln in (text or "").splitlines()]
    raw = {"links": [], "skills": [], "languages": [], "certificates": [], "projects": []}
    scalars, entries, extra = {}, {"experience": [], "education": []}, []
    section, field, found = None, None, 0

    for line in lines:
        s = line.strip()
        if not s:
            continue
        top = _TOP_RE.match(s)
        if top and top.group(1) in _TOP_KEYS:
            section, field = _TOP_KEYS[top.group(1)], None
            found += 1
            value = top.group(3).strip()
            if section in ("experience", "education"):
                continue
            if section in raw:
                if value:
                    raw[section].append(value)
            else:
                scalars[section] = value
            continue
        # Anything we don't have a field for (VOLUNTEERING:, AWARDS:, Driver's license: ...) is kept
        # as "extra information" instead of being lost or landing in the wrong section.
        label = top if (top and top.group(1) not in _TOP_KEYS) else None
        if not label and section not in ("experience", "education") and not _BULLET_RE.match(line):
            label = _LABEL_RE.match(s)
        if label:
            name = label.group(1).strip()
            name = name.capitalize() if name.isupper() else name
            value = label.group(3).strip()
            extra.append(f"{name}: {value}" if value else f"{name}:")
            section, field = "extra", None
            continue
        if section == "extra":
            bullet = _BULLET_RE.match(line)
            item = (bullet.group(1) if bullet else s).strip()
            extra[-1] = f"{extra[-1]} {item}" if extra[-1].endswith(":") else f"{extra[-1]}; {item}"
            continue
        if section in ("experience", "education"):
            sub = _SUB_RE.match(s)
            key = sub.group(1).strip().lower() if sub else ""
            fmap = _SUB_FIELDS[section]
            name = fmap.get(key) or next((v for k, v in fmap.items() if key.startswith(k)), None)
            if sub and name:
                if name == _FIRST_FIELD[section] or not entries[section]:
                    entries[section].append({})
                entry = entries[section][-1]
                value = sub.group(3).strip()
                if name in ("bullets", "details"):
                    entry.setdefault(name, [])
                    if value:
                        entry[name].append(value)
                else:
                    entry[name] = value
                field = name
                continue
            bullet = _BULLET_RE.match(line)
            if entries[section] and (bullet or field in ("bullets", "details")):
                target = field if field in ("bullets", "details") else ("bullets" if section == "experience" else "details")
                entries[section][-1].setdefault(target, []).append((bullet.group(1) if bullet else s).strip())
            continue
        if section in raw:
            bullet = _BULLET_RE.match(line)
            raw[section].append(bullet.group(1) if bullet else s)
        elif section in scalars:
            scalars[section] = (scalars[section] + " " + s).strip()

    if found < 3 or not (scalars.get("name") or entries["experience"]):
        return None  # doesn't look like our format; let the AI read it

    def items(values, join_lowercase=True):
        """Split 'a, b, c' lists. Commas inside (brackets) don't split, and a piece starting
        lowercase ('pulling', 'and installation') stays with the item before it."""
        out = []
        for v in values:
            pieces, buf, depth = [], "", 0
            for ch in v:
                depth += ch == "("
                depth -= ch == ")" and depth > 0
                if ch in ",;" and depth == 0:
                    pieces.append(buf)
                    buf = ""
                else:
                    buf += ch
            pieces.append(buf)
            for p in (x.strip() for x in pieces):
                if not p:
                    continue
                if join_lowercase and out and p[0].islower():
                    out[-1] = f"{out[-1]}, {p}"
                else:
                    out.append(p)
        return out

    experience = []
    for e in entries["experience"]:
        start, end = _split_dates(e.get("dates", ""))
        experience.append({"title": e.get("title", ""), "organization": e.get("organization", ""),
                           "location": e.get("location", ""), "start": start, "end": end,
                           "bullets": e.get("bullets", [])})
    education = []
    for e in entries["education"]:
        start, end = _split_dates(e.get("dates", ""))
        education.append({"degree": e.get("degree", ""), "institution": e.get("institution", ""),
                          "location": e.get("location", ""), "start": start, "end": end,
                          "details": e.get("details", [])})
    certificates = []
    for v in raw["certificates"]:
        for item in re.split(r";", v):
            p = _dash_parts(item) + ["", ""]
            certificates.append({"name": p[0], "issuer": p[1], "date": p[2]})
    projects = []
    for v in raw["projects"]:
        p = _dash_parts(v) + ["", "", ""]
        projects.append({"name": p[0], "description": p[1], "link": p[2],
                         "bullets": [p[3]] if _s(p[3]) else []})

    return normalize_profile({
        **scalars, "links": items(raw["links"], join_lowercase=False), "skills": items(raw["skills"]),
        "languages": items(raw["languages"]), "experience": experience, "education": education,
        "certificates": certificates, "projects": projects,
        "extra_facts": [e for e in extra if not e.endswith(":") and _s(e.split(":", 1)[1])],
    })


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
