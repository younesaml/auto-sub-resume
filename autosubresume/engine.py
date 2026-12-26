"""The Python intelligence engine: everything that can be worked out WITHOUT an AI.

- analyze_job:      role, company, required vs nice-to-have items, years asked for
- match_items:      which job requirements your profile / resume actually shows
- rank_experience:  your most relevant jobs first, each with a stable id (exp1, exp2…)
- score:            the 0–100 match score
- missing_items:    what the job asks for that you don't show, and WHY it's missing
- validate_text:    flags invented tools, terms or numbers in anything the AI writes

The AI only writes sentences. Facts (titles, companies, dates, skills, certificates)
are copied from your profile by this file, so the AI can't change them.
"""

from __future__ import annotations

import re
from datetime import date

# ---------- words ----------

STOPWORDS = set("""
a an and or the of to in on for with by at from as is are be been being this that these those it its
you your we our they their he she his her i me my us them who whom which what when where why how
will would can could should may might must shall do does did done have has had having not no nor
than then so such very more most other some any all each every both few many much own same also
into onto about above below over under again further once here there just only too out up down off
etc via per new including include includes plus well within across among
""".split())

# Words that appear in almost every job post and say nothing about the skill itself.
FILLER = set("""
experience experienced ability able knowledge strong excellent good great proven skill skills skilled
work working worker job role position candidate candidates team teams environment environments
required requirement requirements preferred qualification qualifications responsibilities responsible
duty duties years year minimum least plus bonus nice ideal ideally demonstrated understanding familiar
familiarity proficient proficiency solid basic advanced high level levels detail details oriented
successful successfully opportunity company client clients customer customers support supporting
help helping provide providing perform performing ensure ensuring maintain maintaining use using
must need needs needed want looking seeking join apply day days time full part hour hours week weeks
valid reliable relevant related various other others similar equivalent etc including within
motivated dedicated hardworking hard punctual organized organised communication communicate communicator
friendly professional fast paced pace dependable flexible flexibility independent independently positive
attitude self starter eager learn learner willing willingness quickly efficient efficiently effective
effectively quality focused driven passionate commitment committed dynamic proactive
""".split())

_NUM_RE = re.compile(r"(?<![a-z])\d+(?:[.,]\d+)?%?")


def _stem(w: str) -> str:
    """Rough stemming so install/installs/installing/installation/installer all become 'install'."""
    if w.isdigit() or any(ch.isdigit() for ch in w):
        return w
    for suf in ("ations", "ation", "ating", "ated", "ates", "ate", "ings", "ing", "ies", "ers", "ed", "es",
                "er", "s"):
        if len(w) > len(suf) + 3 and w.endswith(suf):
            w = w[: -len(suf)] + ("y" if suf == "ies" else "")
            break
    if len(w) > 4 and w.endswith("e"):
        w = w[:-1]
    return w


def words(text: str) -> list:
    """Lower-case content words, lightly stemmed. 'Low-voltage installations' -> ['low', 'voltage', 'install']."""
    text = (text or "").lower().replace("’", "'")
    text = re.sub(r"'s\b", "", text)
    out = []
    for w in re.findall(r"[a-z0-9+#]+(?:\.[a-z0-9]+)?", text):
        if w in STOPWORDS or (len(w) < 2 and not w.isdigit()):
            continue
        out.append(_stem(w))
    return out


def key_terms(text: str) -> list:
    """Content words that actually describe a skill (filler like 'experience' removed)."""
    return [w for w in words(text) if w not in FILLER and not w.isdigit()]


def acronyms(text: str) -> set:
    """OSHA, BICSI, Cat6, PLT, SQL… (written in capitals or mixing letters and digits)."""
    found = set(re.findall(r"\b[A-Z][A-Z0-9+#]{1,9}\b", text or ""))
    found |= {m.lower() for m in re.findall(r"\b[A-Za-z]+\d+[A-Za-z0-9]*\b", text or "")}
    return {a.lower() for a in found}


def numbers(text: str) -> set:
    return {n.replace(",", "") for n in _NUM_RE.findall((text or "").lower())}


# ---------- profile text ----------

