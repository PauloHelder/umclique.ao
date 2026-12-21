from django.urls import path

from . import views

app_name = "customer_success"

urlpatterns = [
    path("", views.CustomerSuccessDashboardView.as_view(), name="dashboard"),
    path("services/new/", views.ServiceOfferingCreateView.as_view(), name="service_create"),
    path("contracts/new/", views.ContractCreateView.as_view(), name="contract_create"),
    path("projects/new/", views.ProjectCreateView.as_view(), name="project_create"),
    path("projects/<uuid:public_id>/status/", views.ProjectStatusView.as_view(), name="project_status"),
    path("tickets/new/", views.TicketCreateView.as_view(), name="ticket_create"),
    path("tickets/<uuid:public_id>/status/", views.TicketStatusView.as_view(), name="ticket_status"),
    path("tickets/<uuid:public_id>/activities/", views.TicketActivityCreateView.as_view(), name="ticket_activity"),
    path("tasks/new/", views.InternalTaskCreateView.as_view(), name="task_create"),
    path("tasks/<uuid:public_id>/status/", views.InternalTaskStatusView.as_view(), name="task_status"),
]
