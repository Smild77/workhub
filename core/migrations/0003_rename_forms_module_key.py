from django.db import migrations


def forwards(apps, schema_editor):
    """The planned "forms" module is now called "documents"."""
    ModuleAccess = apps.get_model("core", "ModuleAccess")
    ModuleAccess.objects.filter(module="forms").update(module="documents")


def backwards(apps, schema_editor):
    ModuleAccess = apps.get_model("core", "ModuleAccess")
    ModuleAccess.objects.filter(module="documents").update(module="forms")


class Migration(migrations.Migration):
    dependencies = [("core", "0002_notification_code_notification_params_apitoken_and_more")]
    operations = [migrations.RunPython(forwards, backwards)]