def profile_text(profile: dict) -> str:
    """Everything in the profile as one block of text (what the AI is allowed to draw facts from)."""
    parts = [profile.get(k, "") for k in ("name", "headline", "location", "summary")]
    parts += profile.get("skills", []) + profile.get("languages", []) + profile.get("extra_facts", [])
    for e in profile.get("experience", []):
        parts += [e.get("title", ""), e.get("organization", ""), e.get("location", ""),
                  e.get("start", ""), e.get("end", "")] + e.get("bullets", [])
    for e in profile.get("education", []):
        parts += [e.get("degree", ""), e.get("institution", ""), e.get("start", ""), e.get("end", "")] + e.get("details", [])
    for c in profile.get("certificates", []):
        parts += [c.get("name", ""), c.get("issuer", ""), c.get("date", "")]
    for p in profile.get("projects", []):
        parts += [p.get("name", ""), p.get("description", "")] + p.get("bullets", [])
    return "\n".join(x for x in parts if x)


# ---------- the job ----------

_HEADINGS = [
    ("preferred", r"preferred|nice to have|bonus|pluses|a plus|desired|ideal(ly)?|good to have"),
    ("required", r"requirements?|qualifications?|what you('ll)? (need|bring)|must[- ]haves?|required|"
                 r"skills|who you are|you have|minimum|basic qualifications|essential"),
    ("duties", r"responsibilities|what you('ll)? do|duties|the role|key tasks|day[- ]to[- ]day|job description"),
    ("other", r"benefits|perks|about (us|the company)|compensation|pay|salary|why join|equal opportunity|eeo"),
]
_BULLET = re.compile(r"^\s*(?:[-•*▪◦●]|\d+[.)])\s+")
_YEARS = re.compile(r"(\d+)\s*\+?\s*(?:-|–|to)?\s*\d*\s*\+?\s*years?", re.I)
_PREFERRED_CUE = re.compile(r"\b(preferred|a plus|nice to have|bonus|desired|is a plus|ideally)\b", re.I)
_REQUIRED_CUE = re.compile(r"\b(experience|ability|knowledge|certif|licen[cs]e|must|required|years?|"
                           r"familiar|proficien|understanding|degree|diploma|able to|skill)\w*", re.I)


def _heading_kind(line: str):
    s = line.strip().rstrip(":").strip()
    if not s or len(s) > 60 or _BULLET.match(line):
        return None
    if not (line.strip().endswith(":") or s.isupper() or len(s.split()) <= 5):
        return None
    for kind, pattern in _HEADINGS:
        if re.search(rf"^(?:{pattern})\b", s, re.I) or re.fullmatch(rf".*\b(?:{pattern})", s, re.I):
            return kind
    return None


def _clean_item(line: str) -> str:
    line = _BULLET.sub("", line).strip().rstrip(";.")
    return re.sub(r"\s+", " ", line)


def analyze_job(text: str) -> dict:
    """Read a job post the way a recruiter would skim it. No AI."""
    lines = [ln for ln in (text or "").splitlines()]
    nonblank = [ln.strip() for ln in lines if ln.strip()]

    role, company = "", ""
    for ln in nonblank[:25]:
        m = re.match(r"^(?:job\s*title|title|position|role)\s*[:\-–]\s*(.+)$", ln, re.I)
        if m and not role:
            role = m.group(1).strip()
        m = re.match(r"^(?:company|employer|organization|organisation)\s*(?:name)?\s*[:\-–]\s*(.+)$", ln, re.I)
        if m and not company:
            company = m.group(1).strip()
    if not role and nonblank and len(nonblank[0]) <= 80 and not nonblank[0].endswith("."):
        role = nonblank[0]
    if not company:
        m = re.search(r"\b(?:at|join)\s+([A-Z][\w&.\- ]{1,40}?)(?:[,.!]| is | we | as |\n)", text or "")
        if m:
            company = m.group(1).strip()

    required, preferred, duties = [], [], []
    section = None
    for ln in lines:
        if not ln.strip():
            continue
        kind = _heading_kind(ln)
        if kind:
            section = kind
            continue
        item = _clean_item(ln)
        if len(item) < 4 or len(item) > 220 or not key_terms(item):
            continue
        is_bullet = bool(_BULLET.match(ln))
        if section == "other":
            continue
        if section in ("required", "preferred"):
            (preferred if section == "preferred" or _PREFERRED_CUE.search(item) else required).append(item)
        elif section == "duties":
            duties.append(item)
        elif is_bullet or _REQUIRED_CUE.search(item):
            # No clear headings: treat requirement-sounding lines as requirements.
            if _PREFERRED_CUE.search(item):
                preferred.append(item)
            elif _REQUIRED_CUE.search(item) and len(item) < 160:
                required.append(item)
            elif is_bullet:
                duties.append(item)

    years = [int(m.group(1)) for m in _YEARS.finditer(" ".join(required)) if int(m.group(1)) < 40]
    all_terms = key_terms(" ".join(required + preferred + duties)) or key_terms(text)
    return {
        "role": role[:100], "company": company[:80],
        "required": _dedupe(required)[:20], "preferred": _dedupe(preferred)[:12], "duties": _dedupe(duties)[:15],
        "years_required": max(years) if years else None,
        "terms": list(dict.fromkeys(all_terms)),
        # Words from the qualifications only (tools, certificates, skills). The fact-checker uses
        # these, so ordinary duty verbs like "follow" or "test" never get flagged.
        "qual_terms": list(dict.fromkeys(key_terms(" ".join(required + preferred)))),
    }


