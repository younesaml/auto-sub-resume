"""The Word template: turns the AI's content into a .docx with a fixed, clean look.

The look recreates the template you provided: large name, headline, one contact line,
dark-blue section titles with a thin rule, bold organization with dates on the right,
italic title with location on the right, then bullets. Single column, no tables:
easy for recruiters' scanning software (ATS) to read.

To change the design, edit the STYLE values below. Nothing else needs to change.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

from docx import Document
from docx.enum.section import WD_ORIENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor

STYLE = {
    "font": "Cambria",
    "body_size": 10.5,
    "name_size": 22,
    "heading_size": 13,
    "ink": "333333",
    "name_color": "243447",
    "heading_color": "1F4E6B",
    "link_color": "2A7FA0",
    "muted": "4A4A4A",
    "margin_lr": 0.75,  # inches
    "margin_tb": 0.6,
}
PAGE_W, PAGE_H = 8.5, 11  # US Letter
TEXT_W = PAGE_W - 2 * STYLE["margin_lr"]

HEADINGS = {
    "summary": "Professional Summary", "experience": "Work Experience", "education": "Education",
    "skills": "Skills", "certificates": "Certifications", "projects": "Projects", "languages": "Languages",
}


def _rgb(hex_color: str) -> RGBColor:
    return RGBColor.from_string(hex_color)


def _new_document() -> Document:
    doc = Document()
    sec = doc.sections[0]
    sec.orientation = WD_ORIENT.PORTRAIT
    sec.page_width, sec.page_height = Inches(PAGE_W), Inches(PAGE_H)
    sec.left_margin = sec.right_margin = Inches(STYLE["margin_lr"])
    sec.top_margin = sec.bottom_margin = Inches(STYLE["margin_tb"])
    normal = doc.styles["Normal"]
    normal.font.name = STYLE["font"]
    normal.font.size = Pt(STYLE["body_size"])
    normal.font.color.rgb = _rgb(STYLE["ink"])
    rpr = normal.element.get_or_add_rPr()
    fonts = rpr.find(qn("w:rFonts"))
    if fonts is None:
        fonts = OxmlElement("w:rFonts")
        rpr.append(fonts)
    for attr in ("w:ascii", "w:hAnsi", "w:eastAsia", "w:cs"):
        fonts.set(qn(attr), STYLE["font"])
    pf = normal.paragraph_format
    pf.space_before = pf.space_after = Pt(0)
    pf.line_spacing = 1.0
    return doc


def _para(doc, space_before=0, space_after=0, align=None):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(space_before)
    p.paragraph_format.space_after = Pt(space_after)
    if align is not None:
        p.alignment = align
    return p


def _run(p, text, size=None, bold=False, italic=False, color=None):
    r = p.add_run(text)
    r.bold, r.italic = bold, italic
    if size:
        r.font.size = Pt(size)
    if color:
        r.font.color.rgb = _rgb(color)
    return r


def _link(p, url, text, color):
    """A clickable link (Word needs a little raw XML for this)."""
    if not url.lower().startswith(("http://", "https://", "mailto:")):
        url = "https://" + url
    r_id = p.part.relate_to(url, RT.HYPERLINK, is_external=True)
    link = OxmlElement("w:hyperlink")
    link.set(qn("r:id"), r_id)
    run = OxmlElement("w:r")
    rpr = OxmlElement("w:rPr")
    c = OxmlElement("w:color")
    c.set(qn("w:val"), color)
    rpr.append(c)
    run.append(rpr)
    t = OxmlElement("w:t")
    t.text = text
    t.set(qn("xml:space"), "preserve")
    run.append(t)
    link.append(run)
    p._p.append(link)


def _bottom_rule(p, color):
    ppr = p._p.get_or_add_pPr()
    borders = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    for k, v in (("w:val", "single"), ("w:sz", "6"), ("w:space", "1"), ("w:color", color)):
        bottom.set(qn(k), v)
    borders.append(bottom)
    # Word is picky about element order inside <w:pPr>; put the border where it belongs.
    ppr.insert_element_before(borders, "w:shd", "w:tabs", "w:suppressAutoHyphens", "w:kinsoku", "w:wordWrap",
                              "w:overflowPunct", "w:topLinePunct", "w:autoSpaceDE", "w:autoSpaceDN", "w:bidi",
                              "w:adjustRightInd", "w:snapToGrid", "w:spacing", "w:ind", "w:contextualSpacing",
                              "w:mirrorIndents", "w:suppressOverlap", "w:jc", "w:textDirection",
                              "w:textAlignment", "w:textboxTightWrap", "w:outlineLvl", "w:divId", "w:cnfStyle",
                              "w:rPr", "w:sectPr", "w:pPrChange")


def _header(doc, profile: dict, headline: str):
    p = _para(doc)
    _run(p, profile.get("name") or "Your Name", size=STYLE["name_size"], bold=True, color=STYLE["name_color"])
    if headline:
        p = _para(doc, space_before=1)
        _run(p, headline, color=STYLE["muted"])
    items = []
    if profile.get("email"):
        items.append(("link", f"mailto:{profile['email']}", profile["email"]))
    if profile.get("phone"):
        items.append(("text", None, profile["phone"]))
    if profile.get("location"):
        items.append(("text", None, profile["location"]))
    for link in profile.get("links", []):
        items.append(("link", link, link))
    if items:
        p = _para(doc, space_before=5)
        for i, (kind, url, text) in enumerate(items):
            if i:
                _run(p, " | ", size=10, color=STYLE["muted"])
            if kind == "link":
                _link(p, url, text, STYLE["link_color"])
            else:
                _run(p, text, size=10, color=STYLE["muted"])


def _heading(doc, title: str):
    p = _para(doc, space_before=10, space_after=4)
    _bottom_rule(p, STYLE["heading_color"])
    _run(p, title, size=STYLE["heading_size"], bold=True, color=STYLE["heading_color"])


def _two_sided(doc, left, right, bold=False, italic=False, space_before=0):
    """Left text, and right-aligned text on the same line (dates, locations)."""
    p = _para(doc, space_before=space_before)
    p.paragraph_format.tab_stops.add_tab_stop(Inches(TEXT_W), WD_TAB_ALIGNMENT.RIGHT)
    _run(p, left, bold=bold, italic=italic)
    if right:
        _run(p, "\t" + right)
    return p


def _bullets(doc, items):
    """Real Word bullets: they look right in every program, and Enter continues the list."""
    for i, text in enumerate(items):
        p = doc.add_paragraph(style="List Bullet")
        pf = p.paragraph_format
        pf.space_before = Pt(3 if i == 0 else 0)
        pf.space_after = Pt(1)
        pf.left_indent = Inches(0.25)
        pf.first_line_indent = Inches(-0.17)
        _run(p, text)


def _dates(e) -> str:
    start, end = e.get("start", ""), e.get("end", "")
    return f"{start} – {end}" if start and end else (start or end)


def _section(doc, name: str, resume: dict):
    if name == "summary":
        if not resume["summary"]:
            return
        _heading(doc, HEADINGS[name])
        p = _para(doc, align=WD_ALIGN_PARAGRAPH.JUSTIFY)
        _run(p, resume["summary"])
    elif name == "experience" and resume["experience"]:
        _heading(doc, HEADINGS[name])
        for i, e in enumerate(resume["experience"]):
            _two_sided(doc, e["organization"] or e["title"], _dates(e), bold=True, space_before=0 if i == 0 else 6)
            if e["organization"] and e["title"] or e["location"]:
                _two_sided(doc, e["title"] if e["organization"] else "", e["location"], italic=True)
            _bullets(doc, e["bullets"])
    elif name == "education" and resume["education"]:
        _heading(doc, HEADINGS[name])
        for i, e in enumerate(resume["education"]):
            _two_sided(doc, e["institution"] or e["degree"], _dates(e), bold=True, space_before=0 if i == 0 else 6)
            if e["institution"] and e["degree"] or e["location"]:
                _two_sided(doc, e["degree"] if e["institution"] else "", e["location"], italic=True)
            _bullets(doc, e["details"])
    elif name == "skills" and resume["skills"]:
        _heading(doc, HEADINGS[name])
        p = _para(doc, align=WD_ALIGN_PARAGRAPH.JUSTIFY)
        _run(p, "  •  ".join(resume["skills"]))
    elif name == "certificates" and resume["certificates"]:
        _heading(doc, HEADINGS[name])
        for c in resume["certificates"]:
            detail = ", ".join(x for x in (c["issuer"], c["date"]) if x)
            p = _para(doc, space_after=1)
            _run(p, c["name"])
            if detail:
                _run(p, f" — {detail}", color=STYLE["muted"])
    elif name == "projects" and resume["projects"]:
        _heading(doc, HEADINGS[name])
        for i, pr in enumerate(resume["projects"]):
            p = _two_sided(doc, pr["name"], "", bold=True, space_before=0 if i == 0 else 6)
            if pr["link"]:
                _run(p, "  ")
                _link(p, pr["link"], pr["link"], STYLE["link_color"])
            if pr["description"]:
                p = _para(doc)
                _run(p, pr["description"], italic=True)
            _bullets(doc, pr["bullets"])
    elif name == "languages" and resume["languages"]:
        _heading(doc, HEADINGS[name])
        p = _para(doc)
        _run(p, "  •  ".join(resume["languages"]))


def write_resume(profile: dict, resume: dict, path: Path) -> Path:
    doc = _new_document()
    _header(doc, profile, resume.get("headline") or profile.get("headline", ""))
    for name in resume["section_order"]:
        _section(doc, name, resume)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))
    return path


def write_cover_letter(profile: dict, letter: dict, company: str, role: str, path: Path,
                       today: date | None = None) -> Path:
    doc = _new_document()
    _header(doc, profile, "")
    p = _para(doc, space_before=6, space_after=14)
    _bottom_rule(p, STYLE["heading_color"])
    today = today or date.today()
    p = _para(doc, space_after=12)
    _run(p, f"{today:%B} {today.day}, {today.year}")
    if company or role:
        p = _para(doc, space_after=12)
        _run(p, "Hiring Team" + (f", {company}" if company else ""))
        if role:
            p.add_run().add_break()
            _run(p, f"Re: {role}", italic=True)
    p = _para(doc, space_after=10)
    _run(p, letter["greeting"])
    for text in letter["paragraphs"]:
        p = _para(doc, space_after=10, align=WD_ALIGN_PARAGRAPH.JUSTIFY)
        p.paragraph_format.line_spacing = 1.15
        _run(p, text)
    p = _para(doc, space_before=6)
    _run(p, "Sincerely,")
    p = _para(doc, space_before=18)
    _run(p, profile.get("name") or "", bold=True)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))
    return path
