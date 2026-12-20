from django.urls import path

from . import inbox_api

app_name = "inbox_api"

urlpatterns = [
    path(
        "conversations/",
        inbox_api.ConversationListAPIView.as_view(),
        name="conversation_list",
    ),
    path(
        "conversations/<uuid:public_id>/",
        inbox_api.ConversationDetailAPIView.as_view(),
        name="conversation_detail",
    ),
    path(
        "conversations/<uuid:public_id>/messages/",
        inbox_api.ConversationMessagesAPIView.as_view(),
        name="conversation_messages",
    ),
    path(
        "conversations/<uuid:public_id>/assign/",
        inbox_api.ConversationAssignAPIView.as_view(),
        name="conversation_assign",
    ),
    path(
        "conversations/<uuid:public_id>/transfer/",
        inbox_api.ConversationTransferAPIView.as_view(),
        name="conversation_transfer",
    ),
    path(
        "conversations/<uuid:public_id>/close/",
        inbox_api.ConversationCloseAPIView.as_view(),
        name="conversation_close",
    ),
    path(
        "conversations/<uuid:public_id>/reopen/",
        inbox_api.ConversationReopenAPIView.as_view(),
        name="conversation_reopen",
    ),
]
