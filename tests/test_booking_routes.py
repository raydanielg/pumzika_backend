from django.test import TestCase
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from apps.accounts.constants import BOOKING_DETAIL_ROUTE, BOOKING_ROUTES, KYC_SUBMIT
from apps.accounts.models import RolePermission, RoutePermission, User
from apps.accounts.startup import sync_route_permissions
from apps.bookings.services import create_booking
from tests.base import BaseTestCase


class BookingAccessTests(BaseTestCase):
    url = "/api/v1/bookings/"

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.booking = create_booking(
            cls.guest, property_id=cls.property.pk,
            check_in=cls.check_in, check_out=cls.check_out, guests_count=2,
        )
        cls.detail = f"{cls.url}{cls.booking.pk}/"
        cls.staff = User.objects.create_user(email="staff@test.dev", role="STAFF")
        cls.superadmin = User.objects.create_user(email="super@test.dev", role="SUPER_ADMIN")

    def test_jwt_middleware_and_public_paths(self):
        client = APIClient()
        self.assertEqual(client.get(self.url).status_code, 401)
        self.assertEqual(client.get("/api/v1/properties/").status_code, 200)
        self.assertEqual(client.get("/api/v1/properties/?mine=true").status_code, 401)
        client.credentials(HTTP_AUTHORIZATION="Bearer invalid")
        self.assertEqual(client.get(self.url).status_code, 401)
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {AccessToken.for_user(self.guest)}")
        self.assertEqual(client.get(self.url).data["count"], 1)
        self.assertEqual(client.get(self.detail).status_code, 200)
        RolePermission.objects.filter(role="GUEST", route_id=BOOKING_DETAIL_ROUTE).delete()
        sync_route_permissions()
        self.assertEqual(client.get(self.detail).status_code, 403)
        self.assertEqual(client.head(self.detail).status_code, 403)
        self.assertEqual(client.get(self.detail + "notes/").status_code, 403)
        result = client.get(self.url).data["results"][0]
        self.assertNotIn("special_requests", result)
        self.assertNotIn("commission_amount", result["price"])

    def test_console_middleware_grants_only_mapped_operations(self):
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {AccessToken.for_user(self.guest)}")
        for endpoint, path in (
            ("admin/dashboard/", "/app/overview"),
            ("admin/users/", "/app/users"),
            ("admin/properties/", "/app/properties"),
            ("properties/?mine=true", "/app/listings"),
            ("payouts/wallet/", "/app/wallet"),
            ("payouts/wallet/transactions/", "/app/wallet"),
        ):
            with self.subTest(endpoint=endpoint):
                url = "/api/v1/" + endpoint
                self.assertEqual(client.get(url).status_code, 403)
                grant = RolePermission.objects.create(role="GUEST", route_id=path)
                self.assertEqual(client.get(url).status_code, 200)
                grant.delete()
                self.assertEqual(client.get(url).status_code, 403)
        self.assertEqual(client.get("/api/v1/bookings/cancellation-policies/").status_code, 200)

    def test_scope_and_finances(self):
        for user in (self.admin, self.superadmin, self.host):
            client = self.auth_client(user)
            self.assertEqual(client.get(self.url + "?as=host").data["count"], 1)
            self.assertIn("commission_amount", client.get(self.detail).data["price"])
        for user in (self.staff, self.other_guest):
            client = self.auth_client(user)
            self.assertEqual(client.get(self.url + "?as=host").data["count"], 0)
            self.assertEqual(client.get(self.detail).status_code, 404)
        self.assertEqual(self.auth_client(self.host).get(self.url + "?as=guest").data["count"], 0)
        for role in ("GUEST", "STAFF", "HOST"):
            self.guest.role = role
            self.guest.save(update_fields=["role"])
            client = self.auth_client(User.objects.get(pk=self.guest.pk))
            self.assertEqual(client.get(self.url + "?as=guest").data["count"], 1)
            self.assertNotIn("host_payout_amount", client.get(self.detail).data["price"])

    def test_transfer_and_older_bookings(self):
        other = User.objects.create_user(email="another@test.dev", role="HOST")
        self.property.host = other
        self.property.save(update_fields=["host"])
        self.assertEqual(self.auth_client(other).get(self.detail).status_code, 404)
        self.assertEqual(self.auth_client(self.host).get(self.detail).status_code, 200)
        self.booking.host = None
        self.booking.save(update_fields=["host"])
        self.assertEqual(self.auth_client(other).get(self.detail).status_code, 200)
        self.assertEqual(self.auth_client(self.host).get(self.detail).status_code, 404)

    def test_legacy_grants_and_detail_only(self):
        grants = RolePermission.objects.filter(role="STAFF")
        for code in ("bookings.view", "bookings.view_all", "/console/bookings", BOOKING_DETAIL_ROUTE):
            grants.delete()
            RolePermission.objects.create(role="STAFF", code=code)
            client = self.auth_client(User.objects.get(pk=self.staff.pk))
            if code == BOOKING_DETAIL_ROUTE:
                self.assertEqual(client.get(self.url).status_code, 403)
            else:
                self.assertEqual(client.get(self.url + "?as=all").data["count"], 0)
            status = 403 if code == "/console/bookings" else 404
            self.assertEqual(client.get(self.detail).status_code, status)

    def test_search(self):
        client = self.auth_client(self.admin)
        for q in (self.booking.reference, self.property.title, self.guest.email):
            self.assertEqual(client.get(self.url, {"q": q}).data["count"], 1)
        self.assertEqual(client.get(self.url, {"status": "CANCELLED"}).data["count"], 0)
        self.assertEqual(client.get(self.url, {"check_in_from": self.check_out}).data["count"], 0)


