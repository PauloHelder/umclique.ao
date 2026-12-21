"""Interface web de subscricoes, facturas e pagamentos manuais."""

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.views import View
from django.views.generic import TemplateView

from apps.billing.models import Invoice, Payment, Plan, Subscription
from apps.organizations.mixins import TenantPermissionRequiredMixin
from apps.organizations.permissions import has_permission

from . import services


class BillingOverviewView(TenantPermissionRequiredMixin, TemplateView):
    permission_key = "billing.view"
    template_name = "billing/overview.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        subscription = services.get_current_subscription(tenant=self.request.tenant)
        context.update(
            subscription=services.check_subscription_access(tenant=self.request.tenant),
            subscription_object=subscription,
            invoices=Invoice.objects.filter(tenant=self.request.tenant).order_by("-issued_at")[:10],
            payments=Payment.objects.filter(tenant=self.request.tenant).order_by("-paid_at")[:10],
            plans=Plan.objects.filter(is_active=True, is_public=True).order_by("price_monthly", "name"),
            can_manage_billing=has_permission(
                self.request.user, "billing.manage", self.request.membership
            ),
            back_url=reverse("core:home"),
            back_label="Voltar ao dashboard",
            breadcrumbs=[
                {"label": "Dashboard", "url": reverse("core:home")},
                {"label": "Facturação"},
            ],
        )
        return context


class _BillingActionView(TenantPermissionRequiredMixin, View):
    permission_key = "billing.manage"
    http_method_names = ["post"]

    def handle_error(self, request, exc):
        if isinstance(exc, PermissionDenied):
            raise exc
        if isinstance(exc, ValidationError):
            for error in getattr(exc, "messages", [str(exc)]):
                messages.error(request, error)
            return redirect("billing:overview")
        raise exc


class StartTrialView(_BillingActionView):
    def post(self, request):
        plan = get_object_or_404(Plan, pk=request.POST.get("plan"), is_active=True, is_public=True)
        try:
            services.start_trial(
                tenant=request.tenant,
                actor=request.user,
                membership=request.membership,
                plan=plan,
                organization=request.organization,
            )
        except (ValidationError, PermissionDenied) as exc:
            return self.handle_error(request, exc)
        messages.success(request, "O periodo de teste foi iniciado.")
        return redirect("billing:overview")


class CreateInvoiceView(_BillingActionView):
    def post(self, request):
        subscription = services.get_current_subscription(tenant=request.tenant)
        if subscription is None:
            messages.error(request, "Nao existe uma subscricao activa.")
            return redirect("billing:overview")
        try:
            services.create_invoice(
                tenant=request.tenant,
                actor=request.user,
                membership=request.membership,
                subscription=subscription,
            )
        except (ValidationError, PermissionDenied) as exc:
            return self.handle_error(request, exc)
        messages.success(request, "Factura criada.")
        return redirect("billing:overview")


class RecordManualPaymentView(_BillingActionView):
    def post(self, request, public_id):
        invoice = get_object_or_404(
            Invoice.objects.filter(tenant=request.tenant).select_related("subscription"),
            public_id=public_id,
        )
        try:
            services.record_payment(
                tenant=request.tenant,
                actor=request.user,
                membership=request.membership,
                subscription=invoice.subscription,
                invoice=invoice,
                amount=invoice.amount,
                currency=invoice.currency,
                method=request.POST.get("method", Payment.Method.TRANSFER),
                reference=request.POST.get("reference", ""),
                notes=request.POST.get("notes", ""),
                status=Payment.Status.PENDING,
            )
        except (ValidationError, PermissionDenied) as exc:
            return self.handle_error(request, exc)
        messages.success(request, "Comprovativo de pagamento registado para validacao.")
        return redirect("billing:overview")


class CancelSubscriptionView(_BillingActionView):
    def post(self, request, public_id):
        subscription = get_object_or_404(
            Subscription.objects.filter(tenant=request.tenant), public_id=public_id
        )
        try:
            services.cancel_subscription(
                tenant=request.tenant,
                actor=request.user,
                membership=request.membership,
                subscription=subscription,
                reason=request.POST.get("reason", ""),
                immediate=False,
            )
        except (ValidationError, PermissionDenied) as exc:
            return self.handle_error(request, exc)
        messages.success(request, "Cancelamento agendado para o fim do periodo actual.")
        return redirect("billing:overview")


class ReactivateSubscriptionView(_BillingActionView):
    def post(self, request, public_id):
        subscription = get_object_or_404(
            Subscription.objects.filter(tenant=request.tenant), public_id=public_id
        )
        try:
            services.reactivate_subscription(
                tenant=request.tenant,
                actor=request.user,
                membership=request.membership,
                subscription=subscription,
            )
        except (ValidationError, PermissionDenied) as exc:
            return self.handle_error(request, exc)
        messages.success(request, "Cancelamento removido; subscricao mantida ate ao fim do periodo.")
        return redirect("billing:overview")
