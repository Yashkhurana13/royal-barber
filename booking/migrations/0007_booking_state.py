from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("booking", "0006_alter_booking_payment_status")]

    operations = [
        migrations.AddField(
            model_name="booking", name="state",
            field=models.CharField(choices=[("held", "Held"), ("confirmed", "Confirmed"), ("completed", "Completed"), ("expired", "Expired"), ("cancelled", "Cancelled"), ("refund_pending", "Refund pending"), ("refunded", "Refunded")], default="held", max_length=20, db_index=True),
        ),
        migrations.AddField(model_name="booking", name="hold_expires_at", field=models.DateTimeField(blank=True, null=True)),
        migrations.AddIndex(model_name="booking", index=models.Index(fields=["state", "date"], name="booking_state_date_idx")),
    ]
