"""API REST de Appointments & Scheduling (API_SPECIFICATION.md 4.4 / modulo 06).

Contratos: `GET/POST /appointments/?from=&to=&professional=`,
`GET/PATCH /appointments/{id}/`, `POST /appointments/{id}/remind/` e CRUD de
servicos, profissionais e disponibilidade. Todas as rotas exigem token,
organizacao activa (`X-Organization-ID`) e a permissao correspondente.
"""

import uuid
from datetime import datetime, time

from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.core.exceptions import ValidationError as DjangoValidationError
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime
from rest_framework import serializers, status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.api.exceptions import error_body
from apps.core.api.pagination import StandardPagination
from apps.crm.models import Contact
from apps.organizations.api.permissions import ActiveOrganizationPermission, HasPermissionKey

from . import services
from .models import (
    Appointment,
    AppointmentStatusHistory,
    Availability,
    Professional,
    Service,
)

# --- Serializers -------------------------------------------------------------


class ContactBriefSerializer(serializers.ModelSerializer):
    full_name = serializers.CharField(read_only=True)

    class Meta:
        model = Contact
        fields = ["public_id", "full_name", "phone", "email"]
        read_only_fields = fields


class ServiceSerializer(serializers.ModelSerializer):
    class Meta:
        model = Service
        fields = [
            "id",
            "name",
            "description",
            "duration_minutes",
            "price",
            "is_active",
            "position",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class ProfessionalSerializer(serializers.ModelSerializer):
    user_name = serializers.SerializerMethodField()

    class Meta:
        model = Professional
        fields = [
            "id",
            "full_name",
            "specialty",
            "email",
            "phone",
            "user",
            "user_name",
            "is_active",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields

    def get_user_name(self, obj):
        return obj.user.full_name if obj.user_id else None


class AvailabilitySerializer(serializers.ModelSerializer):
    weekday_display = serializers.CharField(source="get_weekday_display", read_only=True)

    class Meta:
        model = Availability
        fields = [
            "id",
            "professional",
            "weekday",
            "weekday_display",
            "start_time",
            "end_time",
            "valid_from",
            "valid_to",
            "is_active",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class AppointmentStatusHistorySerializer(serializers.ModelSerializer):
    actor_name = serializers.SerializerMethodField()

    class Meta:
        model = AppointmentStatusHistory
        fields = [
            "id",
            "from_status",
            "to_status",
            "actor",
            "actor_name",
            "reason",
            "created_at",
        ]
        read_only_fields = fields

    def get_actor_name(self, obj):
        return obj.actor.full_name if obj.actor_id and obj.actor else "Sistema"


class AppointmentSerializer(serializers.ModelSerializer):
    contact = ContactBriefSerializer(read_only=True)
    professional = ProfessionalSerializer(read_only=True)
    service = ServiceSerializer(read_only=True)
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    history = AppointmentStatusHistorySerializer(
        source="status_history", many=True, read_only=True
    )

    class Meta:
        model = Appointment
        fields = [
            "public_id",
            "contact",
            "professional",
            "service",
            "start_at",
            "end_at",
            "status",
            "status_display",
            "notes",
            "cancelled_reason",
            "reminder_sent_at",
            "created_by",
            "history",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


# --- Helpers -----------------------------------------------------------------


def _validation_error(message: str):
    raise ValidationError({"detail": [message]})


def _from_django_validation(exc: DjangoValidationError):
    raise ValidationError({"detail": list(exc.messages)})


def _conflict_response(exc: DjangoValidationError) -> Response:
    message = (getattr(exc, "messages", None) or [str(exc)])[0]
    return Response(error_body("appointment_conflict", message), status=status.HTTP_409_CONFLICT)


def _resolve_contact(tenant, raw):
    if isinstance(raw, dict):
        raw = raw.get("public_id") or raw.get("id")
    if raw in (None, ""):
        return None
    text = str(raw).strip()
    qs = Contact.objects.unscoped().filter(tenant=tenant)
    contact = None
    try:
        contact = qs.filter(public_id=uuid.UUID(text)).first()
    except ValueError:
        contact = None
    if contact is None and text.isdigit():
        contact = qs.filter(pk=int(text)).first()
    return contact


def _resolve_professional(tenant, raw):
    if isinstance(raw, dict):
        raw = raw.get("id") or raw.get("pk")
    if raw in (None, ""):
        return None
    text = str(raw).strip()
    if not text.isdigit():
        return None
    return Professional.objects.unscoped().filter(tenant=tenant, pk=int(text)).first()


def _resolve_service(tenant, raw):
    if isinstance(raw, dict):
        raw = raw.get("id") or raw.get("pk")
    if raw in (None, ""):
        return None
    text = str(raw).strip()
    if not text.isdigit():
        return None
    return Service.objects.unscoped().filter(tenant=tenant, pk=int(text)).first()


def _get_appointment(public_id):
    return get_object_or_404(
        Appointment.objects.select_related(
            "contact", "professional__user", "service", "created_by"
        ).prefetch_related("status_history__actor"),
        public_id=public_id,
    )


def _get_service(tenant, pk):
    service = Service.objects.unscoped().filter(tenant=tenant, pk=pk).first()
    if service is None:
        from rest_framework.exceptions import NotFound

        raise NotFound()
    return service


def _get_professional(tenant, pk):
    professional = Professional.objects.unscoped().filter(tenant=tenant, pk=pk).first()
    if professional is None:
        from rest_framework.exceptions import NotFound

        raise NotFound()
    return professional


def _get_availability(tenant, pk):
    availability = Availability.objects.unscoped().filter(tenant=tenant, pk=pk).first()
    if availability is None:
        from rest_framework.exceptions import NotFound

        raise NotFound()
    return availability


def _parse_bound(raw, *, end_of_day: bool):
    if raw in (None, ""):
        return None
    text = str(raw).strip()
    parsed_dt = parse_datetime(text)
    if parsed_dt is not None:
        if timezone.is_naive(parsed_dt):
            parsed_dt = timezone.make_aware(parsed_dt, timezone.get_current_timezone())
        return parsed_dt
    parsed_date = parse_date(text)
    if parsed_date is None:
        _validation_error("As datas de filtro tem de estar em ISO 8601 (AAAA-MM-DD ou data/hora).")
    tz = timezone.get_current_timezone()
    if end_of_day:
        return timezone.make_aware(
            datetime.combine(parsed_date, time.max), tz
        )
    return timezone.make_aware(datetime.combine(parsed_date, time.min), tz)


# --- Marcacoes ----------------------------------------------------------------


class AppointmentCollectionAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]

    def get_permissions(self):
        self.permission_key = (
            "appointments.manage" if self.request.method == "POST" else "appointments.view"
        )
        return super().get_permissions()

    def get(self, request):
        tenant = request.tenant
        queryset = (
            Appointment.objects.filter(tenant=tenant)
            .select_related("contact", "professional__user", "service", "created_by")
            .prefetch_related("status_history__actor")
        )
        date_from = _parse_bound(request.query_params.get("from"), end_of_day=False)
        date_to = _parse_bound(request.query_params.get("to"), end_of_day=True)
        if date_from is not None:
            queryset = queryset.filter(start_at__gte=date_from)
        if date_to is not None:
            queryset = queryset.filter(start_at__lte=date_to)
        professional_filter = (request.query_params.get("professional") or "").strip()
        if professional_filter:
            if professional_filter.isdigit():
                queryset = queryset.filter(professional_id=int(professional_filter))
            else:
                queryset = queryset.filter(
                    professional__full_name__icontains=professional_filter
                )
        status_filter = (request.query_params.get("status") or "").strip()
        if status_filter:
            if status_filter not in Appointment.Status.values:
                _validation_error("Estado de marcacao invalido.")
            queryset = queryset.filter(status=status_filter)
        queryset = queryset.order_by("start_at", "id")
        paginator = StandardPagination()
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response(
            AppointmentSerializer(page, many=True).data
        )

    def post(self, request):
        data = request.data
        tenant = request.tenant
        contact = _resolve_contact(tenant, data.get("contact"))
        if contact is None:
            _validation_error("O campo `contact` e obrigatorio e tem de ser valido.")
        professional_raw = data.get("professional", data.get("professional_id"))
        professional = _resolve_professional(tenant, professional_raw)
        if professional is None:
            _validation_error("O campo `professional` e obrigatorio e tem de ser valido.")
        service_raw = data.get("service", data.get("service_id"))
        service = _resolve_service(tenant, service_raw)
        if service is None:
            _validation_error("O campo `service` e obrigatorio e tem de ser valido.")
        start_at = data.get("start_at")
        if start_at in (None, ""):
            _validation_error("O campo `start_at` e obrigatorio.")
        new_status = data.get("status") or Appointment.Status.REQUESTED
        try:
            appointment = services.create_appointment(
                tenant=tenant,
                actor=request.user,
                membership=request.membership,
                contact=contact,
                professional=professional,
                service=service,
                start_at=start_at,
                notes=data.get("notes") or "",
                status=new_status,
            )
        except services.AppointmentConflictError as exc:
            return _conflict_response(exc)
        except DjangoValidationError as exc:
            _from_django_validation(exc)
        except DjangoPermissionDenied as exc:
            raise PermissionDenied(str(exc)) from exc
        appointment = _get_appointment(appointment.public_id)
        return Response(
            AppointmentSerializer(appointment).data, status=status.HTTP_201_CREATED
        )


class AppointmentDetailAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]

    def get_permissions(self):
        self.permission_key = (
            "appointments.manage" if self.request.method == "PATCH" else "appointments.view"
        )
        return super().get_permissions()

    def get(self, request, public_id):
        appointment = _get_appointment(public_id)
        return Response(AppointmentSerializer(appointment).data)

    def patch(self, request, public_id):
        data = request.data
        tenant = request.tenant
        appointment = _get_appointment(public_id)
        target_status = str(data.get("status") or "").strip()
        if not target_status and "start_at" in data:
            target_status = Appointment.Status.RESCHEDULED
        if not target_status:
            _validation_error("O campo `status` e obrigatorio.")
        professional = None
        if data.get("professional") not in (None, "") or data.get("professional_id") not in (
            None,
            "",
        ):
            raw = data.get("professional") if data.get("professional") not in (None, "") else data.get("professional_id")
            professional = _resolve_professional(tenant, raw)
            if professional is None:
                _validation_error("O profissional indicado nao existe nesta organizacao.")
        service = None
        if data.get("service") not in (None, "") or data.get("service_id") not in (None, ""):
            raw = data.get("service") if data.get("service") not in (None, "") else data.get("service_id")
            service = _resolve_service(tenant, raw)
            if service is None:
                _validation_error("O servico indicado nao existe nesta organizacao.")
        notes = data.get("notes") if "notes" in data else None
        try:
            appointment = services.update_appointment_status(
                tenant=tenant,
                appointment=appointment,
                actor=request.user,
                membership=request.membership,
                status=target_status,
                reason=str(data.get("reason") or ""),
                start_at=data.get("start_at") if data.get("start_at") not in (None, "") else None,
                professional=professional,
                service=service,
                notes=notes,
            )
        except services.AppointmentConflictError as exc:
            return _conflict_response(exc)
        except DjangoValidationError as exc:
            _from_django_validation(exc)
        except DjangoPermissionDenied as exc:
            raise PermissionDenied(str(exc)) from exc
        appointment = _get_appointment(appointment.public_id)
        return Response(AppointmentSerializer(appointment).data)


class AppointmentReminderAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]
    permission_key = "appointments.manage"

    def post(self, request, public_id):
        appointment = _get_appointment(public_id)
        try:
            result = services.send_appointment_reminder(
                tenant=request.tenant,
                appointment=appointment,
                actor=request.user,
                membership=request.membership,
                force=bool(request.data.get("force")) if request.data else False,
            )
        except DjangoValidationError as exc:
            _from_django_validation(exc)
        except DjangoPermissionDenied as exc:
            raise PermissionDenied(str(exc)) from exc
        payload = {
            "appointment_id": result["public_id"],
            "status": "already_sent" if result.get("skipped") == "already_sent" else "sent",
            "whatsapp": result["whatsapp"],
            "email": result["email"],
            "reminder_sent_at": result["reminder_sent_at"],
        }
        return Response(payload)


# --- Servicos -----------------------------------------------------------------


class ServiceCollectionAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]

    def get_permissions(self):
        self.permission_key = (
            "services.manage" if self.request.method == "POST" else "appointments.view"
        )
        return super().get_permissions()

    def get(self, request):
        queryset = Service.objects.filter(tenant=request.tenant).order_by(
            "position", "name", "id"
        )
        active_filter = (request.query_params.get("active") or "").strip().lower()
        if active_filter in ("true", "1"):
            queryset = queryset.filter(is_active=True)
        elif active_filter in ("false", "0"):
            queryset = queryset.filter(is_active=False)
        paginator = StandardPagination()
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response(ServiceSerializer(page, many=True).data)

    def post(self, request):
        data = request.data
        name = data.get("name")
        if not isinstance(name, str) or not name.strip():
            _validation_error("O campo `name` e obrigatorio.")
        try:
            service = services.create_service(
                tenant=request.tenant,
                actor=request.user,
                membership=request.membership,
                name=name,
                description=data.get("description") or "",
                duration_minutes=data.get("duration_minutes", 30),
                price=data.get("price"),
                is_active=data.get("is_active", True),
                position=data.get("position", 0),
            )
        except DjangoValidationError as exc:
            _from_django_validation(exc)
        except DjangoPermissionDenied as exc:
            raise PermissionDenied(str(exc)) from exc
        return Response(ServiceSerializer(service).data, status=status.HTTP_201_CREATED)


class ServiceDetailAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]

    def get_permissions(self):
        self.permission_key = (
            "appointments.view" if self.request.method == "GET" else "services.manage"
        )
        return super().get_permissions()

    def get(self, request, pk):
        service = _get_service(request.tenant, pk)
        return Response(ServiceSerializer(service).data)

    def patch(self, request, pk):
        service = _get_service(request.tenant, pk)
        data = request.data
        fields = {}
        for key in (
            "name",
            "description",
            "duration_minutes",
            "price",
            "is_active",
            "position",
        ):
            if key in data:
                fields[key] = data.get(key)
        try:
            service = services.update_service(
                tenant=request.tenant,
                service=service,
                actor=request.user,
                membership=request.membership,
                **fields,
            )
        except DjangoValidationError as exc:
            _from_django_validation(exc)
        except DjangoPermissionDenied as exc:
            raise PermissionDenied(str(exc)) from exc
        return Response(ServiceSerializer(service).data)

    def delete(self, request, pk):
        service = _get_service(request.tenant, pk)
        try:
            services.delete_service(
                tenant=request.tenant,
                service=service,
                actor=request.user,
                membership=request.membership,
            )
        except DjangoValidationError as exc:
            _from_django_validation(exc)
        except DjangoPermissionDenied as exc:
            raise PermissionDenied(str(exc)) from exc
        return Response(status=status.HTTP_204_NO_CONTENT)


