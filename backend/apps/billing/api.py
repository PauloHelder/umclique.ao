from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.core.exceptions import ValidationError as DjangoValidationError
from django.shortcuts import get_object_or_404
from django.utils.dateparse import parse_datetime
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.api.pagination import StandardPagination
from apps.organizations.api.permissions import ActiveOrganizationPermission, HasPermissionKey
from apps.organizations.models import Organization

from . import services
from .models import Invoice, Payment, Plan, Subscription


def _err(exc):
    if isinstance(exc, DjangoPermissionDenied):
        return Response({"error": {"code": "forbidden", "message": str(exc), "details": {}}}, status=403)
    return Response({"error": {"code": "validation_error", "message": list(getattr(exc, 'messages', [str(exc)])), "details": {}}}, status=400)


def _dt(value):
    if not value:
        return None
    dt = parse_datetime(str(value))
    return dt


class PlanAPIView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        qs = Plan.objects.filter(is_active=True, is_public=True).order_by('price_monthly', 'name')
        p = StandardPagination(); page = p.paginate_queryset(qs, request, view=self)
        return p.get_paginated_response([{
            'id': p_.id, 'public_id': str(p_.public_id), 'name': p_.name, 'slug': p_.slug,
            'price_monthly': str(p_.price_monthly), 'price_annual': str(p_.price_annual), 'currency': p_.currency,
            'trial_days': p_.trial_days, 'limits': p_.limits, 'features': p_.features,
        } for p_ in page])

    def post(self, request):
        try:
            plan = services.create_plan(
                actor=request.user,
                name=request.data.get('name'),
                slug=request.data.get('slug', ''),
                description=request.data.get('description', ''),
                price_monthly=request.data.get('price_monthly', 0),
                price_annual=request.data.get('price_annual', 0),
                currency=request.data.get('currency', 'AOA'),
                trial_days=request.data.get('trial_days', 0),
                limits=request.data.get('limits') or {},
                features=request.data.get('features') or {},
                is_active=request.data.get('is_active', True),
                is_public=request.data.get('is_public', True),
            )
        except (DjangoValidationError, DjangoPermissionDenied) as exc:
            return _err(exc)
        return Response({'id': plan.id, 'public_id': str(plan.public_id), 'name': plan.name, 'slug': plan.slug}, status=201)


class CurrentSubscriptionAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]
    permission_key = 'billing.view'

    def get(self, request):
        return Response(services.check_subscription_access(tenant=request.tenant))


class ManualActivateAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        # Apenas superadmin (servico valida). Tenant resolvido pela organizacao informada.
        plan = get_object_or_404(Plan, public_id=request.data.get('plan'))
        org = get_object_or_404(Organization._base_manager.select_related('tenant'), public_id=request.data.get('organization'))
        try:
            sub = services.activate_subscription_manual(
                tenant=org.tenant, actor=request.user, plan=plan, organization=org,
                billing_cycle=request.data.get('billing_cycle', Subscription.BillingCycle.MONTHLY),
                start_at=_dt(request.data.get('start_at')), end_at=_dt(request.data.get('end_at')),
                notes=request.data.get('notes', ''),
            )
        except (DjangoValidationError, DjangoPermissionDenied) as exc:
            return _err(exc)
        return Response({'id': sub.id, 'public_id': str(sub.public_id), 'status': sub.status, 'current_period_start': sub.current_period_start, 'current_period_end': sub.current_period_end}, status=201)


class TrialAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]
    permission_key = 'billing.manage'

    def post(self, request):
        plan = get_object_or_404(Plan, public_id=request.data.get('plan'))
        try:
            sub = services.start_trial(tenant=request.tenant, actor=request.user, membership=request.membership, plan=plan, organization=request.organization)
        except (DjangoValidationError, DjangoPermissionDenied) as exc:
            return _err(exc)
        return Response({'id': sub.id, 'status': sub.status, 'trial_ends_at': sub.trial_ends_at, 'current_period_end': sub.current_period_end}, status=201)


class SubscriptionActionAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]
    permission_key = 'billing.manage'

    def post(self, request, public_id, action):
        sub = get_object_or_404(Subscription.objects.filter(tenant=request.tenant), public_id=public_id)
        try:
            if action == 'cancel':
                sub = services.cancel_subscription(tenant=request.tenant, actor=request.user, membership=request.membership, subscription=sub, reason=request.data.get('reason',''), immediate=bool(request.data.get('immediate', False)))
            elif action == "reactivate":
                sub = services.reactivate_subscription(tenant=request.tenant, actor=request.user, membership=request.membership, subscription=sub)
            elif action == 'renew':
                sub = services.renew_subscription(tenant=request.tenant, actor=request.user, membership=request.membership, subscription=sub)
            elif action == 'past-due':
                sub = services.mark_past_due(tenant=request.tenant, subscription=sub, actor=request.user)
            else:
                return Response({'error': {'code': 'validation_error', 'message': 'Accao invalida.', 'details': {}}}, status=400)
        except (DjangoValidationError, DjangoPermissionDenied) as exc:
            return _err(exc)
        return Response({'id': sub.id, 'status': sub.status, 'current_period_end': sub.current_period_end})


class PaymentAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]

    def get_permissions(self):
        self.permission_key = "billing.view" if self.request.method == "GET" else "billing.manage"
        return super().get_permissions()

    def get(self, request):
        qs = Payment.objects.filter(tenant=request.tenant).select_related('subscription').order_by('-paid_at')
        p = StandardPagination(); page = p.paginate_queryset(qs, request, view=self)
        return p.get_paginated_response([{'id': o.id, 'amount': str(o.amount), 'currency': o.currency, 'status': o.status, 'method': o.method, 'reference': o.reference, 'paid_at': o.paid_at} for o in page])

    def post(self, request):
        sub = get_object_or_404(Subscription.objects.filter(tenant=request.tenant), public_id=request.data.get('subscription'))
        invoice = None
        if request.data.get('invoice'):
            invoice = get_object_or_404(Invoice.objects.filter(tenant=request.tenant), public_id=request.data.get('invoice'))
        try:
            payment = services.record_payment(
                tenant=request.tenant, actor=request.user, membership=request.membership, subscription=sub,
                amount=request.data.get('amount'), currency=request.data.get('currency', sub.plan.currency),
                method=request.data.get('method', Payment.Method.MANUAL), reference=request.data.get('reference',''),
                notes=request.data.get('notes',''), status=request.data.get('status', Payment.Status.PENDING), invoice=invoice,
            )
        except (DjangoValidationError, DjangoPermissionDenied) as exc:
            return _err(exc)
        return Response({'id': payment.id, 'public_id': str(payment.public_id), 'status': payment.status, 'amount': str(payment.amount)}, status=201)


class PlatformPaymentConfirmAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, public_id):
        payment = get_object_or_404(
            Payment.objects.unscoped().select_related("tenant", "invoice", "subscription__organization"),
            public_id=public_id,
        )
        try:
            payment = services.confirm_payment(
                tenant=payment.tenant,
                actor=request.user,
                payment=payment,
            )
        except (DjangoValidationError, DjangoPermissionDenied) as exc:
            return _err(exc)
        return Response(
            {
                "public_id": str(payment.public_id),
                "status": payment.status,
                "confirmed_by": payment.confirmed_by_id,
                "paid_at": payment.paid_at,
            }
        )


class InvoiceAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]
    def get_permissions(self):
        self.permission_key = 'billing.manage' if self.request.method == 'POST' else 'billing.view'
        return super().get_permissions()

    def get(self, request):
        qs = Invoice.objects.filter(tenant=request.tenant).select_related('subscription').order_by('-issued_at')
        p = StandardPagination(); page = p.paginate_queryset(qs, request, view=self)
        return p.get_paginated_response([{'id': o.id, 'public_id': str(o.public_id), 'number': o.number, 'amount': str(o.amount), 'currency': o.currency, 'status': o.status, 'period_start': o.period_start, 'period_end': o.period_end} for o in page])

    def post(self, request):
        sub = get_object_or_404(Subscription.objects.filter(tenant=request.tenant), public_id=request.data.get('subscription'))
        try:
            inv = services.create_invoice(tenant=request.tenant, actor=request.user, membership=request.membership, subscription=sub, amount=request.data.get('amount'), currency=request.data.get('currency'), due_at=_dt(request.data.get('due_at')), notes=request.data.get('notes',''))
        except (DjangoValidationError, DjangoPermissionDenied) as exc:
            return _err(exc)
        return Response({'id': inv.id, 'public_id': str(inv.public_id), 'number': inv.number, 'status': inv.status}, status=201)
