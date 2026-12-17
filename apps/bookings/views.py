"""Booking endpoints."""
from __future__ import annotations

from django.db import models as db_models
from django.utils import timezone
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import decorators, generics, status, viewsets
from rest_framework.permissions import SAFE_METHODS, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.common.schema import schema_empty_queryset
from apps.common.exceptions import PermissionDeniedError
from apps.admin_panel.services import audit
from apps.properties.models import Property
from apps.common.exceptions import NotFoundError

from . import services
from .models import Booking, CancellationPolicy
from .serializers import (
    BookingCreateSerializer,
    BookingQuoteSerializer,
    BookingSerializer,
    BookingSummarySerializer,
    CancelBookingSerializer,
    CancellationPolicySerializer,
    HostBookingSerializer,
)


class CancellationPolicyListView(generics.ListAPIView):
    """Public — guests need to see cancellation terms before booking."""

    serializer_class = CancellationPolicySerializer
    queryset = CancellationPolicy.objects.filter(is_active=True).prefetch_related("rules")
    pagination_class = None
    permission_classes = [IsAuthenticated]


class BookingViewSet(viewsets.GenericViewSet,
                     generics.ListAPIView,
                     generics.RetrieveAPIView,
                     generics.CreateAPIView):
    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend]
    filterset_fields = ["status", "property"]

    def summary_only(self):
        return (
            getattr(self.request, "booking_summary_only", True)
            or self.request.query_params.get("summary") == "true"
        )

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return schema_empty_queryset(self)
        params = self.request.query_params
        qs = services.visible_bookings(self.request.user, params.get("as", "guest"))

        if not self.summary_only():
            qs = qs.prefetch_related("guests", "status_history", "events")

        # Convenience buckets — common client-side filters.
        bucket = params.get("bucket")
        today = timezone.now().date()
        if bucket == "upcoming":
            qs = qs.filter(status=Booking.Status.CONFIRMED, check_in__gte=today)
        elif bucket == "in_progress":
            qs = qs.filter(status=Booking.Status.CHECKED_IN)
        elif bucket == "completed":
            qs = qs.filter(status=Booking.Status.COMPLETED)
        elif bucket == "cancelled":
            qs = qs.filter(status=Booking.Status.CANCELLED)
        elif bucket == "unpaid":
            qs = qs.filter(status__in=[Booking.Status.PENDING,
                                       Booking.Status.AWAITING_PAYMENT])

        # Reference + date + counterparty search.
        if ref := params.get("reference"):
            qs = qs.filter(reference__icontains=ref)
        if params.get("check_in_from"):
            qs = qs.filter(check_in__gte=params["check_in_from"])
        if params.get("check_in_to"):
            qs = qs.filter(check_in__lte=params["check_in_to"])
        if params.get("check_out_from"):
            qs = qs.filter(check_out__gte=params["check_out_from"])
        if q := params.get("q"):
            # Staff/hosts search guests; guests search property title.
            qs = qs.filter(
                db_models.Q(guest__email__icontains=q)
                | db_models.Q(guest__first_name__icontains=q)
                | db_models.Q(guest__last_name__icontains=q)
                | db_models.Q(property_title__icontains=q)
                | db_models.Q(property_title="", property__title__icontains=q)
                | db_models.Q(reference__icontains=q)
            )
        return qs.order_by("-created_at", "-id")

    def get_object(self):
        qs = services.visible_bookings(
            self.request.user, for_write=self.request.method not in SAFE_METHODS
        )
        if getattr(self.request, "booking_guest_only", False):
            qs = qs.filter(guest=self.request.user)
        if self.action == "retrieve":
            qs = qs.prefetch_related("guests", "status_history", "events")
        return generics.get_object_or_404(qs, pk=self.kwargs["pk"])

    def get_serializer_class(self):
        if self.action == "create":
            return BookingCreateSerializer
        if self.action == "list":
            if self.summary_only():
                return BookingSummarySerializer
            if services.is_booking_admin(self.request.user):
                return HostBookingSerializer
            return BookingSerializer
        obj = getattr(self, "_obj", None)
        if obj and services.can_view_host_details(self.request.user, obj):
            return HostBookingSerializer
        return BookingSerializer

    def retrieve(self, request, *args, **kwargs):
        obj = self.get_object()
        self._obj = obj
        return Response(self.get_serializer(obj).data)

    def create(self, request, *args, **kwargs):
        serializer = BookingCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        guests = data.get("guests") or {}
        booking = services.create_booking(
            request.user,
            idempotency_key=request.headers.get("Idempotency-Key"),
            property_id=data["property_id"],
            check_in=data["check_in"],
            check_out=data["check_out"],
            guests_count=data.get("guests_count") or 1,
            unit_id=data.get("unit_id"),
            adults=guests.get("adults"),
            children=guests.get("children", 0),
            infants=guests.get("infants", 0),
            promo_code=data.get("promo_code", ""),
            special_requests=data.get("special_requests", ""),
            guest_details=data.get("guest_details"),
            request=request,
        )
        return Response(BookingSerializer(booking).data, status=status.HTTP_201_CREATED)

    @decorators.action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        booking = self.get_object()
        serializer = CancelBookingSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        booking = services.cancel_booking(
            booking, request.user, serializer.validated_data.get("reason", "")
        )
        audit(actor=request.user, action="booking.cancelled",
              target=booking, request=request)
        return Response(BookingSerializer(booking).data)

    @decorators.action(detail=True, methods=["post"])
    def check_in(self, request, pk=None):
        booking = self.get_object()
        if not services.can_view_host_details(request.user, booking):
            raise PermissionDeniedError("Only the host can check in a guest.")
        booking = services.check_in(booking, request.user)
        audit(actor=request.user, action="booking.checked_in",
              target=booking, request=request)
        return Response(BookingSerializer(booking).data)

    @decorators.action(detail=True, methods=["post"])
    def no_show(self, request, pk=None):
        booking = self.get_object()
        if not services.can_view_host_details(request.user, booking):
            raise PermissionDeniedError("Only the host can mark a no-show.")
        booking = services.mark_no_show(booking, request.user)
        audit(actor=request.user, action="booking.no_show",
              target=booking, request=request)
        return Response(BookingSerializer(booking).data)

    @decorators.action(detail=True, methods=["get", "post"])
    def notes(self, request, pk=None):
        """Booking notes — internal notes never reach guests."""
        from .models import BookingNote
        from .serializers import BookingNoteSerializer

        booking = self.get_object()
        is_privileged = services.can_view_host_details(request.user, booking)
        if request.method == "POST":
            serializer = BookingNoteSerializer(data=request.data)
            serializer.is_valid(raise_exception=True)
            BookingNote.objects.create(
                booking=booking, author=request.user,
                body=serializer.validated_data["body"],
                is_internal=(
                    is_privileged
                    and serializer.validated_data.get("is_internal", False)
                ),
            )
            return Response({"detail": "Note added."}, status=201)
        qs = booking.notes.all()
        if not is_privileged:
            qs = qs.filter(is_internal=False)
        return Response(BookingNoteSerializer(qs, many=True).data)

    @decorators.action(detail=True, methods=["post"])
    def complete(self, request, pk=None):
        booking = self.get_object()
        if not services.can_view_host_details(request.user, booking):
            raise PermissionDeniedError("Only the host can complete a booking.")
        booking = services.complete_booking(booking, request.user)
        audit(actor=request.user, action="booking.completed",
              target=booking, request=request)
        return Response(BookingSerializer(booking).data)


class BookingQuoteView(APIView):
    """Price preview — computed on the backend, never trusted from the client."""

    permission_classes = [IsAuthenticated]
    serializer_class = BookingQuoteSerializer

    def post(self, request):
        serializer = BookingQuoteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        prop = Property.objects.filter(pk=data["property_id"]).first()
        if prop is None:
            raise NotFoundError("Property not found.", code="PROPERTY_NOT_FOUND")
        unit = None
        if data.get("unit_id"):
            unit = prop.units.filter(pk=data["unit_id"], is_active=True).first()
            if unit is None:
                raise NotFoundError("Unit not found.", code="UNIT_NOT_FOUND")
        quote = services.quote_for_property(
            prop, data["check_in"], data["check_out"],
            data.get("promo_code", ""), guest=request.user, unit=unit,
        )
        return Response(quote)
