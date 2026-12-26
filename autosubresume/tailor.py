"""The resume writer: write -> check like a recruiter -> improve once -> (cover letter).

Typical cost: 2 AI calls when the first draft is already good, 4 when it gets
improved, +1 for a cover letter.
"""

from __future__ import annotations

import json

from . import schemas
from .profiles import CERTIFICATE_FIELDS, EDUCATION_FIELDS, EXPERIENCE_FIELDS, PROJECT_FIELDS, _entries, _list, _s

TARGET_SCORE = 80
MAX_JOB_CHARS = 20000

HONESTY = """RULES: EXAGGERATE, NEVER INVENT (most important):
- Sell the candidate. Present their real experience as strongly and confidently as possible, aimed at THIS job, so they look like a natural fit.
- You MAY: use confident, active wording ("assisted with installs" -> "performed installations alongside senior technicians"); emphasise responsibility, ownership and impact; name the technical skills their real work naturally involved; frame experience from another field as transferable to this one (e.g. IT -> technician); use the job's own vocabulary; reorder, merge, shorten or drop content.
- You must NEVER invent: employers, job titles, dates, degrees, certificates, licenses, tools or skills they never mention, or numbers/metrics that aren't in the profile. Facts come ONLY from the PROFILE (including extra_facts and any NEW FACTS).
- If the job asks for something the profile doesn't show at all, leave it out. The candidate will be told separately."""

LENGTH = {
    1: "LENGTH: must fit on ONE page: roughly 350–475 words in total. At most 4 roles, at most 3 bullets per role, keep bullets to one line where possible.",
    2: "LENGTH: may use up to TWO pages: roughly 600–850 words in total. At most 5 bullets per role.",
}

RESUME_GUIDE = """WHAT EACH FIELD MEANS:
- headline: one line under the name, matched to this role and true to the profile.
- summary: 2–3 sentences aimed at this job.
- section_order: which sections to show, most useful first, chosen from: summary, experience, education, skills, certificates, projects, languages. Leave out sections that are empty or don't help for this job. Summary usually comes first.
- skills: the profile's skills most relevant to this job, most relevant first.
- experience / education / certificates / projects: pick and order the most relevant entries. Keep titles, organizations, institutions, locations and dates EXACTLY as in the profile. Rewrite bullets to highlight what matters for this job.
- languages: copy from the profile when useful."""

TAILOR_SYSTEM = f"""You are an expert resume writer and recruiter. You tailor a candidate's resume to one specific job.

{HONESTY}

{RESUME_GUIDE}
- company and role: taken from the job posting (empty company if it isn't named).
- changes: 2–5 short notes telling the candidate what you emphasised and why.

{{length}}

Answer with JSON only, in exactly this shape:
{schemas.shape(schemas.TAILOR)}"""

REVIEW_SYSTEM = f"""You are a strict recruiter and an applicant tracking system (ATS). Compare the RESUME to the JOB, and check it against the candidate PROFILE.

- match_score: 0–100, how well this resume fits this job (requirements, keywords, relevance). Be honest: 85+ means a strong fit.
- missing: requirements, skills, tools, certifications or qualifications the JOB asks for that the RESUME does not show. Use short names the candidate will recognise (e.g. "OSHA 10 certification", "Fiber optic splicing", "2+ years of experience"). importance is "required" if the job says required/must/minimum, otherwise "nice to have". At most 10, most important first.
- unsupported: only INVENTED facts in the RESUME: employers, titles, dates, degrees, certificates, licenses, tools/skills, or numbers that appear nowhere in the PROFILE. Confident or stronger wording of real experience is fine and must NOT be listed. Quote each briefly. Empty list if nothing is invented.
- strengths: 2–4 short reasons this resume fits the job.

Answer with JSON only, in exactly this shape:
{schemas.shape(schemas.REVIEW)}"""

REVISE_SYSTEM = f"""You are an expert resume writer. Improve the RESUME for the JOB using the REVIEW.

{HONESTY}

HOW TO IMPROVE:
- Remove or fix every statement listed under "unsupported".
- Add items from "missing" ONLY if the PROFILE (or NEW FACTS) actually supports them. Work NEW FACTS in where they fit best (skills, a relevant bullet, or the summary).
- Work the job's keywords in naturally wherever they are true.

{RESUME_GUIDE}
- changes: 1–4 short notes on what you changed in this revision.

{{length}}

Answer with JSON only, in exactly this shape:
{schemas.shape(schemas.REVISE)}"""

COVER_SYSTEM = f"""You write cover letters. Write one for this JOB, from this candidate.

{HONESTY}
- The candidate's NOTES are their own words about why they want this job. Use them; they are true.

STYLE:
- 3–4 short paragraphs, 220–330 words in total. Natural, confident and specific; no clichés such as "I am writing to express my interest".
- Paragraph 1: the role and company, and why the candidate wants it (use the NOTES if given).
- Middle: 2–3 concrete, relevant experiences or skills from the profile, tied to what the job needs.
- Last: availability and a short thank-you.
- greeting: "Dear Hiring Manager," unless the job names a person to address.
- Do NOT include a sign-off or the candidate's name; the app adds those.

Answer with JSON only, in exactly this shape:
{schemas.shape(schemas.COVER)}"""


