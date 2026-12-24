from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.core.exceptions import ValidationError as DjangoValidationError
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.views.generic import FormView, TemplateView, View

from apps.accounts.models import User
from apps.billing import services as billing_services
from apps.billing.models import Payment, Plan, Subscription
from apps.organizations.models import Organization
from apps.whatsapp.models import Channel

from . import services
from .forms import (
    ManualSubscriptionActivationForm,
    PlatformPlanEditForm,
    PlatformUserCreateForm,
)


class PlatformAdminRequiredMixin(LoginRequiredMixin):
    page_label = "Plataforma"

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated or not request.user.is_platform_admin:
            raise PermissionDenied('Apenas superadministrador.')
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.setdefault(
            "back_url",
            reverse("platform_admin:dashboard") if self.page_label != "Plataforma" else "/",
        )
        context.setdefault(
            "back_label",
            "Voltar à plataforma" if self.page_label != "Plataforma" else "Voltar à aplicação",
        )
        context.setdefault(
            "breadcrumbs",
            [
                {"label": "Plataforma", "url": reverse("platform_admin:dashboard")},
                {"label": self.page_label},
            ]
            if self.page_label != "Plataforma"
            else [{"label": "Plataforma"}],
        )
        return context


class PlatformDashboardView(PlatformAdminRequiredMixin, TemplateView):
    page_label = "Plataforma"
    template_name = 'platform_admin/dashboard.html'
    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['metrics'] = services.global_metrics(actor=self.request.user)
        return ctx


class PlatformOrganizationsView(PlatformAdminRequiredMixin, TemplateView):
    page_label = "Organizações"
    template_name = 'platform_admin/organizations.html'
    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        organizations = services.list_organizations(actor=self.request.user)
        # Subscrição mais recente de cada organização (mostra o plano actual e
        # torna visível a atribuição manual de planos).
        subscriptions = (
            Subscription.objects.unscoped()
            .select_related("plan")
            .filter(organization__in=organizations)
            .order_by("-created_at", "-id")
        )
        latest_by_org = {}
        for subscription in subscriptions:
            latest_by_org.setdefault(subscription.organization_id, subscription)
        for organization in organizations:
            organization.current_subscription = latest_by_org.get(organization.pk)
        ctx['organizations'] = organizations
        return ctx


class PlatformOrganizationStatusView(PlatformAdminRequiredMixin, View):
    def post(self, request, public_id):
        org = get_object_or_404(Organization._base_manager.select_related('tenant'), public_id=public_id)
        services.update_organization_status(actor=request.user, organization=org, status=request.POST.get('status'), reason=request.POST.get('reason',''), ip_address=request.META.get('REMOTE_ADDR'))
        return redirect('platform_admin:organizations')


class PlatformSubscriptionActivateView(PlatformAdminRequiredMixin, FormView):
    page_label = "Activar subscrição"
    form_class = ManualSubscriptionActivationForm
    template_name = "platform_admin/subscription_form.html"

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["initial"] = {**kwargs.get("initial", {}), "start_at": timezone.localtime()}
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["organization"] = get_object_or_404(
            Organization._base_manager, public_id=self.kwargs["public_id"]
        )
        return context

    def form_valid(self, form):
        organization = get_object_or_404(
            Organization._base_manager.select_related("tenant"),
            public_id=self.kwargs["public_id"],
        )
        try:
            billing_services.activate_subscription_manual(
                tenant=organization.tenant,
                actor=self.request.user,
                plan=form.cleaned_data["plan"],
                organization=organization,
                billing_cycle=form.cleaned_data["billing_cycle"],
                start_at=form.cleaned_data["start_at"],
                end_at=form.cleaned_data["end_at"],
                notes=form.cleaned_data["notes"],
            )
        except DjangoValidationError as exc:
            for error in getattr(exc, "messages", [str(exc)]):
                form.add_error(None, error)
            return self.form_invalid(form)
        messages.success(self.request, "Subscrição manual activada e auditada.")
        return redirect("platform_admin:organizations")


class PlatformUsersView(PlatformAdminRequiredMixin, TemplateView):
    page_label = "Utilizadores"
    template_name = 'platform_admin/users.html'
    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['users'] = services.list_users(actor=self.request.user, q=self.request.GET.get('q',''))
        ctx['q'] = self.request.GET.get('q','')
        return ctx


class PlatformUserCreateView(PlatformAdminRequiredMixin, FormView):
    """Novo utilizador (PRD Módulo 02 — gestão de utilizadores)."""

    page_label = "Novo utilizador"
    form_class = PlatformUserCreateForm
    template_name = "platform_admin/user_form.html"

    def form_valid(self, form):
        try:
            services.create_user(
                actor=self.request.user,
                email=form.cleaned_data["email"],
                full_name=form.cleaned_data["full_name"],
                password=form.cleaned_data["password"],
                organization=form.cleaned_data.get("organization"),
                role_key=form.cleaned_data.get("role") or "agent",
                ip_address=self.request.META.get("REMOTE_ADDR"),
            )
        except DjangoValidationError as exc:
            for error in getattr(exc, "messages", [str(exc)]):
                form.add_error(None, error)
            return self.form_invalid(form)
        messages.success(self.request, "Utilizador criado.")
        return redirect("platform_admin:users")


