from django.db import migrations, models


def delete_old_otps(apps, schema_editor):
    apps.get_model("user", "OTP").objects.using(
        schema_editor.connection.alias
    ).all().delete()


class Migration(migrations.Migration):
    dependencies = [("user", "0001_initial")]

    operations = [
        migrations.RunPython(delete_old_otps, migrations.RunPython.noop),
        migrations.RemoveField(model_name="otp", name="code"),
        migrations.AddField(
            model_name="otp",
            name="code_hash",
            field=models.CharField(default="", max_length=128),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name="otp",
            name="attempts",
            field=models.PositiveSmallIntegerField(default=0),
        ),
        migrations.AddField(
            model_name="otp",
            name="used_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
