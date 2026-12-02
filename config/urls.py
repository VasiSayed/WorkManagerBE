from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path
from rest_framework.response import Response
from rest_framework.views import APIView


class HealthCheckAPIView(APIView):
    authentication_classes = []
    permission_classes = []

    def get(self, request):
        return Response({"status": "ok", "app": "personal-work-manager"})


urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/health/", HealthCheckAPIView.as_view()),
    path("api/auth/", include("accounts.urls")),
    path("api/", include("workmanager.urls")),
    path("api/social/", include("connections.urls")),
    path("api/property-management/", include("property_management.urls")),
    path("api/findit/", include("findit.urls")),
    path("api/timesheets/", include("timesheets.urls")),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
