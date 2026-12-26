"""The resume pipeline: Python analyses and checks, the AI only writes.

1. Python reads the job and ranks your experience (engine.py).
2. The AI rewrites the headline, summary and bullets for this job. Each bullet list points
   back to one of your real jobs by id, so titles, companies and dates can't change.
3. Python checks every sentence. Anything with tools, terms or numbers that aren't in your
   profile goes back to the AI once; if it's still unsupported, Python puts your original
   wording back and tells you.
4. Python builds the final resume (skills, education, certificates straight from your profile),
   calculates the score and lists what's missing.

AI calls per resume: 1 (+1 only if something was flagged, +1 for a cover letter).
Works the same with any provider: Ollama (local), Gemini, Claude or OpenAI.
"""

from __future__ import annotations

import json
import re

from . import engine, schemas
from .profiles import CERTIFICATE_FIELDS, EDUCATION_FIELDS, EXPERIENCE_FIELDS, PROJECT_FIELDS, _entries, _list, _s

MAX_JOB_CHARS = 12000

RULES = """RULES: EXAGGERATE, NEVER INVENT (most important):
- Sell the candidate. Present their real experience as strongly and confidently as possible, aimed at THIS job, so they look like a natural fit.
- You MAY: use confident, active wording ("assisted with installs" -> "performed installations alongside senior technicians"); emphasise responsibility, ownership and impact; frame experience from another field as transferable to this one (e.g. IT -> technician); use the job's vocabulary ONLY for things the candidate really did.
- You must NEVER add: tools, equipment, certificates, licenses, technologies or skills the candidate doesn't mention, or any numbers that aren't in their information. Never change employers, titles or dates."""

LENGTH = {
    1: {"roles": 4, "bullets": 3, "text": "ONE page: at most 3 bullets per job, one line each where possible."},
    2: {"roles": 6, "bullets": 5, "text": "up to TWO pages: at most 5 bullets per job."},
}

WRITE_SYSTEM = f"""You are an expert resume writer. Rewrite a candidate's resume content for one specific job.

{RULES}

WHAT TO WRITE:
- company and role: from the job posting (empty string if not named).
- headline: one short line under the name, aimed at this role, true to the candidate.
- summary: 2–3 sentences aimed at this job.
- experience: for EACH job listed under CANDIDATE JOBS, return its "id" exactly as given and new "bullets" that rewrite that job's own facts for this role. Use only facts from that job and the candidate's information.
- changes: 2–4 short notes telling the candidate what you emphasised and why.
LENGTH: {{length}}

Answer with JSON only, in exactly this shape:
{schemas.shape(schemas.WRITE)}"""

FIX_SYSTEM = WRITE_SYSTEM + """

IMPORTANT: Your previous answer contained things that are NOT in the candidate's information (listed under PROBLEMS).
Rewrite and remove every one of them. Do not mention them at all."""

COVER_SYSTEM = f"""You write cover letters. Write one for this JOB, from this candidate.

{RULES}
- The candidate's NOTES are their own words about why they want this job. Use them; they are true.

STYLE:
- 3–4 short paragraphs, 220–330 words in total. Natural, confident and specific; no clichés such as "I am writing to express my interest".
- Paragraph 1: the role and company, and why the candidate wants it (use the NOTES if given).
- Middle: 2–3 concrete, relevant experiences or skills from the candidate's information, tied to what the job needs.
- Last: availability and a short thank-you.
- greeting: "Dear Hiring Manager," unless the job names a person to address.
- Do NOT include a sign-off or the candidate's name; the app adds those.

Answer with JSON only, in exactly this shape:
{schemas.shape(schemas.COVER)}"""


# ---------- small helpers ----------

