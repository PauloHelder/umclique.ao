"""Interface web de Appointments & Scheduling (PRD Modulo 06)."""

import secrets
from datetime import datetime, time, timedelta
from urllib.parse import urlencode

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views import View
from django.views.generic import TemplateView

from apps.organizations.mixins import TenantPermissionRequiredMixin
from apps.organizations.permissions import has_permission

from . import google_calendar, google_sync, services
from .forms import (
    AppointmentForm,
    AvailabilityForm,
    CancelAppointmentForm,
    ProfessionalForm,
    RescheduleForm,
    ServiceForm,
)
from .models import (
    Appointment,
    Availability,
    GoogleCalendarConnection,
    Professional,
    ProfessionalCalendar,
    Service,
)

PAGE_SIZE = 25


def _can(request, key: str) -> bool:
    return has_permission(request.user, key, request.membership)


def _validation_messages(exc: ValidationError) -> list[str]:
    return list(getattr(exc, "messages", None) or [str(exc)])


def _tabs_context(request, active_tab: str) -> dict:
    return {
        "active_tab": active_tab,
        "can_view_appointments": _can(request, "appointments.view"),
        "can_manage_appointments": _can(request, "appointments.manage"),
        "can_manage_services": _can(request, "services.manage"),
        "can_manage_professionals": _can(request, "professionals.manage"),
        "can_manage_availability": _can(request, "availability.manage"),
    }


def _render(request, template_name: str, context: dict):
    view_name = request.resolver_match.url_name if request.resolver_match else ""
    parent_by_view = {
        "appointment_create": ("appointments:agenda", "Nova marcação"),
        "service_create": ("appointments:service_list", "Novo serviço"),
        "service_update": ("appointments:service_list", "Editar serviço"),
        "professional_create": ("appointments:professional_list", "Novo profissional"),
        "professional_update": ("appointments:professional_list", "Editar profissional"),
        "availability_create": ("appointments:availability_list", "Nova disponibilidade"),
        "availability_update": ("appointments:availability_list", "Editar disponibilidade"),
    }
    parent_name, page_label = parent_by_view.get(
        view_name, ("appointments:agenda", "Marcações")
    )
    parent_url = reverse(parent_name)
    context.setdefault("back_url", parent_url)
    context.setdefault("back_label", "Voltar")
    context.setdefault(
        "breadcrumbs",
        [
            {"label": "Marcações", "url": reverse("appointments:agenda")},
            {"label": page_label},
        ],
    )
    return render(request, template_name, context)


# --- Agenda -------------------------------------------------------------------


