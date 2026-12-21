"""Interface web de listas, campanhas, consentimento e calendario editorial."""

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.views import View
from django.views.generic import FormView, TemplateView

from apps.organizations.mixins import TenantPermissionRequiredMixin
from apps.organizations.permissions import has_permission
from apps.whatsapp.models import WhatsAppTemplate

from . import services
from .forms import (
    CampaignForm,
    ConsentForm,
    ContentItemForm,
    ListMemberForm,
    MarketingListForm,
    SegmentForm,
)
from .models import Campaign, ContentItem, MarketingList


class MarketingHomeView(TenantPermissionRequiredMixin, TemplateView):
    permission_key = "marketing.view"
    template_name = "marketing/home.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        tenant = self.request.tenant
        context.update(
            breadcrumbs=[{"label": "Dashboard", "url": "/"}, {"label": "Marketing"}],
            back_url="/",
            lists=MarketingList.objects.filter(tenant=tenant).prefetch_related("members")[:50],
            segments=services.Segment.objects.filter(tenant=tenant)[:50],
            campaigns=Campaign.objects.filter(tenant=tenant).select_related("segment", "marketing_list")[:50],
            content_items=ContentItem.objects.filter(tenant=tenant)[:50],
            can_manage_segments=has_permission(self.request.user, "segments.manage", self.request.membership),
            can_manage_campaigns=has_permission(self.request.user, "campaigns.manage", self.request.membership),
            can_manage_content=has_permission(self.request.user, "content.manage", self.request.membership),
            can_manage_consent=has_permission(self.request.user, "consent.manage", self.request.membership),
            can_view_templates=has_permission(self.request.user, "templates.view", self.request.membership),
            consent_form=ConsentForm(tenant=tenant),
            member_form=ListMemberForm(tenant=tenant),
        )
        if context["can_view_templates"]:
            context["templates"] = WhatsAppTemplate.objects.filter(tenant=tenant).order_by("name", "language")[:50]
        return context


class _TenantFormView(TenantPermissionRequiredMixin, FormView):
    form_class = None
    success_message = "Alteracoes guardadas."
    back_url_name = "marketing:home"

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["tenant"] = self.request.tenant
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(
            back_url="/marketing/",
            back_label="Voltar ao marketing",
            breadcrumbs=[
                {"label": "Marketing", "url": "/marketing/"},
                {"label": getattr(self, "page_label", "Novo registo")},
            ],
        )
        return context

    def form_invalid(self, form):
        return self.render_to_response(self.get_context_data(form=form))

    def _service_error(self, exc):
        if isinstance(exc, PermissionDenied):
            raise exc
        if isinstance(exc, ValidationError):
            for error in getattr(exc, "messages", [str(exc)]):
                messages.error(self.request, error)
            return self.form_invalid(self.get_form())
        raise exc


class MarketingListCreateView(_TenantFormView):
    permission_key = "segments.manage"
    form_class = MarketingListForm
    template_name = "marketing/list_form.html"
    page_label = "Nova lista"

    def form_valid(self, form):
        try:
            services.create_list(
                tenant=self.request.tenant,
                actor=self.request.user,
                membership=self.request.membership,
                name=form.cleaned_data["name"],
                description=form.cleaned_data["description"],
            )
        except (ValidationError, PermissionDenied) as exc:
            return self._service_error(exc)
        messages.success(self.request, "Lista criada.")
        return redirect("marketing:home")


class SegmentCreateView(_TenantFormView):
    permission_key = "segments.manage"
    form_class = SegmentForm
    template_name = "marketing/segment_form.html"
    page_label = "Novo segmento"

    def form_valid(self, form):
        try:
            services.create_segment(
                tenant=self.request.tenant,
                actor=self.request.user,
                membership=self.request.membership,
                name=form.cleaned_data["name"],
                description=form.cleaned_data["description"],
                filters=form.cleaned_data["filters_json"],
            )
        except (ValidationError, PermissionDenied) as exc:
            return self._service_error(exc)
        messages.success(self.request, "Segmento criado.")
        return redirect("marketing:home")


class CampaignCreateView(_TenantFormView):
    permission_key = "campaigns.manage"
    form_class = CampaignForm
    template_name = "marketing/campaign_form.html"
    page_label = "Nova campanha"

    def form_valid(self, form):
        data = form.cleaned_data
        try:
            services.create_campaign(
                tenant=self.request.tenant,
                actor=self.request.user,
                membership=self.request.membership,
                name=data["name"],
                channel=data["channel"],
                marketing_list=data.get("marketing_list"),
                segment=data.get("segment"),
                whatsapp_channel=data.get("whatsapp_channel"),
                subject=data.get("subject", ""),
                template_name=data.get("template_name", ""),
                template_language=data.get("template_language", ""),
                content=data["content"],
                scheduled_at=data.get("scheduled_at"),
            )
        except (ValidationError, PermissionDenied) as exc:
            return self._service_error(exc)
        messages.success(self.request, "Campanha criada ou agendada.")
        return redirect("marketing:home")


