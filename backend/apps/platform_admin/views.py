from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect
from django.views.generic import TemplateView, View

from apps.accounts.models import User
from apps.billing.models import Plan
from apps.organizations.models import Organization
from apps.whatsapp.models import Channel

from . import services


class PlatformAdminRequiredMixin(LoginRequiredMixin):
    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated or not request.user.is_platform_admin:
            raise PermissionDenied('Apenas superadministrador.')
        return super().dispatch(request, *args, **kwargs)


class PlatformDashboardView(PlatformAdminRequiredMixin, TemplateView):
    template_name = 'platform_admin/dashboard.html'
    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['metrics'] = services.global_metrics(actor=self.request.user)
        return ctx


class PlatformOrganizationsView(PlatformAdminRequiredMixin, TemplateView):
    template_name = 'platform_admin/organizations.html'
    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['organizations'] = services.list_organizations(actor=self.request.user)
        return ctx


class PlatformOrganizationStatusView(PlatformAdminRequiredMixin, View):
    def post(self, request, public_id):
        org = get_object_or_404(Organization._base_manager.select_related('tenant'), public_id=public_id)
        services.update_organization_status(actor=request.user, organization=org, status=request.POST.get('status'), reason=request.POST.get('reason',''), ip_address=request.META.get('REMOTE_ADDR'))
        return redirect('platform_admin:organizations')


class PlatformUsersView(PlatformAdminRequiredMixin, TemplateView):
    template_name = 'platform_admin/users.html'
    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['users'] = services.list_users(actor=self.request.user, q=self.request.GET.get('q',''))
        ctx['q'] = self.request.GET.get('q','')
        return ctx


class PlatformUserStatusView(PlatformAdminRequiredMixin, View):
    def post(self, request, public_id):
        user = get_object_or_404(User, public_id=public_id)
        is_active = request.POST.get('is_active') == '1'
        services.update_user_status(actor=request.user, user=user, is_active=is_active, ip_address=request.META.get('REMOTE_ADDR'))
        return redirect('platform_admin:users')


class PlatformPlansView(PlatformAdminRequiredMixin, TemplateView):
    template_name = 'platform_admin/plans.html'
    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['plans'] = services.list_plans(actor=self.request.user)
        return ctx


class PlatformPlanToggleView(PlatformAdminRequiredMixin, View):
    def post(self, request, public_id):
        plan = get_object_or_404(Plan, public_id=public_id)
        services.update_plan(actor=request.user, plan=plan, is_active=(request.POST.get('is_active') == '1'))
        return redirect('platform_admin:plans')


class PlatformChannelsView(PlatformAdminRequiredMixin, TemplateView):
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
    template_name = 'platform_admin/usage.html'
    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['usage_rows'] = services.usage_overview(actor=self.request.user)
        return ctx


class PlatformAuditLogsView(PlatformAdminRequiredMixin, TemplateView):
    template_name = 'platform_admin/audit_logs.html'
    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['logs'] = services.list_audit_logs(actor=self.request.user, action=self.request.GET.get('action',''))[:200]
        ctx['action'] = self.request.GET.get('action','')
        return ctx