class AgendaView(TenantPermissionRequiredMixin, TemplateView):
    permission_key = "appointments.view"
    template_name = "appointments/agenda.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        request = self.request
        selected_date = parse_date((request.GET.get("date") or "").strip()) or timezone.localdate()
        period = (request.GET.get("view") or "day").strip()
        if period not in ("day", "week"):
            period = "day"
        if period == "week":
            start_date = selected_date - timedelta(days=selected_date.weekday())
            days_count = 7
            step = timedelta(days=7)
        else:
            start_date = selected_date
            days_count = 1
            step = timedelta(days=1)
        end_date_exclusive = start_date + timedelta(days=days_count)
        tz = timezone.get_current_timezone()
        start_dt = timezone.make_aware(datetime.combine(start_date, time.min), tz)
        end_dt = timezone.make_aware(datetime.combine(end_date_exclusive, time.min), tz)

        appointments_qs = (
            Appointment.objects.select_related("contact", "professional", "service")
            .filter(start_at__gte=start_dt, start_at__lt=end_dt)
            .order_by("start_at", "id")
        )
        professionals = list(
            Professional.objects.filter(is_active=True).order_by("full_name", "id")
        )
        raw_professional = (request.GET.get("professional") or "").strip()
        selected_professional = ""
        if raw_professional:
            if raw_professional.isdigit():
                professional_id = int(raw_professional)
                if any(p.pk == professional_id for p in professionals) or Professional.objects.filter(
                    pk=professional_id
                ).exists():
                    selected_professional = str(professional_id)
                    appointments_qs = appointments_qs.filter(professional_id=professional_id)
            else:
                selected_professional = ""
                appointments_qs = appointments_qs.none()

        appointments = list(appointments_qs)
        days = []
        for offset in range(days_count):
            day = start_date + timedelta(days=offset)
            days.append(
                {
                    "date": day,
                    "appointments": [
                        item
                        for item in appointments
                        if timezone.localtime(item.start_at).date() == day
                    ],
                }
            )

        filter_params = {"view": period}
        if selected_professional:
            filter_params["professional"] = selected_professional

        def _period_url(target_date) -> str:
            params = dict(filter_params)
            params["date"] = target_date.isoformat()
            return f"{reverse('appointments:agenda')}?{urlencode(params)}"

        service_filter = (request.GET.get("service") or "").strip()
        if service_filter.isdigit():
            appointments_qs_services = [
                a for a in appointments if str(a.service_id) == service_filter
            ]
            appointments = appointments_qs_services
            for day in days:
                day["appointments"] = [
                    item
                    for item in appointments
                    if timezone.localtime(item.start_at).date() == day["date"]
                ]
            filter_params["service"] = service_filter
        status_filter = (request.GET.get("status") or "").strip()
        if status_filter in Appointment.Status.values:
            appointments = [a for a in appointments if a.status == status_filter]
            for day in days:
                day["appointments"] = [
                    item
                    for item in appointments
                    if timezone.localtime(item.start_at).date() == day["date"]
                ]
            filter_params["status"] = status_filter
        else:
            status_filter = ""
        origin_filter = (request.GET.get("origin") or "").strip()
        if origin_filter in Appointment.Origin.values:
            appointments = [a for a in appointments if a.origin == origin_filter]
            for day in days:
                day["appointments"] = [
                    item
                    for item in appointments
                    if timezone.localtime(item.start_at).date() == day["date"]
                ]
            filter_params["origin"] = origin_filter
        else:
            origin_filter = ""

        context.update(
            _tabs_context(request, "agenda"),
            breadcrumbs=[
                {"label": "Dashboard", "url": reverse("core:home")},
                {"label": "Marcações"},
            ],
            back_url=reverse("core:home"),
            back_label="Voltar ao dashboard",
            period=period,
            selected_date=selected_date,
            start_date=start_date,
            end_date=end_date_exclusive - timedelta(days=1),
            days=days,
            appointments=appointments,
            professionals=professionals,
            selected_professional=selected_professional,
            selected_service=service_filter,
            selected_status=status_filter,
            selected_origin=origin_filter,
            services=list(Service.objects.filter(tenant=request.tenant).order_by("position", "name")),
            status_options=Appointment.Status.choices,
            origin_options=Appointment.Origin.choices,
            can_manage_sync=_can(request, "appointments.manage"),
            prev_url=_period_url(start_date - step),
            next_url=_period_url(start_date + step),
            today_url=_period_url(timezone.localdate()),
            filters=request.GET,
            query_string="",
        )
        return context


# --- Marcacoes ----------------------------------------------------------------


class AppointmentCreateView(TenantPermissionRequiredMixin, View):
    permission_key = "appointments.manage"

    def _render(self, request, form):
        return _render(
            request,
            "appointments/appointment_form.html",
            {"form": form, **_tabs_context(request, "agenda")},
        )

    def get(self, request):
        initial = {}
        for key in ("contact", "professional", "service"):
            value = (request.GET.get(key) or "").strip()
            if value.isdigit():
                initial[key] = int(value)
        return self._render(request, AppointmentForm(tenant=request.tenant, initial=initial))

    def post(self, request):
        form = AppointmentForm(request.POST, tenant=request.tenant)
        if not form.is_valid():
            return self._render(request, form)
        data = form.cleaned_data
        try:
            appointment = services.create_appointment(
                tenant=request.tenant,
                actor=request.user,
                membership=request.membership,
                contact=data["contact"],
                professional=data["professional"],
                service=data["service"],
                start_at=data["start_at"],
                notes=data["notes"],
            )
        except ValidationError as exc:
            for error in _validation_messages(exc):
                form.add_error(None, error)
            return self._render(request, form)
        messages.success(request, "Marcacao criada.")
        return redirect("appointments:appointment_detail", public_id=appointment.public_id)


