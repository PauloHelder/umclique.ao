"""API REST de Analytics, com validacao de periodo e exportacao CSV."""

import csv
import json
from datetime import datetime, time

from django.http import HttpResponse
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.organizations.api.permissions import ActiveOrganizationPermission, HasPermissionKey
from apps.organizations.permissions import has_permission

from . import services


def _parse_bound(raw, *, end=False):
    value = (raw or "").strip()
    if not value:
        return None
    parsed_datetime = parse_datetime(value)
    if parsed_datetime is not None:
        if timezone.is_naive(parsed_datetime):
            return timezone.make_aware(parsed_datetime, timezone.get_current_timezone())
        return parsed_datetime
    parsed_date = parse_date(value)
    if parsed_date is None:
        raise ValidationError({"detail": ["As datas têm de estar no formato ISO 8601 (AAAA-MM-DD ou data/hora)."]})
    boundary = time.max if end else time.min
    return timezone.make_aware(datetime.combine(parsed_date, boundary), timezone.get_current_timezone())


def _period(request):
    date_from = _parse_bound(request.query_params.get("from"), end=False)
    date_to = _parse_bound(request.query_params.get("to"), end=True)
    if date_from is not None and date_to is not None and date_from > date_to:
        raise ValidationError({"detail": ["A data inicial tem de ser anterior ou igual à data final."]})
    return date_from, date_to


def _report_data(request, report_type, date_from, date_to):
    report_permissions = {
        "overview": "analytics.dashboard",
        "attendance": "analytics.support",
        "commercial": "analytics.sales",
        "marketing": "analytics.marketing",
    }
    key = report_permissions.get(report_type)
    if key is None:
        raise ValidationError({"detail": ["Tipo de relatório inválido."]})
    if not has_permission(request.user, key, request.membership):
        from rest_framework.exceptions import PermissionDenied

        raise PermissionDenied("Não tens permissão para exportar este relatório.")
    kwargs = {"tenant": request.tenant, "date_from": date_from, "date_to": date_to}
    if report_type == "overview":
        return services.overview(**kwargs, actor=request.user, membership=request.membership)
    if report_type == "attendance":
        return services.attendance_report(**kwargs, actor=request.user, membership=request.membership)
    if report_type == "commercial":
        return services.commercial_report(**kwargs, actor=request.user, membership=request.membership)
    return services.marketing_report(**kwargs)


def _report_response(request, report_type):
    date_from, date_to = _period(request)
    kwargs = {"tenant": request.tenant, "date_from": date_from, "date_to": date_to}
    if report_type == "overview":
        data = services.overview(**kwargs, actor=request.user, membership=request.membership)
    elif report_type == "attendance":
        data = services.attendance_report(**kwargs, actor=request.user, membership=request.membership)
    elif report_type == "commercial":
        data = services.commercial_report(**kwargs, actor=request.user, membership=request.membership)
    else:
        data = services.marketing_report(**kwargs)
    return Response(data)


class OverviewAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]
    permission_key = "analytics.dashboard"

    def get(self, request):
        return _report_response(request, "overview")


class AttendanceAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]
    permission_key = "analytics.support"

    def get(self, request):
        return _report_response(request, "attendance")


class CommercialAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]
    permission_key = "analytics.sales"

    def get(self, request):
        return _report_response(request, "commercial")


class MarketingAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]
    permission_key = "analytics.marketing"

    def get(self, request):
        return _report_response(request, "marketing")


class AnalyticsExportAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]
    permission_key = "reports.export"

    def get(self, request):
        report_type = (request.query_params.get("report") or "overview").strip().lower()
        date_from, date_to = _period(request)
        data = _report_data(request, report_type, date_from, date_to)
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = f'attachment; filename="umclique-{report_type}.csv"'
        response.write("\ufeff")
        writer = csv.writer(response)
        writer.writerow(["indicador", "valor"])
        for key, value in data.items():
            writer.writerow([key, json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list)) else value])
        return response
