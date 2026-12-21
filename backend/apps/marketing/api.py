"""API REST de Marketing: listas, segmentos, campanhas, consentimento e conteudo."""

from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.core.exceptions import ValidationError as DjangoValidationError
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.api.pagination import StandardPagination
from apps.crm.models import Contact
from apps.organizations.api.permissions import ActiveOrganizationPermission, HasPermissionKey
from apps.tenants.exceptions import TenantError
from apps.whatsapp.models import Channel, WhatsAppTemplate

from . import services
from .models import (
    Campaign,
    CampaignEvent,
    ContactConsent,
    ContentItem,
    MarketingList,
    Segment,
)


def _err(exc):
    if isinstance(exc, DjangoPermissionDenied):
        return Response(
            {"error": {"code": "permission_denied", "message": str(exc), "details": {}}},
            status=403,
        )
    if isinstance(exc, TenantError):
        return Response(
            {"error": {"code": "tenant_mismatch", "message": "Recurso nao encontrado.", "details": {}}},
            status=404,
        )
    messages = list(getattr(exc, "messages", [str(exc)]))
    return Response(
        {"error": {"code": "validation_error", "message": messages, "details": {}}},
        status=400,
    )


def _parse_datetime(value, label="data"):
    if value in (None, ""):
        return None
    parsed = parse_datetime(str(value))
    if parsed is None:
        raise DjangoValidationError(f"{label} deve estar no formato ISO 8601.")
    if timezone.is_naive(parsed):
        parsed = timezone.make_aware(parsed, timezone.get_current_timezone())
    return parsed


def _campaign_summary(campaign):
    return {
        "id": campaign.pk,
        "public_id": str(campaign.public_id),
        "name": campaign.name,
        "status": campaign.status,
        "channel": campaign.channel,
        "scheduled_at": campaign.scheduled_at,
    }


class MarketingListAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]

    def get_permissions(self):
        self.permission_key = "segments.manage" if self.request.method == "POST" else "marketing.view"
        return super().get_permissions()

    def get(self, request):
        qs = MarketingList.objects.filter(tenant=request.tenant).order_by("name")
        paginator = StandardPagination()
        page = paginator.paginate_queryset(qs, request, view=self)
        return paginator.get_paginated_response(
            [{"id": obj.pk, "name": obj.name, "description": obj.description, "is_active": obj.is_active} for obj in page]
        )

    def post(self, request):
        try:
            obj = services.create_list(
                tenant=request.tenant,
                actor=request.user,
                membership=request.membership,
                name=request.data.get("name"),
                description=request.data.get("description", ""),
            )
        except (DjangoValidationError, DjangoPermissionDenied, TenantError) as exc:
            return _err(exc)
        return Response({"id": obj.pk, "name": obj.name}, status=201)


class MarketingListMemberAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]
    permission_key = "segments.manage"

    def post(self, request, list_id):
        marketing_list = get_object_or_404(MarketingList.objects.filter(tenant=request.tenant), pk=list_id)
        contact = get_object_or_404(Contact.objects.filter(tenant=request.tenant), public_id=request.data.get("contact"))
        try:
            obj = services.add_list_member(
                tenant=request.tenant,
                actor=request.user,
                membership=request.membership,
                marketing_list=marketing_list,
                contact=contact,
            )
        except (DjangoValidationError, DjangoPermissionDenied, TenantError) as exc:
            return _err(exc)
        return Response({"id": obj.pk, "contact": str(contact.public_id)}, status=201)


class SegmentAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]

    def get_permissions(self):
        self.permission_key = "segments.manage" if self.request.method == "POST" else "marketing.view"
        return super().get_permissions()

    def get(self, request):
        qs = Segment.objects.filter(tenant=request.tenant).order_by("name")
        paginator = StandardPagination()
        page = paginator.paginate_queryset(qs, request, view=self)
        results = []
        for segment in page:
            results.append({
                "id": segment.pk,
                "name": segment.name,
                "description": segment.description,
                "filters": segment.filters,
                "contacts_count": services.segment_contacts(tenant=request.tenant, segment=segment).count(),
            })
        return paginator.get_paginated_response(results)

    def post(self, request):
        try:
            obj = services.create_segment(
                tenant=request.tenant,
                actor=request.user,
                membership=request.membership,
                name=request.data.get("name"),
                description=request.data.get("description", ""),
                filters=request.data.get("filters") or {},
            )
        except (DjangoValidationError, DjangoPermissionDenied, TenantError) as exc:
            return _err(exc)
        return Response({"id": obj.pk, "name": obj.name, "filters": obj.filters}, status=201)


class SegmentContactsAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]
    permission_key = "segments.manage"

    def get(self, request, segment_id):
        segment = get_object_or_404(Segment.objects.filter(tenant=request.tenant), pk=segment_id)
        qs = services.segment_contacts(tenant=request.tenant, segment=segment)
        paginator = StandardPagination()
        page = paginator.paginate_queryset(qs, request, view=self)
        return paginator.get_paginated_response(
            [{"public_id": str(c.public_id), "name": c.full_name, "phone": c.phone, "email": c.email} for c in page]
        )


class CampaignAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]

    def get_permissions(self):
        self.permission_key = "campaigns.manage" if self.request.method == "POST" else "marketing.view"
        return super().get_permissions()

    def get(self, request):
        qs = Campaign.objects.filter(tenant=request.tenant).order_by("-created_at")
        paginator = StandardPagination()
        page = paginator.paginate_queryset(qs, request, view=self)
        return paginator.get_paginated_response([_campaign_summary(campaign) for campaign in page])

    def post(self, request):
        marketing_list = None
        segment = None
        whatsapp_channel = None
        if request.data.get("marketing_list"):
            marketing_list = get_object_or_404(
                MarketingList.objects.filter(tenant=request.tenant), pk=request.data.get("marketing_list")
            )
        if request.data.get("segment"):
            segment = get_object_or_404(Segment.objects.filter(tenant=request.tenant), pk=request.data.get("segment"))
        if request.data.get("whatsapp_channel"):
            whatsapp_channel = get_object_or_404(
                Channel.objects.filter(tenant=request.tenant), pk=request.data.get("whatsapp_channel")
            )
        try:
            campaign = services.create_campaign(
                tenant=request.tenant,
                actor=request.user,
                membership=request.membership,
                name=request.data.get("name"),
                content=request.data.get("content", ""),
                subject=request.data.get("subject", ""),
                channel=request.data.get("channel", "whatsapp"),
                marketing_list=marketing_list,
                segment=segment,
                scheduled_at=_parse_datetime(request.data.get("scheduled_at"), "scheduled_at"),
                template_name=request.data.get("template_name", ""),
                template_language=request.data.get("template_language", ""),
                template_variables=request.data.get("template_variables") or {},
                whatsapp_channel=whatsapp_channel,
            )
        except (DjangoValidationError, DjangoPermissionDenied, TenantError) as exc:
            return _err(exc)
        return Response(_campaign_summary(campaign), status=201)


class CampaignSendAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]
    permission_key = "campaigns.manage"

    def post(self, request, public_id):
        campaign = get_object_or_404(Campaign.objects.filter(tenant=request.tenant), public_id=public_id)
        try:
            result = services.send_campaign(
                tenant=request.tenant,
                campaign=campaign,
                actor=request.user,
                membership=request.membership,
            )
        except (DjangoValidationError, DjangoPermissionDenied, TenantError) as exc:
            return _err(exc)
        campaign.refresh_from_db()
        return Response({"campaign": _campaign_summary(campaign), "results": result})


class CampaignScheduleAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]
    permission_key = "campaigns.manage"

    def post(self, request, public_id):
        campaign = get_object_or_404(Campaign.objects.filter(tenant=request.tenant), public_id=public_id)
        try:
            campaign = services.schedule_campaign(
                tenant=request.tenant,
                campaign=campaign,
                actor=request.user,
                membership=request.membership,
                scheduled_at=_parse_datetime(request.data.get("scheduled_at"), "scheduled_at"),
            )
        except (DjangoValidationError, DjangoPermissionDenied, TenantError) as exc:
            return _err(exc)
        return Response(_campaign_summary(campaign))


class CampaignCancelAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]
    permission_key = "campaigns.manage"

    def post(self, request, public_id):
        campaign = get_object_or_404(Campaign.objects.filter(tenant=request.tenant), public_id=public_id)
        try:
            campaign = services.cancel_campaign(
                tenant=request.tenant,
                campaign=campaign,
                actor=request.user,
                membership=request.membership,
                reason=request.data.get("reason", ""),
            )
        except (DjangoValidationError, DjangoPermissionDenied, TenantError) as exc:
            return _err(exc)
        return Response(_campaign_summary(campaign))


class CampaignMetricsAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]
    permission_key = "marketing.view"

    def get(self, request, public_id):
        campaign = get_object_or_404(Campaign.objects.filter(tenant=request.tenant), public_id=public_id)
        return Response({
            "campaign": _campaign_summary(campaign),
            "metrics": services.campaign_metrics(tenant=request.tenant, campaign=campaign),
            "events": list(CampaignEvent.objects.filter(campaign=campaign).values("event_type", "metadata", "created_at")),
        })


