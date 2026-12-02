from django.urls import include, path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register(r"entries", views.TimesheetEntryViewSet, basename="timesheet-entry")

urlpatterns = [
    path("preview/", views.PreviewView.as_view(), name="timesheet-preview"),
    path("pdf/", views.PasteToPdfView.as_view(), name="timesheet-pdf"),
    path("", include(router.urls)),
]
