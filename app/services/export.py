from __future__ import annotations

import csv
import io
from datetime import datetime
from typing import Any, Iterable

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

UNIVERSITY = "MASINDE MULIRO UNIVERSITY OF SCIENCE AND TECHNOLOGY"
SCHOOL = "SCHOOL OF COMPUTING AND INFORMATICS"
DEPARTMENT = "DEPARTMENT OF COMPUTER SCIENCE"

NAVY = "FF0B1F3A"
BLUE = "FF1D4ED8"
LIGHT_BLUE = "FFDBEAFE"
GREEN = "FF15803D"
RED = "FFB91C1C"


def _metadata_lines(
    *, course_code: str, course_title: str, academic_year: str, semester: str, lecturer: str
) -> list[str]:
    return [
        UNIVERSITY,
        SCHOOL,
        DEPARTMENT,
        "",
        f"COURSE: {course_code}",
        f"COURSE TITLE: {course_title}",
        f"ACADEMIC YEAR: {academic_year}",
        f"SEMESTER: {semester}",
        f"LECTURER: {lecturer}",
    ]


def build_csv(
    *,
    rows: list[dict[str, Any]],
    violations: list[dict[str, Any]],
    summary: dict[str, Any],
    course_code: str,
    course_title: str,
    academic_year: str,
    semester: str,
    lecturer: str,
) -> bytes:
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    for line in _metadata_lines(
        course_code=course_code,
        course_title=course_title,
        academic_year=academic_year,
        semester=semester,
        lecturer=lecturer,
    ):
        writer.writerow([line])
    writer.writerow([])
    writer.writerow(["EXAMINATION RESULTS"])
    writer.writerow(
        [
            "No.",
            "Student Name",
            "Registration Number",
            "Programme",
            "Score",
            "Total Marks",
            "Percentage",
            "Grade",
            "Status",
            "Submission Time",
            "Violations",
        ]
    )
    for row in rows:
        writer.writerow(
            [
                row["no"],
                row["student_name"],
                row["registration_number"] or "",
                row["programme"] or "",
                row["score"],
                row["total_marks"],
                row["percentage"],
                row["grade"],
                "PASS" if row["passed"] else "FAIL",
                row["submitted_at"],
                row["violations"],
            ]
        )
    writer.writerow([])
    writer.writerow(["SUMMARY"])
    for label, key in [
        ("Total Students", "total_students"),
        ("Sat Examination", "sat"),
        ("Passed", "passed"),
        ("Failed", "failed"),
        ("Average Score (%)", "average_score"),
        ("Highest Score", "highest_score"),
        ("Lowest Score", "lowest_score"),
    ]:
        writer.writerow([label, summary.get(key)])
    writer.writerow([])
    writer.writerow(["EXAMINATION VIOLATIONS"])
    writer.writerow(
        [
            "No.",
            "Student Name",
            "Registration Number",
            "Violation Type",
            "Severity",
            "Occurrences",
            "First Occurrence",
            "Last Occurrence",
            "Review Status",
        ]
    )
    for index, violation in enumerate(violations, start=1):
        writer.writerow(
            [
                index,
                violation.get("student_name"),
                violation.get("registration_number") or "",
                violation.get("violation_type"),
                violation.get("severity"),
                violation.get("occurrences"),
                violation.get("first_occurrence"),
                violation.get("last_occurrence"),
                violation.get("review_status"),
            ]
        )
    return output.getvalue().encode("utf-8-sig")


def _style_title(cell) -> None:
    cell.font = Font(bold=True, size=14, color="FFFFFFFF")
    cell.fill = PatternFill("solid", fgColor=NAVY)
    cell.alignment = Alignment(horizontal="center", vertical="center")


