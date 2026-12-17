"""Import the local presentation fixtures from seeder.ts through the ORM."""
import json
import subprocess
import sys
from dataclasses import asdict
from datetime import timedelta

from django.conf import settings
from django.core.files import File
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Avg, Count
from django.utils import timezone

from apps.accounts.models import HostProfile, User
from apps.availability.models import AvailabilityDate
from apps.availability.services import mark_dates_booked
from apps.bookings.cancellation import policy_snapshot
from apps.bookings.models import Booking, BookingPrice, CancellationPolicy
from apps.bookings.pricing import compute_quote
from apps.locations.models import Area
from apps.payments.models import Payment, PaymentProvider, PaymentTransaction
from apps.payouts.services import credit_host_for_booking
from apps.properties.models import Amenity, Property, PropertyImage, PropertyType
from apps.reviews.models import PropertyReview


def account(name, role):
    email = f"{name}@pumzika.dev"
    user = User.objects.filter(email=email).first()
    if not user:
        user = User.objects.create_user(
            email=email, role=role, first_name=name.title(), last_name="Demo",
            is_email_verified=True, password="Staff123!x" if role == User.Role.STAFF else None,
        )
    if user.role != role:
        raise CommandError(f"Unexpected role for {email}. No account changes made.")
    if role == User.Role.HOST:
        HostProfile.objects.get_or_create(user=user, defaults={
            "verification_status": HostProfile.VerificationStatus.VERIFIED,
            "display_name": user.full_name,
        })
    return user


def listing(spec, host):
    area = Area.objects.select_related("district__city__region__country").get(name=spec["area"])
    city = area.district.city
    rooms = spec["bedrooms"]
    prop, created = Property.objects.get_or_create(
        host=host, title=spec["title"], defaults={
            "description": spec["description"],
            "property_type": PropertyType.objects.get(code=spec["kind"]),
            "country": city.region.country, "region": city.region, "city": city,
            "district": area.district, "area": area, "address": f"{area.name}, {city.name}",
            "latitude": city.latitude, "longitude": city.longitude,
            "max_guests": rooms * 2, "bedrooms": rooms, "beds": rooms + 1,
            "bathrooms": max(1, rooms // 2), "base_price": spec["price"],
            "currency": "TZS", "cleaning_fee": 15000,
            "cancellation_policy": CancellationPolicy.objects.get(code="MODERATE"),
            "status": spec["status"],
        },
    )
    if not prop.images.exists():
        path = settings.BASE_DIR / "demo" / "photos" / (spec["photo"] + ".webp")
        with path.open("rb") as source:
            PropertyImage.objects.create(property=prop, image=File(source, name=path.name),
                                         is_cover=True, caption="Sample photo")
    if created or not prop.amenities.exists():
        names = ["WiFi", "Hot Water", "TV", "Parking"]
        if spec["kind"] in ("VILLA", "RESORT"):
            names += ["Swimming Pool", "Garden"]
        prop.amenities.add(*Amenity.objects.filter(name__in=names))
    return prop


def reservation(prop, guest, key, offset, stars, comment):
    if Booking.objects.filter(reference=key).exists():
        return False
    start = timezone.localdate() + timedelta(days=offset)
    end = start + timedelta(days=3)
    if AvailabilityDate.objects.filter(property=prop, date__gte=start, date__lt=end).exists():
        return False
    completed = offset < 0
    paid = timezone.now() + timedelta(days=min(offset - 5, -1))
    policy = prop.cancellation_policy
    booking = Booking.objects.create(
        reference=key, property=prop, guest=guest, host=prop.host, currency=prop.currency,
        property_title=prop.title, property_city_name=prop.city.name,
        property_address=prop.address, cancellation_policy=policy,
        cancellation_policy_name=policy.name, cancellation_policy_snapshot=policy_snapshot(policy),
        guests_count=2, adults=2, check_in=start, check_out=end,
        confirmed_at=paid, checked_in_at=paid + timedelta(days=5) if completed else None,
        completed_at=paid + timedelta(days=8) if completed else None,
        status=Booking.Status.COMPLETED if completed else Booking.Status.CONFIRMED,
    )
    mark_dates_booked(prop, start, end, booking)
    quote = compute_quote(prop, start, end)
    BookingPrice.objects.create(booking=booking, **asdict(quote))
    payment = Payment.objects.create(
        booking=booking, user=guest, reference=f"PAY-{key}", idempotency_key=key,
        provider=PaymentProvider.objects.get(code="MOCK"), amount=quote.total,
        currency=prop.currency, status=Payment.Status.SUCCESS, paid_at=paid,
    )
    PaymentTransaction.objects.create(payment=payment, event_type="DEMO_PAYMENT",
                                      to_status=payment.status, amount=payment.amount)
    if completed:
        credit_host_for_booking(booking)
        PropertyReview.objects.create(booking=booking, property=prop, reviewer=guest,
                                     rating=stars, comment=comment)
    return True


class Command(BaseCommand):
    help = "Seed the local Pumzika presentation. Run bun seeder.ts from api/."

    def add_arguments(self, parser):
        parser.add_argument("--stdin", action="store_true")

    @transaction.atomic
    def handle(self, *args, **options):
        if not settings.DEBUG or not settings.SETTINGS_MODULE.endswith(".development"):
            raise CommandError("Use the development settings with DEBUG enabled.")
        data = json.load(sys.stdin) if options["stdin"] else json.loads(
            subprocess.check_output(["bun", str(settings.BASE_DIR / "seeder.ts"), "--json"])
        )
        call_command("seed_dev", preserve_existing=True)
        hosts = [account(name, User.Role.HOST) for name in data["hosts"]]
        guests = [account(name, User.Role.GUEST) for name in data["guests"]]
        account(data["staff"], User.Role.STAFF)
        inserted = 0
        for i, spec in enumerate(data["listings"]):
            prop = listing(spec, hosts[spec["host"]])
            if prop.status != Property.Status.PUBLISHED:
                continue
            for j, offset in enumerate(data["offsets"]):
                key = f"DEMO-{spec['photo'].upper()}-{j}"
                inserted += reservation(
                    prop, guests[(i+j) % len(guests)], key, offset,
                    4 if j < (i % 3) else 5, data["comments"][(i+j) % len(data["comments"])],
                )
            stats = prop.reviews.filter(is_published=True).aggregate(
                average=Avg("rating"), total=Count("id"))
            if stats["total"]:
                Property.objects.filter(pk=prop.pk).update(
                    rating=stats["average"], review_count=stats["total"])
        self.stdout.write(self.style.SUCCESS(
            f"Presentation ready. {len(data['listings'])} listings, {inserted} new bookings."
        ))
