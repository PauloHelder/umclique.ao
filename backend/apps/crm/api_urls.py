from django.urls import path

from . import api

app_name = "crm_api"

urlpatterns = [
    path("contacts/", api.ContactListCreateAPIView.as_view(), name="contact_list"),
    path("contacts/<uuid:public_id>/", api.ContactDetailAPIView.as_view(), name="contact_detail"),
    path("contacts/<uuid:public_id>/tags/", api.ContactTagsAPIView.as_view(), name="contact_tags"),
    path("contacts/<uuid:public_id>/timeline/", api.ContactTimelineAPIView.as_view(), name="contact_timeline"),
    path("leads/", api.LeadListCreateAPIView.as_view(), name="lead_list"),
    path("leads/<uuid:public_id>/", api.LeadDetailAPIView.as_view(), name="lead_detail"),
    path("tasks/", api.TaskListCreateAPIView.as_view(), name="task_list"),
    path("tasks/<uuid:public_id>/", api.TaskDetailAPIView.as_view(), name="task_detail"),
]