def build_xlsx(
    *,
    rows: list[dict[str, Any]],
    violations: list[dict[str, Any]],
    summary: dict[str, Any],
    course_code: str,
    course_title: str,
    academic_year: str,
    semester: str,
    lecturer: str,
) -> bytes:
    workbook = Workbook()
    results = workbook.active
    results.title = "Results"
    results.sheet_view.showGridLines = False

    results.merge_cells("A1:K1")
    _style_title(results["A1"])
    results["A1"] = UNIVERSITY
    results.row_dimensions[1].height = 28

    results.merge_cells("A2:K2")
    results["A2"] = SCHOOL
    results["A2"].font = Font(bold=True, size=12, color=NAVY)
    results["A2"].alignment = Alignment(horizontal="center")
    results.merge_cells("A3:K3")
    results["A3"] = DEPARTMENT
    results["A3"].font = Font(bold=True, size=11, color=NAVY)
    results["A3"].alignment = Alignment(horizontal="center")

    meta = [
        ("COURSE", f"{course_code}"),
        ("COURSE TITLE", course_title),
        ("ACADEMIC YEAR", academic_year),
        ("SEMESTER", semester),
        ("LECTURER", lecturer),
    ]
    for index, (label, value) in enumerate(meta, start=5):
        results.cell(row=index, column=1, value=label).font = Font(bold=True, color=NAVY)
        results.cell(row=index, column=2, value=value)

    header_row = 11
    headers = [
        "No.",
        "Student Name",
        "Registration Number",
        "Programme",
        "Score",
        "Total Marks",
        "Percentage",
        "Grade",
        "Status",
        "Submission Time",
        "Violations",
    ]
    for col, header in enumerate(headers, start=1):
        cell = results.cell(row=header_row, column=col, value=header)
        cell.font = Font(bold=True, color="FFFFFFFF")
        cell.fill = PatternFill("solid", fgColor=BLUE)
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    results.row_dimensions[header_row].height = 30

    thin = Side(style="thin", color="FFCBD5E1")
    for row_index, row in enumerate(rows, start=header_row + 1):
        values = [
            row["no"],
            row["student_name"],
            row["registration_number"] or "",
            row["programme"] or "",
            row["score"],
            row["total_marks"],
            row["percentage"],
            row["grade"],
            "PASS" if row["passed"] else "FAIL",
            row["submitted_at"],
            row["violations"],
        ]
        for col, value in enumerate(values, start=1):
            cell = results.cell(row=row_index, column=col, value=value)
            cell.border = Border(bottom=thin)
            cell.alignment = Alignment(vertical="center", wrap_text=col == 4)
        results.cell(row=row_index, column=9).font = Font(
            bold=True, color=GREEN if row["passed"] else RED
        )

    widths = [7, 28, 22, 38, 9, 12, 12, 8, 10, 22, 11]
    for index, width in enumerate(widths, start=1):
        results.column_dimensions[get_column_letter(index)].width = width
    results.freeze_panes = f"A{header_row + 1}"
    results.auto_filter.ref = f"A{header_row}:K{header_row + max(len(rows), 1)}"

    # Summary sheet
    summary_ws = workbook.create_sheet("Summary")
    summary_ws.sheet_view.showGridLines = False
    summary_ws.merge_cells("A1:D1")
    _style_title(summary_ws["A1"])
    summary_ws["A1"] = "EXAMINATION SUMMARY"
    summary_ws["A1"].font = Font(bold=True, size=14, color="FFFFFFFF")
    summary_ws["A1"].fill = PatternFill("solid", fgColor=NAVY)
    summary_ws["A1"].alignment = Alignment(horizontal="center")

    summary_rows = [
        ("Institution", UNIVERSITY),
        ("Course", f"{course_code} - {course_title}"),
        ("Academic Year", academic_year),
        ("Semester", semester),
        ("Lecturer", lecturer),
        ("Total Students", summary.get("total_students")),
        ("Sat Examination", summary.get("sat")),
        ("Passed", summary.get("passed")),
        ("Failed", summary.get("failed")),
        ("Average Score (%)", summary.get("average_score")),
        ("Highest Score", summary.get("highest_score")),
        ("Lowest Score", summary.get("lowest_score")),
    ]
    for index, (label, value) in enumerate(summary_rows, start=3):
        summary_ws.cell(row=index, column=1, value=label).font = Font(bold=True, color=NAVY)
        summary_ws.cell(row=index, column=2, value=value)
    summary_ws.column_dimensions["A"].width = 28
    summary_ws.column_dimensions["B"].width = 70

    # Violations sheet
    violations_ws = workbook.create_sheet("Violations")
    violations_ws.sheet_view.showGridLines = False
    violations_ws.merge_cells("A1:I1")
    _style_title(violations_ws["A1"])
    violations_ws["A1"] = "EXAMINATION VIOLATIONS"
    violations_ws["A1"].font = Font(bold=True, size=14, color="FFFFFFFF")
    violations_ws["A1"].fill = PatternFill("solid", fgColor=NAVY)
    violations_ws["A1"].alignment = Alignment(horizontal="center")

    v_headers = [
        "No.",
        "Student Name",
        "Registration Number",
        "Violation Type",
        "Severity",
        "Occurrences",
        "First Occurrence",
        "Last Occurrence",
        "Review Status",
    ]
    for col, header in enumerate(v_headers, start=1):
        cell = violations_ws.cell(row=3, column=col, value=header)
        cell.font = Font(bold=True, color="FFFFFFFF")
        cell.fill = PatternFill("solid", fgColor=RED)
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    for row_index, violation in enumerate(violations, start=4):
        values = [
            row_index - 3,
            violation.get("student_name"),
            violation.get("registration_number") or "",
            violation.get("violation_type"),
            violation.get("severity"),
            violation.get("occurrences"),
            violation.get("first_occurrence"),
            violation.get("last_occurrence"),
            violation.get("review_status"),
        ]
        for col, value in enumerate(values, start=1):
            cell = violations_ws.cell(row=row_index, column=col, value=value)
            cell.border = Border(bottom=thin)
    for index, width in enumerate([7, 28, 22, 30, 12, 14, 22, 22, 16], start=1):
        violations_ws.column_dimensions[get_column_letter(index)].width = width
    violations_ws.freeze_panes = "A4"
    violations_ws.auto_filter.ref = f"A3:I{3 + max(len(violations), 1)}"

    stream = io.BytesIO()
    workbook.save(stream)
    return stream.getvalue()


