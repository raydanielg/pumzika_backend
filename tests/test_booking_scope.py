"""Booking reads and mutations must agree about who owns the reservation."""
from apps.accounts.models import User
from apps.bookings.services import create_booking

from .base import BaseTestCase


class BookingScopeTests(BaseTestCase):
    url = "/api/v1/bookings/"

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.booking = create_booking(
            cls.guest, property_id=cls.property.pk,
            check_in=cls.check_in, check_out=cls.check_out, guests_count=2,
        )
        cls.detail = f"{cls.url}{cls.booking.pk}/"

    def test_v1_list_and_optional_summary(self):
        client = self.auth_client(self.guest)
        full = client.get(self.url).data["results"][0]
        self.assertIn("status_history", full)
        self.assertIn("nightly_subtotal", full["price"])
        self.assertNotIn("commission_amount", full["price"])
        admin = self.auth_client(self.admin)
        self.assertIn("commission_amount", admin.get(self.url).data["results"][0]["price"])
        for reader in (client, admin):
            summary = reader.get(self.url, {"summary": "true"}).data["results"][0]
            self.assertNotIn("special_requests", summary)
            self.assertEqual(set(summary["price"]), {"total", "nights"})

    def test_staff_have_no_management_privileges_on_personal_trips(self):
        self.guest.role = User.Role.STAFF
        self.guest.save(update_fields=["role"])
        client = self.auth_client(self.guest)
        self.assertNotIn("commission_amount", client.get(self.url).data["results"][0]["price"])
        for action in ("check_in", "no_show", "complete"):
            self.assertEqual(client.post(self.detail + action + "/").status_code, 403)

    def test_unrelated_staff_and_transferred_properties_cannot_be_managed(self):
        other = User.objects.create_user(email="another@test.dev", role=User.Role.HOST)
        staff = User.objects.create_user(email="operator@test.dev", role=User.Role.STAFF)
        self.property.host = other
        self.property.save(update_fields=["host"])
        self.assertEqual(self.auth_client(self.host).get(self.detail).status_code, 200)
        for user in (other, self.host, staff):
            client = self.auth_client(user)
            for action in ("cancel", "check_in", "no_show", "complete", "notes"):
                with self.subTest(user=user.role, action=action):
                    response = client.post(self.detail + action + "/", {"reason": "test"})
                    self.assertEqual(response.status_code, 404)
