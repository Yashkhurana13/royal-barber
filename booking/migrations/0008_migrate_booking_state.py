from django.db import migrations


def migrate_booking_state(apps, schema_editor):
    bookings = apps.get_model("booking", "Booking").objects.using(schema_editor.connection.alias)
    # Unknown or abandoned legacy rows must not reserve capacity indefinitely.
    bookings.all().update(state="expired")
    bookings.filter(status__in=["upcoming", "pending"], payment_status="paid").update(state="confirmed")
    bookings.filter(status="completed").update(state="completed")
    bookings.filter(status="canceled").update(state="cancelled")
    with_refund = bookings.filter(status="canceled", refund_id__isnull=False).exclude(refund_id="")
    with_refund.update(state="refund_pending")
    with_refund.filter(payment_status="refunded").update(state="refunded")
    # A terminal refunded status existed in the old choices as well.
    bookings.filter(status="refunded").update(state="refunded")


class Migration(migrations.Migration):
    dependencies = [("booking", "0007_booking_state")]
    operations = [migrations.RunPython(migrate_booking_state, migrations.RunPython.noop)]
