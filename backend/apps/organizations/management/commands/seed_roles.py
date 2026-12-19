"""Semeia permissões, papéis do sistema e respectivas ligações a partir da matriz.

Idempotente e reconciliador: pode correr em cada deploy (`python manage.py seed_roles`).
Ligações de papéis do sistema que deixaram de constar da matriz são removidas.
"""
from django.core.management.base import BaseCommand
from django.db import transaction

from apps.organizations.models import Permission, Role, RolePermission
from apps.organizations.permissions import PERMISSION_MATRIX, SYSTEM_ROLES


class Command(BaseCommand):
    help = "Semeia permissões e papéis do sistema conforme docs/PERMISSIONS_MATRIX.md."

    def handle(self, *args, **options):
        with transaction.atomic():
            permission_ids = {}
            for module, entries in PERMISSION_MATRIX.items():
                for key, name, action, _roles in entries:
                    permission, _ = Permission.objects.update_or_create(
                        key=key,
                        defaults={
                            "module": module,
                            "action": action or key.rsplit(".", 1)[-1],
                            "name": name,
                        },
                    )
                    permission_ids[key] = permission.pk

            granted = {role_key: [] for role_key in SYSTEM_ROLES}
            for entries in PERMISSION_MATRIX.values():
                for key, _name, _action, roles in entries:
                    for role_key in roles:
                        granted[role_key].append(permission_ids[key])

            for role_key, name in SYSTEM_ROLES.items():
                role, _ = Role.objects.update_or_create(
                    is_system=True,
                    key=role_key,
                    defaults={"name": name, "is_active": True, "tenant": None, "organization": None},
                )
                wanted = set(granted[role_key])
                existing = set(
                    RolePermission.objects.filter(role=role).values_list("permission_id", flat=True)
                )
                RolePermission.objects.bulk_create(
                    RolePermission(role=role, permission_id=pid) for pid in wanted - existing
                )
                RolePermission.objects.filter(role=role).exclude(permission_id__in=wanted).delete()

            # Papéis do sistema que saíram da matriz ficam inactivos (nunca se apagam).
            Role.objects.filter(is_system=True).exclude(key__in=SYSTEM_ROLES).update(
                is_active=False
            )

        self.stdout.write(
            self.style.SUCCESS(
                f"{len(permission_ids)} permissões e {len(SYSTEM_ROLES)} papéis do sistema sincronizados."
            )
        )
