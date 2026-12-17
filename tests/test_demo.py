"""Integration check for the presentation dataset and repeat runs."""
import shutil
from tempfile import TemporaryDirectory
from unittest import skipUnless

from django.core.management import call_command
from django.test import TestCase

from apps.accounts.models import RolePermission, User
from apps.bookings.models import Booking
from apps.payments.models import Payment
from apps.payouts.models import HostWallet, WalletTransaction
from apps.properties.models import Property, PropertyImage
from apps.reviews.models import PropertyReview


@skipUnless(shutil.which("bun"), "The presentation fixtures require Bun")
class DemoTests(TestCase):
    def test_seed_and_replay(self):
        with TemporaryDirectory() as media, self.settings(
            DEBUG=True, MEDIA_ROOT=media, SETTINGS_MODULE="config.settings.development",
        ):
            call_command("seed_demo")
            host = User.objects.get(email="host@pumzika.dev")
            original_password = host.password
            RolePermission.objects.filter(role=host.role, code="payouts.request").delete()
            RolePermission.objects.create(role=host.role, code="/app/overview")
            balances = dict(HostWallet.objects.values_list("user_id", "balance"))
            self.assertGreater(balances[host.id], 0)
            call_command("seed_demo")
            self.assertEqual(User.objects.count(), 17)
            self.assertEqual(Property.objects.filter(status="PUBLISHED").count(), 12)
            self.assertEqual(PropertyImage.objects.filter(is_cover=True).count(), 14)
            self.assertEqual(Booking.objects.count(), 60)
            self.assertEqual(Payment.objects.filter(provider__code="MOCK").count(), 60)
            self.assertEqual(PropertyReview.objects.count(), 48)
            self.assertEqual(WalletTransaction.objects.count(), 48)
            self.assertEqual(dict(HostWallet.objects.values_list("user_id", "balance")), balances)
            host.refresh_from_db()
            self.assertEqual(host.password, original_password)
            self.assertTrue(host.has_console_route("/app/overview"))
            self.assertFalse(host.has_console_route("/app/wallet"))