# --- Profissionais -------------------------------------------------------------


class ProfessionalCollectionAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]

    def get_permissions(self):
        self.permission_key = (
            "professionals.manage"
            if self.request.method == "POST"
            else "appointments.view"
        )
        return super().get_permissions()

    def get(self, request):
        queryset = (
            Professional.objects.filter(tenant=request.tenant)
            .select_related("user")
            .order_by("full_name", "id")
        )
        active_filter = (request.query_params.get("active") or "").strip().lower()
        if active_filter in ("true", "1"):
            queryset = queryset.filter(is_active=True)
        elif active_filter in ("false", "0"):
            queryset = queryset.filter(is_active=False)
        paginator = StandardPagination()
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response(
            ProfessionalSerializer(page, many=True).data
        )

    def post(self, request):
        data = request.data
        full_name = data.get("full_name")
        if not isinstance(full_name, str) or not full_name.strip():
            _validation_error("O campo `full_name` e obrigatorio.")
        user = None
        if data.get("user") not in (None, ""):
            from apps.accounts.models import User

            raw_user = data.get("user")
            text_user = str(raw_user).strip()
            user = User.objects.filter(pk=int(text_user)).first() if text_user.isdigit() else None
            if user is None:
                _validation_error("O utilizador indicado nao existe.")
        try:
            professional = services.create_professional(
                tenant=request.tenant,
                actor=request.user,
                membership=request.membership,
                full_name=full_name,
                specialty=data.get("specialty") or "",
                email=data.get("email") or "",
                phone=data.get("phone") or "",
                user=user,
                is_active=data.get("is_active", True),
            )
        except DjangoValidationError as exc:
            _from_django_validation(exc)
        except DjangoPermissionDenied as exc:
            raise PermissionDenied(str(exc)) from exc
        professional = (
            Professional.objects.select_related("user").get(pk=professional.pk)
        )
        return Response(
            ProfessionalSerializer(professional).data, status=status.HTTP_201_CREATED
        )


class ProfessionalDetailAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]

    def get_permissions(self):
        self.permission_key = (
            "appointments.view" if self.request.method == "GET" else "professionals.manage"
        )
        return super().get_permissions()

    def get(self, request, pk):
        professional = _get_professional(request.tenant, pk)
        return Response(ProfessionalSerializer(professional).data)

    def patch(self, request, pk):
        professional = _get_professional(request.tenant, pk)
        data = request.data
        fields = {}
        for key in ("full_name", "specialty", "email", "phone", "is_active"):
            if key in data:
                fields[key] = data.get(key)
        if "user" in data:
            raw_user = data.get("user")
            if raw_user in (None, ""):
                fields["user"] = None
            else:
                from apps.accounts.models import User

                text_user = str(raw_user).strip()
                user = (
                    User.objects.filter(pk=int(text_user)).first()
                    if text_user.isdigit()
                    else None
                )
                if user is None:
                    _validation_error("O utilizador indicado nao existe.")
                fields["user"] = user
        try:
            professional = services.update_professional(
                tenant=request.tenant,
                professional=professional,
                actor=request.user,
                membership=request.membership,
                **fields,
            )
        except DjangoValidationError as exc:
            _from_django_validation(exc)
        except DjangoPermissionDenied as exc:
            raise PermissionDenied(str(exc)) from exc
        return Response(ProfessionalSerializer(professional).data)

    def delete(self, request, pk):
        professional = _get_professional(request.tenant, pk)
        try:
            services.delete_professional(
                tenant=request.tenant,
                professional=professional,
                actor=request.user,
                membership=request.membership,
            )
        except DjangoValidationError as exc:
            _from_django_validation(exc)
        except DjangoPermissionDenied as exc:
            raise PermissionDenied(str(exc)) from exc
        return Response(status=status.HTTP_204_NO_CONTENT)


