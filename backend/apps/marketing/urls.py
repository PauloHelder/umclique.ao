from django.urls import path

from . import views

app_name = "marketing"

urlpatterns = [
    path("", views.MarketingHomeView.as_view(), name="home"),
    path("lists/new/", views.MarketingListCreateView.as_view(), name="list_create"),
    path("lists/members/add/", views.MarketingListMemberView.as_view(), name="list_member_add"),
    path("segments/new/", views.SegmentCreateView.as_view(), name="segment_create"),
    path("campaigns/new/", views.CampaignCreateView.as_view(), name="campaign_create"),
    path("campaigns/<uuid:public_id>/send/", views.CampaignSendView.as_view(), name="campaign_send"),
    path("campaigns/<uuid:public_id>/cancel/", views.CampaignCancelView.as_view(), name="campaign_cancel"),
    path("campaigns/<uuid:public_id>/report/", views.CampaignReportView.as_view(), name="campaign_report"),
    path("content/new/", views.ContentItemCreateView.as_view(), name="content_create"),
    path("consents/update/", views.MarketingConsentView.as_view(), name="consent_update"),
    path("unsubscribe/<str:token>/", views.MarketingUnsubscribeView.as_view(), name="unsubscribe"),
]
