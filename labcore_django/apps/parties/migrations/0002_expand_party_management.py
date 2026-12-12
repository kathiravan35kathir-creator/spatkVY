from django.db import migrations, models

def populate_names(apps, schema_editor):
    Party = apps.get_model("parties", "Party")
    for party in Party.objects.all().iterator():
        party.party_name = party.company_name or party.party_code
        party.display_name = party.party_name
        party.save(update_fields=["party_name", "display_name"])

class Migration(migrations.Migration):
    dependencies = [("parties", "0001_initial")]
    operations = [
        migrations.CreateModel(name="PartyCodeSequence", fields=[("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")), ("prefix", models.CharField(max_length=3, unique=True)), ("next_number", models.PositiveIntegerField(default=1))]),
        migrations.RenameField(model_name="party", old_name="code", new_name="party_code"),
        migrations.RenameField(model_name="party", old_name="phone", new_name="phone_number"),
        migrations.RenameField(model_name="party", old_name="gstin", new_name="gst_number"),
        migrations.RenameField(model_name="party", old_name="pan", new_name="pan_number"),
        migrations.RenameField(model_name="party", old_name="billing_address", new_name="billing_address_line_1"),
        migrations.RenameField(model_name="party", old_name="shipping_address", new_name="shipping_address_line_1"),
        migrations.AddField(model_name="party", name="party_name", field=models.CharField(default="", max_length=180)),
        migrations.AddField(model_name="party", name="alternate_phone", field=models.CharField(blank=True, max_length=10)),
        migrations.AddField(model_name="party", name="display_name", field=models.CharField(blank=True, max_length=180)),
        migrations.AddField(model_name="party", name="gst_registered", field=models.BooleanField(default=False)),
        migrations.AddField(model_name="party", name="business_type", field=models.CharField(default="other", max_length=24)),
        migrations.AddField(model_name="party", name="balance_type", field=models.CharField(default="receive", max_length=10)),
        migrations.AddField(model_name="party", name="billing_address_line_2", field=models.CharField(blank=True, max_length=220)),
        migrations.AddField(model_name="party", name="billing_city", field=models.CharField(blank=True, max_length=100)),
        migrations.AddField(model_name="party", name="billing_state", field=models.CharField(blank=True, max_length=100)),
        migrations.AddField(model_name="party", name="billing_pincode", field=models.CharField(blank=True, max_length=6)),
        migrations.AddField(model_name="party", name="billing_country", field=models.CharField(default="India", max_length=80)),
        migrations.AddField(model_name="party", name="shipping_same_as_billing", field=models.BooleanField(default=True)),
        migrations.AddField(model_name="party", name="shipping_address_line_2", field=models.CharField(blank=True, max_length=220)),
        migrations.AddField(model_name="party", name="shipping_city", field=models.CharField(blank=True, max_length=100)),
        migrations.AddField(model_name="party", name="shipping_state", field=models.CharField(blank=True, max_length=100)),
        migrations.AddField(model_name="party", name="shipping_pincode", field=models.CharField(blank=True, max_length=6)),
        migrations.AddField(model_name="party", name="shipping_country", field=models.CharField(default="India", max_length=80)),
        migrations.RunPython(populate_names, migrations.RunPython.noop),
        migrations.AlterField(model_name="party", name="party_name", field=models.CharField(max_length=180)),
    ]