class AppointmentDetailView(TenantPermissionRequiredMixin, TemplateView):
    permission_key = "appointments.view"
    template_name = "appointments/appointment_detail.html"

    def _get_appointment(self, request, public_id):
        return get_object_or_404(
            Appointment.objects.filter(tenant=request.tenant).select_related(
                "contact", "professional__user", "service", "created_by"
            ).prefetch_related("status_history__actor"),
            public_id=public_id,
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        request = self.request
        appointment = self._get_appointment(request, self.kwargs["public_id"])
        can_manage = _can(request, "appointments.manage")
        context.update(
            _tabs_context(request, "agenda"),
            breadcrumbs=[
                {"label": "Marcações", "url": reverse("appointments:agenda")},
                {"label": "Detalhe da marcação"},
            ],
            back_url=reverse("appointments:agenda"),
            back_label="Voltar à agenda",
            appointment=appointment,
            history=list(appointment.status_history.all()),
            reschedule_form=RescheduleForm(
                tenant=request.tenant, appointment=appointment
            ),
            cancel_form=CancelAppointmentForm(),
            can_manage=can_manage,
            can_confirm=can_manage
            and appointment.status
            in (Appointment.Status.REQUESTED, Appointment.Status.RESCHEDULED),
            can_reschedule=can_manage and appointment.is_active,
            can_cancel=can_manage and appointment.is_active,
            can_complete=can_manage and appointment.is_active,
            can_no_show=can_manage and appointment.is_active,
            can_remind=can_manage
            and appointment.is_active
            and appointment.reminder_sent_at is None,
            can_retry_sync=can_manage and appointment.can_retry_google_sync,
            google_settings_url=reverse("appointments:google_settings"),
        )
        return context


class _AppointmentActionView(TenantPermissionRequiredMixin, View):
    permission_key = "appointments.manage"
    http_method_names = ["post"]
    action = ""

    def _appointment(self, request, public_id):
        return get_object_or_404(
            Appointment.objects.filter(tenant=request.tenant), public_id=public_id
        )

    def _redirect(self, appointment):
        return redirect("appointments:appointment_detail", public_id=appointment.public_id)

    def post(self, request, public_id):
        appointment = self._appointment(request, public_id)
        try:
            self.handle(request, appointment)
        except PermissionDenied:
            raise
        except ValidationError as exc:
            for error in _validation_messages(exc):
                messages.error(request, error)
        return self._redirect(appointment)


class AppointmentConfirmView(_AppointmentActionView):
    def handle(self, request, appointment):
        services.confirm_appointment(
            tenant=request.tenant,
            appointment=appointment,
            actor=request.user,
            membership=request.membership,
        )
        messages.success(request, "Marcacao confirmada.")


class AppointmentCancelView(_AppointmentActionView):
    def handle(self, request, appointment):
        reason = (request.POST.get("reason") or "").strip()
        services.cancel_appointment(
            tenant=request.tenant,
            appointment=appointment,
            actor=request.user,
            membership=request.membership,
            reason=reason,
        )
        messages.success(request, "Marcacao cancelada.")


class AppointmentRescheduleView(_AppointmentActionView):
    def handle(self, request, appointment):
        form = RescheduleForm(request.POST, tenant=request.tenant, appointment=appointment)
        if not form.is_valid():
            errors = []
            for field_errors in form.errors.values():
                errors.extend(field_errors)
            raise ValidationError(errors or ["Dados de remarcacao invalidos."])
        data = form.cleaned_data
        services.reschedule_appointment(
            tenant=request.tenant,
            appointment=appointment,
            actor=request.user,
            membership=request.membership,
            start_at=data["start_at"],
            professional=data.get("professional") or None,
            service=data.get("service") or None,
            notes=data.get("notes") if data.get("notes") not in (None, "") else None,
            reason=data.get("reason") or "",
        )
        messages.success(request, "Marcacao remarcada.")


class AppointmentCompleteView(_AppointmentActionView):
    def handle(self, request, appointment):
        services.complete_appointment(
            tenant=request.tenant,
            appointment=appointment,
            actor=request.user,
            membership=request.membership,
        )
        messages.success(request, "Marcacao concluida.")


class AppointmentNoShowView(_AppointmentActionView):
    def handle(self, request, appointment):
        services.mark_no_show(
            tenant=request.tenant,
            appointment=appointment,
            actor=request.user,
            membership=request.membership,
        )
        messages.success(request, "Marcacao marcada como nao comparência.")


class AppointmentRemindView(_AppointmentActionView):
    def handle(self, request, appointment):
        result = services.send_appointment_reminder(
            tenant=request.tenant,
            appointment=appointment,
            actor=request.user,
            membership=request.membership,
        )
        if result.get("skipped") == "already_sent":
            messages.info(request, "O lembrete desta marcacao ja foi enviado.")
        else:
            delivered = [
                label
                for key, label in (("whatsapp", "WhatsApp"), ("email", "email"))
                if result.get(key)
            ]
            if delivered:
                messages.success(
                    request,
                    "Lembrete enviado (" + " e ".join(delivered) + ").",
                )
            else:
                messages.warning(
                    request,
                    "Lembrete processado, mas nenhum canal estava disponivel para o contacto.",
                )


class AppointmentSyncRetryView(_AppointmentActionView):
    def handle(self, request, appointment):
        updated = google_sync.retry_sync(
            tenant=request.tenant,
            appointment=appointment,
            actor=request.user,
            membership=request.membership,
        )
        if updated.sync_status == Appointment.SyncStatus.FAILED:
            messages.warning(
                request,
                "Nova tentativa de sincronização falhou: "
                f"{updated.sync_last_error or 'erro no Google Calendar.'}",
            )
        else:
            messages.success(request, "Sincronização com o Google Calendar concluída.")


# --- Google Calendar (OAuth, associações e estado) ---------------------------


def _google_connection(request):
    return (
        GoogleCalendarConnection.objects.filter(tenant=request.tenant)
        .select_related("connected_by")
        .first()
    )


def _mark_connection_error(connection, exc) -> str:
    message = str(getattr(exc, "message", None) or exc or "Erro no Google Calendar.")[:500]
    connection.status = (
        GoogleCalendarConnection.Status.EXPIRED
        if isinstance(exc, google_calendar.GoogleAuthExpiredError)
        else GoogleCalendarConnection.Status.ERROR
    )
    connection.last_error = message
    connection.save(update_fields=["status", "last_error", "updated_at"])
    return message


class GoogleCalendarSettingsView(TenantPermissionRequiredMixin, TemplateView):
    permission_key = "appointments.view"
    template_name = "appointments/google_settings.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        request = self.request
        connection = _google_connection(request)
        calendars = []
        calendar_error = ""
        if connection is not None:
            if connection.has_credentials and connection.status != GoogleCalendarConnection.Status.DISCONNECTED:
                try:
                    calendars = google_calendar.list_calendars(connection)
                except google_calendar.GoogleCalendarError as exc:
                    calendar_error = _mark_connection_error(connection, exc)
            else:
                calendar_error = "A ligação ao Google Calendar não está autenticada."
        links = list(
            ProfessionalCalendar.objects.filter(tenant=request.tenant)
            .select_related("professional", "connection")
            .order_by("professional__full_name", "id")
        )
        linked_by_calendar: dict[str, list[str]] = {}
        for link in links:
            linked_by_calendar.setdefault(link.google_calendar_id, []).append(
                link.professional.full_name
            )
        for calendar in calendars:
            calendar["linked_professionals"] = linked_by_calendar.get(calendar["id"], [])
            calendar["can_write"] = calendar.get("access_role") in ("owner", "writer")
        professionals = list(
            Professional.objects.filter(tenant=request.tenant, is_active=True).order_by(
                "full_name", "id"
            )
        )
        context.update(
            _tabs_context(request, "google"),
            breadcrumbs=[
                {"label": "Marcações", "url": reverse("appointments:agenda")},
                {"label": "Google Calendar"},
            ],
            back_url=reverse("appointments:agenda"),
            back_label="Voltar à agenda",
            connection=connection,
            calendars=calendars,
            calendar_error=calendar_error,
            links=links,
            professionals=professionals,
            can_manage_google=_can(request, "appointments.manage"),
            simulated=google_calendar.is_simulated(),
            oauth_redirect_uri=google_calendar.callback_url(request),
        )
        return context


class GoogleOAuthStartView(TenantPermissionRequiredMixin, View):
    permission_key = "appointments.manage"

    def get(self, request):
        state = secrets.token_urlsafe(32)
        request.session["google_oauth_state"] = {
            "state": state,
            "tenant_id": request.tenant.pk,
            "user_id": request.user.pk,
        }
        return redirect(google_calendar.build_authorization_url(state=state, request=request))


class GoogleOAuthCallbackView(TenantPermissionRequiredMixin, View):
    permission_key = "appointments.manage"

    def get(self, request):
        stored = request.session.pop("google_oauth_state", None) or {}
        received_state = (request.GET.get("state") or "").strip()
        error = (request.GET.get("error") or "").strip()
        if error:
            messages.error(request, "Autorização Google cancelada ou recusada.")
            return redirect("appointments:google_settings")
        if (
            not stored
            or not received_state
            or not secrets.compare_digest(str(stored.get("state") or ""), received_state)
            or stored.get("tenant_id") != request.tenant.pk
            or stored.get("user_id") != getattr(request.user, "pk", None)
        ):
            messages.error(request, "Pedido de autorização Google inválido ou expirado. Tenta novamente.")
            return redirect("appointments:google_settings")
        code = (request.GET.get("code") or "").strip()
        if not code:
            messages.error(request, "O Google não devolveu código de autorização.")
            return redirect("appointments:google_settings")
        try:
            tokens = google_calendar.exchange_code(
                code=code, redirect_uri=google_calendar.callback_url(request)
            )
        except google_calendar.GoogleCalendarError as exc:
            messages.error(
                request,
                "Não foi possível ligar ao Google Calendar: "
                f"{getattr(exc, 'message', str(exc))}",
            )
            return redirect("appointments:google_settings")
        connection = _google_connection(request)
        if connection is None:
            connection = GoogleCalendarConnection(tenant=request.tenant)
        connection.access_token = tokens.get("access_token", "")
        if tokens.get("refresh_token"):
            connection.refresh_token = tokens["refresh_token"]
        connection.token_expires_at = timezone.now() + timedelta(
            seconds=int(tokens.get("expires_in") or 3600)
        )
        connection.scopes = str(tokens.get("scopes") or "")
        connection.google_account_email = str(tokens.get("email") or "")
        connection.status = GoogleCalendarConnection.Status.CONNECTED
        connection.last_error = ""
        connection.connected_by = request.user
        connection.save()
        messages.success(request, "Google Calendar ligado. Associa explicitamente os calendários aos profissionais.")
        return redirect("appointments:google_settings")


class GoogleCalendarDisconnectView(TenantPermissionRequiredMixin, View):
    permission_key = "appointments.manage"
    http_method_names = ["post"]

    def post(self, request):
        connection = _google_connection(request)
        if connection is not None:
            google_calendar.revoke(connection)
            connection.access_token = ""
            connection.refresh_token = ""
            connection.token_expires_at = None
            connection.status = GoogleCalendarConnection.Status.DISCONNECTED
            connection.last_error = ""
            connection.save(
                update_fields=[
                    "access_token_encrypted",
                    "refresh_token_encrypted",
                    "token_expires_at",
                    "status",
                    "last_error",
                    "updated_at",
                ]
            )
            messages.success(request, "Ligação ao Google Calendar desligada e credenciais removidas.")
        return redirect("appointments:google_settings")


class GoogleCalendarTestView(TenantPermissionRequiredMixin, View):
    permission_key = "appointments.manage"
    http_method_names = ["post"]

    def post(self, request):
        connection = _google_connection(request)
        if connection is None or not connection.has_credentials:
            messages.error(request, "Não existe uma ligação autenticada ao Google Calendar.")
            return redirect("appointments:google_settings")
        try:
            google_calendar.list_calendars(connection)
        except google_calendar.GoogleCalendarError as exc:
            messages.error(
                request,
                "Teste de ligação falhou: " + _mark_connection_error(connection, exc),
            )
        else:
            connection.status = GoogleCalendarConnection.Status.CONNECTED
            connection.last_error = ""
            connection.last_success_at = timezone.now()
            connection.save(update_fields=["status", "last_error", "last_success_at", "updated_at"])
            messages.success(request, "Ligação ao Google Calendar verificada com sucesso.")
        return redirect("appointments:google_settings")


class GoogleCalendarAssociateView(TenantPermissionRequiredMixin, View):
    permission_key = "appointments.manage"
    http_method_names = ["post"]

    def post(self, request):
        connection = _google_connection(request)
        if connection is None or not connection.has_credentials:
            messages.error(request, "Liga primeiro o Google Calendar da organização.")
            return redirect("appointments:google_settings")
        raw_professional = (request.POST.get("professional") or "").strip()
        calendar_id = (request.POST.get("google_calendar_id") or "").strip()
        professional = (
            Professional.objects.filter(
                tenant=request.tenant, pk=int(raw_professional), is_active=True
            ).first()
            if raw_professional.isdigit()
            else None
        )
        if professional is None:
            messages.error(request, "Selecciona um profissional activo.")
            return redirect("appointments:google_settings")
        if not calendar_id:
            messages.error(request, "Selecciona um calendário Google.")
            return redirect("appointments:google_settings")
        try:
            calendars = google_calendar.list_calendars(connection)
        except google_calendar.GoogleCalendarError as exc:
            messages.error(request, _mark_connection_error(connection, exc))
            return redirect("appointments:google_settings")
        calendar = next((item for item in calendars if item.get("id") == calendar_id), None)
        if calendar is None:
            messages.error(request, "Calendário Google não encontrado na conta ligada.")
            return redirect("appointments:google_settings")
        if calendar.get("access_role") not in ("owner", "writer"):
            messages.error(
                request,
                "Este calendário é apenas de leitura; não pode ser usado para escrever marcações.",
            )
            return redirect("appointments:google_settings")
        ProfessionalCalendar.objects.update_or_create(
            tenant=request.tenant,
            professional=professional,
            google_calendar_id=calendar_id,
            defaults={
                "connection": connection,
                "summary": str(calendar.get("summary") or "")[:200],
                "timezone": str(calendar.get("timezone") or "")[:80],
                "access_role": str(calendar.get("access_role") or "")[:40],
                "is_active": True,
            },
        )
        messages.success(
            request,
            f"Calendário «{calendar.get('summary') or calendar_id}» associado a {professional.full_name}.",
        )
        return redirect("appointments:google_settings")


class GoogleCalendarAssociationRemoveView(TenantPermissionRequiredMixin, View):
    permission_key = "appointments.manage"
    http_method_names = ["post"]

    def post(self, request, pk):
        link = get_object_or_404(
            ProfessionalCalendar.objects.filter(tenant=request.tenant), pk=pk
        )
        label = link.summary or link.google_calendar_id
        link.delete()
        messages.success(request, f"Associação ao calendário «{label}» removida.")
        return redirect("appointments:google_settings")


# --- Servicos -----------------------------------------------------------------


def _render_service_form(request, form, *, is_edit: bool, service=None):
    return _render(
        request,
        "appointments/service_form.html",
        {
            "form": form,
            "is_edit": is_edit,
            "service": service,
            **_tabs_context(request, "services"),
        },
    )


class ServiceListView(TenantPermissionRequiredMixin, TemplateView):
    permission_key = "appointments.view"
    template_name = "appointments/service_list.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(
            _tabs_context(self.request, "services"),
            breadcrumbs=[
                {"label": "Marcações", "url": reverse("appointments:agenda")},
                {"label": "Serviços"},
            ],
            back_url=reverse("appointments:agenda"),
            back_label="Voltar à agenda",
            services=list(Service.objects.all().order_by("position", "name", "id")),
        )
        return context


