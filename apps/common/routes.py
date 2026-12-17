"""Map resolved API operations to console permissions before dispatch."""
from django.http import JsonResponse
from django.utils.deprecation import MiddlewareMixin
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.request import Request
from rest_framework_simplejwt.authentication import JWTAuthentication

from apps.accounts.constants import (
    BOOKING_CANCEL, BOOKING_DETAIL_ROUTE, BOOKINGS_ROUTE, CREATE_LISTING_ROUTE,
)

CANCEL_BOOKING = ("POST", "bookings:booking-cancel")

# Match Django names, including router format suffixes, never a client-supplied path.
ROUTES = {
    ("GET", "admin_panel:dashboard"): "/app/overview",
    ("GET", "admin_panel:admin-user-list"): "/app/users",
    ("GET", "admin_panel:properties"): "/app/properties",
    ("POST", "properties:property-list"): CREATE_LISTING_ROUTE,
    ("GET", "payouts:wallet"): "/app/wallet",
    ("GET", "payouts:wallet-transactions"): "/app/wallet",
    ("GET", "bookings:booking-list"): BOOKINGS_ROUTE,
    ("GET", "bookings:booking-detail"): BOOKING_DETAIL_ROUTE,
    ("GET", "bookings:booking-notes"): BOOKING_DETAIL_ROUTE,
    CANCEL_BOOKING: BOOKING_DETAIL_ROUTE,
    ("POST", "bookings:booking-check-in"): BOOKING_DETAIL_ROUTE,
    ("POST", "bookings:booking-no-show"): BOOKING_DETAIL_ROUTE,
    ("POST", "bookings:booking-complete"): BOOKING_DETAIL_ROUTE,
    ("POST", "bookings:booking-notes"): BOOKING_DETAIL_ROUTE,
}


class RequestJWTAuthentication(JWTAuthentication):
    """Reuse the token validated by the middleware for DRF dispatch."""

    def authenticate(self, request):
        if hasattr(request, "_route_auth"):
            return request._route_auth
        return super().authenticate(request)


class RoutePermissionMiddleware(MiddlewareMixin):
    def process_view(self, request, view_func, view_args, view_kwargs):
        method = "GET" if request.method == "HEAD" else request.method
        operation = (method, request.resolver_match.view_name)
        route = ROUTES.get(operation)
        if operation == ("GET", "properties:property-list") and request.GET.get("mine") == "true":
            route = "/app/listings"
        if route is None:
            return None

        # Django's session middleware cannot identify a bearer-token user.
        api_request = Request(request, authenticators=[JWTAuthentication()])
        try:
            user = api_request.user
        except AuthenticationFailed:
            return self.deny(request, 401, "Authentication failed.")
        if not user.is_authenticated:
            return self.deny(request, 401, "Authentication required.")
        if user.is_access_blocked or not user.has_console_route(route):
            return self.deny(request, 403, "Permission denied.")
        if route == BOOKINGS_ROUTE:
            # The v1 list historically included details, even without a detail request.
            request.booking_summary_only = not user.has_console_route(BOOKING_DETAIL_ROUTE)
        elif operation == CANCEL_BOOKING:
            # Cancelling another guest's stay requires a separate management grant.
            request.booking_guest_only = not user.has_perm_code(BOOKING_CANCEL)
        request._route_auth = (user, api_request.auth)
        return None

    @staticmethod
    def deny(request, status, message):
        response = JsonResponse({
            "success": False, "message": message,
            "error": {"code": "UNAUTHORIZED" if status == 401 else "PERMISSION_DENIED",
                      "message": message},
            "request_id": getattr(request, "request_id", ""),
        }, status=status)
        if status == 401:
            response["WWW-Authenticate"] = 'Bearer realm="api"'
        return response