def _results_table_data(rows: list[dict[str, Any]]) -> list[list[Any]]:
    return [
        [
            row["no"], row["student_name"], row["registration_number"] or "",
            row["programme"] or "", row["score"], row["total_marks"],
            row["percentage"], row["grade"],
            "PASS" if row["passed"] else "FAIL", row["submitted_at"], row["violations"],
        ]
        for row in rows
    ]


RESULT_HEADERS = [
    "No.", "Student Name", "Registration Number", "Programme", "Score",
    "Total Marks", "Percentage", "Grade", "Status", "Submission Time", "Violations",
]
VIOLATION_HEADERS = [
    "No.", "Student Name", "Registration Number", "Violation Type", "Severity",
    "Occurrences", "First Occurrence", "Last Occurrence", "Review Status",
]


def _violations_table_data(violations: list[dict[str, Any]]) -> list[list[Any]]:
    return [
        [
            i, v.get("student_name") or "", v.get("registration_number") or "",
            v.get("violation_type") or "", v.get("severity") or "",
            v.get("occurrences"), v.get("first_occurrence") or "",
            v.get("last_occurrence") or "", v.get("review_status") or "",
        ]
        for i, v in enumerate(violations, start=1)
    ]


def _summary_items(summary: dict[str, Any]) -> list[tuple[str, Any]]:
    return [
        ("Total Students", summary.get("total_students")),
        ("Sat Examination", summary.get("sat")),
        ("Passed", summary.get("passed")),
        ("Failed", summary.get("failed")),
        ("Average Score (%)", summary.get("average_score")),
        ("Highest Score", summary.get("highest_score")),
        ("Lowest Score", summary.get("lowest_score")),
    ]


def build_docx(
    *,
    rows: list[dict[str, Any]],
    violations: list[dict[str, Any]],
    summary: dict[str, Any],
    course_code: str,
    course_title: str,
    academic_year: str,
    semester: str,
    lecturer: str,
) -> bytes:
    from docx import Document
    from docx.enum.section import WD_ORIENT
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt, RGBColor

    doc = Document()
    section = doc.sections[0]
    section.orientation = WD_ORIENT.LANDSCAPE
    section.page_width, section.page_height = section.page_height, section.page_width
    section.top_margin = section.bottom_margin = Cm(1.2)
    section.left_margin = section.right_margin = Cm(1.2)

    def shade(cell, hex_color: str) -> None:
        tc_pr = cell._tc.get_or_add_tcPr()
        shd = OxmlElement("w:shd")
        shd.set(qn("w:val"), "clear")
        shd.set(qn("w:fill"), hex_color)
        tc_pr.append(shd)

    def centered(text: str, size: int, bold: bool = False, color: str | None = None):
        para = doc.add_paragraph()
        para.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = para.add_run(text)
        run.bold = bold
        run.font.size = Pt(size)
        if color:
            run.font.color.rgb = RGBColor.from_string(color)
        return para

    centered(UNIVERSITY, 14, bold=True, color="0B1F3A")
    centered(SCHOOL, 11, bold=True, color="0B1F3A")
    centered(DEPARTMENT, 10)
    meta = doc.add_paragraph()
    meta.add_run(
        f"COURSE: {course_code}   |   {course_title}   |   {academic_year}   |   "
        f"Semester {semester}   |   Lecturer: {lecturer}"
    ).font.size = Pt(9)

    def add_table(headers: list[str], data: list[list[Any]], header_color: str) -> None:
        table = doc.add_table(rows=1, cols=len(headers))
        table.style = "Table Grid"
        header_cells = table.rows[0].cells
        for i, header in enumerate(headers):
            header_cells[i].text = ""
            run = header_cells[i].paragraphs[0].add_run(header)
            run.bold = True
            run.font.size = Pt(8)
            run.font.color.rgb = RGBColor.from_string("FFFFFF")
            shade(header_cells[i], header_color)
        for row_data in data:
            cells = table.add_row().cells
            for i, value in enumerate(row_data):
                cells[i].text = ""
                run = cells[i].paragraphs[0].add_run("" if value is None else str(value))
                run.font.size = Pt(8)
        doc.add_paragraph()

    doc.add_heading("Examination Results", level=1)
    add_table(RESULT_HEADERS, _results_table_data(rows), "0B1F3A")

    doc.add_heading("Summary", level=1)
    summary_table = doc.add_table(rows=0, cols=2)
    summary_table.style = "Table Grid"
    for label, value in _summary_items(summary):
        cells = summary_table.add_row().cells
        cells[0].text = ""
        run = cells[0].paragraphs[0].add_run(label)
        run.bold = True
        run.font.size = Pt(9)
        cells[1].text = ""
        run = cells[1].paragraphs[0].add_run("" if value is None else str(value))
        run.font.size = Pt(9)
    doc.add_paragraph()

    doc.add_heading("Examination Violations", level=1)
    add_table(VIOLATION_HEADERS, _violations_table_data(violations), "B91C1C")

    stream = io.BytesIO()
    doc.save(stream)
    return stream.getvalue()