# --- Disponibilidade -----------------------------------------------------------


class AvailabilityCollectionAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]

    def get_permissions(self):
        self.permission_key = (
            "availability.manage"
            if self.request.method == "POST"
            else "appointments.view"
        )
        return super().get_permissions()

    def get(self, request):
        queryset = (
            Availability.objects.filter(tenant=request.tenant)
            .select_related("professional")
            .order_by("professional__full_name", "weekday", "start_time", "id")
        )
        raw_professional = (request.query_params.get("professional") or "").strip()
        if raw_professional:
            if not raw_professional.isdigit():
                _validation_error("O parametro `professional` tem de ser numerico.")
            queryset = queryset.filter(professional_id=int(raw_professional))
        paginator = StandardPagination()
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response(
            AvailabilitySerializer(page, many=True).data
        )

    def post(self, request):
        data = request.data
        professional = _resolve_professional(request.tenant, data.get("professional"))
        if professional is None:
            _validation_error("O campo `professional` e obrigatorio e tem de ser valido.")
        if data.get("weekday") in (None, ""):
            _validation_error("O campo `weekday` e obrigatorio.")
        if data.get("start_time") in (None, "") or data.get("end_time") in (None, ""):
            _validation_error("Os campos `start_time` e `end_time` sao obrigatorios.")
        try:
            availability = services.create_availability(
                tenant=request.tenant,
                actor=request.user,
                membership=request.membership,
                professional=professional,
                weekday=data.get("weekday"),
                start_time=data.get("start_time"),
                end_time=data.get("end_time"),
                valid_from=data.get("valid_from"),
                valid_to=data.get("valid_to"),
                is_active=data.get("is_active", True),
            )
        except DjangoValidationError as exc:
            _from_django_validation(exc)
        except DjangoPermissionDenied as exc:
            raise PermissionDenied(str(exc)) from exc
        return Response(
            AvailabilitySerializer(availability).data, status=status.HTTP_201_CREATED
        )


class AvailabilityDetailAPIView(APIView):
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission, HasPermissionKey]

    def get_permissions(self):
        self.permission_key = (
            "appointments.view"
            if self.request.method == "GET"
            else "availability.manage"
        )
        return super().get_permissions()

    def get(self, request, pk):
        availability = _get_availability(request.tenant, pk)
        return Response(AvailabilitySerializer(availability).data)

    def patch(self, request, pk):
        availability = _get_availability(request.tenant, pk)
        data = request.data
        fields = {}
        if "professional" in data:
            professional = _resolve_professional(request.tenant, data.get("professional"))
            if professional is None:
                _validation_error("O profissional indicado nao existe nesta organizacao.")
            fields["professional"] = professional
        for key in (
            "weekday",
            "start_time",
            "end_time",
            "valid_from",
            "valid_to",
            "is_active",
        ):
            if key in data:
                fields[key] = data.get(key)
        try:
            availability = services.update_availability(
                tenant=request.tenant,
                availability=availability,
                actor=request.user,
                membership=request.membership,
                **fields,
            )
        except DjangoValidationError as exc:
            _from_django_validation(exc)
        except DjangoPermissionDenied as exc:
            raise PermissionDenied(str(exc)) from exc
        return Response(AvailabilitySerializer(availability).data)

    def delete(self, request, pk):
        availability = _get_availability(request.tenant, pk)
        try:
            services.delete_availability(
                tenant=request.tenant,
                availability=availability,
                actor=request.user,
                membership=request.membership,
            )
        except DjangoValidationError as exc:
            _from_django_validation(exc)
        except DjangoPermissionDenied as exc:
            raise PermissionDenied(str(exc)) from exc
        return Response(status=status.HTTP_204_NO_CONTENT)
