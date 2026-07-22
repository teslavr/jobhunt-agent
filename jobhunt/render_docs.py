"""Render a resume model / cover text to DOCX and PDF.

DOCX via python-docx (native unicode). PDF via fpdf2 with a system Unicode TTF so
Unicode (accents, diacritics), em-dashes and bullets render correctly.
"""
import os

from docx import Document
from docx.shared import Pt, RGBColor
from fpdf import FPDF

# (regular, bold) TTF candidates — first that exists wins; bold falls back to regular.
_FONT_CANDIDATES = [
    ("/System/Library/Fonts/Supplemental/Arial.ttf", "/System/Library/Fonts/Supplemental/Arial Bold.ttf"),
    ("/Library/Fonts/Arial.ttf", "/Library/Fonts/Arial Bold.ttf"),
    ("/System/Library/Fonts/Supplemental/Arial Unicode.ttf", None),
]


def _fonts():
    for reg, bold in _FONT_CANDIDATES:
        if os.path.exists(reg):
            return reg, (bold if bold and os.path.exists(bold) else reg)
    return None, None


# --------------------------------------------------------------------- DOCX
def resume_docx(model, path):
    doc = Document()
    normal = doc.styles["Normal"].font
    normal.name = "Calibri"
    normal.size = Pt(10.5)

    h = doc.add_paragraph()
    r = h.add_run(model["name"])
    r.bold = True
    r.font.size = Pt(20)
    doc.add_paragraph(model["contact"]).runs[0].font.size = Pt(9)
    hl = doc.add_paragraph().add_run(model["headline"])
    hl.bold = True
    hl.font.size = Pt(11)
    if model.get("tailored_note"):
        n = doc.add_paragraph().add_run(model["tailored_note"])
        n.italic = True
        n.font.size = Pt(9)
        n.font.color.rgb = RGBColor(0x66, 0x66, 0x66)

    def heading(t):
        p = doc.add_paragraph()
        rr = p.add_run(t.upper())
        rr.bold = True
        rr.font.size = Pt(11)
        rr.font.color.rgb = RGBColor(0x1a, 0x1a, 0x1a)

    heading("Summary")
    doc.add_paragraph(model["summary"])

    heading("Experience")
    for exp in model["experience"]:
        p = doc.add_paragraph()
        rr = p.add_run(f"{exp['title']} — {exp['company']}")
        rr.bold = True
        d = p.add_run(f"   ({exp['dates']})")
        d.italic = True
        d.font.size = Pt(9)
        for b in exp["bullets"]:
            doc.add_paragraph(b, style="List Bullet")

    heading("Skills")
    doc.add_paragraph(" · ".join(model["skills"]))
    heading("Education")
    for e in model["education"]:
        doc.add_paragraph(e, style="List Bullet")
    heading("Languages")
    doc.add_paragraph(model["languages"])

    doc.save(path)
    return path


def cover_docx(text, path):
    doc = Document()
    doc.styles["Normal"].font.name = "Calibri"
    doc.styles["Normal"].font.size = Pt(11)
    for para in text.split("\n\n"):
        for i, line in enumerate(para.split("\n")):
            if line.startswith("- "):
                doc.add_paragraph(line[2:], style="List Bullet")
            else:
                doc.add_paragraph(line)
    doc.save(path)
    return path


# ---------------------------------------------------------------------- PDF
class _PDF(FPDF):
    fam = "helvetica"


def _new_pdf():
    reg, bold = _fonts()
    p = _PDF(format="A4")
    p.set_auto_page_break(True, margin=16)
    p.set_margins(18, 16, 18)
    p.add_page()
    if reg:
        p.add_font("u", "", reg)
        p.add_font("u", "B", bold)
        p.add_font("u", "I", reg)
        p.fam = "u"
    return p


def resume_pdf(model, path):
    p = _new_pdf()
    W = p.w - p.l_margin - p.r_margin

    def mc(txt, h=5):  # multi_cell that always returns to the left margin
        p.multi_cell(W, h, txt, new_x="LMARGIN", new_y="NEXT")

    p.set_font(p.fam, "B", 20)
    p.cell(0, 9, model["name"], new_x="LMARGIN", new_y="NEXT")
    p.set_font(p.fam, "", 9)
    p.cell(0, 5, model["contact"], new_x="LMARGIN", new_y="NEXT")
    p.ln(1)
    p.set_font(p.fam, "B", 11)
    mc(model["headline"])
    if model.get("tailored_note"):
        p.set_font(p.fam, "I", 8.5)
        p.set_text_color(110, 110, 110)
        mc(model["tailored_note"], 4.5)
        p.set_text_color(0, 0, 0)

    def heading(t):
        p.ln(2)
        p.set_font(p.fam, "B", 11)
        p.cell(0, 6, t.upper(), new_x="LMARGIN", new_y="NEXT")
        p.set_draw_color(200, 200, 200)
        p.line(p.l_margin, p.get_y(), p.w - p.r_margin, p.get_y())
        p.ln(1)

    heading("Summary")
    p.set_font(p.fam, "", 10)
    mc(model["summary"])

    heading("Experience")
    for exp in model["experience"]:
        p.set_font(p.fam, "B", 10.5)
        mc(f"{exp['title']} — {exp['company']}  ({exp['dates']})")
        p.set_font(p.fam, "", 10)
        for b in exp["bullets"]:
            mc(f"•  {b}")
        p.ln(1)

    heading("Skills")
    p.set_font(p.fam, "", 9.5)
    mc(" · ".join(model["skills"]))
    heading("Education")
    p.set_font(p.fam, "", 10)
    for e in model["education"]:
        mc(f"•  {e}")
    heading("Languages")
    mc(model["languages"])

    p.output(path)
    return path


def cover_pdf(text, path):
    p = _new_pdf()
    W = p.w - p.l_margin - p.r_margin
    p.set_font(p.fam, "", 11)
    for para in text.split("\n\n"):
        for line in para.split("\n"):
            body = f"•  {line[2:]}" if line.startswith("- ") else line
            p.multi_cell(W, 6, body, new_x="LMARGIN", new_y="NEXT")
        p.ln(3)
    p.output(path)
    return path
