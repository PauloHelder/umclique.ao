from django.urls import path

from . import api

app_name = "automation_api"

urlpatterns = [
    path("workflows/", api.WorkflowCollectionAPIView.as_view(), name="workflow_list"),
    path(
        "workflows/<uuid:public_id>/",
        api.WorkflowDetailAPIView.as_view(),
        name="workflow_detail",
    ),
    path(
        "workflows/<uuid:public_id>/toggle/",
        api.WorkflowToggleAPIView.as_view(),
        name="workflow_toggle",
    ),
    path(
        "workflows/<uuid:public_id>/executions/",
        api.WorkflowExecutionsAPIView.as_view(),
        name="workflow_executions",
    ),
    path(
        "executions/<uuid:public_id>/logs/",
        api.ExecutionLogsAPIView.as_view(),
        name="execution_logs",
    ),
    path(
        "executions/<uuid:public_id>/reprocess/",
        api.ExecutionReprocessAPIView.as_view(),
        name="execution_reprocess",
    ),
]
