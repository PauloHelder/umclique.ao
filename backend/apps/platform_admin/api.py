from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.core.exceptions import ValidationError as DjangoValidationError
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import User
from apps.billing import services as billing_services
from apps.billing.models import Plan
from apps.core.api.pagination import StandardPagination
from apps.organizations.models import Organization
from apps.whatsapp.models import Channel

from . import services


def _err(exc, status=400):
    if isinstance(exc, DjangoPermissionDenied):
        return Response({'error': {'code': 'forbidden', 'message': str(exc), 'details': {}}}, status=403)
    return Response({'error': {'code': 'validation_error', 'message': list(getattr(exc,'messages',[str(exc)])), 'details': {}}}, status=status)


class PlatformPermission(IsAuthenticated):
    def has_permission(self, request, view):
        return super().has_permission(request, view) and getattr(request.user, 'is_platform_admin', False)


class MetricsAPIView(APIView):
    permission_classes = [PlatformPermission]
    def get(self, request):
        return Response(services.global_metrics(actor=request.user))


class OrganizationsAPIView(APIView):
    permission_classes = [PlatformPermission]
    def get(self, request):
        qs = services.list_organizations(actor=request.user, status=request.query_params.get('status',''))
        p = StandardPagination(); page = p.paginate_queryset(qs, request, view=self)
        return p.get_paginated_response([{'public_id': str(o.public_id), 'name': o.trading_name or o.legal_name, 'status': o.status, 'tenant_id': o.tenant_id, 'email': o.email} for o in page])


class OrganizationStatusAPIView(APIView):
    permission_classes = [PlatformPermission]
    def patch(self, request, public_id):
        org = get_object_or_404(Organization._base_manager.select_related('tenant'), public_id=public_id)
        try:
            org = services.update_organization_status(actor=request.user, organization=org, status=request.data.get('status'), reason=request.data.get('reason',''), ip_address=request.META.get('REMOTE_ADDR'))
        except (DjangoValidationError, DjangoPermissionDenied) as exc:
            return _err(exc)
        return Response({'public_id': str(org.public_id), 'status': org.status})


class UsersAPIView(APIView):
    permission_classes = [PlatformPermission]
    def get(self, request):
        qs = services.list_users(actor=request.user, q=request.query_params.get('q',''))
        p = StandardPagination(); page = p.paginate_queryset(qs, request, view=self)
        return p.get_paginated_response([{'public_id': str(u.public_id), 'email': u.email, 'full_name': u.full_name, 'is_active': u.is_active, 'is_platform_admin': u.is_platform_admin, 'is_customer_success_staff': u.is_customer_success_staff} for u in page])

    def post(self, request):
        """Cria um utilizador (PRD Módulo 02 — gestão de utilizadores)."""
        organization = None
        raw_organization = request.data.get("organization") or request.data.get("organization_id")
        if raw_organization:
            organization = get_object_or_404(
                Organization._base_manager, public_id=raw_organization
            )
        try:
            user = services.create_user(
                actor=request.user,
                email=request.data.get("email", ""),
                full_name=request.data.get("full_name", ""),
                password=request.data.get("password", ""),
                organization=organization,
                role_key=request.data.get("role") or "agent",
                ip_address=request.META.get("REMOTE_ADDR"),
            )
        except (DjangoValidationError, DjangoPermissionDenied) as exc:
            return _err(exc)
        return Response(
            {
                "public_id": str(user.public_id),
                "email": user.email,
                "full_name": user.full_name,
                "is_active": user.is_active,
                "organization": str(organization.public_id) if organization else None,
            },
            status=201,
        )


class UserStatusAPIView(APIView):
    permission_classes = [PlatformPermission]
    def patch(self, request, public_id):
        user = get_object_or_404(User, public_id=public_id)
        try:
            user = services.update_user_status(
                actor=request.user,
                user=user,
                is_active=bool(request.data.get("is_active")) if "is_active" in request.data else None,
                is_customer_success_staff=bool(request.data.get("is_customer_success_staff")) if "is_customer_success_staff" in request.data else None,
                ip_address=request.META.get("REMOTE_ADDR"),
            )
        except (DjangoValidationError, DjangoPermissionDenied) as exc:
            return _err(exc)
        return Response({'public_id': str(user.public_id), 'is_active': user.is_active, 'is_customer_success_staff': user.is_customer_success_staff})