def build_pdf(
    *,
    rows: list[dict[str, Any]],
    violations: list[dict[str, Any]],
    summary: dict[str, Any],
    course_code: str,
    course_title: str,
    academic_year: str,
    semester: str,
    lecturer: str,
) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    stream = io.BytesIO()
    doc_template = SimpleDocTemplate(
        stream, pagesize=landscape(A4),
        leftMargin=12 * mm, rightMargin=12 * mm, topMargin=12 * mm, bottomMargin=12 * mm,
        title=f"{course_code} Examination Results", author=lecturer,
    )
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("t", parent=styles["Title"], alignment=TA_CENTER, textColor=colors.HexColor("#0B1F3A"))
    heading_style = ParagraphStyle("h", parent=styles["Heading1"], textColor=colors.HexColor("#0B1F3A"))
    cell_style = ParagraphStyle("c", parent=styles["Normal"], fontSize=7.5, leading=9)
    header_style = ParagraphStyle("hc", parent=cell_style, textColor=colors.white, fontName="Helvetica-Bold")

    def p(text: Any, style=cell_style) -> Paragraph:
        return Paragraph("" if text is None else str(text).replace("&", "&amp;").replace("<", "&lt;"), style)

    def make_table(headers: list[str], data: list[list[Any]], header_hex: str) -> Table:
        table_data = [[p(h, header_style) for h in headers]] + [[p(c) for c in row] for row in data]
        table = Table(table_data, repeatRows=1, hAlign="LEFT")
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(header_hex)),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
        ]))
        return table

    story = [
        Paragraph(UNIVERSITY, title_style),
        Paragraph(SCHOOL, title_style),
        Paragraph(DEPARTMENT, title_style),
        Spacer(1, 4 * mm),
        Paragraph(
            f"COURSE: {course_code} &nbsp;|&nbsp; {course_title} &nbsp;|&nbsp; "
            f"{academic_year} &nbsp;|&nbsp; Semester {semester} &nbsp;|&nbsp; Lecturer: {lecturer}",
            styles["Normal"],
        ),
        Spacer(1, 4 * mm),
        Paragraph("Examination Results", heading_style),
        make_table(RESULT_HEADERS, _results_table_data(rows), "#0B1F3A"),
        Spacer(1, 5 * mm),
        Paragraph("Summary", heading_style),
    ]
    summary_data = [[p(label), p(value)] for label, value in _summary_items(summary)]
    summary_table = Table(summary_data, hAlign="LEFT")
    summary_table.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
        ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
    ]))
    story.append(summary_table)
    story.append(Spacer(1, 5 * mm))
    story.append(Paragraph("Examination Violations", heading_style))
    story.append(make_table(VIOLATION_HEADERS, _violations_table_data(violations), "#B91C1C"))
    doc_template.build(story)
    return stream.getvalue()


def export_filename(extension: str) -> str:
    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    return f"MMUST_RESULTS_{stamp}.{extension}"
