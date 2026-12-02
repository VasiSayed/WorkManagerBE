from django.contrib import admin

from .models import TimesheetEntry


@admin.register(TimesheetEntry)
class TimesheetEntryAdmin(admin.ModelAdmin):
    list_display = ("date", "project", "minutes", "employee", "owner", "source")
    list_filter = ("source",)
    search_fields = ("project", "description", "employee")
