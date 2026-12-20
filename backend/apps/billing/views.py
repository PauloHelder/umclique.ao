from django.views.generic import TemplateView

from apps.organizations.mixins import TenantPermissionRequiredMixin

from . import services
from .models import Invoice, Payment


class BillingOverviewView(TenantPermissionRequiredMixin, TemplateView):
    permission_key = 'billing.view'
    template_name = 'billing/overview.html'
    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['subscription'] = services.check_subscription_access(tenant=self.request.tenant)
        ctx['invoices'] = Invoice.objects.filter(tenant=self.request.tenant).order_by('-issued_at')[:10]
        ctx['payments'] = Payment.objects.filter(tenant=self.request.tenant).order_by('-paid_at')[:10]
        return ctx
