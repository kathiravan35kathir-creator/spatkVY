from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from apps.accounts.roles import LAB_STAFF, OWNER
from apps.core import factories
from apps.core.testing import login_verified, make_staff

from . import dynamic
from .models import TestField, TestType, TestTypeVersion


class PublishTests(TestCase):
    def test_publish_snapshots_fields_and_later_edits_do_not_change_it(self):
        t = factories.test_type()
        v1 = t.latest_version()
        self.assertEqual([f["key"] for f in v1.fields], ["grade", "cubes", "photo", "strength"])
        TestField.objects.filter(test_type=t, key="grade").update(label="Concrete grade")
        v1.refresh_from_db()
        self.assertEqual(v1.fields[0]["label"], "Grade")
        t.publish(None)
        self.assertEqual(t.current_version, 2)
        self.assertEqual(t.latest_version().fields[0]["label"], "Concrete grade")

    def test_versions_are_immutable(self):
        version = factories.test_type().latest_version()
        with self.assertRaises(RuntimeError):
            version.save()

    def test_cannot_publish_without_customer_fields(self):
        t = TestType.objects.create(code="EMPTY", name="Empty")
        with self.assertRaises(ValidationError):
            t.publish(None)


class DynamicFormTests(TestCase):
    def setUp(self):
        self.specs = factories.test_type().latest_version().fields_for("intake")

    def form(self, data, files=None):
        return dynamic.form_class_for(self.specs)(data=data, files=files or {})

    def test_valid_data(self):
        f = self.form({"grade": "M20", "cubes": "3"})
        self.assertTrue(f.is_valid(), f.errors)
        self.assertEqual(dynamic.to_json(self.specs, f.cleaned_data), {"grade": "M20", "cubes": "3"})

    def test_required_range_and_choice_validation(self):
        f = self.form({"grade": "M99", "cubes": "50"})
        self.assertFalse(f.is_valid())
        self.assertIn("grade", f.errors)
        self.assertIn("cubes", f.errors)
        self.assertIn("grade", self.form({}).errors)

    def test_file_type_and_content_checked(self):
        exe = SimpleUploadedFile("photo.exe", b"MZ...", content_type="application/octet-stream")
        self.assertIn("photo", self.form({"grade": "M20", "cubes": "1"}, {"photo": exe}).errors)
        fake_png = SimpleUploadedFile("photo.png", b"not really a png", content_type="image/png")
        self.assertIn("photo", self.form({"grade": "M20", "cubes": "1"}, {"photo": fake_png}).errors)
        real = SimpleUploadedFile("photo.png", factories.PNG_BYTES, content_type="image/png")
        self.assertTrue(self.form({"grade": "M20", "cubes": "1"}, {"photo": real}).is_valid())


class BuilderViewTests(TestCase):
    def test_owner_builds_and_publishes_a_test_type(self):
        login_verified(self.client, make_staff(OWNER, "boss"))
        r = self.client.post(reverse("forms_builder:add"), {"code": "wa", "name": "Water absorption", "turnaround_days": 4, "sort_order": 1, "is_active": "on"})
        t = TestType.objects.get(code="WA")
        self.assertRedirects(r, reverse("forms_builder:detail", args=[t.pk]), fetch_redirect_response=False)
        self.client.post(reverse("forms_builder:field_add", args=[t.pk]), {"label": "Brick type", "field_type": "select", "audience": "intake", "options_text": "Clay\nFly ash", "max_file_mb": 10, "sort_order": 10, "required": "on"})
        field = TestField.objects.get(test_type=t)
        self.assertEqual(field.key, "brick_type")
        self.assertEqual(field.options, ["Clay", "Fly ash"])
        self.client.post(reverse("forms_builder:publish", args=[t.pk]))
        t.refresh_from_db()
        self.assertEqual(t.current_version, 1)
        self.assertContains(self.client.get(reverse("forms_builder:preview", args=[t.pk])), "Brick type")

    def test_select_without_options_rejected(self):
        login_verified(self.client, make_staff(OWNER, "boss"))
        t = TestType.objects.create(code="X", name="X")
        self.client.post(reverse("forms_builder:field_add", args=[t.pk]), {"label": "Kind", "field_type": "select", "audience": "intake", "max_file_mb": 10, "sort_order": 1})
        self.assertFalse(TestField.objects.filter(test_type=t).exists())

    def test_lab_staff_can_view_but_not_edit(self):
        t = factories.test_type()
        login_verified(self.client, make_staff(LAB_STAFF, "tech"))
        self.assertEqual(self.client.get(reverse("forms_builder:detail", args=[t.pk])).status_code, 200)
        self.assertEqual(self.client.post(reverse("forms_builder:publish", args=[t.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse("forms_builder:field_add", args=[t.pk])).status_code, 403)

    def test_seed_command(self):
        from django.core.management import call_command
        call_command("seed_test_types", verbosity=0)
        call_command("seed_test_types", verbosity=0)
        from apps.forms_builder.management.commands.seed_test_types import ANALYSES
        self.assertEqual(TestType.objects.filter(current_version=1).count(), len(ANALYSES))
        self.assertEqual(TestTypeVersion.objects.count(), len(ANALYSES))
        cv = TestType.objects.get(code="CV")
        self.assertEqual(cv.material_category, "Electrochemical studies")
        self.assertEqual((cv.item.hsn_sac, cv.item.tax_rate, cv.item.academy_price), ("998346", 18, None))
        self.assertTrue(cv.fields.filter(audience="result", field_type="file", required=True).exists())

    def test_seed_can_retire_old_examples_without_deleting(self):
        from django.core.management import call_command
        old = TestType.objects.create(code="CCS", name="Concrete cube")
        call_command("seed_test_types", "--retire-old-examples", verbosity=0)
        old.refresh_from_db()
        self.assertFalse(old.is_active)
