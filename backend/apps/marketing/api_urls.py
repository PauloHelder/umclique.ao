from django.urls import path
from . import api
app_name = "marketing_api"
urlpatterns = [
    path("marketing/lists/", api.MarketingListAPIView.as_view(), name="list"),
    path("campaigns/", api.CampaignAPIView.as_view(), name="campaign_list"),
    path("campaigns/<uuid:public_id>/send/", api.CampaignSendAPIView.as_view(), name="campaign_send"),
    path("campaigns/<uuid:public_id>/metrics/", api.CampaignMetricsAPIView.as_view(), name="campaign_metrics"),
    path("marketing/consents/", api.ConsentAPIView.as_view(), name="consent"),
    path("marketing/content/", api.ContentItemAPIView.as_view(), name="content"),
]
