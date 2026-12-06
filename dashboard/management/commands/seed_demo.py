"""Reset sample data for the ephemeral demo, preserving superusers."""
from datetime import time, timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from booking.models import Booking, CartItem, Staff
from booking.state import BookingState
from contact.models import Contact
from dashboard.models import Service
from payment.models import Payment
from user.models import OTP


class Command(BaseCommand):
    help = "Wipe and reseed demo data (keeps superusers)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--force", action="store_true",
            help="Allow destructive reseeding outside DEMO_MODE for local use.",
        )

    @transaction.atomic
    def handle(self, *args, **options):
        if not settings.DEMO_MODE and not options["force"]:
            self.stdout.write(
                "Skipping seed_demo: DEMO_MODE is disabled. "
                "Use --force only for local destructive reseeding."
            )
            return

        User = get_user_model()
        for model in (Booking, Payment, CartItem, OTP, Contact, Staff, Service):
            model.objects.all().delete()
        User.objects.filter(is_superuser=False).delete()

        services = []
        for name, price, minutes, slug, description in (
            ("Haircut", 199, 25, "haircut", "Classic or modern cut, finished with a wash and style."),
            ("Beard trim & styling", 199, 20, "beard-trim", "Beard trimmed and shaped to your preferred length."),
            ("Facial", 499, 30, "facial", "Face cleansed, exfoliated, and moisturised."),
            ("Hair wash", 199, 20, "hair-wash", "Hair washed with shampoo and conditioner."),
            ("Shaving", 199, 20, "shaving", "A close shave with shaving cream and a fresh blade."),
            ("Hair colour", 399, 40, "hair-colour", "Hair coloured in your chosen shade."),
            ("Kids haircut", 149, 20, "kids-haircut", "A haircut for children, trimmed to the style you choose."),
            ("Groom package", 9999, 120, "groom-package", "Haircut, shave, facial, and styling for the wedding day."),
        ):
            services.append(Service.objects.create(
                name=name, price=price, duration=timedelta(minutes=minutes), description=description,
                static_image=f"images/services/{slug}.jpg",
            ))

        staff = [Staff.objects.create(name=name) for name in ("Arjun", "Vikram", "Sameer")]
        customer = User.objects.create_user(phone="+919000000001", name="Demo Customer")
        User.objects.create_user(phone="+919000000002", name="Demo Manager", is_staff=True)
        other_customers = [
            User.objects.create_user(phone="+919000000003", name="Aman Sharma"),
            User.objects.create_user(phone="+919000000004", name="Rohan Singh"),
        ]
        today = timezone.localdate()
        for user, service, barber, days, slot, state in (
            (customer, services[0], staff[0], 1, time(11), BookingState.CONFIRMED),
            (customer, services[1], staff[1], 3, time(15), BookingState.CONFIRMED),
            (customer, services[2], staff[2], -1, time(14), BookingState.COMPLETED),
            (customer, services[3], staff[0], -2, time(12), BookingState.REFUNDED),
            (other_customers[0], services[0], staff[0], 0, time(11), BookingState.CONFIRMED),
            (other_customers[1], services[1], staff[1], 0, time(17), BookingState.CONFIRMED),
        ):
            Booking.objects.create(
                user=user, service=service, staff=barber, date=today + timedelta(days=days),
                slot=slot, price=service.price, state=state,
                refund_id="demo-refund" if state == BookingState.REFUNDED else None,
                refund_amount=service.price if state == BookingState.REFUNDED else None,
            )
        self.stdout.write(self.style.SUCCESS("Demo data seeded: 8 services, 3 staff, 4 users, 6 bookings."))
