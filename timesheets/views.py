from django.db import transaction
from django.db.models import Count, Q, Sum
from django.http import HttpResponse
from rest_framework import decorators, permissions, response, status, viewsets
from rest_framework.pagination import PageNumberPagination
from rest_framework.views import APIView

from .models import TimesheetEntry
from .serializers import PasteSerializer, TimesheetEntrySerializer
from .services import parsing, validation
from .services.durations import format_minutes
from .services.pdf import pdf_filename, render_pdf
from .services.reports import PeriodError, build_report, period_from


def _parse_paste(data):
    """Pasted text -> (entries, errors, info) using the shared services."""
    rows, info = parsing.parse(data.get("text", ""))
    entries, errors = validation.validate(rows, data.get("project_name", ""))
    info["rows_read"] = len(rows)
    return entries, errors, info


def _pdf_response(report, project_name=""):
    pdf = render_pdf(report, project_name)
    resp = HttpResponse(pdf, content_type="application/pdf")
    resp["Content-Disposition"] = f'attachment; filename="{pdf_filename(report, project_name)}"'
    resp["Access-Control-Expose-Headers"] = "Content-Disposition"
    resp["Cache-Control"] = "private, no-store"
    return resp


# ---------------------------------------------------------------------------
# Paste & convert (nothing stored)
# ---------------------------------------------------------------------------


class PasteMixin:
    permission_classes = [permissions.IsAuthenticated]

    def prepare(self, request):
        data = PasteSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        try:
            period = period_from(v)
        except PeriodError as exc:
            return None, response.Response({"detail": str(exc), "code": "invalid_period"}, status=400)
        entries, errors, info = _parse_paste(v)
        return (v, period, entries, errors, info), None


class PreviewView(PasteMixin, APIView):
    """POST pasted text -> parsed, filtered, sorted rows with totals and every validation error."""

    def post(self, request):
        prepared, error = self.prepare(request)
        if error:
            return error
        v, period, entries, errors, info = prepared
        report = build_report(entries, period, v.get("project_name", ""))
        return response.Response({**report, "errors": errors, "info": info})


class PasteToPdfView(PasteMixin, APIView):
    """POST pasted text -> PDF. Refuses when rows are invalid unless skip_invalid=true is sent."""

    def post(self, request):
        prepared, error = self.prepare(request)
        if error:
            return error
        v, period, entries, errors, info = prepared
        if errors and not v["skip_invalid"]:
            return response.Response(
                {"detail": f"{len({e['line'] for e in errors})} row(s) have errors. Fix them, or download skipping them.",
                 "code": "invalid_rows", "errors": errors},
                status=400,
            )
        report = build_report(entries, period, v.get("project_name", ""))
        if not report["entries"]:
            return response.Response({"detail": "No entries fall inside the selected period.", "code": "empty"}, status=400)
        return _pdf_response(report, v.get("project_name", ""))


# ---------------------------------------------------------------------------
# Saved timesheet
# ---------------------------------------------------------------------------


class EntryPagination(PageNumberPagination):
    page_size = 50
    page_size_query_param = "page_size"
    max_page_size = 500


def _filter_params(request):
    """Query params -> period. period=range&date_from=..&date_to=.., period=month&month=&year=,
    or period=days&dates=YYYY-MM-DD,YYYY-MM-DD (days picked on the calendar)."""
    params = request.query_params
    return period_from({k: params.get(k) for k in ("period", "date_from", "date_to", "month", "year", "dates")})


