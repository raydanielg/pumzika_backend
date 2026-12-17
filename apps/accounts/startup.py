"""Synchronize console permissions once per web process, after Django setup."""
from django.db import connections, transaction
from django.db.models import F

from .constants import BOOKING_ROUTES, CONSOLE_ROUTES, KYC_SUBMIT, ROLE_DEFAULTS
from .models import RolePermission, RoutePermission, User


def grant_fields(permission):
    if permission in CONSOLE_ROUTES:
        return {"route_id": permission}
    return {"code": permission}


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
    # Promote exact path grants when a previously unknown route is registered.
    RolePermission.objects.filter(code__in=missing).update(route_id=F("code"), code=None)
    # Existing default guests had no console page. Only extend their grants on
    # first registration of BOTH routes, never on a grant change or restart.
    if registered and set(BOOKING_ROUTES).issubset(missing):
        guest = RolePermission.objects.filter(role=User.Role.GUEST)
        if set(guest.values_list("code", flat=True)) == {KYC_SUBMIT}:
            RolePermission.objects.bulk_create([
                RolePermission(role=User.Role.GUEST, route_id=path) for path in BOOKING_ROUTES
            ], ignore_conflicts=True)

    if not registered and not RolePermission.objects.exists() and not User.objects.exists():
        RolePermission.objects.bulk_create([
            RolePermission(role=role, **grant_fields(code))
            for role, codes in ROLE_DEFAULTS.items() for code in codes
        ], ignore_conflicts=True)


def initialize_permissions():
    try:
        sync_route_permissions()
    finally:
        # Do not share a startup connection with forked web workers.
        connections.close_all()