class PlatformUserStatusView(PlatformAdminRequiredMixin, View):
    def post(self, request, public_id):
        user = get_object_or_404(User, public_id=public_id)
        is_active = request.POST.get('is_active') == '1'
        services.update_user_status(actor=request.user, user=user, is_active=is_active, ip_address=request.META.get('REMOTE_ADDR'))
        return redirect('platform_admin:users')


class PlatformUserCustomerSuccessView(PlatformAdminRequiredMixin, View):
    def post(self, request, public_id):
        user = get_object_or_404(User, public_id=public_id)
        enabled = request.POST.get("is_customer_success_staff") == "1"
        services.update_user_status(
            actor=request.user,
            user=user,
            is_customer_success_staff=enabled,
            ip_address=request.META.get("REMOTE_ADDR"),
        )
        return redirect("platform_admin:users")


class PlatformPlansView(PlatformAdminRequiredMixin, TemplateView):
    page_label = "Planos"
    template_name = 'platform_admin/plans.html'
    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['plans'] = services.list_plans(actor=self.request.user)
        return ctx


class PlatformPlanEditView(PlatformAdminRequiredMixin, FormView):
    """Edi��o de pre�os, limites e funcionalidades de um plano (auditada)."""

    page_label = "Editar plano"
    form_class = PlatformPlanEditForm
    template_name = "platform_admin/plan_form.html"

    def get_plan(self):
        return get_object_or_404(Plan, public_id=self.kwargs["public_id"])

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["plan"] = self.get_plan()
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["plan_obj"] = self.get_plan()
        return context

    def form_valid(self, form):
        plan = self.get_plan()
        data = form.cleaned_data
        try:
            services.update_plan(
                actor=self.request.user,
                plan=plan,
                name=data["name"],
                description=data.get("description") or "",
                price_monthly=data["price_monthly"],
                price_annual=data["price_annual"],
                currency=data["currency"],
                trial_days=data["trial_days"],
                is_active=bool(data.get("is_active")),
                is_public=bool(data.get("is_public")),
                limits=data["limits"],
                features=data["features"],
            )
        except DjangoValidationError as exc:
            for error in getattr(exc, "messages", [str(exc)]):
                form.add_error(None, error)
            return self.form_invalid(form)
        messages.success(self.request, "Plano actualizado e auditado.")
        return redirect("platform_admin:plans")


class PlatformPlanToggleView(PlatformAdminRequiredMixin, View):
    def post(self, request, public_id):
        plan = get_object_or_404(Plan, public_id=public_id)
        services.update_plan(actor=request.user, plan=plan, is_active=(request.POST.get('is_active') == '1'))
        return redirect('platform_admin:plans')


class PlatformChannelsView(PlatformAdminRequiredMixin, TemplateView):
    page_label = "Canais"
    template_name = 'platform_admin/channels.html'
    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['channels'] = services.list_channels(actor=self.request.user)
        return ctx


class PlatformChannelStatusView(PlatformAdminRequiredMixin, View):
    def post(self, request, public_id):
        channel = get_object_or_404(Channel.objects.unscoped().select_related('tenant'), public_id=public_id)
        services.update_channel_status(actor=request.user, channel=channel, status=request.POST.get('status'), ip_address=request.META.get('REMOTE_ADDR'))
        return redirect('platform_admin:channels')


class PlatformUsageView(PlatformAdminRequiredMixin, TemplateView):
    page_label = "Utilização"
    template_name = 'platform_admin/usage.html'
    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['usage_rows'] = services.usage_overview(actor=self.request.user)
        return ctx


class PlatformAuditLogsView(PlatformAdminRequiredMixin, TemplateView):
    page_label = "Auditoria"
    template_name = 'platform_admin/audit_logs.html'
    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['logs'] = services.list_audit_logs(actor=self.request.user, action=self.request.GET.get('action',''))[:200]
        ctx['action'] = self.request.GET.get('action','')
        return ctx


class PlatformPaymentsView(PlatformAdminRequiredMixin, TemplateView):
    page_label = "Pagamentos"
    template_name = "platform_admin/payments.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["payments"] = (
            Payment.objects.unscoped()
            .filter(status=Payment.Status.PENDING)
            .select_related("tenant", "invoice", "subscription__organization")
            .order_by("created_at")[:100]
        )
        return context


class PlatformPaymentConfirmView(PlatformAdminRequiredMixin, View):
    http_method_names = ["post"]

    def post(self, request, public_id):
        payment = get_object_or_404(
            Payment.objects.unscoped().select_related("tenant"),
            public_id=public_id,
        )
        try:
            billing_services.confirm_payment(
                tenant=payment.tenant,
                actor=request.user,
                payment=payment,
            )
        except DjangoValidationError as exc:
            for error in getattr(exc, "messages", [str(exc)]):
                messages.error(request, error)
        else:
            messages.success(request, "Pagamento confirmado e factura actualizada.")
        return redirect("platform_admin:payments")