class TimesheetEntryViewSet(viewsets.ModelViewSet):
    """The user's own timesheet. Filters: project (repeatable), employee, search, period/month/date range."""

    serializer_class = TimesheetEntrySerializer
    permission_classes = [permissions.IsAuthenticated]
    pagination_class = EntryPagination

    def get_queryset(self):
        qs = TimesheetEntry.objects.filter(owner=self.request.user)
        if self.action not in ("list", "summary", "export"):
            return qs
        params = self.request.query_params
        projects = [p for p in params.getlist("project") if p.strip()]
        if projects:
            qs = qs.filter(project__in=projects)
        if params.get("employee"):
            qs = qs.filter(employee__iexact=params["employee"].strip())
        search = params.get("search", "").strip()
        for word in search.split()[:6]:
            qs = qs.filter(Q(description__icontains=word) | Q(project__icontains=word) | Q(employee__icontains=word))
        period = _filter_params(self.request)
        if period.kind == "days":
            qs = qs.filter(date__in=period.days)
        elif period.kind != "all":
            qs = qs.filter(date__range=(period.start, period.end))
        sort = {"oldest": ("date", "id"), "newest": ("-date", "-id"), "project": ("project", "date", "id")}.get(params.get("sort"), ("-date", "-id"))
        return qs.order_by(*sort)

    def handle_exception(self, exc):
        if isinstance(exc, PeriodError):
            return response.Response({"detail": str(exc), "code": "invalid_period"}, status=400)
        return super().handle_exception(exc)

    def perform_create(self, serializer):
        serializer.save(owner=self.request.user, source=TimesheetEntry.Source.MANUAL)

    @decorators.action(detail=False, methods=["get"])
    def summary(self, request):
        """Totals for the current filters: grand total and per project."""
        qs = self.get_queryset()
        rows = qs.order_by().values("project").annotate(minutes=Sum("minutes"), entries=Count("id")).order_by("project")
        total = sum(r["minutes"] for r in rows)
        return response.Response({
            "grand_total_minutes": total,
            "grand_total": format_minutes(total),
            "entries": sum(r["entries"] for r in rows),
            "projects": [{"project": r["project"], "minutes": r["minutes"], "duration": format_minutes(r["minutes"]),
                          "entries": r["entries"]} for r in rows],
        })

    @decorators.action(detail=False, methods=["get"])
    def projects(self, request):
        """Every project name the user has used (for filters and the add form)."""
        names = (TimesheetEntry.objects.filter(owner=request.user).order_by().values_list("project", flat=True).distinct())
        return response.Response(sorted(set(names), key=str.lower))

    @decorators.action(detail=False, methods=["get"])
    def export(self, request):
        """PDF of exactly what the list shows with the same filters."""
        entries = list(self.get_queryset().order_by("date", "id"))
        if not entries:
            return response.Response({"detail": "Nothing to export for these filters.", "code": "empty"}, status=400)
        period = _filter_params(request)
        report = build_report(entries, period, request.query_params.get("project_name", ""))
        return _pdf_response(report)

    @decorators.action(detail=False, methods=["post"], url_path="import")
    def import_paste(self, request):
        """Save pasted rows into the timesheet. Rows already saved (same date, project, task, time, employee) are skipped."""
        data = PasteSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        try:
            period = period_from(v)
        except PeriodError as exc:
            return response.Response({"detail": str(exc), "code": "invalid_period"}, status=400)
        entries, errors, info = _parse_paste(v)
        if errors and not v["skip_invalid"]:
            return response.Response(
                {"detail": "Some rows have errors. Fix them, or import only the valid rows.", "code": "invalid_rows",
                 "errors": errors}, status=400)
        entries = [e for e in entries if period.contains(e.date)]
        existing = set(
            TimesheetEntry.objects.filter(owner=request.user, date__in={e.date for e in entries})
            .values_list("date", "project", "description", "minutes", "employee")
        )
        new, duplicates = [], 0
        for e in entries:
            key = (e.date, e.project, e.description, e.minutes, e.employee)
            if key in existing:
                duplicates += 1
                continue
            existing.add(key)
            new.append(TimesheetEntry(owner=request.user, project=e.project, date=e.date, description=e.description,
                                      minutes=e.minutes, employee=e.employee, source=TimesheetEntry.Source.IMPORT))
        with transaction.atomic():
            TimesheetEntry.objects.bulk_create(new)
        return response.Response({
            "imported": len(new), "duplicates_skipped": duplicates, "invalid_skipped": len({e["line"] for e in errors}),
            "minutes": sum(e.minutes for e in new), "duration": format_minutes(sum(e.minutes for e in new)),
        }, status=status.HTTP_201_CREATED)
