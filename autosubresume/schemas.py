"""The exact shape of every answer we ask the AI for.

Claude and ChatGPT are forced to follow these shapes exactly (structured outputs).
Gemini gets the same shape as an example in its instructions, and the app
cleans up its answer afterwards (see the normalize_* functions).
"""

from __future__ import annotations

import json

SECTIONS = ["summary", "experience", "education", "skills", "certificates", "projects", "languages"]

S = {"type": "string"}
LIST_S = {"type": "array", "items": S}


def _obj(**props) -> dict:
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


def _arr(item: dict) -> dict:
    return {"type": "array", "items": item}


EXPERIENCE = _obj(title=S, organization=S, location=S, start=S, end=S, bullets=LIST_S)
EDUCATION = _obj(degree=S, institution=S, location=S, start=S, end=S, details=LIST_S)
CERTIFICATE = _obj(name=S, issuer=S, date=S)
PROJECT = _obj(name=S, description=S, link=S, bullets=LIST_S)

PROFILE = _obj(
    name=S, headline=S, email=S, phone=S, location=S, links=LIST_S, summary=S, skills=LIST_S,
    experience=_arr(EXPERIENCE), education=_arr(EDUCATION), certificates=_arr(CERTIFICATE),
    projects=_arr(PROJECT), languages=LIST_S, extra_facts=LIST_S,
)

RESUME = _obj(
    headline=S, summary=S,
    section_order=_arr({"type": "string", "enum": SECTIONS}),
    skills=LIST_S, experience=_arr(EXPERIENCE), education=_arr(EDUCATION),
    certificates=_arr(CERTIFICATE), projects=_arr(PROJECT), languages=LIST_S,
)

# What the AI writes for a resume. Everything else (titles, companies, dates, skills, education,
# certificates, section order, score, missing items) is done by Python in engine.py / tailor.py.
# Each rewritten bullet list points back to a real profile job by its id ("exp1", "exp2", …).
WRITE = _obj(
    company=S, role=S, headline=S, summary=S,
    experience=_arr(_obj(id=S, bullets=LIST_S)),
    changes=LIST_S,
)
COVER = _obj(greeting=S, paragraphs=LIST_S)


def example(schema: dict):
    """A small sample answer built from a schema, shown to Gemini so it knows the shape."""
    t = schema.get("type")
    if t == "object":
        return {k: example(v) for k, v in schema["properties"].items()}
    if t == "array":
        return [example(schema["items"])]
    if t == "integer":
        return 0
    if "enum" in schema:
        return "|".join(schema["enum"])
    return "..."


def shape(schema: dict) -> str:
    return json.dumps(example(schema), ensure_ascii=False)
