"""Privilege changes must never change the refund on a personal trip."""
import json
from decimal import Decimal
from unittest.mock import patch

from apps.accounts.models import User
from apps.bookings import services
from apps.bookings.cancellation import compute_cancellation
from apps.payments import services as payments
from apps.payments.models import Payment
from apps.payments.providers import mock_webhook_signature

from .base import BaseTestCase


class PersonalRefundTests(BaseTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.booking = services.create_booking(
            cls.guest, property_id=cls.property.pk, check_in=cls.check_in,
            check_out=cls.check_out, guests_count=2,
        )
        cls.payment = payments.initiate_payment(
            cls.guest, booking_id=cls.booking.pk, provider_code="MOCK",
            idempotency_key="personal-trip",
        )
        body = json.dumps({
            "event_id": "personal-paid", "event_type": "payment.success",
            "data": {"reference": cls.payment.reference},
        }).encode()
        payments.process_webhook(
            "MOCK", body, {"x-webhook-signature": mock_webhook_signature(body)}
        )
        cls.booking.refresh_from_db()
        cls.payment.refresh_from_db()

    @patch("apps.bookings.cancellation._hours_until_check_in", return_value=1)
    def test_personal_refund_does_not_depend_on_role(self, _hours):
        for role in User.Role.values:
            with self.subTest(role=role):
                self.guest.role = role
                result = compute_cancellation(self.booking, self.guest)
                self.assertEqual(result.refund_amount, Decimal("0"))
        for actor in (self.host, self.admin):
            result = compute_cancellation(self.booking, actor)
            self.assertEqual(result.refund_amount, self.booking.price.total)

    @patch("apps.bookings.cancellation._hours_until_check_in", return_value=1)
    def test_paid_staff_trip_late_cancellation(self, _hours):
        self.guest.role = User.Role.STAFF
        self.guest.save(update_fields=["role"])
        cancelled = services.cancel_booking(self.booking, self.guest)
        self.assertEqual(cancelled.cancellation.refund_amount, Decimal("0"))
        self.assertFalse(self.payment.refunds.exists())
        self.payment.refresh_from_db()
        self.assertEqual(self.payment.status, Payment.Status.SUCCESS)
        event = cancelled.events.get(event_type="BOOKING_CANCELLED")
        self.assertEqual(event.data["cancelled_by_role"], "GUEST")
