from django.contrib import admin

from .models import Booking, CartItem, Staff
from .state import BookingState, IllegalTransition, transition


@admin.register(Booking)
class BookingAdmin(admin.ModelAdmin):
    list_display = ('user', 'user_name', 'service', 'date', 'slot', 'display_status', 'created_at')
    list_filter = ('state', 'date', 'service')
    search_fields = ('user_name', 'service__name')
    readonly_fields = ('user_name', 'state', 'hold_expires_at')
    actions = ['mark_completed', 'mark_canceled']

    def _transition_selected(self, request, queryset, target):
        updated = 0
        for booking in queryset:
            try:
                transition(booking, target)
            except IllegalTransition:
                continue
            updated += 1
        self.message_user(request, f"{updated} booking(s) marked as {target}")

    @admin.action(description="Mark selected bookings as completed")
    def mark_completed(self, request, queryset):
        self._transition_selected(request, queryset, BookingState.COMPLETED)

    @admin.action(description="Mark selected bookings as cancelled")
    def mark_canceled(self, request, queryset):
        self._transition_selected(request, queryset, BookingState.CANCELLED)


admin.site.register(CartItem)
admin.site.register(Staff)
