from io import BytesIO
from tempfile import TemporaryDirectory

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from PIL import Image

from apps.accounts.constants import CONSOLE_ROUTES, CREATE_LISTING_ROUTE, PROPERTY_CREATE
from apps.accounts.models import RolePermission, RoutePermission
from apps.accounts.startup import sync_route_permissions
from apps.properties.models import Amenity, Property
from tests.base import BaseTestCase


class StartupTests(TestCase):
    def test_bootstrap_and_preserve_revocations(self):
        sync_route_permissions()
        self.assertSetEqual(set(RoutePermission.objects.values_list("path", flat=True)), set(CONSOLE_ROUTES))
        self.assertTrue(RolePermission.objects.filter(role="HOST", code=PROPERTY_CREATE).exists())
        RolePermission.objects.all().delete()
        RoutePermission.objects.filter(path=CREATE_LISTING_ROUTE).delete()
        sync_route_permissions()
        self.assertFalse(RolePermission.objects.exists())
        self.assertEqual(RoutePermission.objects.count(), len(CONSOLE_ROUTES))

    def test_custom_setup(self):
        grant = RolePermission.objects.create(role="STAFF", code="/app/custom")
        sync_route_permissions()
        sync_route_permissions()
        self.assertEqual(list(RolePermission.objects.all()), [grant])


class CreateListingTests(BaseTestCase):
    def payload(self):
        return dict(title="Garden home", property_type=self.prop_type.pk,
                    description="A quiet stay", country=self.country.pk, address="12 Lane",
                    city=self.city.pk, region=self.region.pk, currency="TZS", base_price="95000")

    def test_draft_with_cover_and_amenities(self):
        client = self.auth_client(self.host)
        self.assertIn(CREATE_LISTING_ROUTE, client.get("/api/v1/users/me/").data["routes"])
        output = BytesIO()
        Image.new("RGB", (1024, 768)).save(output, "JPEG")
        photos = [SimpleUploadedFile(f"{i}.jpg", output.getvalue(), "image/jpeg") for i in range(2)]
        ids = [Amenity.objects.create(name=name).pk for name in ("Desk", "Kitchen")]
        with TemporaryDirectory() as folder, self.settings(MEDIA_ROOT=folder):
            response = client.post("/api/v1/properties/", {
                **self.payload(), "photos": photos, "amenity_ids": ids,
            }, format="multipart")
            self.assertEqual(response.status_code, 201, response.data)
            listing = Property.objects.get(pk=response.data["id"])
            self.assertEqual(listing.status, "DRAFT")
            self.assertEqual(listing.host, self.host)
            self.assertCountEqual(listing.amenities.values_list("pk", flat=True), ids)
            self.assertEqual(list(listing.images.values_list("is_cover", flat=True)), [True, False])
            self.assertEqual(client.get("/api/v1/properties/?mine=true").data["results"][0]["status"], "DRAFT")

    def test_route_only_grant_and_denial(self):
        client = self.auth_client(self.guest)
        self.assertEqual(client.post("/api/v1/properties/", self.payload()).status_code, 403)
        RolePermission.objects.create(role=self.guest.role, code=CREATE_LISTING_ROUTE)
        client = self.auth_client(type(self.guest).objects.get(pk=self.guest.pk))
        response = client.post("/api/v1/properties/", self.payload(), format="json")
        self.assertEqual(response.status_code, 201, response.data)
        url = f"/api/v1/properties/{response.data['id']}/"
        self.assertEqual(client.patch(url, {"title": "Edit"}).status_code, 403)

    def test_invalid_photo_creates_nothing(self):
        response = self.auth_client(self.host).post("/api/v1/properties/", {
            **self.payload(), "photos": [SimpleUploadedFile("invalid.jpg", b"invalid")],
        }, format="multipart")
        self.assertEqual(response.status_code, 400)
        self.assertFalse(Property.objects.filter(title="Garden home").exists())
