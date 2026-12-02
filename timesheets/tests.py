import re
from datetime import date
from pathlib import Path

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase
from rest_framework.test import APIClient

from .models import TimesheetEntry
from .services import parsing, validation
from .services.durations import DurationError, format_minutes, parse_duration
from .services.pdf import render_pdf
from .services.reports import Period, PeriodError, build_report, period_from

SAMPLES = Path(__file__).parent / "samples"
HEADER = "Project\tDate\tTask Description\tTime Spent\tEmployee"


def tsv(*rows, extra_cols=0):
    lines = [HEADER + "".join(f"\tColumn {i}" for i in range(1, extra_cols + 1))]
    lines += ["\t".join(list(r) + [""] * extra_cols) for r in rows]
    return "\n".join(lines)


def page_count(pdf):
    return len(re.findall(rb"/Type\s*/Page[^s]", pdf))


def run(text, project_name="", period=None):
    rows, _ = parsing.parse(text)
    entries, errors = validation.validate(rows, project_name)
    return build_report(entries, period or Period("all", None, None), project_name), errors


class DurationTests(SimpleTestCase):
    def test_formats(self):
        self.assertEqual(parse_duration("2 hr 00 min"), 120)
        self.assertEqual(parse_duration("0 hr 45 min"), 45)
        self.assertEqual(parse_duration("1 hr 5 min"), 65)
        self.assertEqual(parse_duration("2 hrs 30 mins"), 150)
        self.assertEqual(parse_duration("45 min"), 45)
        self.assertEqual(parse_duration("1h 30m"), 90)
        self.assertEqual(parse_duration("3 hours"), 180)
        self.assertEqual(format_minutes(120), "2 hr 00 min")
        self.assertEqual(format_minutes(65), "1 hr 05 min")
        self.assertEqual(format_minutes(1445), "24 hr 05 min")

    def test_malformed(self):
        for bad in ["", "two hours", "2:30", "1 hr 75 min", "0 hr 00 min", "25 hr 00 min", "-1 hr"]:
            with self.subTest(bad=bad), self.assertRaises(DurationError):
                parse_duration(bad)


class ParsingTests(SimpleTestCase):
    def test_all_three_formats_give_the_same_rows(self):
        results = []
        for name in ("sample_input.md", "sample_input.tsv", "sample_input.csv"):
            report, errors = run((SAMPLES / name).read_text(encoding="utf-8"))
            self.assertEqual(errors, [], name)
            results.append([(e["project"], e["date"], e["description"], e["duration"]) for e in report["entries"]])
        self.assertEqual(results[0], results[1])
        self.assertEqual(results[1], results[2])
        self.assertEqual(len(results[0]), 5)

    def test_markdown_skips_separators_empty_rows_repeated_headers_and_extra_columns(self):
        rows, info = parsing.parse((SAMPLES / "sample_input.md").read_text(encoding="utf-8"))
        self.assertEqual(info["format"], "markdown")
        self.assertEqual(info["repeated_headers_skipped"], 1)
        self.assertEqual(len(rows), 5)
        self.assertEqual(rows[0].employee, "Vasi")  # Column 1..18 never leak into fields

    def test_descriptions_kept_exactly_and_entities_decoded(self):
        text = tsv(("P", "12/2/2026", "Built the login page &amp; password reset flow; fixed&#x20;the  mobile layout", "1 hr 00 min", ""))
        report, errors = run(text)
        self.assertEqual(errors, [])
        self.assertEqual(report["entries"][0]["description"], "Built the login page & password reset flow; fixed the  mobile layout")

    def test_additional_empty_columns_and_rows_ignored(self):
        text = tsv(("P", "12/1/2026", "Task", "1 hr 00 min", "A"), ("", "", "", "", ""), extra_cols=18)
        text += "\n\t\t\t\t\t\t\t\n"
        report, errors = run(text)
        self.assertEqual((len(report["entries"]), errors), (1, []))

    def test_without_header_uses_first_five_columns(self):
        report, errors = run("P,12/1/2026,Task one,1 hr 00 min,Ann,x,y")
        self.assertEqual(errors, [])
        self.assertEqual(report["entries"][0]["employee"], "Ann")