def _dedupe(items: list) -> list:
    seen, out = set(), []
    for i in items:
        k = i.lower()
        if k not in seen:
            seen.add(k)
            out.append(i)
    return out


# ---------- matching ----------

def coverage(item: str, haystack_terms: set, haystack_acronyms: set) -> float:
    """How much of a requirement is shown in some text (0..1). Specific terms (acronyms, Cat6) count double."""
    terms = list(dict.fromkeys(key_terms(item)))
    if not terms:
        return 1.0
    acr = acronyms(item)
    total = hit = 0.0
    for t in terms:
        weight = 2.0 if t in acr else 1.0
        total += weight
        if t in haystack_terms or t in haystack_acronyms:
            hit += weight
    return hit / total


def match_items(job: dict, text: str) -> dict:
    """For each job item: matched (shown), partial, or not shown in `text`."""
    terms, acr = set(key_terms(text)), acronyms(text)
    result = {}
    for kind in ("required", "preferred", "duties"):
        result[kind] = [(item, coverage(item, terms, acr)) for item in job[kind]]
    return result


def score(job: dict, text: str, years_short: bool = False) -> int:
    """0–100: required items count most, nice-to-haves less, duties a little."""
    m = match_items(job, text)
    weights = {"required": 3.0, "preferred": 1.5, "duties": 1.0}
    total = got = 0.0
    for kind, pairs in m.items():
        for _, cov in pairs:
            total += weights[kind]
            got += weights[kind] * (1.0 if cov >= 0.6 else 0.6 if cov >= 0.34 else 0.0)
    if total == 0:  # no structure found: plain keyword overlap
        jt = set(job["terms"])
        value = len(jt & set(key_terms(text))) / len(jt) if jt else 0.5
    else:
        value = got / total
    pct = round(100 * value)
    if years_short:
        pct -= 10
    return max(0, min(100, pct))


# ---------- experience ----------

_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}


def _parse_date(text: str, is_end: bool):
    t = (text or "").strip().lower()
    if not t:
        return None
    if t in ("present", "current", "now", "today", "ongoing"):
        d = date.today()
        return d.year * 12 + d.month
    m = re.search(r"([a-z]{3})[a-z]*\.?\s+(\d{4})", t)
    if m and m.group(1) in _MONTHS:
        return int(m.group(2)) * 12 + _MONTHS[m.group(1)]
    m = re.search(r"\b(19|20)\d{2}\b", t)
    if m and not re.search(r"before|prior|until", t):
        return int(m.group(0)) * 12 + (12 if is_end else 1)
    return None


def years_of_experience(profile: dict) -> float | None:
    """Total time covered by jobs with readable dates (overlapping jobs counted once)."""
    spans = []
    for e in profile.get("experience", []):
        a, b = _parse_date(e.get("start", ""), False), _parse_date(e.get("end", ""), True)
        if a and b and b >= a:
            spans.append((a, b))
    if not spans:
        return None
    spans.sort()
    months, cur_a, cur_b = 0, spans[0][0], spans[0][1]
    for a, b in spans[1:]:
        if a <= cur_b:
            cur_b = max(cur_b, b)
        else:
            months += cur_b - cur_a + 1
            cur_a, cur_b = a, b
    months += cur_b - cur_a + 1
    return round(months / 12, 1)