class ServiceCreateView(TenantPermissionRequiredMixin, View):
    permission_key = "services.manage"

    def get(self, request):
        return _render_service_form(request, ServiceForm(), is_edit=False)

    def post(self, request):
        form = ServiceForm(request.POST)
        if not form.is_valid():
            return _render_service_form(request, form, is_edit=False)
        data = form.cleaned_data
        try:
            services.create_service(
                tenant=request.tenant,
                actor=request.user,
                membership=request.membership,
                name=data["name"],
                description=data["description"],
                duration_minutes=data["duration_minutes"],
                price=data["price"],
                is_active=data["is_active"],
                position=data["position"],
            )
        except ValidationError as exc:
            for error in _validation_messages(exc):
                form.add_error(None, error)
            return _render_service_form(request, form, is_edit=False)
        messages.success(request, "Servico criado.")
        return redirect("appointments:service_list")


class ServiceUpdateView(TenantPermissionRequiredMixin, View):
    permission_key = "services.manage"

    def _service(self, pk):
        return get_object_or_404(Service.objects, pk=pk)

    def get(self, request, pk):
        service = self._service(pk)
        return _render_service_form(
            request, ServiceForm(service=service), is_edit=True, service=service
        )

    def post(self, request, pk):
        service = self._service(pk)
        form = ServiceForm(request.POST, service=service)
        if not form.is_valid():
            return _render_service_form(request, form, is_edit=True, service=service)
        data = form.cleaned_data
        try:
            services.update_service(
                tenant=request.tenant,
                service=service,
                actor=request.user,
                membership=request.membership,
                name=data["name"],
                description=data["description"],
                duration_minutes=data["duration_minutes"],
                price=data["price"],
                is_active=data["is_active"],
                position=data["position"],
            )
        except ValidationError as exc:
            for error in _validation_messages(exc):
                form.add_error(None, error)
            return _render_service_form(request, form, is_edit=True, service=service)
        messages.success(request, "Servico actualizado.")
        return redirect("appointments:service_list")


