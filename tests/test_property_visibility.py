"""Public property representations remain public for authenticated staff."""
from apps.accounts.constants import PROPERTY_CREATE
from apps.accounts.models import RolePermission, User
from apps.properties.models import Property

from .base import BaseTestCase


class PropertyVisibilityTests(BaseTestCase):
    url = "/api/v1/properties/"
    admin_url = "/api/v1/admin/properties/"

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.staff = User.objects.create_user(email="staff@test.dev", role=User.Role.STAFF)
        cls.detail = f"{cls.url}{cls.property.pk}/"
        cls.by_slug = f"{cls.url}{cls.property.slug}/"
        cls.units = cls.detail + "units/"
        cls.property.units.create(name="Public", is_active=True)
        cls.hidden = cls.property.units.create(name="Private", is_active=False)

    def test_revoked_staff_cannot_browse_drafts(self):
        self.property.status = Property.Status.DRAFT
        self.property.save(update_fields=["status"])
        client = self.auth_client(self.staff)
        self.assertEqual(client.get(self.admin_url).data["results"][0]["address"], self.property.address)
        RolePermission.objects.filter(role=User.Role.STAFF).delete()
        client = self.auth_client(User.objects.get(pk=self.staff.pk))
        self.assertEqual(client.get(self.admin_url).status_code, 403)
        self.assertEqual(client.get(self.url).data["count"], 0)
        for path in (self.detail, self.by_slug, self.units, self.detail + "?mine=true"):
            self.assertEqual(client.get(path).status_code, 404)
        host = self.auth_client(self.host)
        self.assertEqual(host.get(self.detail + "?mine=true").data["address"], self.property.address)

    def test_public_reads_hide_private_fields_and_inactive_units(self):
        RolePermission.objects.filter(role=User.Role.STAFF).delete()
        for user in (self.staff, self.admin, self.guest):
            client = self.auth_client(user)
            for item in (
                client.get(self.url).data["results"][0],
                client.get(self.detail).data,
                client.get(self.by_slug).data,
            ):
                self.assertFalse({"address", "latitude", "longitude", "rejection_reason"} & item.keys())
                self.assertFalse(item["exact_location_available"])
                self.assertEqual([unit["name"] for unit in item["units"]], ["Public"])
            self.assertEqual([u["name"] for u in client.get(self.units).data], ["Public"])
        host = self.auth_client(self.host)
        self.assertEqual(host.get(self.detail).data["address"], self.property.address)
        self.assertEqual(len(host.get(self.units).data), 2)

    def test_staff_with_create_grant_cannot_change_another_hosts_units(self):
        RolePermission.objects.create(role=User.Role.STAFF, code=PROPERTY_CREATE)
        client = self.auth_client(self.staff)
        self.assertEqual(client.post(self.units, {"name": "New"}).status_code, 404)
        self.assertEqual(client.delete(f"{self.units}{self.hidden.pk}/").status_code, 404)
        self.assertEqual(self.property.units.count(), 2)