class ContentItemCreateView(_TenantFormView):
    permission_key = "content.manage"
    form_class = ContentItemForm
    template_name = "marketing/content_form.html"
    page_label = "Novo conteudo"

    def form_valid(self, form):
        data = form.cleaned_data
        try:
            services.create_content_item(
                tenant=self.request.tenant,
                actor=self.request.user,
                membership=self.request.membership,
                title=data["title"],
                body=data["body"],
                channel=data["channel"],
                status=data["status"],
                scheduled_for=data.get("scheduled_for"),
            )
        except (ValidationError, PermissionDenied) as exc:
            return self._service_error(exc)
        messages.success(self.request, "Conteudo editorial guardado.")
        return redirect("marketing:home")


class MarketingListMemberView(TenantPermissionRequiredMixin, View):
    permission_key = "segments.manage"

    def post(self, request):
        form = ListMemberForm(request.POST, tenant=request.tenant)
        if not form.is_valid():
            for error in form.errors.get("__all__", []):
                messages.error(request, error)
            messages.error(request, "Verifica a lista e o contacto seleccionados.")
            return redirect("marketing:home")
        try:
            services.add_list_member(
                tenant=request.tenant,
                actor=request.user,
                membership=request.membership,
                marketing_list=form.cleaned_data["marketing_list"],
                contact=form.cleaned_data["contact"],
            )
        except (ValidationError, PermissionDenied) as exc:
            if isinstance(exc, PermissionDenied):
                raise
            for error in getattr(exc, "messages", [str(exc)]):
                messages.error(request, error)
        else:
            messages.success(request, "Contacto adicionado a lista.")
        return redirect("marketing:home")


class MarketingConsentView(TenantPermissionRequiredMixin, View):
    permission_key = "consent.manage"

    def post(self, request):
        form = ConsentForm(request.POST, tenant=request.tenant)
        if not form.is_valid():
            messages.error(request, "Verifica os dados do consentimento.")
            return redirect("marketing:home")
        try:
            services.set_consent(
                tenant=request.tenant,
                actor=request.user,
                membership=request.membership,
                contact=form.cleaned_data["contact"],
                channel=form.cleaned_data["channel"],
                status=form.cleaned_data["status"],
                source="manual",
            )
        except (ValidationError, PermissionDenied) as exc:
            if isinstance(exc, PermissionDenied):
                raise
            for error in getattr(exc, "messages", [str(exc)]):
                messages.error(request, error)
        else:
            messages.success(request, "Consentimento actualizado.")
        return redirect("marketing:home")


class CampaignActionView(TenantPermissionRequiredMixin, View):
    permission_key = "campaigns.manage"
    http_method_names = ["post"]
    action = ""

    def post(self, request, public_id):
        campaign = get_object_or_404(Campaign.objects.filter(tenant=request.tenant), public_id=public_id)
        try:
            if self.action == "send":
                result = services.send_campaign(
                    tenant=request.tenant,
                    campaign=campaign,
                    actor=request.user,
                    membership=request.membership,
                )
                messages.success(request, f"Despacho concluido: {result.get('sent', 0)} enviados.")
            elif self.action == "cancel":
                services.cancel_campaign(
                    tenant=request.tenant,
                    campaign=campaign,
                    actor=request.user,
                    membership=request.membership,
                    reason=request.POST.get("reason", ""),
                )
                messages.success(request, "Campanha cancelada.")
        except PermissionDenied:
            raise
        except ValidationError as exc:
            for error in getattr(exc, "messages", [str(exc)]):
                messages.error(request, error)
        return redirect("marketing:home")


class CampaignSendView(CampaignActionView):
    action = "send"


class CampaignCancelView(CampaignActionView):
    action = "cancel"


class CampaignReportView(TenantPermissionRequiredMixin, TemplateView):
    permission_key = "marketing.view"
    template_name = "marketing/campaign_report.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        campaign = get_object_or_404(
            Campaign.objects.filter(tenant=self.request.tenant),
            public_id=self.kwargs["public_id"],
        )
        context.update(
            campaign=campaign,
            metrics=services.campaign_metrics(tenant=self.request.tenant, campaign=campaign),
            events=campaign.events.all()[:100],
            back_url="/marketing/",
            back_label="Voltar ao marketing",
            breadcrumbs=[
                {"label": "Marketing", "url": "/marketing/"},
                {"label": campaign.name, "url": f"/marketing/campaigns/{campaign.public_id}/report/"},
                {"label": "Relatorio"},
            ],
        )
        return context


class MarketingUnsubscribeView(View):
    """Cancelamento publico protegido por token assinado e sem dados expostos."""

    template_name = "marketing/unsubscribe.html"

    def get(self, request, token):
        return render(request, self.template_name, {"token": token, "done": False})

    def post(self, request, token):
        try:
            services.unsubscribe_from_token(token)
        except ValidationError as exc:
            return render(
                request,
                self.template_name,
                {"token": token, "done": False, "errors": getattr(exc, "messages", [str(exc)])},
                status=400,
            )
        return render(request, self.template_name, {"token": token, "done": True})
