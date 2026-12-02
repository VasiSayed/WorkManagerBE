"""Timesheet PDF (A4, ReportLab platypus), built in memory.

Layout: centred TIMESHEET heading, project name (single-project reports), reporting period,
a bordered table with light grey header that repeats on every page, wrapped descriptions,
grand total, a project-wise summary for multi-project reports, and "Page X of Y".
"""

import io
import re
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas as rl_canvas
from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

PAGE_W, PAGE_H = A4
MARGIN = 15 * mm
CONTENT_W = PAGE_W - 2 * MARGIN
HEADER_GREY = colors.HexColor("#E5E7EB")
GRID_GREY = colors.HexColor("#9CA3AF")
TOTAL_GREY = colors.HexColor("#F3F4F6")

BASE = ParagraphStyle("base", fontName="Helvetica", fontSize=9, leading=11.5)
CELL = ParagraphStyle("cell", parent=BASE, wordWrap="CJK")  # CJK wrap also breaks very long words/URLs
HEAD = ParagraphStyle("head", parent=BASE, fontName="Helvetica-Bold")
RIGHT = ParagraphStyle("right", parent=BASE, alignment=TA_RIGHT)
RIGHT_BOLD = ParagraphStyle("rightb", parent=RIGHT, fontName="Helvetica-Bold")
TITLE = ParagraphStyle("title", fontName="Helvetica-Bold", fontSize=18, leading=22, alignment=TA_CENTER, spaceAfter=4)
SUB = ParagraphStyle("sub", parent=BASE, fontSize=10.5, leading=14, alignment=TA_CENTER)
SECTION = ParagraphStyle("section", parent=BASE, fontName="Helvetica-Bold", fontSize=10.5, leading=14, spaceBefore=10, spaceAfter=4)


def _p(text, style=CELL):
    """Paragraph with the text escaped (descriptions are shown exactly as written) and line breaks kept."""
    safe = escape(str(text or "")).replace("\n", "<br/>")
    safe = re.sub(r"  ", " &nbsp;", safe)
    return Paragraph(safe, style)


class _NumberedCanvas(rl_canvas.Canvas):
    """Adds "Page X of Y" after the whole document is laid out."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._pages = []

    def showPage(self):
        self._pages.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        total = len(self._pages)
        for state in self._pages:
            self.__dict__.update(state)
            if total > 1:
                self.setFont("Helvetica", 8)
                self.setFillColor(colors.HexColor("#6B7280"))
                self.drawCentredString(PAGE_W / 2, 8 * mm, f"Page {self._pageNumber} of {total}")
            super().showPage()
        super().save()


def _table_style(rows):
    style = [
        ("BACKGROUND", (0, 0), (-1, 0), HEADER_GREY),
        ("GRID", (0, 0), (-1, -1), 0.5, GRID_GREY),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]
    return TableStyle(style)


def render_pdf(report, project_name=""):
    """report: output of reports.build_report. Returns PDF bytes."""
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=A4, leftMargin=MARGIN, rightMargin=MARGIN, topMargin=MARGIN, bottomMargin=16 * mm,
        title="Timesheet", author="WorkManager",
    )
    story = [Paragraph("TIMESHEET", TITLE)]
    name = report.get("project_name") or (project_name if report["single_project"] else "")
    if report["single_project"] and name:
        story.append(_p(f"Project: {name}", SUB))
    story.append(_p(f"Period: {report['period']['label']}", SUB))
    story.append(Spacer(1, 6 * mm))

    multi = not report["single_project"]
    show_emp = report["show_employee"]
    # Column widths (mm) chosen so dates/durations never wrap and descriptions get the rest.
    cols = [("Date", 22)]
    if multi:
        cols.append(("Project", 32))
    cols.append(("Task Description", None))
    cols.append(("Time Spent", 24))
    if show_emp:
        cols.append(("Employee", 30))
    fixed = sum(w for _, w in cols if w) * mm
    widths = [(w * mm if w else CONTENT_W - fixed) for _, w in cols]

    head = [_p(label, HEAD) for label, _ in cols]
    body = []
    for e in report["entries"]:
        row = [_p(e["date"])]
        if multi:
            row.append(_p(e["project"]))
        row.append(_p(e["description"]))
        row.append(_p(e["duration"], RIGHT))
        if show_emp:
            row.append(_p(e["employee"]))
        body.append(row)
    if not body:
        body.append([_p("No entries in this period.")] + [_p("") for _ in cols[1:]])

    total_row = [_p("Grand total", HEAD)] + [_p("") for _ in cols[1:]]
    total_row[[label for label, _ in cols].index("Time Spent")] = _p(report["grand_total"], RIGHT_BOLD)
    table = Table([head] + body + [total_row], colWidths=widths, repeatRows=1)
    style = _table_style(body)
    last = len(body) + 1
    style.add("BACKGROUND", (0, last), (-1, last), TOTAL_GREY)
    style.add("SPAN", (0, last), (len(cols) - 3 if show_emp else len(cols) - 2, last))
    table.setStyle(style)
    story.append(table)

    if multi and report["project_totals"]:
        rows = [[_p("Project", HEAD), _p("Entries", HEAD), _p("Total time", HEAD)]]
        for t in report["project_totals"]:
            rows.append([_p(t["project"]), _p(str(t["entries"]), RIGHT), _p(t["duration"], RIGHT)])
        rows.append([_p("Grand total", HEAD), _p(str(len(report["entries"])), RIGHT_BOLD), _p(report["grand_total"], RIGHT_BOLD)])
        summary = Table(rows, colWidths=[CONTENT_W - 60 * mm, 24 * mm, 36 * mm], repeatRows=1)
        sstyle = _table_style(rows)
        sstyle.add("BACKGROUND", (0, len(rows) - 1), (-1, len(rows) - 1), TOTAL_GREY)
        summary.setStyle(sstyle)
        story.append(KeepTogether([Paragraph("Project-wise summary", SECTION), summary]))

    doc.build(story, canvasmaker=_NumberedCanvas)
    return buf.getvalue()


def pdf_filename(report, project_name=""):
    name = report.get("project_name") or project_name or ("Multiple projects" if not report["single_project"] else "Timesheet")
    period = report["period"]
    if period["kind"] == "month":
        when = period["label"].replace(" ", "-")
    elif period["kind"] == "range":
        when = f"{period['start']}_to_{period['end']}"
    elif period["kind"] == "days":
        when = period["start"] if period["start"] == period["end"] else f"selected-days-{period['start']}_to_{period['end']}"
    else:
        when = "all-dates"
    slug = re.sub(r"[^A-Za-z0-9]+", "-", f"Timesheet-{name}-{when}").strip("-")
    return f"{slug[:120]}.pdf"
