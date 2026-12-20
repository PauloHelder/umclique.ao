from django.core.exceptions import PermissionDenied as DjangoPermissionDenied, ValidationError as DjangoValidationError
from django.shortcuts import get_object_or_404
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework import status

from apps.core.api.pagination import StandardPagination
from apps.crm.models import Contact
from apps.organizations.api.permissions import ActiveOrganizationPermission, HasPermissionKey

from . import services
from .models import Campaign, CampaignEvent, CampaignRecipient, ContactConsent, ContentItem, MarketingList


def _err(exc):
    return Response({"error": {"code": "validation_error", "message": list(exc.messages), "details": {}}}, status=400)


class MarketingListAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]
    permission_key = "campaigns.manage"
    def get(self, request):
        qs = MarketingList.objects.filter(tenant=request.tenant).order_by("name")
        p = StandardPagination(); page = p.paginate_queryset(qs, request, view=self)
        return p.get_paginated_response([{"id": o.id, "name": o.name, "description": o.description} for o in page])
    def post(self, request):
        try:
            obj = services.create_list(tenant=request.tenant, actor=request.user, membership=request.membership, name=request.data.get("name"), description=request.data.get("description", ""))
        except DjangoValidationError as exc:
            return _err(exc)
        return Response({"id": obj.id, "name": obj.name}, status=201)


class CampaignAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]
    def get_permissions(self):
        self.permission_key = "campaigns.manage" if self.request.method == "POST" else "campaigns.view"
        return super().get_permissions()
    def get(self, request):
        qs = Campaign.objects.filter(tenant=request.tenant).order_by("-created_at")
        p = StandardPagination(); page = p.paginate_queryset(qs, request, view=self)
        return p.get_paginated_response([{"id": c.id, "public_id": str(c.public_id), "name": c.name, "status": c.status, "channel": c.channel} for c in page])
    def post(self, request):
        mlist = None
        if request.data.get("marketing_list"):
            mlist = get_object_or_404(MarketingList.objects.filter(tenant=request.tenant), pk=request.data.get("marketing_list"))
        try:
            c = services.create_campaign(tenant=request.tenant, actor=request.user, membership=request.membership, name=request.data.get("name"), content=request.data.get("content",""), channel=request.data.get("channel","whatsapp"), marketing_list=mlist)
        except DjangoValidationError as exc:
            return _err(exc)
        return Response({"id": c.id, "public_id": str(c.public_id), "name": c.name, "status": c.status}, status=201)


class CampaignSendAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]
    permission_key = "campaigns.manage"
    def post(self, request, public_id):
        campaign = get_object_or_404(Campaign.objects.filter(tenant=request.tenant), public_id=public_id)
        try:
            result = services.send_campaign(tenant=request.tenant, campaign=campaign, actor=request.user, membership=request.membership)
        except DjangoValidationError as exc:
            return _err(exc)
        return Response(result)


class CampaignMetricsAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]
    permission_key = "campaigns.manage"
    def get(self, request, public_id):
        campaign = get_object_or_404(Campaign.objects.filter(tenant=request.tenant), public_id=public_id)
        return Response(services.campaign_metrics(tenant=request.tenant, campaign=campaign))


class ConsentAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]
    permission_key = "campaigns.manage"
    def post(self, request):
        contact = get_object_or_404(Contact.objects.filter(tenant=request.tenant), public_id=request.data.get("contact"))
        consent = services.set_consent(tenant=request.tenant, actor=request.user, membership=request.membership, contact=contact, channel=request.data.get("channel","whatsapp"), status=request.data.get("status", ContactConsent.Status.OPTED_OUT), source=request.data.get("source","manual"), notes=request.data.get("notes",""))
        return Response({"id": consent.id, "status": consent.status}, status=201)


class ContentItemAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]
    permission_key = "campaigns.manage"
    def get(self, request):
        qs = ContentItem.objects.filter(tenant=request.tenant).order_by("-scheduled_for", "-created_at")
        p = StandardPagination(); page = p.paginate_queryset(qs, request, view=self)
        return p.get_paginated_response([{"id": o.id, "title": o.title, "status": o.status, "channel": o.channel, "scheduled_for": o.scheduled_for} for o in page])
    def post(self, request):
        try:
            obj = services.create_content_item(tenant=request.tenant, actor=request.user, membership=request.membership, title=request.data.get("title"), body=request.data.get("body",""), channel=request.data.get("channel","whatsapp"), status=request.data.get("status", ContentItem.Status.IDEA), scheduled_for=request.data.get("scheduled_for"))
        except DjangoValidationError as exc:
            return _err(exc)
        return Response({"id": obj.id, "title": obj.title, "status": obj.status}, status=201)