class ServiceDeleteView(TenantPermissionRequiredMixin, View):
    permission_key = "services.manage"
    http_method_names = ["post"]

    def post(self, request, pk):
        service = get_object_or_404(Service.objects, pk=pk)
        try:
            services.delete_service(
                tenant=request.tenant,
                service=service,
                actor=request.user,
                membership=request.membership,
            )
        except ValidationError as exc:
            for error in _validation_messages(exc):
                messages.error(request, error)
        else:
            messages.success(request, "Servico eliminado.")
        return redirect("appointments:service_list")


# --- Profissionais ------------------------------------------------------------


def _render_professional_form(request, form, *, is_edit: bool, professional=None):
    return _render(
        request,
        "appointments/professional_form.html",
        {
            "form": form,
            "is_edit": is_edit,
            "professional": professional,
            **_tabs_context(request, "professionals"),
        },
    )


class ProfessionalListView(TenantPermissionRequiredMixin, TemplateView):
    permission_key = "appointments.view"
    template_name = "appointments/professional_list.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(
            _tabs_context(self.request, "professionals"),
            breadcrumbs=[
                {"label": "Marcações", "url": reverse("appointments:agenda")},
                {"label": "Profissionais"},
            ],
            back_url=reverse("appointments:agenda"),
            back_label="Voltar à agenda",
            professionals=list(
                Professional.objects.select_related("user").order_by("full_name", "id")
            ),
        )
        return context


