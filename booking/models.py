from datetime import datetime

from django.conf import settings
from django.db import models
from django.utils import timezone

from dashboard.models import Service
from .state import BookingState


class CartItem(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    service = models.ForeignKey(Service, on_delete=models.CASCADE)
    quantity = models.PositiveIntegerField(default=1)
    added_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.service.name} x {self.quantity}"


class Booking(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    user_name = models.CharField(max_length=255, editable=False)
    service = models.ForeignKey('dashboard.Service', on_delete=models.CASCADE)
    date = models.DateField()
    slot = models.TimeField()
    price = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    state = models.CharField(max_length=20, choices=BookingState.choices, default=BookingState.HELD, db_index=True)
    hold_expires_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    staff = models.ForeignKey('booking.Staff', null=True, blank=True, on_delete=models.SET_NULL, related_name='bookings')
    refund_id = models.CharField(max_length=255, blank=True, null=True)
    refund_idempotency_key = models.CharField(max_length=32, blank=True)
    refund_amount = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)

    class Meta:
        indexes = [models.Index(fields=['state', 'date'], name='booking_state_date_idx')]

    def __str__(self):
        return f"{self.user} - {self.service.name} on {self.date} at {self.slot} [{self.state}]"

    def scheduled_datetime(self):
        naive = datetime.combine(self.date, self.slot)
        return timezone.make_aware(naive, timezone.get_current_timezone())

    @property
    def display_status(self):
        if self.state == BookingState.CONFIRMED and timezone.now() >= self.scheduled_datetime():
            return "Awaiting completion"
        return self.get_state_display()

    def latest_payment(self):
        return self.payments.order_by("-created_at").first()

    def save(self, *args, **kwargs):
        if self.user_id:
            self.user_name = self.user.name or self.user.phone
        super().save(*args, **kwargs)


class Staff(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='staff_profile',
        null=True, blank=True,
    )
    name = models.CharField(max_length=100, blank=True)
    is_active = models.BooleanField(default=True)

    def __str__(self):
        if self.user_id:
            return self.user.get_full_name() or self.user.get_username()
        return self.name or f"Staff {self.pk}"

    @staticmethod
    def available_staff_count():
        from .services import capacity

        return capacity()
