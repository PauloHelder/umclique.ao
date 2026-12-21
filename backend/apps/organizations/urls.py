from django.urls import path

from . import views

app_name = "organizations"

urlpatterns = [
    path("new/", views.OrganizationCreateView.as_view(), name="create"),
    path("settings/", views.OrganizationSettingsView.as_view(), name="settings"),
    path("team/", views.TeamView.as_view(), name="team"),
    path("team/invite/", views.MemberInviteView.as_view(), name="member_invite"),
    path(
        "team/<uuid:public_id>/role/",
        views.MemberRoleView.as_view(),
        name="member_role",
    ),
    path(
        "team/<uuid:public_id>/remove/",
        views.MemberRemoveView.as_view(),
        name="member_remove",
    ),
    path(
        "team/<uuid:public_id>/resend/",
        views.MemberResendInviteView.as_view(),
        name="member_resend",
    ),
]
