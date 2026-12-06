from datetime import date, time

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor


@pytest.mark.django_db(transaction=True)
def test_legacy_booking_rows_migrate_without_losing_refunds():
    # Rewind the service table too, matching the historical Service model below.
    old_target = [
        ("booking", "0006_alter_booking_payment_status"),
        ("dashboard", "0002_alter_service_description"),
    ]
    executor = MigrationExecutor(connection)
    latest = executor.loader.graph.leaf_nodes()
    executor.migrate(old_target)
    try:
        apps = executor.loader.project_state(old_target).apps
        User = apps.get_model("user", "CustomUser")
        Service = apps.get_model("dashboard", "Service")
        Booking = apps.get_model("booking", "Booking")
        user = User.objects.create(phone="+919000000099")
        service = Service.objects.create(name="Legacy haircut", price="199.00")
        cases = [
            ("upcoming", "paid", None, False, "confirmed"),
            ("pending", "paid", None, True, "confirmed"),
            ("upcoming", "Unpaid", None, True, "expired"),
            ("pending", "failed", None, False, "expired"),
            ("completed", "Unpaid", None, False, "completed"),
            ("canceled", "refunded", "rfnd_1", True, "refunded"),
            ("canceled", "paid", "rfnd_2", True, "refund_pending"),
            ("canceled", "refund_pending", "rfnd_3", False, "refund_pending"),
            ("canceled", "paid", None, True, "cancelled"),
            ("canceled", "Unpaid", "", False, "cancelled"),
            ("refunded", "refunded", "rfnd_4", False, "refunded"),
        ]
        ids = []
        for status, payment_status, refund_id, is_paid, _ in cases:
            booking = Booking.objects.create(user=user, service=service, user_name="Legacy", date=date(2026, 12, 8), slot=time(11), price="199.00", status=status, payment_status=payment_status, refund_id=refund_id, refund_amount="199.00" if refund_id else None, is_paid=is_paid)
            ids.append(booking.pk)
        executor = MigrationExecutor(connection)
        executor.migrate(latest)
        Booking = executor.loader.project_state(latest).apps.get_model("booking", "Booking")
        for pk, (_, _, refund_id, _, expected) in zip(ids, cases):
            booking = Booking.objects.get(pk=pk)
            assert booking.state == expected
            assert booking.hold_expires_at is None
            assert booking.refund_id == refund_id
            assert str(booking.price) == "199.00"
            assert booking.user_name == "Legacy"
            if refund_id:
                assert str(booking.refund_amount) == "199.00"
        assert not {"status", "payment_status", "is_paid"} & {f.name for f in Booking._meta.fields}
    finally:
        MigrationExecutor(connection).migrate(latest)
