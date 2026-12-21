from django.urls import path

from . import views

app_name='analytics'
urlpatterns=[
    path('', views.AnalyticsDashboardView.as_view(), name='dashboard'),
    path('export/', views.AnalyticsExportView.as_view(), name='export'),
]
