"""Organizações — API REST (API_SPECIFICATION.md §4.1)."""
from rest_framework import generics
from rest_framework.permissions import SAFE_METHODS, IsAuthenticated
from rest_framework.response import Response

from apps.organizations.services import create_organization, update_organization

from .permissions import ActiveOrganizationPermission, HasPermissionKey
from .serializers import OrganizationSerializer, user_organizations


class OrganizationListCreateView(generics.ListCreateAPIView):
    """`GET` — organizações do utilizador autenticado; `POST` — autocadastro."""

    serializer_class = OrganizationSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return user_organizations(self.request.user)

    def perform_create(self, serializer):
        serializer.instance = create_organization(
            user=self.request.user, **serializer.validated_data
        )


class OrganizationCurrentView(generics.RetrieveUpdateAPIView):
    """Organização activa (header `X-Organization-ID`). Só quem tem `tenant.update` escreve."""

    serializer_class = OrganizationSerializer
    permission_classes = [IsAuthenticated, ActiveOrganizationPermission]
    permission_key = "tenant.update"
    http_method_names = ["get", "patch", "head", "options"]

    def get_permissions(self):
        permissions = [IsAuthenticated(), ActiveOrganizationPermission()]
        if self.request.method not in SAFE_METHODS:
            permissions.append(HasPermissionKey())
        return permissions

    def get_object(self):
        return self.request.organization

    def update(self, request, *args, **kwargs):
        partial = kwargs.pop("partial", False)
        serializer = self.get_serializer(request.organization, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        # Verificação de tenant no serviço (PRD 5.3), não na view.
        organization = update_organization(
            tenant=request.tenant, organization=request.organization, **serializer.validated_data
        )
        return Response(self.get_serializer(organization).data)
