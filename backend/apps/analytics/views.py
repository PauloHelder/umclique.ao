from django.views.generic import TemplateView
from apps.organizations.mixins import TenantPermissionRequiredMixin
from . import services

class AnalyticsDashboardView(TenantPermissionRequiredMixin, TemplateView):
    permission_key = 'analytics.dashboard'
    template_name = 'analytics/dashboard.html'
    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['overview'] = services.overview(tenant=self.request.tenant)
        ctx['commercial'] = services.commercial_report(tenant=self.request.tenant)
        ctx['attendance'] = services.attendance_report(tenant=self.request.tenant)
        ctx['marketing'] = services.marketing_report(tenant=self.request.tenant)
        return ctx