class PlansAPIView(APIView):
    permission_classes = [PlatformPermission]
    def get(self, request):
        qs = services.list_plans(actor=request.user)
        p = StandardPagination(); page = p.paginate_queryset(qs, request, view=self)
        return p.get_paginated_response([{'public_id': str(o.public_id), 'name': o.name, 'slug': o.slug, 'price_monthly': str(o.price_monthly), 'price_annual': str(o.price_annual), 'is_active': o.is_active, 'limits': o.limits, 'features': o.features} for o in page])

    def post(self, request):
        try:
            plan = billing_services.create_plan(
                actor=request.user,
                name=request.data.get("name"),
                slug=request.data.get("slug", ""),
                description=request.data.get("description", ""),
                price_monthly=request.data.get("price_monthly", 0),
                price_annual=request.data.get("price_annual", 0),
                currency=request.data.get("currency", "AOA"),
                trial_days=request.data.get("trial_days", 0),
                limits=request.data.get("limits") or {},
                features=request.data.get("features") or {},
                is_active=request.data.get("is_active", True),
                is_public=request.data.get("is_public", True),
            )
        except (DjangoValidationError, DjangoPermissionDenied) as exc:
            return _err(exc)
        return Response(
            {"public_id": str(plan.public_id), "name": plan.name, "slug": plan.slug},
            status=201,
        )


class PlanDetailAPIView(APIView):
    permission_classes = [PlatformPermission]
    def patch(self, request, public_id):
        plan = get_object_or_404(Plan, public_id=public_id)
        try:
            plan = services.update_plan(actor=request.user, plan=plan, **request.data)
        except (DjangoValidationError, DjangoPermissionDenied) as exc:
            return _err(exc)
        return Response({'public_id': str(plan.public_id), 'name': plan.name, 'is_active': plan.is_active, 'limits': plan.limits, 'features': plan.features})


class ChannelsAPIView(APIView):
    permission_classes = [PlatformPermission]
    def get(self, request):
        qs = services.list_channels(actor=request.user).select_related("whatsapp_account")
        p = StandardPagination(); page = p.paginate_queryset(qs, request, view=self)
        return p.get_paginated_response(
            [
                {
                    "public_id": str(obj.public_id),
                    "name": obj.name,
                    "status": obj.status,
                    "provider": getattr(getattr(obj, "whatsapp_account", None), "provider", None),
                    "tenant_id": obj.tenant_id,
                }
                for obj in page
            ]
        )


class ChannelStatusAPIView(APIView):
    permission_classes = [PlatformPermission]
    def patch(self, request, public_id):
        channel = get_object_or_404(Channel.objects.unscoped().select_related('tenant'), public_id=public_id)
        try:
            channel = services.update_channel_status(actor=request.user, channel=channel, status=request.data.get('status'), ip_address=request.META.get('REMOTE_ADDR'))
        except (DjangoValidationError, DjangoPermissionDenied) as exc:
            return _err(exc)
        return Response({'public_id': str(channel.public_id), 'status': channel.status})


class UsageAPIView(APIView):
    permission_classes = [PlatformPermission]
    def get(self, request):
        return Response({'results': services.usage_overview(actor=request.user)})


class AuditLogsAPIView(APIView):
    permission_classes = [PlatformPermission]

    def get(self, request):
        date_from = _parse_audit_date(request.query_params.get("date_from"), end=False)
        date_to = _parse_audit_date(request.query_params.get("date_to"), end=True)
        qs = services.list_audit_logs(
            actor=request.user,
            tenant_id=request.query_params.get("tenant_id") or None,
            actor_filter=request.query_params.get("actor", ""),
            action=request.query_params.get("action", ""),
            date_from=date_from,
            date_to=date_to,
        )
        p = StandardPagination(); page = p.paginate_queryset(qs, request, view=self)
        return p.get_paginated_response([{'id': o.id, 'action': o.action, 'target_type': o.target_type, 'target_id': o.target_id, 'actor': getattr(o.actor,'email',None), 'tenant_id': o.tenant_id, 'metadata': o.metadata, 'created_at': o.created_at} for o in page])


def _parse_audit_date(raw, *, end):
    if not raw:
        return None
    value = parse_datetime(raw)
    if value is not None:
        return timezone.make_aware(value, timezone.get_current_timezone()) if timezone.is_naive(value) else value
    parsed = parse_date(raw)
    if parsed is None:
        from rest_framework.exceptions import ValidationError

        raise ValidationError({"detail": ["A data tem de estar no formato ISO 8601."]})
    from datetime import datetime, time

    return timezone.make_aware(
        datetime.combine(parsed, time.max if end else time.min),
        timezone.get_current_timezone(),
    )