class ProfessionalCreateView(TenantPermissionRequiredMixin, View):
    permission_key = "professionals.manage"

    def get(self, request):
        return _render_professional_form(
            request, ProfessionalForm(tenant=request.tenant), is_edit=False
        )

    def post(self, request):
        form = ProfessionalForm(request.POST, tenant=request.tenant)
        if not form.is_valid():
            return _render_professional_form(request, form, is_edit=False)
        data = form.cleaned_data
        try:
            services.create_professional(
                tenant=request.tenant,
                actor=request.user,
                membership=request.membership,
                full_name=data["full_name"],
                specialty=data["specialty"],
                email=data["email"],
                phone=data["phone"],
                user=data["user"],
                is_active=data["is_active"],
            )
        except ValidationError as exc:
            for error in _validation_messages(exc):
                form.add_error(None, error)
            return _render_professional_form(request, form, is_edit=False)
        messages.success(request, "Profissional criado.")
        return redirect("appointments:professional_list")


class ProfessionalUpdateView(TenantPermissionRequiredMixin, View):
    permission_key = "professionals.manage"

    def _professional(self, pk):
        return get_object_or_404(Professional.objects, pk=pk)

    def get(self, request, pk):
        professional = self._professional(pk)
        return _render_professional_form(
            request,
            ProfessionalForm(tenant=request.tenant, professional=professional),
            is_edit=True,
            professional=professional,
        )

    def post(self, request, pk):
        professional = self._professional(pk)
        form = ProfessionalForm(
            request.POST, tenant=request.tenant, professional=professional
        )
        if not form.is_valid():
            return _render_professional_form(
                request, form, is_edit=True, professional=professional
            )
        data = form.cleaned_data
        try:
            services.update_professional(
                tenant=request.tenant,
                professional=professional,
                actor=request.user,
                membership=request.membership,
                full_name=data["full_name"],
                specialty=data["specialty"],
                email=data["email"],
                phone=data["phone"],
                user=data["user"],
                is_active=data["is_active"],
            )
        except ValidationError as exc:
            for error in _validation_messages(exc):
                form.add_error(None, error)
            return _render_professional_form(
                request, form, is_edit=True, professional=professional
            )
        messages.success(request, "Profissional actualizado.")
        return redirect("appointments:professional_list")


