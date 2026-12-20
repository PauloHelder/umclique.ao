"""WhatsApp Management — interface web (canais, templates, eventos e custos)."""

from datetime import timedelta

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views import View
from django.views.generic import ListView, TemplateView

from apps.organizations.mixins import MembershipRequiredMixin, TenantPermissionRequiredMixin
from apps.organizations.permissions import has_permission

from . import services
from .forms import ChannelForm
from .models import Channel, Message, WebhookEvent, WhatsAppAccount, WhatsAppTemplate
from .providers import ProviderError, ProviderUnsupportedError

PAGE_SIZE = 25


def _can(request, key: str) -> bool:
    return has_permission(request.user, key, request.membership)


def _query_string(request) -> str:
    params = request.GET.copy()
    params.pop("page", None)
    return params.urlencode()


def _tab_context(request, active: str) -> dict:
    return {
        "active_tab": active,
        "can_view_channels": _can(request, "channels.view"),
        "can_manage_channels": _can(request, "channels.manage"),
        "can_view_templates": _can(request, "templates.view"),
        "can_manage_templates": _can(request, "templates.manage"),
        "can_view_costs": _can(request, "whatsapp.costs.view"),
    }


class IndexView(MembershipRequiredMixin, View):
    """Entrada do módulo: encaminha para a primeira secção permitida."""

    def get(self, request):
        if _can(request, "channels.view"):
            return redirect("whatsapp:channel_list")
        if _can(request, "templates.view"):
            return redirect("whatsapp:template_list")
        if _can(request, "whatsapp.costs.view"):
            return redirect("whatsapp:costs")
        raise PermissionDenied


# --- Canais -----------------------------------------------------------------


def _channel_queryset():
    return Channel.objects.filter(type=Channel.Type.WHATSAPP).select_related("whatsapp_account")


def _channel_for(request, public_id):
    return get_object_or_404(_channel_queryset(), public_id=public_id)


class ChannelListView(TenantPermissionRequiredMixin, ListView):
    permission_key = "channels.view"
    template_name = "whatsapp/channels/list.html"
    context_object_name = "channels"
    paginate_by = PAGE_SIZE

    def get_queryset(self):
        qs = _channel_queryset().order_by("name", "id")
        status = self.request.GET.get("status", "").strip()
        if status:
            qs = qs.filter(status=status)
        return qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        request = self.request
        context.update(
            filters=request.GET,
            query_string=_query_string(request),
            statuses=Channel.Status.choices,
            **_tab_context(request, "channels"),
        )
        return context


class ChannelCreateView(TenantPermissionRequiredMixin, View):
    permission_key = "channels.manage"
    template_name = "whatsapp/channels/form.html"

    def _render(self, request, form):
        return render(
            request,
            self.template_name,
            {"form": form, "is_edit": False, **_tab_context(request, "channels")},
        )

    def get(self, request):
        return self._render(request, ChannelForm())

    def post(self, request):
        form = ChannelForm(request.POST)
        if form.is_valid():
            data = form.channel_data()
            try:
                channel = services.create_channel(tenant=request.tenant, **data)
            except ValidationError as exc:
                form.add_error(None, " ".join(exc.messages))
            else:
                messages.success(
                    request,
                    f"Canal «{channel.name}» criado. Testa a ligação após configurar o webhook.",
                )
                return redirect("whatsapp:channel_list")
        return self._render(request, form)


class ChannelUpdateView(TenantPermissionRequiredMixin, View):
    permission_key = "channels.manage"
    template_name = "whatsapp/channels/form.html"

    def _render(self, request, channel, form):
        return render(
            request,
            self.template_name,
            {
                "form": form,
                "channel": channel,
                "is_edit": True,
                **_tab_context(request, "channels"),
            },
        )

    def get(self, request, public_id):
        channel = _channel_for(request, public_id)
        return self._render(request, channel, ChannelForm(channel=channel))

    def post(self, request, public_id):
        channel = _channel_for(request, public_id)
        form = ChannelForm(request.POST, channel=channel)
        if form.is_valid():
            data = form.channel_data()
            token = data.pop("token", "")
            webhook_secret = data.pop("webhook_secret", "")
            data.pop("provider", None)
            try:
                services.update_channel(
                    tenant=request.tenant,
                    channel=channel,
                    token=token or None,
                    webhook_secret=webhook_secret or None,
                    **data,
                )
            except ValidationError as exc:
                form.add_error(None, " ".join(exc.messages))
            else:
                messages.success(request, "Canal actualizado.")
                return redirect("whatsapp:channel_list")
        return self._render(request, channel, form)


class ChannelSyncView(TenantPermissionRequiredMixin, View):
    permission_key = "channels.manage"
    http_method_names = ["post"]

    def post(self, request, public_id):
        channel = _channel_for(request, public_id)
        try:
            result = services.sync_channel_status(tenant=request.tenant, channel=channel)
        except ProviderError as exc:
            messages.error(request, f"Não foi possível sincronizar o canal: {exc.message}")
        else:
            messages.success(
                request,
                f"Estado do canal actualizado ({result.status}).",
            )
        return redirect("whatsapp:channel_list")


