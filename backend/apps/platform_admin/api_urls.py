from django.urls import path

from . import api

app_name = 'platform_admin_api'
urlpatterns = [
    path('platform/metrics/', api.MetricsAPIView.as_view(), name='metrics'),
    path('platform/organizations/', api.OrganizationsAPIView.as_view(), name='organizations'),
    path('platform/organizations/<uuid:public_id>/status/', api.OrganizationStatusAPIView.as_view(), name='organization_status'),
    path('platform/users/', api.UsersAPIView.as_view(), name='users'),
    path('platform/users/<uuid:public_id>/status/', api.UserStatusAPIView.as_view(), name='user_status'),
    path('platform/plans/', api.PlansAPIView.as_view(), name='plans'),
    path('platform/plans/<uuid:public_id>/', api.PlanDetailAPIView.as_view(), name='plan_detail'),
    path('platform/channels/', api.ChannelsAPIView.as_view(), name='channels'),
    path('platform/channels/<uuid:public_id>/status/', api.ChannelStatusAPIView.as_view(), name='channel_status'),
    path('platform/usage/', api.UsageAPIView.as_view(), name='usage'),
    path('platform/audit-logs/', api.AuditLogsAPIView.as_view(), name='audit_logs'),
]
