from django.contrib import admin, messages

from payment import refunds

from .models import Booking, CartItem, Staff
from .state import BookingState, IllegalTransition


@admin.register(Booking)
class BookingAdmin(admin.ModelAdmin):
    list_display = ('user', 'user_name', 'service', 'date', 'slot', 'display_status', 'created_at')
    list_filter = ('state', 'date', 'service')
    search_fields = ('user_name', 'service__name')
    readonly_fields = (
        'user_name', 'state', 'hold_expires_at', 'refund_id', 'refund_amount', 'refund_idempotency_key',
    )
    actions = ['mark_completed', 'mark_canceled']

    def _update_selected(self, request, queryset, target):
        updated = 0
        for booking in queryset:
            try:
                if target == BookingState.COMPLETED:
                    refunds.complete_booking(booking)
                else:
                    refunds.cancel_booking(booking, by_manager=True)
            except (IllegalTransition, refunds.CancelNotAllowed, refunds.RefundFailed) as exc:
                self.message_user(request, f"Booking {booking.pk}: {exc}", level=messages.ERROR)
                continue
            updated += 1
        self.message_user(request, f"{updated} booking(s) marked as {target}")

    @admin.action(description="Mark selected bookings as completed")
    def mark_completed(self, request, queryset):
        self._update_selected(request, queryset, BookingState.COMPLETED)

    @admin.action(description="Mark selected bookings as cancelled")
    def mark_canceled(self, request, queryset):
        self._update_selected(request, queryset, BookingState.CANCELLED)


admin.site.register(CartItem)
admin.site.register(Staff)