class ProfessionalDeleteView(TenantPermissionRequiredMixin, View):
    permission_key = "professionals.manage"
    http_method_names = ["post"]

    def post(self, request, pk):
        professional = get_object_or_404(Professional.objects, pk=pk)
        try:
            services.delete_professional(
                tenant=request.tenant,
                professional=professional,
                actor=request.user,
                membership=request.membership,
            )
        except ValidationError as exc:
            for error in _validation_messages(exc):
                messages.error(request, error)
        else:
            messages.success(request, "Profissional eliminado.")
        return redirect("appointments:professional_list")


# --- Disponibilidade ----------------------------------------------------------


def _render_availability_form(request, form, *, is_edit: bool, availability=None):
    return _render(
        request,
        "appointments/availability_form.html",
        {
            "form": form,
            "is_edit": is_edit,
            "availability": availability,
            **_tabs_context(request, "availability"),
        },
    )


class AvailabilityListView(TenantPermissionRequiredMixin, TemplateView):
    permission_key = "appointments.view"
    template_name = "appointments/availability_list.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        request = self.request
        queryset = Availability.objects.select_related("professional").order_by(
            "professional__full_name", "weekday", "start_time", "id"
        )
        raw_professional = (request.GET.get("professional") or "").strip()
        if raw_professional.isdigit():
            queryset = queryset.filter(professional_id=int(raw_professional))
        context.update(
            _tabs_context(request, "availability"),
            breadcrumbs=[
                {"label": "Marcações", "url": reverse("appointments:agenda")},
                {"label": "Disponibilidade"},
            ],
            back_url=reverse("appointments:agenda"),
            back_label="Voltar à agenda",
            availabilities=list(queryset),
            professionals=list(Professional.objects.order_by("full_name", "id")),
            selected_professional=raw_professional if raw_professional.isdigit() else "",
            filters=request.GET,
        )
        return context