# ---------- cleaning up AI answers ----------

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


def normalize_review(d) -> dict:
    d = d if isinstance(d, dict) else {}
    try:
        score = max(0, min(100, int(d.get("match_score", 0))))
    except (TypeError, ValueError):
        score = 0
    missing = []
    for m in d.get("missing") or []:
        if isinstance(m, str):
            m = {"item": m}
        if isinstance(m, dict) and _s(m.get("item")):
            imp = m.get("importance")
            missing.append({"item": _s(m["item"]), "importance": imp if imp in ("required", "nice to have")
                            else "nice to have"})
    return {"match_score": score, "missing": missing[:10], "unsupported": _list(d.get("unsupported")),
            "strengths": _list(d.get("strengths"))}


def normalize_cover(d) -> dict:
    d = d if isinstance(d, dict) else {}
    paragraphs = [p for p in (_s(x) for x in (d.get("paragraphs") or [])) if p]
    return {"greeting": _s(d.get("greeting")) or "Dear Hiring Manager,", "paragraphs": paragraphs}


# ---------- the steps ----------

def _j(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _job(job_text: str) -> str:
    job_text = (job_text or "").strip()
    if not job_text:
        raise ValueError("Paste the job description first.")
    return job_text[:MAX_JOB_CHARS]


def _facts_block(new_facts) -> str:
    return ("\n\nNEW FACTS (from the candidate, true):\n- " + "\n- ".join(new_facts)) if new_facts else ""


def review(ai, profile: dict, job_text: str, resume: dict, new_facts=None) -> dict:
    user = (f"JOB:\n{_job(job_text)}\n\nPROFILE:\n{_j(profile)}{_facts_block(new_facts)}"
            f"\n\nRESUME:\n{_j(resume)}")
    return normalize_review(ai.ask_json(REVIEW_SYSTEM, user, schemas.REVIEW, max_tokens=8000))


def revise(ai, profile, job_text, resume, review_result, pages=1, new_facts=None):
    user = (f"JOB:\n{_job(job_text)}\n\nPROFILE:\n{_j(profile)}{_facts_block(new_facts)}"
            f"\n\nRESUME:\n{_j(resume)}\n\nREVIEW:\n{_j(review_result)}")
    out = ai.ask_json(REVISE_SYSTEM.replace("{length}", LENGTH[pages]), user, schemas.REVISE)
    return normalize_resume(out.get("resume")), _list(out.get("changes"))


def cover_letter(ai, profile: dict, job_text: str, notes: str = "") -> dict:
    user = f"JOB:\n{_job(job_text)}\n\nPROFILE:\n{_j(profile)}\n\nNOTES:\n{notes.strip() or '(none given)'}"
    letter = normalize_cover(ai.ask_json(COVER_SYSTEM, user, schemas.COVER, max_tokens=8000))
    if not letter["paragraphs"]:
        raise ValueError("The AI returned an empty cover letter. Please try again.")
    return letter


def generate(ai, profile: dict, job_text: str, cover: bool = False, cover_notes: str = "",
             pages: int = 1, log=print) -> dict:
    """The full run for one job. Returns everything the screen and the Word files need."""
    pages = 2 if pages == 2 else 1
    job = _job(job_text)

    log("Reading the job and writing your resume")
    out = ai.ask_json(TAILOR_SYSTEM.replace("{length}", LENGTH[pages]),
                      f"JOB:\n{job}\n\nPROFILE:\n{_j(profile)}", schemas.TAILOR)
    resume = normalize_resume(out.get("resume"))
    changes = _list(out.get("changes"))
    company, role = _s(out.get("company")), _s(out.get("role"))

    log("Checking it like a recruiter would")
    rev = review(ai, profile, job, resume)
    history = [rev["match_score"]]

    if rev["match_score"] < TARGET_SCORE or rev["unsupported"]:
        log(f"Scored {rev['match_score']}/100, improving it")
        resume, more = revise(ai, profile, job, resume, rev, pages)
        changes += more
        log("Checking the improved version")
        rev = review(ai, profile, job, resume)
        history.append(rev["match_score"])

    letter = None
    if cover:
        log("Writing your cover letter")
        letter = cover_letter(ai, profile, job, cover_notes)

    return {"company": company, "role": role, "resume": resume, "review": rev, "changes": changes,
            "cover": letter, "history": history, "pages": pages}


def update_with_facts(ai, profile: dict, job_text: str, resume: dict, last_review: dict, facts: list,
                      pages: int = 1, log=print):
    """'I have this': the user tells us true things the job wants; we work them in and re-check."""
    facts = _list(facts)
    if not facts:
        raise ValueError("Type at least one thing you have, then click Update.")
    log("Adding what you told me to your resume")
    resume, changes = revise(ai, profile, job_text, resume, last_review, pages, new_facts=facts)
    log("Checking the updated version")
    rev = review(ai, profile, job_text, resume, new_facts=facts)
    return resume, rev, changes
