from django.urls import path

from . import views

app_name = "automation"

urlpatterns = [
    path("", views.WorkflowListView.as_view(), name="workflow_list"),
    path("workflows/new/", views.WorkflowCreateView.as_view(), name="workflow_create"),
    path("workflows/<uuid:public_id>/", views.WorkflowDetailView.as_view(), name="workflow_detail"),
    path(
        "workflows/<uuid:public_id>/edit/",
        views.WorkflowUpdateView.as_view(),
        name="workflow_update",
    ),
    path(
        "workflows/<uuid:public_id>/toggle/",
        views.WorkflowToggleView.as_view(),
        name="workflow_toggle",
    ),
    path(
        "workflows/<uuid:public_id>/nodes/",
        views.WorkflowNodeCreateView.as_view(),
        name="node_create",
    ),
    path(
        "workflows/<uuid:public_id>/nodes/<int:pk>/delete/",
        views.WorkflowNodeDeleteView.as_view(),
        name="node_delete",
    ),
    path("executions/", views.ExecutionListView.as_view(), name="execution_list"),
    path(
        "executions/<uuid:public_id>/",
        views.ExecutionDetailView.as_view(),
        name="execution_detail",
    ),
    path(
        "executions/<uuid:public_id>/reprocess/",
        views.ExecutionReprocessView.as_view(),
        name="execution_reprocess",
    ),
]
