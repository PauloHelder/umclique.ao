from django.urls import path

from . import views

app_name = "crm"

urlpatterns = [
    path("contacts/", views.ContactListView.as_view(), name="contact_list"),
    path("contacts/new/", views.ContactCreateView.as_view(), name="contact_create"),
    path("contacts/import/", views.ContactImportView.as_view(), name="contact_import"),
    path("contacts/export/", views.ContactExportView.as_view(), name="contact_export"),
    path("contacts/<uuid:public_id>/", views.ContactDetailView.as_view(), name="contact_detail"),
    path(
        "contacts/<uuid:public_id>/edit/",
        views.ContactUpdateView.as_view(),
        name="contact_update",
    ),
    path(
        "contacts/<uuid:public_id>/delete/",
        views.ContactDeleteView.as_view(),
        name="contact_delete",
    ),
    path(
        "contacts/<uuid:public_id>/anonymize/",
        views.ContactAnonymizeView.as_view(),
        name="contact_anonymize",
    ),
    path(
        "contacts/<uuid:public_id>/notes/",
        views.ContactNoteView.as_view(),
        name="contact_note",
    ),
    path("tags/", views.TagListView.as_view(), name="tag_list"),
    path("tags/<int:pk>/delete/", views.TagDeleteView.as_view(), name="tag_delete"),
    path("custom-fields/", views.CustomFieldListView.as_view(), name="custom_field_list"),
    path(
        "custom-fields/new/",
        views.CustomFieldCreateView.as_view(),
        name="custom_field_create",
    ),
    path(
        "custom-fields/<int:pk>/edit/",
        views.CustomFieldUpdateView.as_view(),
        name="custom_field_update",
    ),
    path("leads/", views.LeadListView.as_view(), name="lead_list"),
    path("leads/new/", views.LeadCreateView.as_view(), name="lead_create"),
    path("leads/<uuid:public_id>/edit/", views.LeadUpdateView.as_view(), name="lead_update"),
    path("leads/<uuid:public_id>/convert/", views.LeadConvertView.as_view(), name="lead_convert"),
    path("tasks/", views.TaskListView.as_view(), name="task_list"),
    path("tasks/new/", views.TaskCreateView.as_view(), name="task_create"),
    path("tasks/<uuid:public_id>/edit/", views.TaskUpdateView.as_view(), name="task_update"),
    path(
        "tasks/<uuid:public_id>/complete/",
        views.TaskCompleteView.as_view(),
        name="task_complete",
    ),
]
