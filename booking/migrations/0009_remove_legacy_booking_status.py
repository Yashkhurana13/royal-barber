from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("booking", "0008_migrate_booking_state")]
    operations = [
        migrations.RemoveIndex(model_name="booking", name="booking_boo_status_6f8d87_idx"),
        migrations.RemoveField(model_name="booking", name="status"),
        migrations.RemoveField(model_name="booking", name="payment_status"),
        migrations.RemoveField(model_name="booking", name="is_paid"),
    ]
