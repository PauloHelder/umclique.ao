"""Dashboard e exportacoes de Analytics."""

import csv
import json
from datetime import datetime, time

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime
from django.views import View
from django.views.generic import TemplateView

from apps.organizations.mixins import TenantPermissionRequiredMixin
from apps.organizations.permissions import has_permission

from . import services


def _html_bound(raw, *, end=False):
    if not raw:
        return None
    parsed = parse_datetime(raw)
    if parsed is not None:
        return timezone.make_aware(parsed, timezone.get_current_timezone()) if timezone.is_naive(parsed) else parsed
    parsed_date = parse_date(raw)
    if parsed_date is None:
        raise ValueError("Data invalida. Usa AAAA-MM-DD.")
    return timezone.make_aware(
        datetime.combine(parsed_date, time.max if end else time.min),
        timezone.get_current_timezone(),
    )


def _agent_rows(rows):
    maximum = max((row["total"] for row in rows), default=0) or 1
    return [{**row, "percentage": round(row["total"] * 100 / maximum)} for row in rows]


class AnalyticsDashboardView(TenantPermissionRequiredMixin, TemplateView):
    permission_key = "analytics.dashboard"
    template_name = "analytics/dashboard.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        request = self.request
        date_from_raw = (request.GET.get("from") or "").strip()
        date_to_raw = (request.GET.get("to") or "").strip()
        try:
            date_from = _html_bound(date_from_raw, end=False)
            date_to = _html_bound(date_to_raw, end=True)
            if date_from and date_to and date_from > date_to:
                raise ValueError("A data inicial tem de ser anterior ou igual a data final.")
        except ValueError as exc:
            messages.error(request, str(exc))
            date_from = date_to = None
            date_from_raw = date_to_raw = ""

        kwargs_period = {"tenant": request.tenant, "date_from": date_from, "date_to": date_to}
        membership = request.membership
        ctx["overview"] = services.overview(
            **kwargs_period, actor=request.user, membership=membership
        )
        ctx["can_view_support"] = has_permission(request.user, "analytics.support", membership)
        ctx["can_view_sales"] = has_permission(request.user, "analytics.sales", membership)
        ctx["can_view_marketing"] = has_permission(request.user, "analytics.marketing", membership)
        ctx["can_export"] = has_permission(request.user, "reports.export", membership)
        if ctx["can_view_support"]:
            attendance = services.attendance_report(
                **kwargs_period, actor=request.user, membership=membership
            )
            attendance["conversation_statuses"] = _agent_rows(attendance["conversations_by_status"])
            attendance["agents"] = _agent_rows(attendance["outbound_messages_by_agent"])
            ctx["attendance"] = attendance
        if ctx["can_view_sales"]:
            ctx["commercial"] = services.commercial_report(
                **kwargs_period, actor=request.user, membership=membership
            )
        if ctx["can_view_marketing"]:
            ctx["marketing"] = services.marketing_report(**kwargs_period)
        ctx.update(
            date_from=date_from_raw,
            date_to=date_to_raw,
            breadcrumbs=[{"label": "Dashboard", "url": "/"}, {"label": "Analytics"}],
            back_url="/",
            back_label="Voltar ao dashboard",
        )
        return ctx


class AnalyticsExportView(TenantPermissionRequiredMixin, View):
    permission_key = "reports.export"

    def get(self, request):
        report_type = (request.GET.get("report") or "overview").strip().lower()
        permissions = {
            "overview": "analytics.dashboard",
            "attendance": "analytics.support",
            "commercial": "analytics.sales",
            "marketing": "analytics.marketing",
        }
        permission = permissions.get(report_type)
        if permission is None:
            messages.error(request, "Tipo de relatório inválido.")
            return self.handle_no_permission()
        if not has_permission(request.user, permission, request.membership):
            raise PermissionDenied
        try:
            date_from = _html_bound(request.GET.get("from", ""), end=False)
            date_to = _html_bound(request.GET.get("to", ""), end=True)
            if date_from and date_to and date_from > date_to:
                raise ValueError("A data inicial tem de ser anterior ou igual a data final.")
        except ValueError as exc:
            messages.error(request, str(exc))
            return HttpResponse(str(exc), status=400, content_type="text/plain; charset=utf-8")
        kwargs = {"tenant": request.tenant, "date_from": date_from, "date_to": date_to}
        if report_type == "overview":
            data = services.overview(**kwargs, actor=request.user, membership=request.membership)
        elif report_type == "attendance":
            data = services.attendance_report(**kwargs, actor=request.user, membership=request.membership)
        elif report_type == "commercial":
            data = services.commercial_report(**kwargs, actor=request.user, membership=request.membership)
        else:
            data = services.marketing_report(**kwargs)
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = f'attachment; filename="umclique-{report_type}.csv"'
        response.write("\ufeff")
        writer = csv.writer(response)
        writer.writerow(["indicador", "valor"])
        for key, value in data.items():
            writer.writerow([key, json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list)) else value])
        return response
