from django.urls import path

from . import api

app_name = 'analytics_api'
urlpatterns = [
    path('analytics/overview/', api.OverviewAPIView.as_view(), name='overview'),
    path('analytics/attendance/', api.AttendanceAPIView.as_view(), name='attendance'),
    path('analytics/commercial/', api.CommercialAPIView.as_view(), name='commercial'),
    path('analytics/marketing/', api.MarketingAPIView.as_view(), name='marketing'),
    path('analytics/export/', api.AnalyticsExportAPIView.as_view(), name='export'),
]
