from django.urls import path

from . import api

app_name = 'customer_success_api'
urlpatterns = [
    path('platform/cs/services/', api.ServiceOfferingAPIView.as_view(), name='services'),
    path('platform/cs/contracts/', api.ContractAPIView.as_view(), name='contracts'),
    path('platform/cs/projects/', api.ProjectAPIView.as_view(), name='projects'),
    path('platform/cs/projects/<uuid:public_id>/status/', api.ProjectStatusAPIView.as_view(), name='project_status'),
    path('platform/cs/tickets/', api.TicketAPIView.as_view(), name='tickets'),
    path('platform/cs/tickets/<uuid:public_id>/status/', api.TicketStatusAPIView.as_view(), name='ticket_status'),
    path('platform/cs/tickets/<uuid:public_id>/activities/', api.TicketActivityAPIView.as_view(), name='ticket_activity'),
    path('platform/cs/tasks/', api.InternalTaskAPIView.as_view(), name='tasks'),
]