class CampaignReportAPIView(CampaignMetricsAPIView):
    pass


class ConsentAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]
    permission_key = "consent.manage"

    def get(self, request):
        qs = ContactConsent.objects.filter(tenant=request.tenant).select_related("contact").order_by("-changed_at")
        if request.query_params.get("contact"):
            qs = qs.filter(contact__public_id=request.query_params["contact"])
        paginator = StandardPagination()
        page = paginator.paginate_queryset(qs, request, view=self)
        return paginator.get_paginated_response([
            {"id": row.pk, "contact": str(row.contact.public_id), "channel": row.channel, "status": row.status, "source": row.source, "changed_at": row.changed_at}
            for row in page
        ])

    def post(self, request):
        contact = get_object_or_404(Contact.objects.filter(tenant=request.tenant), public_id=request.data.get("contact"))
        try:
            consent = services.set_consent(
                tenant=request.tenant,
                actor=request.user,
                membership=request.membership,
                contact=contact,
                channel=request.data.get("channel", "whatsapp"),
                status=request.data.get("status", ContactConsent.Status.OPTED_OUT),
                source=request.data.get("source", "manual"),
                notes=request.data.get("notes", ""),
            )
        except (DjangoValidationError, DjangoPermissionDenied, TenantError) as exc:
            return _err(exc)
        return Response({"id": consent.pk, "status": consent.status}, status=201)


class MarketingTemplatesAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]
    permission_key = "templates.view"

    def get(self, request):
        qs = WhatsAppTemplate.objects.filter(tenant=request.tenant)
        if request.query_params.get("channel"):
            qs = qs.filter(whatsapp_account__channel__pk=request.query_params["channel"])
        if request.query_params.get("status"):
            qs = qs.filter(status=request.query_params["status"])
        return Response([
            {"id": obj.pk, "name": obj.name, "language": obj.language, "status": obj.status, "category": obj.category, "body": obj.body, "channel": obj.whatsapp_account.channel_id}
            for obj in qs.select_related("whatsapp_account").order_by("name", "language")
        ])


class ContentItemAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]

    def get_permissions(self):
        self.permission_key = "content.manage" if self.request.method == "POST" else "marketing.view"
        return super().get_permissions()

    def get(self, request):
        qs = ContentItem.objects.filter(tenant=request.tenant).order_by("scheduled_for", "-created_at")
        if request.query_params.get("status"):
            qs = qs.filter(status=request.query_params["status"])
        paginator = StandardPagination()
        page = paginator.paginate_queryset(qs, request, view=self)
        return paginator.get_paginated_response([
            {"id": item.pk, "title": item.title, "body": item.body, "status": item.status, "channel": item.channel, "scheduled_for": item.scheduled_for, "published_at": item.published_at}
            for item in page
        ])

    def post(self, request):
        try:
            item = services.create_content_item(
                tenant=request.tenant,
                actor=request.user,
                membership=request.membership,
                title=request.data.get("title"),
                body=request.data.get("body", ""),
                channel=request.data.get("channel", "whatsapp"),
                status=request.data.get("status", ContentItem.Status.IDEA),
                scheduled_for=_parse_datetime(request.data.get("scheduled_for"), "scheduled_for"),
            )
        except (DjangoValidationError, DjangoPermissionDenied, TenantError) as exc:
            return _err(exc)
        return Response({"id": item.pk, "title": item.title, "status": item.status}, status=201)


class ContentItemDetailAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]
    permission_key = "content.manage"

    def patch(self, request, item_id):
        item = get_object_or_404(ContentItem.objects.filter(tenant=request.tenant), pk=item_id)
        fields = {}
        for field in ("title", "body", "channel", "status"):
            if field in request.data:
                fields[field] = request.data.get(field)
        if "scheduled_for" in request.data:
            try:
                fields["scheduled_for"] = _parse_datetime(request.data.get("scheduled_for"), "scheduled_for")
            except DjangoValidationError as exc:
                return _err(exc)
        try:
            item = services.update_content_item(
                tenant=request.tenant,
                actor=request.user,
                membership=request.membership,
                content_item=item,
                **fields,
            )
        except (DjangoValidationError, DjangoPermissionDenied, TenantError) as exc:
            return _err(exc)
        return Response({"id": item.pk, "title": item.title, "status": item.status, "scheduled_for": item.scheduled_for})
