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

NAVY = "0B1F3A"
BLUE = "1D4ED8"
LIGHT_BLUE = "DBEAFE"
GREEN = "15803D"
RED = "B91C1C"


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
    cell.font = Font(bold=True, size=14, color="FFFFFF")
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
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor=BLUE)
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    results.row_dimensions[header_row].height = 30

    thin = Side(style="thin", color="CBD5E1")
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
    summary_ws["A1"].font = Font(bold=True, size=14, color="FFFFFF")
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
    violations_ws["A1"].font = Font(bold=True, size=14, color="FFFFFF")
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
        cell.font = Font(bold=True, color="FFFFFF")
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


def export_filename(extension: str) -> str:
    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    return f"MMUST_CSC311_RESULTS_{stamp}.{extension}"
