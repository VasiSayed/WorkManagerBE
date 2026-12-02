from rest_framework import serializers

from .models import TimesheetEntry
from .services.durations import DurationError, format_minutes, parse_duration
from .services.validation import format_date, parse_date


class FlexibleDateField(serializers.DateField):
    """Accepts YYYY-MM-DD (date pickers) or M/D/YYYY (the timesheet format)."""

    def to_internal_value(self, value):
        if isinstance(value, str) and "/" in value:
            try:
                return parse_date(value)
            except ValueError as exc:
                raise serializers.ValidationError(str(exc))
        return super().to_internal_value(value)


class TimesheetEntrySerializer(serializers.ModelSerializer):
    date = FlexibleDateField()
    # Send either "duration" ("2 hr 00 min", "1h 30m", "45 min") or "minutes".
    duration = serializers.CharField(write_only=True, required=False, allow_blank=True)
    duration_display = serializers.SerializerMethodField()
    date_display = serializers.SerializerMethodField()

    class Meta:
        model = TimesheetEntry
        fields = ["id", "project", "date", "date_display", "description", "minutes", "duration", "duration_display",
                  "employee", "source", "created_at", "updated_at"]
        read_only_fields = ["id", "source", "created_at", "updated_at"]
        extra_kwargs = {"minutes": {"required": False}}

    def get_duration_display(self, obj):
        return format_minutes(obj.minutes)

    def get_date_display(self, obj):
        return format_date(obj.date)

    def validate_project(self, value):
        value = (value or "").strip()
        if not value:
            raise serializers.ValidationError("Project is required.")
        return value

    def validate_description(self, value):
        if not (value or "").strip():
            raise serializers.ValidationError("Task description is required.")
        return value.strip()

    def validate(self, attrs):
        text = attrs.pop("duration", None)
        if text not in (None, ""):
            try:
                attrs["minutes"] = parse_duration(text)
            except DurationError as exc:
                raise serializers.ValidationError({"duration": str(exc)})
        if not self.instance and not attrs.get("minutes"):
            raise serializers.ValidationError({"duration": "Time spent is required (e.g. 2 hr 00 min)."})
        if "employee" in attrs:
            attrs["employee"] = (attrs["employee"] or "").strip()
        return attrs


class PasteSerializer(serializers.Serializer):
    """Body for preview / PDF / import from pasted text."""

    text = serializers.CharField(allow_blank=True, max_length=2_000_000, trim_whitespace=False)
    project_name = serializers.CharField(required=False, allow_blank=True, max_length=200)
    period = serializers.ChoiceField(choices=["range", "month", "all"], required=False, default="all")
    date_from = serializers.CharField(required=False, allow_blank=True)
    date_to = serializers.CharField(required=False, allow_blank=True)
    month = serializers.IntegerField(required=False, allow_null=True)
    year = serializers.IntegerField(required=False, allow_null=True)
    skip_invalid = serializers.BooleanField(required=False, default=False)
