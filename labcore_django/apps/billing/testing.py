"""Shared setup for billing tests."""
from decimal import Decimal

from apps.core import factories
from apps.core.models import CompanyProfile
from apps.gst.gstin import check_digit
from apps.intake import services as intake
from apps.items.models import Item


def gstin(prefix14):
    return prefix14 + check_digit(prefix14)


COMPANY_GSTIN = gstin("33AABCS1234K1Z")
KARNATAKA_GSTIN = gstin("29AAACK4321M1Z")


def setup_company(**changes):
    profile = CompanyProfile.get()
    profile.gstin, profile.state_code = COMPANY_GSTIN, "33"
    for key, value in changes.items():
        setattr(profile, key, value)
    profile.save()
    return profile


def priced_test(code, name, industry, academy=None, rate=18):
    t = factories.test_type(code=code, name=name)
    item, _ = Item.objects.get_or_create(sku=f"TST-{code}", defaults={
        "name": name, "item_type": Item.ItemType.LAB_TEST, "hsn_sac": "998346", "unit": Item.Unit.SERVICE,
        "tax_rate": Decimal(str(rate)), "sale_price": Decimal(str(industry)),
        "academy_price": Decimal(str(academy)) if academy is not None else None, "track_inventory": False,
    })
    t.item = item
    t.save(update_fields=["item"])
    return t


def sample_request(party, contact, tests, user=None, category="", samples=1):
    link, _ = intake.create_form_link(customer=party, contact=contact, test_types=tests, user=user, send=False)
    materials = [intake.MaterialEntry(f"Sample {i + 1}", tests=[intake.TestEntry(t.latest_version(), {"grade": "M20", "cubes": "1"}) for t in tests])
                 for i in range(samples)]
    return intake.submit(link, materials, applicant={"applicant_category": category, "institute": party.party_name})