def rank_experience(profile: dict, job: dict) -> list:
    """Profile jobs, most relevant to this job first, each tagged with a stable id (exp1 = first in profile)."""
    jt = set(job["terms"])
    ranked = []
    for i, e in enumerate(profile.get("experience", [])):
        text = " ".join([e.get("title", ""), e.get("organization", "")] + e.get("bullets", []))
        terms = set(key_terms(text))
        relevance = len(terms & jt) / (len(jt) ** 0.5 or 1)
        if (e.get("end", "") or "").strip().lower() in ("present", "current", "now"):
            relevance += 0.3
        relevance += 0.05 * (len(profile["experience"]) - i)  # keep profile order as a tie-breaker
        ranked.append({"id": f"exp{i + 1}", "relevance": round(relevance, 3), **e})
    return sorted(ranked, key=lambda x: -x["relevance"])


def rank_list(items: list, job: dict, text_of=lambda x: x) -> list:
    """Order skills / certificates / projects by relevance to the job (stable for ties)."""
    jt = set(job["terms"])
    scored = [(-(len(set(key_terms(text_of(it))) & jt)), i, it) for i, it in enumerate(items)]
    return [it for _, _, it in sorted(scored)]


# ---------- what's missing ----------

def missing_items(job: dict, profile: dict, resume_text: str, limit: int = 10) -> list:
    """Job items the resume doesn't show, with the reason:
    - "not_in_profile": your profile doesn't mention it. You may still have it: add it if you do.
    - "left_out":       it's in your profile but didn't make it onto this resume.
    - "lacking":        your profile shows you don't meet it (e.g. fewer years than asked).
    """
    p_text = profile_text(profile)
    p_terms, p_acr = set(key_terms(p_text)), acronyms(p_text)
    r_terms, r_acr = set(key_terms(resume_text)), acronyms(resume_text)
    out = []
    yrs = years_of_experience(profile)
    if job.get("years_required") and yrs is not None and yrs < job["years_required"]:
        out.append({"item": f"{job['years_required']}+ years of experience (your profile shows about {yrs:g})",
                    "importance": "required", "kind": "lacking"})
    for kind, importance in (("required", "required"), ("preferred", "nice to have")):
        for item in job[kind]:
            if _YEARS.search(item) and not key_terms(_YEARS.sub("", item)):
                continue  # pure "N years" line: handled above
            if coverage(item, r_terms, r_acr) >= 0.6:
                continue
            in_profile = coverage(item, p_terms, p_acr) >= 0.6
            out.append({"item": item[:140], "importance": importance,
                        "kind": "left_out" if in_profile else "not_in_profile"})
    return out[:limit]


def strengths(job: dict, resume_text: str, limit: int = 4) -> list:
    m = match_items(job, resume_text)
    good = [item for item, cov in m["required"] + m["preferred"] if cov >= 0.6]
    return [f"Shows: {g[:120]}" for g in good[:limit]]


# ---------- claim validation ----------

def validate_text(text: str, profile: dict, job: dict) -> list:
    """Return the reasons a piece of AI-written text isn't backed by the profile (empty = fine).

    Flags: numbers not in the profile, and job-specific terms or acronyms (tools, certificates,
    standards…) that the job mentions but the profile never does. Confident wording is fine.
    """
    p_text = profile_text(profile)
    p_terms, p_acr, p_nums = set(key_terms(p_text)), acronyms(p_text), numbers(p_text)
    job_terms = set(job.get("qual_terms", job.get("terms", [])))
    problems = []
    bad_nums = sorted(n for n in numbers(text) if n not in p_nums and n.rstrip("%") not in p_nums)
    if bad_nums:
        problems.append("numbers not in your profile: " + ", ".join(bad_nums))
    invented = []
    for a in sorted(acronyms(text)):
        if a not in p_acr and a not in p_terms and _stem(a) not in p_terms:
            invented.append(a.upper() if a.isalpha() else a)
    for t in dict.fromkeys(key_terms(text)):
        if re.sub(r"[+#%]", "", t).isdigit():
            continue  # numbers like "2+" are handled by the number check above
        if t in job_terms and t not in p_terms and t not in p_acr and t not in {x.lower() for x in invented}:
            invented.append(t)
    if invented:
        problems.append("not in your profile: " + ", ".join(invented[:6]))
    return problems
