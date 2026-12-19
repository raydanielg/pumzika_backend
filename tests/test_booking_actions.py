"""Booking actions require detail access, including for list-only owners."""
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from apps.accounts.constants import BOOKING_CANCEL, BOOKING_DETAIL_ROUTE
from apps.accounts.models import RolePermission, User
from apps.bookings.models import Booking
from apps.bookings.services import create_booking

from .base import BaseTestCase


class BookingActionPermissionTests(BaseTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.booking = create_booking(
            cls.guest, property_id=cls.property.pk,
            check_in=cls.check_in, check_out=cls.check_out, guests_count=2,
        )
        cls.url = f"/api/v1/bookings/{cls.booking.pk}/"

    def test_list_only_host_cannot_use_detail_actions(self):
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {AccessToken.for_user(self.host)}")
        RolePermission.objects.filter(role=self.host.role, route_id=BOOKING_DETAIL_ROUTE).delete()
        self.assertEqual(client.get("/api/v1/bookings/?as=host").data["count"], 1)
        for action in ("cancel", "check_in", "no_show", "complete", "notes"):
            with self.subTest(action=action):
                response = client.post(self.url + action + "/", {"reason": "test", "body": "note"})
                self.assertEqual(response.status_code, 403)
                self.assertNotIn("special_requests", response.json())
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.status, Booking.Status.PENDING)
        self.assertFalse(self.booking.notes.exists())

    def test_read_grants_do_not_authorize_management_cancellation(self):
        for actor in (self.host, self.admin):
            with self.subTest(role=actor.role):
                RolePermission.objects.filter(role=actor.role, code=BOOKING_CANCEL).delete()
                client = self.auth_client(actor)
                self.assertEqual(client.get(self.url).status_code, 200)
                response = client.post(self.url + "cancel/", {"reason": "test"})
                self.assertEqual(response.status_code, 404)

    def test_authorized_host_can_cancel(self):
        response = self.auth_client(self.host).post(self.url + "cancel/", {"reason": "test"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["status"], Booking.Status.CANCELLED)

    def test_staff_can_cancel_their_personal_reservation(self):
        self.guest.role = User.Role.STAFF
        self.guest.save(update_fields=["role"])
        response = self.auth_client(self.guest).post(self.url + "cancel/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["status"], Booking.Status.CANCELLED)
