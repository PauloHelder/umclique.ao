from django.urls import path

from . import views

app_name='billing'
urlpatterns=[
    path('', views.BillingOverviewView.as_view(), name='overview'),
    path('trial/', views.StartTrialView.as_view(), name='trial'),
    path('invoices/create/', views.CreateInvoiceView.as_view(), name='invoice_create'),
    path('invoices/<uuid:public_id>/payments/', views.RecordManualPaymentView.as_view(), name='payment_record'),
    path('subscriptions/<uuid:public_id>/cancel/', views.CancelSubscriptionView.as_view(), name='subscription_cancel'),
    path('subscriptions/<uuid:public_id>/reactivate/', views.ReactivateSubscriptionView.as_view(), name='subscription_reactivate'),
]
