"""Object-level permissions for properties."""
from __future__ import annotations

from rest_framework.permissions import SAFE_METHODS, BasePermission

from apps.accounts.constants import CREATE_LISTING_ROUTE, PROPERTY_CREATE


class IsPropertyHostOrStaff(BasePermission):
    def has_object_permission(self, request, view, obj) -> bool:
        user = request.user
        if not user or not user.is_authenticated:
            return False
        if user.is_staff_role or user.is_superuser:
            return True
        return obj.host_id == user.id


class PublicReadOrHostWrite(BasePermission):
    """Guests may read PUBLISHED listings; only hosts may create/edit."""

    def has_permission(self, request, view) -> bool:
        if request.method in SAFE_METHODS:
            return True
        if not request.user.is_authenticated:
            return False
        if view.action == "create":
            return request.user.has_console_route(CREATE_LISTING_ROUTE)
        return request.user.has_perm_code(PROPERTY_CREATE)
