from datetime import datetime
from django.utils import timezone
from django.utils.dateparse import parse_datetime, parse_date
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.organizations.api.permissions import ActiveOrganizationPermission, HasPermissionKey
from . import services


def _parse(request, name, end=False):
    raw = (request.query_params.get(name) or '').strip()
    if not raw:
        return None
    dt = parse_datetime(raw)
    if dt:
        return timezone.make_aware(dt) if timezone.is_naive(dt) else dt
    d = parse_date(raw)
    if not d:
        return None
    if end:
        return timezone.make_aware(datetime.combine(d, datetime.max.time()))
    return timezone.make_aware(datetime.combine(d, datetime.min.time()))


class OverviewAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]
    permission_key = "analytics.dashboard"
    def get(self, request):
        return Response(services.overview(tenant=request.tenant, date_from=_parse(request,'from'), date_to=_parse(request,'to', end=True)))


class AttendanceAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]
    permission_key = "analytics.support"
    def get(self, request):
        return Response(services.attendance_report(tenant=request.tenant, date_from=_parse(request,'from'), date_to=_parse(request,'to', end=True)))


class CommercialAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]
    permission_key = "analytics.sales"
    def get(self, request):
        return Response(services.commercial_report(tenant=request.tenant, date_from=_parse(request,'from'), date_to=_parse(request,'to', end=True)))


class MarketingAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]
    permission_key = "analytics.marketing"
    def get(self, request):
        return Response(services.marketing_report(tenant=request.tenant, date_from=_parse(request,'from'), date_to=_parse(request,'to', end=True)))
