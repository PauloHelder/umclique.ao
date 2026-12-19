"""Autenticação — API REST (API_SPECIFICATION.md §4.1): token e `/me/`."""
from django.contrib.auth import authenticate
from rest_framework import serializers
from rest_framework.authtoken.models import Token
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.accounts.models import User
from apps.organizations.api.serializers import OrganizationSerializer
from apps.organizations.models import Membership
from apps.organizations.services import get_active_memberships


class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["public_id", "email", "full_name", "is_platform_admin"]


class MembershipSerializer(serializers.ModelSerializer):
    organization = OrganizationSerializer(read_only=True)
    role = serializers.CharField(source="role.key", read_only=True)

    class Meta:
        model = Membership
        fields = ["organization", "role", "status", "joined_at"]


class TokenSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True, trim_whitespace=False)

    def validate(self, attrs):
        user = authenticate(
            request=self.context["request"], username=attrs["email"], password=attrs["password"]
        )
        if user is None:
            # Mensagem igual para email desconhecido e password errada.
            raise serializers.ValidationError("Email ou palavra-passe inválidos.", code="invalid")
        attrs["user"] = user
        return attrs


class TokenView(APIView):
    """`POST /auth/token/` — troca email/password por um token de API."""

    authentication_classes = []
    permission_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "login"

    def post(self, request):
        serializer = TokenSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        user = serializer.validated_data["user"]
        token, _ = Token.objects.get_or_create(user=user)
        return Response({"token": token.key, "user": UserSerializer(user).data})


class MeView(APIView):
    """`GET /me/` — utilizador + memberships activas."""

    def get(self, request):
        memberships = get_active_memberships(request.user).select_related("organization")
        return Response(
            {
                "user": UserSerializer(request.user).data,
                "memberships": MembershipSerializer(memberships, many=True).data,
            }
        )
