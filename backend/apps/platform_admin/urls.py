from django.urls import path

from . import views

app_name = 'platform_admin'
urlpatterns = [
    path('', views.PlatformDashboardView.as_view(), name='dashboard'),
    path('organizations/', views.PlatformOrganizationsView.as_view(), name='organizations'),
    path('organizations/<uuid:public_id>/status/', views.PlatformOrganizationStatusView.as_view(), name='organization_status'),
    path('organizations/<uuid:public_id>/subscription/', views.PlatformSubscriptionActivateView.as_view(), name='subscription_activate'),
    path('users/', views.PlatformUsersView.as_view(), name='users'),
    path('users/novo/', views.PlatformUserCreateView.as_view(), name='user_create'),
    path('users/<uuid:public_id>/status/', views.PlatformUserStatusView.as_view(), name='user_status'),
    path('users/<uuid:public_id>/customer-success/', views.PlatformUserCustomerSuccessView.as_view(), name='user_customer_success'),
    path('plans/', views.PlatformPlansView.as_view(), name='plans'),
    path('plans/<uuid:public_id>/editar/', views.PlatformPlanEditView.as_view(), name='plan_edit'),
    path('plans/<uuid:public_id>/toggle/', views.PlatformPlanToggleView.as_view(), name='plan_toggle'),
    path('channels/', views.PlatformChannelsView.as_view(), name='channels'),
    path('channels/<uuid:public_id>/status/', views.PlatformChannelStatusView.as_view(), name='channel_status'),
    path('usage/', views.PlatformUsageView.as_view(), name='usage'),
    path('audit-logs/', views.PlatformAuditLogsView.as_view(), name='audit_logs'),
    path('payments/', views.PlatformPaymentsView.as_view(), name='payments'),
    path('payments/<uuid:public_id>/confirm/', views.PlatformPaymentConfirmView.as_view(), name='payment_confirm'),
]
