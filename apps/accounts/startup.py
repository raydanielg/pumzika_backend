"""Synchronize console permissions once per web process, after Django setup."""
from django.db import connections, transaction

from .constants import CONSOLE_ROUTES, ROLE_DEFAULTS
from .models import RolePermission, RoutePermission, User


@transaction.atomic
def sync_route_permissions():
    registered = set(RoutePermission.objects.values_list("path", flat=True))
    missing = sorted(CONSOLE_ROUTES.keys() - registered)
    if not missing:
        return
    # A unique path and unique (role, code) make concurrent workers safe.
    RoutePermission.objects.bulk_create(
        [RoutePermission(path=path) for path in missing], ignore_conflicts=True,
    )
    # Never restore deleted grants or infer new grants on configured databases.
    if not registered and not RolePermission.objects.exists() and not User.objects.exists():
        RolePermission.objects.bulk_create([
            RolePermission(role=role, code=code)
            for role, codes in ROLE_DEFAULTS.items() for code in codes
        ], ignore_conflicts=True)


def initialize_permissions():
    try:
        sync_route_permissions()
    finally:
        # Do not share a startup connection with forked web workers.
        connections.close_all()