class BookingStartupTests(TestCase):
    def test_upgrade_and_restart(self):
        RoutePermission.objects.create(path="/app/users")
        RolePermission.objects.create(role="GUEST", code=KYC_SUBMIT)
        sync_route_permissions()
        for path in BOOKING_ROUTES:
            self.assertTrue(RoutePermission.objects.filter(path=path).exists())
            self.assertTrue(RolePermission.objects.filter(role="GUEST", route_id=path).exists())
        RolePermission.objects.filter(role="GUEST", route_id__in=BOOKING_ROUTES).delete()
        sync_route_permissions()
        self.assertFalse(RolePermission.objects.filter(role="GUEST", route_id__in=BOOKING_ROUTES).exists())

    def test_existing_custom_roles(self):
        RoutePermission.objects.create(path="/app/users")
        RolePermission.objects.create(role="GUEST", code="/app/custom")
        sync_route_permissions()
        self.assertEqual(list(RolePermission.objects.values_list("code", flat=True)), ["/app/custom"])

    def test_clean_install(self):
        sync_route_permissions()
        sync_route_permissions()
        for role in User.Role.values:
            self.assertEqual(RolePermission.objects.filter(role=role, route_id__in=BOOKING_ROUTES).count(), 2)

    def test_link_existing_paths_only(self):
        direct = RolePermission.objects.create(role="HOST", code=BOOKING_DETAIL_ROUTE)
        legacy = RolePermission.objects.create(role="HOST", code="/console/bookings")
        custom = RolePermission.objects.create(role="HOST", code="reports.export")
        sync_route_permissions()
        direct.refresh_from_db()
        self.assertIsNone(direct.code)
        self.assertEqual(direct.route.path, BOOKING_DETAIL_ROUTE)
        for grant in (legacy, custom):
            self.assertTrue(RolePermission.objects.filter(pk=grant.pk, code=grant.code, route=None).exists())

    def test_role_permission_form_and_constraints(self):
        from django.db import IntegrityError, transaction
        from apps.accounts.admin import RolePermissionForm

        path = RoutePermission.objects.create(path="/app/bookings")
        form = RolePermissionForm(data={"role": "HOST", "route": path.pk, "code": ""})
        self.assertTrue(form.is_valid(), form.errors)
        grant = form.save()
        self.assertEqual(grant.route, path)
        self.assertIsNone(grant.code)
        for fields in ({}, {"route": path}, {"route": path, "code": "legacy"}):
            with self.assertRaises(IntegrityError), transaction.atomic():
                RolePermission.objects.create(role="HOST", **fields)
        self.assertFalse(RolePermissionForm(data={"role": "STAFF", "code": path.pk}).is_valid())