class ChannelToggleView(TenantPermissionRequiredMixin, View):
    permission_key = "channels.manage"
    http_method_names = ["post"]

    def post(self, request, public_id):
        channel = _channel_for(request, public_id)
        active = not channel.is_active
        services.set_channel_active(tenant=request.tenant, channel=channel, active=active)
        messages.success(
            request,
            f"Canal «{channel.name}» {'activado' if active else 'desactivado'}.",
        )
        return redirect("whatsapp:channel_list")


# --- Templates --------------------------------------------------------------


class TemplateListView(TenantPermissionRequiredMixin, ListView):
    permission_key = "templates.view"
    template_name = "whatsapp/templates/list.html"
    context_object_name = "templates"
    paginate_by = PAGE_SIZE

    def get_queryset(self):
        qs = WhatsAppTemplate.objects.select_related("whatsapp_account__channel").order_by(
            "name", "language", "id"
        )
        status = self.request.GET.get("status", "").strip()
        if status:
            qs = qs.filter(status=status)
        account = self.request.GET.get("account", "").strip()
        if account.isdigit():
            qs = qs.filter(whatsapp_account_id=int(account))
        return qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        request = self.request
        context.update(
            filters=request.GET,
            query_string=_query_string(request),
            statuses=WhatsAppTemplate.Status.choices,
            meta_channels=Channel.objects.filter(
                type=Channel.Type.WHATSAPP,
                is_active=True,
                whatsapp_account__provider=WhatsAppAccount.Provider.META_CLOUD,
            )
            .select_related("whatsapp_account")
            .order_by("name"),
            **_tab_context(request, "templates"),
        )
        return context


class TemplateSyncView(TenantPermissionRequiredMixin, View):
    permission_key = "templates.manage"
    http_method_names = ["post"]

    def post(self, request, public_id):
        channel = _channel_for(request, public_id)
        try:
            result = services.sync_templates(tenant=request.tenant, channel=channel)
        except ProviderUnsupportedError as exc:
            messages.error(request, exc.message)
        except ProviderError as exc:
            messages.error(request, f"Não foi possível sincronizar templates: {exc.message}")
        else:
            messages.success(
                request,
                f"Templates sincronizados: {result['total']} no total "
                f"({result['created']} novos, {result['updated']} actualizados).",
            )
        return redirect("whatsapp:template_list")


# --- Eventos / logs e custos ------------------------------------------------


class WebhookEventListView(TenantPermissionRequiredMixin, ListView):
    permission_key = "channels.view"
    template_name = "whatsapp/events/list.html"
    context_object_name = "events"
    paginate_by = PAGE_SIZE

    def get_queryset(self):
        # WebhookEvent não tem gestor com âmbito de tenant (é recebido antes de o resolver):
        # o filtro explícito por tenant é obrigatório.
        qs = WebhookEvent.objects.filter(tenant=self.request.tenant).select_related("channel")
        status = self.request.GET.get("status", "").strip()
        if status:
            qs = qs.filter(process_status=status)
        provider = self.request.GET.get("provider", "").strip()
        if provider:
            qs = qs.filter(provider=provider)
        return qs.order_by("-received_at", "-id")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        request = self.request
        context.update(
            filters=request.GET,
            query_string=_query_string(request),
            statuses=WebhookEvent.ProcessStatus.choices,
            providers=WebhookEvent.Provider.choices,
            failed_count=WebhookEvent.objects.filter(
                tenant=request.tenant, process_status=WebhookEvent.ProcessStatus.FAILED
            ).count(),
            **_tab_context(request, "events"),
        )
        return context


class CostsView(TenantPermissionRequiredMixin, TemplateView):
    permission_key = "whatsapp.costs.view"
    template_name = "whatsapp/costs/list.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        request = self.request
        since = timezone.now() - timedelta(days=30)
        rows = (
            Message.objects.filter(direction=Message.Direction.OUTBOUND, created_at__gte=since)
            .values(
                "conversation__channel__name",
                "conversation__channel__whatsapp_account__provider",
                "message_type",
            )
            .annotate(total=Count("id"))
            .order_by(
                "conversation__channel__name",
                "conversation__channel__whatsapp_account__provider",
                "message_type",
            )
        )
        labels = dict(Message.MessageType.choices)
        provider_labels = dict(WhatsAppAccount.Provider.choices)
        usage_rows = [
            {
                "channel": row["conversation__channel__name"],
                "provider": provider_labels.get(
                    row["conversation__channel__whatsapp_account__provider"],
                    row["conversation__channel__whatsapp_account__provider"],
                ),
                "message_type": labels.get(row["message_type"], row["message_type"]),
                "total": row["total"],
            }
            for row in rows
        ]
        context.update(
            usage_rows=usage_rows,
            total_messages=sum(row["total"] for row in usage_rows),
            window_days=30,
            **_tab_context(request, "costs"),
        )
        return context