class AvailabilityCreateView(TenantPermissionRequiredMixin, View):
    permission_key = "availability.manage"

    def get(self, request):
        initial = {}
        raw_professional = (request.GET.get("professional") or "").strip()
        if raw_professional.isdigit():
            initial["professional"] = int(raw_professional)
        return _render_availability_form(
            request,
            AvailabilityForm(tenant=request.tenant, initial=initial),
            is_edit=False,
        )

    def post(self, request):
        form = AvailabilityForm(request.POST, tenant=request.tenant)
        if not form.is_valid():
            return _render_availability_form(request, form, is_edit=False)
        data = form.cleaned_data
        try:
            services.create_availability(
                tenant=request.tenant,
                actor=request.user,
                membership=request.membership,
                professional=data["professional"],
                weekday=data["weekday"],
                start_time=data["start_time"],
                end_time=data["end_time"],
                valid_from=data["valid_from"],
                valid_to=data["valid_to"],
                is_active=data["is_active"],
            )
        except ValidationError as exc:
            for error in _validation_messages(exc):
                form.add_error(None, error)
            return _render_availability_form(request, form, is_edit=False)
        messages.success(request, "Disponibilidade criada.")
        return redirect("appointments:availability_list")


class AvailabilityUpdateView(TenantPermissionRequiredMixin, View):
    permission_key = "availability.manage"

    def _availability(self, pk):
        return get_object_or_404(Availability.objects, pk=pk)

    def get(self, request, pk):
        availability = self._availability(pk)
        return _render_availability_form(
            request,
            AvailabilityForm(tenant=request.tenant, availability=availability),
            is_edit=True,
            availability=availability,
        )

    def post(self, request, pk):
        availability = self._availability(pk)
        form = AvailabilityForm(
            request.POST, tenant=request.tenant, availability=availability
        )
        if not form.is_valid():
            return _render_availability_form(
                request, form, is_edit=True, availability=availability
            )
        data = form.cleaned_data
        try:
            services.update_availability(
                tenant=request.tenant,
                availability=availability,
                actor=request.user,
                membership=request.membership,
                professional=data["professional"],
                weekday=data["weekday"],
                start_time=data["start_time"],
                end_time=data["end_time"],
                valid_from=data["valid_from"],
                valid_to=data["valid_to"],
                is_active=data["is_active"],
            )
        except ValidationError as exc:
            for error in _validation_messages(exc):
                form.add_error(None, error)
            return _render_availability_form(
                request, form, is_edit=True, availability=availability
            )
        messages.success(request, "Disponibilidade actualizada.")
        return redirect("appointments:availability_list")


class AvailabilityDeleteView(TenantPermissionRequiredMixin, View):
    permission_key = "availability.manage"
    http_method_names = ["post"]

    def post(self, request, pk):
        availability = get_object_or_404(Availability.objects, pk=pk)
        try:
            services.delete_availability(
                tenant=request.tenant,
                availability=availability,
                actor=request.user,
                membership=request.membership,
            )
        except ValidationError as exc:
            for error in _validation_messages(exc):
                messages.error(request, error)
        else:
            messages.success(request, "Disponibilidade eliminada.")
        return redirect("appointments:availability_list")
