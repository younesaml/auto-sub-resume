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

TAILOR = _obj(company=S, role=S, resume=RESUME, changes=LIST_S)
REVISE = _obj(resume=RESUME, changes=LIST_S)
REVIEW = _obj(
    match_score={"type": "integer"},
    missing=_arr(_obj(item=S, importance={"type": "string", "enum": ["required", "nice to have"]})),
    unsupported=LIST_S,
    strengths=LIST_S,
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
