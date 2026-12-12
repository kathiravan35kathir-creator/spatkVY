from django.db import migrations


def create_profile(apps, schema_editor):
    CompanyProfile = apps.get_model("core", "CompanyProfile")
    if not CompanyProfile.objects.exists():
        CompanyProfile.objects.create()


class Migration(migrations.Migration):
    dependencies = [("core", "0001_initial")]
    operations = [migrations.RunPython(create_profile, migrations.RunPython.noop)]