class ValidationTests(SimpleTestCase):
    def test_invalid_rows_reported_with_line_and_field(self):
        text = tsv(
            ("P", "13/1/2026", "Bad month", "1 hr 00 min", ""),
            ("P", "2/30/2026", "Not a real day", "1 hr 00 min", ""),
            ("P", "2026-12-01", "Wrong format", "1 hr 00 min", ""),
            ("P", "12/1/2026", "Bad time", "lots", ""),
            ("P", "12/1/2026", "", "1 hr 00 min", ""),
            ("", "12/1/2026", "No project", "1 hr 00 min", ""),
            ("P", "12/1/2026", "Good", "1 hr 00 min", ""),
        )
        report, errors = run(text)
        self.assertEqual(len(report["entries"]), 1)
        by_line = {(e["line"], e["field"]) for e in errors}
        self.assertEqual(by_line, {(2, "date"), (3, "date"), (4, "date"), (5, "duration"), (6, "description"), (7, "project")})
        # The project box fills in rows that have no project.
        _, errors = run(text, project_name="Fallback")
        self.assertNotIn((7, "project"), {(e["line"], e["field"]) for e in errors})

    def test_date_format_kept(self):
        self.assertEqual(validation.parse_date("12/1/2026"), date(2026, 12, 1))
        self.assertEqual(validation.format_date(date(2026, 12, 1)), "12/1/2026")


class ReportTests(SimpleTestCase):
    def test_single_project(self):
        text = tsv(("Alpha", "12/3/2026", "B", "1 hr 30 min", ""), ("Alpha", "12/1/2026", "A", "2 hr 00 min", ""))
        report, _ = run(text)
        self.assertTrue(report["single_project"])
        self.assertEqual(report["project_name"], "Alpha")
        self.assertEqual([e["date"] for e in report["entries"]], ["12/1/2026", "12/3/2026"])  # chronological
        self.assertEqual((report["grand_total_minutes"], report["grand_total"]), (210, "3 hr 30 min"))
        self.assertFalse(report["show_employee"])

    def test_multiple_projects_totals(self):
        report, errors = run((SAMPLES / "sample_input.tsv").read_text(encoding="utf-8"))
        self.assertEqual(errors, [])
        self.assertFalse(report["single_project"])
        totals = {t["project"]: t["duration"] for t in report["project_totals"]}
        self.assertEqual(totals, {"Mobile App": "3 hr 30 min", "Website Revamp": "6 hr 15 min"})
        self.assertEqual(report["grand_total"], "9 hr 45 min")

    def test_date_range_filtering(self):
        period = period_from({"period": "range", "date_from": "2026-12-02", "date_to": "2026-12-03"})
        report, _ = run((SAMPLES / "sample_input.tsv").read_text(encoding="utf-8"), period=period)
        self.assertEqual([e["date"] for e in report["entries"]], ["12/2/2026", "12/2/2026", "12/3/2026"])
        self.assertEqual(report["outside_period"], 2)
        self.assertEqual(report["period"]["label"], "12/2/2026 to 12/3/2026")

    def test_monthly_filtering(self):
        text = tsv(("P", "11/30/2026", "Nov", "1 hr 00 min", ""), ("P", "12/1/2026", "Dec", "1 hr 00 min", ""),
                   ("P", "12/31/2026", "Dec end", "1 hr 00 min", ""), ("P", "1/1/2027", "Jan", "1 hr 00 min", ""))
        report, _ = run(text, period=period_from({"period": "month", "month": 12, "year": 2026}))
        self.assertEqual([e["description"] for e in report["entries"]], ["Dec", "Dec end"])
        self.assertEqual(report["period"]["label"], "December 2026")

    def test_bad_periods(self):
        with self.assertRaises(PeriodError):
            period_from({"period": "range", "date_from": "2026-12-05", "date_to": "2026-12-01"})
        with self.assertRaises(PeriodError):
            period_from({"period": "month", "month": 13, "year": 2026})


class PdfTests(SimpleTestCase):
    def test_single_and_multi_project_pdfs(self):
        report, _ = run(tsv(("Alpha", "12/1/2026", "A", "1 hr 00 min", "")))
        pdf = render_pdf(report)
        self.assertTrue(pdf.startswith(b"%PDF"))
        self.assertEqual(page_count(pdf), 1)
        report, _ = run((SAMPLES / "sample_input.md").read_text(encoding="utf-8"))
        self.assertTrue(render_pdf(report).startswith(b"%PDF"))

    def test_long_descriptions_and_multi_page(self):
        long_text = ("Investigated the reporting pipeline end to end, " * 40) + "averyveryverylongwordwithoutanyspaces" * 6
        rows = [("P" if i % 2 else "Q", f"12/{i % 28 + 1}/2026", long_text if i % 5 == 0 else f"Task {i}", "1 hr 00 min", "Emp")
                for i in range(120)]
        report, errors = run(tsv(*rows))
        self.assertEqual(errors, [])
        pdf = render_pdf(report)
        self.assertGreater(page_count(pdf), 2)
        self.assertIn(b"Page", pdf)  # page numbers are drawn


class ApiTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(email="ts@example.com", password="pass12345!")
        self.other = get_user_model().objects.create_user(email="other@example.com", password="pass12345!")
        self.client = APIClient()
        self.client.force_authenticate(self.user)
        self.sample = (SAMPLES / "sample_input.md").read_text(encoding="utf-8")

    def test_preview_and_pdf_from_paste(self):
        res = self.client.post("/api/timesheets/preview/", {"text": self.sample, "period": "month", "month": 12, "year": 2026}, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual((len(res.data["entries"]), res.data["errors"], res.data["grand_total"]), (5, [], "9 hr 45 min"))
        res = self.client.post("/api/timesheets/pdf/", {"text": self.sample, "period": "month", "month": 12, "year": 2026}, format="json")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res["Content-Type"], "application/pdf")
        self.assertIn('attachment; filename="Timesheet-Multiple-projects-December-2026.pdf"', res["Content-Disposition"])

    def test_pdf_refuses_invalid_rows_unless_asked(self):
        text = tsv(("P", "12/1/2026", "Good", "1 hr 00 min", ""), ("P", "12/x/2026", "Bad", "1 hr 00 min", ""))
        res = self.client.post("/api/timesheets/pdf/", {"text": text}, format="json")
        self.assertEqual((res.status_code, res.data["code"]), (400, "invalid_rows"))
        res = self.client.post("/api/timesheets/pdf/", {"text": text, "skip_invalid": True}, format="json")
        self.assertEqual(res.status_code, 200)

    def test_import_add_filter_summary_export(self):
        res = self.client.post("/api/timesheets/entries/import/", {"text": self.sample}, format="json")
        self.assertEqual((res.status_code, res.data["imported"], res.data["duplicates_skipped"]), (201, 5, 0))
        res = self.client.post("/api/timesheets/entries/import/", {"text": self.sample}, format="json")
        self.assertEqual((res.data["imported"], res.data["duplicates_skipped"]), (0, 5))  # no duplicates
        res = self.client.post("/api/timesheets/entries/", {"project": "Mobile App", "date": "12/5/2026",
                                                             "description": "Store listing", "duration": "1 hr 00 min"}, format="json")
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual((res.data["date_display"], res.data["duration_display"]), ("12/5/2026", "1 hr 00 min"))
        self.client.post("/api/timesheets/entries/", {"project": "X", "date": "2026-12-05", "description": "d", "duration": "nope"}, format="json")
        self.assertEqual(TimesheetEntry.objects.count(), 6)

        res = self.client.get("/api/timesheets/entries/?project=Mobile%20App&period=month&month=12&year=2026")
        self.assertEqual(res.data["count"], 3)
        res = self.client.get("/api/timesheets/entries/summary/?project=Mobile%20App")
        self.assertEqual(res.data["grand_total"], "4 hr 30 min")
        res = self.client.get("/api/timesheets/entries/summary/?period=range&date_from=2026-12-01&date_to=2026-12-02")
        self.assertEqual((res.data["entries"], res.data["grand_total"]), (3, "6 hr 45 min"))
        self.assertEqual(self.client.get("/api/timesheets/entries/projects/").data, ["Mobile App", "Website Revamp"])

        res = self.client.get("/api/timesheets/entries/export/?project=Website%20Revamp&period=month&month=12&year=2026")
        self.assertEqual(res.status_code, 200)
        self.assertIn("Timesheet-Website-Revamp-December-2026.pdf", res["Content-Disposition"])
        res = self.client.get("/api/timesheets/entries/export/?project=Nope")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(self.client.get("/api/timesheets/entries/?period=range&date_from=x").status_code, 400)

    def test_export_selected_days(self):
        self.client.post("/api/timesheets/entries/import/", {"text": self.sample}, format="json")
        url = "/api/timesheets/entries/{}/?period=days&dates=2026-12-01,2026-12-03"
        self.assertEqual(self.client.get(url.format("summary")).data["grand_total"], "2 hr 45 min")
        res = self.client.get(url.format("export"))
        self.assertEqual(res.status_code, 200)
        self.assertIn("Timesheet-Website-Revamp-selected-days-2026-12-01-to-2026-12-03.pdf", res["Content-Disposition"])
        one = self.client.get("/api/timesheets/entries/export/?period=days&dates=2026-12-02")
        self.assertIn("Multiple-projects-2026-12-02.pdf", one["Content-Disposition"])
        self.assertEqual(self.client.get("/api/timesheets/entries/?period=days&dates=nope").status_code, 400)
        self.assertEqual(period_from({"period": "days", "dates": "2026-12-03,2026-12-01"}).label, "12/1/2026, 12/3/2026")

    def test_entries_are_private(self):
        self.client.post("/api/timesheets/entries/import/", {"text": self.sample}, format="json")
        other = APIClient()
        other.force_authenticate(self.other)
        self.assertEqual(other.get("/api/timesheets/entries/").data["count"], 0)
        entry = TimesheetEntry.objects.first()
        self.assertEqual(other.delete(f"/api/timesheets/entries/{entry.id}/").status_code, 404)
