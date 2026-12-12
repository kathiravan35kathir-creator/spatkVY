from decimal import Decimal
from django.core.management.base import BaseCommand
from apps.parties.models import Party

SAMPLE_PARTIES = [
    {"party_name":"Arun Agro Research Centre","party_type":"customer","phone_number":"9876543210","company_name":"Arun Agro Research Centre","gst_registered":True,"gst_number":"33ABCDE1234F1Z5","business_type":"research","opening_balance":Decimal("18500"),"balance_type":"receive","billing_city":"Coimbatore","billing_state":"Tamil Nadu","billing_pincode":"641001"},
    {"party_name":"Meenakshi Water Solutions","party_type":"customer","phone_number":"9840123456","company_name":"Meenakshi Water Solutions Pvt Ltd","business_type":"private_limited","opening_balance":Decimal("7200"),"balance_type":"receive","billing_city":"Chennai","billing_state":"Tamil Nadu","billing_pincode":"600032"},
    {"party_name":"Sri Lab Chemicals","party_type":"supplier","phone_number":"9790012345","company_name":"Sri Lab Chemicals","gst_registered":True,"gst_number":"33AAECS4567L1Z2","business_type":"partnership","opening_balance":Decimal("12400"),"balance_type":"pay","billing_city":"Madurai","billing_state":"Tamil Nadu","billing_pincode":"625001"},
    {"party_name":"Bharat Scientific Equipments","party_type":"supplier","phone_number":"9884012345","company_name":"Bharat Scientific Equipments","business_type":"proprietorship","opening_balance":Decimal("36000"),"balance_type":"pay","billing_city":"Salem","billing_state":"Tamil Nadu","billing_pincode":"636001"},
    {"party_name":"Kaveri Food Analytics","party_type":"both","phone_number":"9962512345","company_name":"Kaveri Food Analytics LLP","business_type":"partnership","opening_balance":Decimal("4500"),"balance_type":"receive","billing_city":"Tiruchirappalli","billing_state":"Tamil Nadu","billing_pincode":"620001"},
    {"party_name":"Legacy Calibration Services","party_type":"customer","phone_number":"9003012345","company_name":"Legacy Calibration Services","business_type":"other","opening_balance":Decimal("0"),"balance_type":"receive","billing_city":"Erode","billing_state":"Tamil Nadu","billing_pincode":"638001","is_active":False},
]

class Command(BaseCommand):
    help = "Create six optional demonstration parties without overwriting existing records."
    def handle(self, *args, **options):
        created = 0
        for data in SAMPLE_PARTIES:
            _, was_created = Party.objects.get_or_create(party_name=data["party_name"], defaults=data)
            created += int(was_created)
        self.stdout.write(self.style.SUCCESS(f"Sample parties ready: {created} created, {len(SAMPLE_PARTIES)-created} already existed."))
