from django.urls import path

from . import api

app_name = 'billing_api'
urlpatterns = [
    path('billing/plans/', api.PlanAPIView.as_view(), name='plans'),
    path('billing/subscription/', api.CurrentSubscriptionAPIView.as_view(), name='subscription_current'),
    path('billing/subscription/activate-manual/', api.ManualActivateAPIView.as_view(), name='subscription_activate_manual'),
    path('billing/subscription/trial/', api.TrialAPIView.as_view(), name='subscription_trial'),
    path('billing/subscriptions/<uuid:public_id>/<str:action>/', api.SubscriptionActionAPIView.as_view(), name='subscription_action'),
    path('billing/payments/', api.PaymentAPIView.as_view(), name='payments'),
    path('platform/billing/payments/<uuid:public_id>/confirm/', api.PlatformPaymentConfirmAPIView.as_view(), name='payment_confirm'),
    path('billing/invoices/', api.InvoiceAPIView.as_view(), name='invoices'),
]
