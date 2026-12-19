from apps.organizations.permissions import PermissionChecker


def permissions(request):
    """Expõe `perms_key` aos templates (resolvido de forma preguiçosa — sem consulta extra
    quando não é usado)."""
    user = getattr(request, "user", None)
    if user is None:
        return {}
    return {"perms_key": PermissionChecker(user, getattr(request, "membership", None))}