def _j(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _job(job_text: str) -> str:
    job_text = (job_text or "").strip()
    if not job_text:
        raise ValueError("Paste the job description first.")
    return job_text[:MAX_JOB_CHARS]


def normalize_resume(d) -> dict:
    d = d if isinstance(d, dict) else {}
    order = [s for s in (d.get("section_order") or []) if s in schemas.SECTIONS]
    order = list(dict.fromkeys(order)) or list(schemas.SECTIONS)
    return {
        "headline": _s(d.get("headline")), "summary": _s(d.get("summary")), "section_order": order,
        "skills": _list(d.get("skills")),
        "experience": _entries(d.get("experience"), EXPERIENCE_FIELDS),
        "education": _entries(d.get("education"), EDUCATION_FIELDS),
        "certificates": _entries(d.get("certificates"), CERTIFICATE_FIELDS),
        "projects": _entries(d.get("projects"), PROJECT_FIELDS),
        "languages": _list(d.get("languages")),
    }


def normalize_cover(d) -> dict:
    d = d if isinstance(d, dict) else {}
    paragraphs = [p for p in (_s(x) for x in (d.get("paragraphs") or [])) if p]
    return {"greeting": _s(d.get("greeting")) or "Dear Hiring Manager,", "paragraphs": paragraphs}


def resume_text(resume: dict) -> str:
    parts = [resume.get("headline", ""), resume.get("summary", "")] + resume.get("skills", [])
    for e in resume.get("experience", []):
        parts += [e["title"], e["organization"]] + e["bullets"]
    for e in resume.get("education", []):
        parts += [e["degree"], e["institution"]] + e["details"]
    parts += [c["name"] for c in resume.get("certificates", [])]
    for p in resume.get("projects", []):
        parts += [p["name"], p["description"]] + p["bullets"]
    return "\n".join(x for x in parts if x)


# ---------- the AI writing step + Python checks ----------

def _candidate_block(profile: dict, ranked: list, limits: dict) -> str:
    jobs = [{"id": e["id"], "title": e["title"], "organization": e["organization"],
             "dates": " – ".join(x for x in (e["start"], e["end"]) if x), "facts": e["bullets"]}
            for e in ranked[: limits["roles"]]]
    info = {k: profile.get(k) for k in ("headline", "summary", "skills", "certificates", "extra_facts")
            if profile.get(k)}
    info["education"] = [f"{e['degree']}, {e['institution']}" for e in profile.get("education", [])]
    ids = ", ".join(j["id"] for j in jobs)
    return (f"CANDIDATE INFORMATION:\n{_j(info)}\n\nCANDIDATE JOBS (most relevant first):\n{_j(jobs)}\n\n"
            f"Return one experience entry for EVERY job id: {ids}.")


def _job_block(job: dict, job_text: str) -> str:
    summary = {"role": job["role"], "company": job["company"], "requirements": job["required"][:12],
               "nice_to_have": job["preferred"][:8], "duties": job["duties"][:8]}
    return f"JOB (key points):\n{_j(summary)}\n\nFULL JOB POSTING:\n{_job(job_text)}"


def _check_draft(draft: dict, profile: dict, job: dict, ranked_ids: set) -> list:
    """Every sentence the AI wrote, checked by Python. Returns [(where, text, problems)]."""
    found = []
    for where in ("headline", "summary"):
        probs = engine.validate_text(draft.get(where, ""), profile, job)
        if probs:
            found.append((where, draft.get(where, ""), probs))
    for e in draft.get("experience", []):
        if e["id"] not in ranked_ids:
            continue
        for b in e["bullets"]:
            probs = engine.validate_text(b, profile, job)
            if probs:
                found.append((e["id"], b, probs))
    return found


def _clean_draft(raw) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    exp = []
    for e in raw.get("experience") or []:
        if isinstance(e, dict) and _s(e.get("id")):
            exp.append({"id": _s(e["id"]).lower(), "bullets": _list(e.get("bullets"))})
    return {"company": _s(raw.get("company")), "role": _s(raw.get("role")), "headline": _s(raw.get("headline")),
            "summary": _s(raw.get("summary")), "experience": exp, "changes": _list(raw.get("changes"))}


def write_resume(ai, profile: dict, job_text: str, pages: int = 1, log=print):
    """AI writes, Python validates (one retry), Python assembles. Returns (resume, info)."""
    pages = 2 if pages == 2 else 1
    limits = LENGTH[pages]
    job = engine.analyze_job(job_text)
    ranked = engine.rank_experience(profile, job)
    ranked_ids = {e["id"] for e in ranked[: limits["roles"]]}

    system = WRITE_SYSTEM.replace("{length}", limits["text"])
    user = f"{_job_block(job, job_text)}\n\n{_candidate_block(profile, ranked, limits)}"
    log("Writing your resume")
    draft = _clean_draft(ai.ask_json(system, user, schemas.WRITE))

    problems = _check_draft(draft, profile, job, ranked_ids)
    if problems:
        log("Checking every line against your profile, fixing a few")
        listing = "\n".join(f"- {where}: \"{text}\" ({'; '.join(p)})" for where, text, p in problems)
        fixed = _clean_draft(ai.ask_json(FIX_SYSTEM.replace("{length}", limits["text"]),
                                         f"{user}\n\nPROBLEMS:\n{listing}", schemas.WRITE))
        # Keep the good parts of the first draft; take the fixed version only where it gave one.
        flagged_parts = {where for where, _, _ in problems}
        for where in ("headline", "summary"):
            if where in flagged_parts and fixed[where]:
                draft[where] = fixed[where]
        fixed_exp = {e["id"]: e["bullets"] for e in fixed["experience"] if e["bullets"]}
        draft["experience"] = [{"id": e["id"], "bullets": fixed_exp.pop(e["id"])}
                               if e["id"] in flagged_parts and e["id"] in fixed_exp else e
                               for e in draft["experience"]]
        draft["experience"] += [{"id": i, "bullets": b} for i, b in fixed_exp.items()
                                if i not in {e["id"] for e in draft["experience"]}]
        draft["changes"] = fixed["changes"] or draft["changes"]
    else:
        log("Checking every line against your profile")
    # "What the AI changed" notes are checked too (no claiming things that aren't there).
    draft["changes"] = [c for c in draft["changes"] if not engine.validate_text(c, profile, job)]

    # Anything still unsupported: put the user's own wording back and report it.
    flagged = []
    if engine.validate_text(draft["headline"], profile, job):
        flagged.append(f"Headline: kept your own instead of “{draft['headline']}”")
        draft["headline"] = profile.get("headline", "")
    if engine.validate_text(draft["summary"], profile, job):
        flagged.append("Summary: kept your own; the AI's version mentioned things not in your profile")
        draft["summary"] = profile.get("summary", "")
    rewritten = {e["id"]: e["bullets"] for e in draft["experience"]}

    experience = []
    for e in ranked[: limits["roles"]]:
        bullets = []
        for b in rewritten.get(e["id"], []):
            probs = engine.validate_text(b, profile, job)
            if probs:
                flagged.append(f"Removed: “{b}” ({'; '.join(probs)})")
            else:
                bullets.append(b)
        if not bullets:  # nothing usable from the AI: your original bullets
            bullets = list(e["bullets"])
        experience.append({k: e[k] for k in EXPERIENCE_FIELDS if k != "bullets"} | {"bullets": bullets[: limits["bullets"]]})

    resume = assemble(profile, job, draft["headline"], draft["summary"], experience, pages)
    info = {"job": job, "company": job["company"] or draft["company"], "role": job["role"] or draft["role"],
            "changes": draft["changes"], "flagged": flagged}
    return resume, info


def assemble(profile: dict, job: dict, headline: str, summary: str, experience: list, pages: int) -> dict:
    """Build the final resume. Skills, education, certificates, projects and languages come straight
    from the profile (ordered by relevance); Python decides which sections to show and in what order."""
    skills = engine.rank_list(profile.get("skills", []), job)
    # Extra information the job asks for (e.g. "Driver's license: Yes") goes on the resume too.
    qual = set(job.get("qual_terms", []))
    for fact in reversed(profile.get("extra_facts", [])):
        if set(engine.key_terms(fact.split(":", 1)[0])) & qual:
            m = re.match(r"^(.+?):\s*(yes|y|true|valid)\.?$", fact.strip(), re.I)
            label = m.group(1).strip() if m else fact.strip()
            if label.lower() not in {s.lower() for s in skills}:
                skills.insert(0, label)
    certs = engine.rank_list(profile.get("certificates", []), job, lambda c: f"{c['name']} {c['issuer']}")
    projects = engine.rank_list(profile.get("projects", []), job,
                                lambda p: " ".join([p["name"], p["description"]] + p["bullets"]))
    jt = set(job["terms"])
    relevant_projects = [p for p in projects
                         if set(engine.key_terms(" ".join([p["name"], p["description"]] + p["bullets"]))) & jt]
    if not experience:
        relevant_projects = projects  # no jobs yet: projects carry the resume
    order = ["summary"]
    order += ["experience", "skills"] if experience else ["skills", "projects"]
    order += ["education"]
    if certs:
        order.append("certificates")
    if experience and relevant_projects:
        order.insert(order.index("education"), "projects")
    order.append("languages")
    return normalize_resume({
        "headline": headline or profile.get("headline", ""), "summary": summary or profile.get("summary", ""),
        "section_order": order, "skills": skills[: 12 if pages == 1 else 20], "experience": experience,
        "education": profile.get("education", []), "certificates": certs,
        "projects": relevant_projects[: 2 if pages == 1 else 4], "languages": profile.get("languages", []),
    })


def review(profile: dict, job: dict, resume: dict, flagged: list) -> dict:
    """Score, missing items and strengths, all calculated by Python."""
    text = resume_text(resume)
    yrs = engine.years_of_experience(profile)
    short = bool(job.get("years_required") and yrs is not None and yrs < job["years_required"])
    return {"match_score": engine.score(job, text, years_short=short),
            "missing": engine.missing_items(job, profile, text),
            "unsupported": flagged, "strengths": engine.strengths(job, text)}


def cover_letter(ai, profile: dict, job_text: str, notes: str = "") -> tuple:
    job = engine.analyze_job(job_text)
    info = {k: v for k, v in profile.items() if v and k not in ("email", "phone", "links")}
    user = f"{_job_block(job, job_text)}\n\nCANDIDATE INFORMATION:\n{_j(info)}\n\nNOTES:\n{notes.strip() or '(none given)'}"
    letter = normalize_cover(ai.ask_json(COVER_SYSTEM, user, schemas.COVER, max_tokens=8000))
    if not letter["paragraphs"]:
        raise ValueError("The AI returned an empty cover letter. Please try again.")
    flags = []
    if notes.strip():  # the user's own notes count as facts for the letter
        profile = dict(profile, extra_facts=profile.get("extra_facts", []) + [notes.strip()])
    for p in letter["paragraphs"]:
        probs = engine.validate_text(p, profile, job)
        if probs:
            flags.append(f"Cover letter: check “{p[:90]}…” ({'; '.join(probs)})")
    return letter, flags


def generate(ai, profile: dict, job_text: str, cover: bool = False, cover_notes: str = "",
             pages: int = 1, log=print) -> dict:
    """The full run for one job. Returns everything the screen and the Word files need."""
    _job(job_text)
    log("Reading the job and matching it to your profile")
    resume, info = write_resume(ai, profile, job_text, pages, log)
    flagged = list(info["flagged"])
    letter = None
    if cover:
        log("Writing your cover letter")
        letter, cflags = cover_letter(ai, profile, job_text, cover_notes)
        flagged += cflags
    log("Scoring the match")
    rev = review(profile, info["job"], resume, flagged)
    return {"company": info["company"], "role": info["role"], "resume": resume, "review": rev,
            "changes": info["changes"], "cover": letter, "history": [rev["match_score"]],
            "pages": 2 if pages == 2 else 1}


def update_with_facts(ai, profile: dict, job_text: str, resume: dict, last_review: dict, facts: list,
                      pages: int = 1, log=print):
    """'I have this': new true facts join the profile, then the resume is rewritten and re-checked."""
    facts = _list(facts)
    if not facts:
        raise ValueError("Type at least one thing you have, then click Update.")
    profile = dict(profile, extra_facts=_list(profile.get("extra_facts", []) + facts))
    log("Adding what you told me to your resume")
    new_resume, info = write_resume(ai, profile, job_text, pages, log)
    log("Scoring the match")
    rev = review(profile, info["job"], new_resume, info["flagged"])
    return new_resume, rev, info["changes"]
