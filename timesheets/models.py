from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models


class TimesheetEntry(models.Model):
    """One line of the user's timesheet. Durations are stored as whole minutes."""

    class Source(models.TextChoices):
        MANUAL = "manual", "Added by hand"
        IMPORT = "import", "Pasted / imported"

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="timesheet_entries")
    project = models.CharField(max_length=200)
    date = models.DateField()
    description = models.TextField()
    minutes = models.PositiveIntegerField(validators=[MinValueValidator(1), MaxValueValidator(24 * 60)])
    employee = models.CharField(max_length=150, blank=True)
    source = models.CharField(max_length=10, choices=Source.choices, default=Source.MANUAL)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-date", "-id"]
        indexes = [
            models.Index(fields=["owner", "date"], name="ts_owner_date_idx"),
            models.Index(fields=["owner", "project"], name="ts_owner_project_idx"),
        ]

    def __str__(self):
        return f"{self.date} {self.project} {self.minutes}m"
