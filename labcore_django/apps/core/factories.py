"""Small object factories shared by tests."""
from django.core.files.uploadedfile import SimpleUploadedFile

from apps.forms_builder.models import TestField, TestType
from apps.parties.models import Contact, Party

PDF_BYTES = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


def pdf(name="report.pdf"):
    return SimpleUploadedFile(name, PDF_BYTES, content_type="application/pdf")


def customer(name="Acme Builders", mobile="9876500001", email="site@acme.example"):
    party = Party.objects.create(party_name=name, party_type=Party.PartyType.CUSTOMER, phone_number=mobile)
    contact = Contact.objects.create(customer=party, name=f"{name} Contact", mobile=mobile, email=email, is_primary=True)
    return party, contact


def test_type(code="CUBE", name="Cube strength", days=3, publish=True):
    existing = TestType.objects.filter(code=code).first()
    if existing:
        return existing
    t = TestType.objects.create(code=code, name=name, turnaround_days=days)
    TestField.objects.create(test_type=t, key="grade", label="Grade", field_type="select", options=["M20", "M25"], required=True, sort_order=1)
    TestField.objects.create(test_type=t, key="cubes", label="Cubes", field_type="number", required=True, min_value=1, max_value=12, sort_order=2)
    TestField.objects.create(test_type=t, key="photo", label="Photo", field_type="file", allowed_extensions="jpg,png,pdf", sort_order=3)
    TestField.objects.create(test_type=t, key="strength", label="Strength", field_type="number", audience="result", required=True, unit="MPa", sort_order=4)
    if publish:
        t.publish(None)
    return t
