from django.urls import path

from . import api

app_name = "marketing_api"
urlpatterns = [
    path("marketing/lists/", api.MarketingListAPIView.as_view(), name="list"),
    path("marketing/lists/<int:list_id>/members/", api.MarketingListMemberAPIView.as_view(), name="list_members"),
    path("segments/", api.SegmentAPIView.as_view(), name="segments"),
    path("segments/<int:segment_id>/contacts/", api.SegmentContactsAPIView.as_view(), name="segment_contacts"),
    path("campaigns/", api.CampaignAPIView.as_view(), name="campaign_list"),
    path("campaigns/<uuid:public_id>/send/", api.CampaignSendAPIView.as_view(), name="campaign_send"),
    path("campaigns/<uuid:public_id>/schedule/", api.CampaignScheduleAPIView.as_view(), name="campaign_schedule"),
    path("campaigns/<uuid:public_id>/cancel/", api.CampaignCancelAPIView.as_view(), name="campaign_cancel"),
    path("campaigns/<uuid:public_id>/metrics/", api.CampaignMetricsAPIView.as_view(), name="campaign_metrics"),
    path("campaigns/<uuid:public_id>/report/", api.CampaignReportAPIView.as_view(), name="campaign_report"),
    path("marketing/consents/", api.ConsentAPIView.as_view(), name="consent"),
    path("marketing/templates/", api.MarketingTemplatesAPIView.as_view(), name="templates"),
    path("marketing/content/", api.ContentItemAPIView.as_view(), name="content"),
    path("marketing/content/<int:item_id>/", api.ContentItemDetailAPIView.as_view(), name="content_detail"),
]
