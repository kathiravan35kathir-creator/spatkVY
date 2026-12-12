"""System accounts for purchases, input tax credit and Payment-Out (PLAN.md §13.1). Adds rows only."""
import uuid

from django.db import migrations, models

ACCOUNTS = [
    ("1300", "Input CGST", "asset", "input_cgst"),
    ("1301", "Input SGST", "asset", "input_sgst"),
    ("1302", "Input IGST", "asset", "input_igst"),
    ("1310", "Supplier advances", "asset", "supplier_adv"),
    ("2000", "Sundry creditors (suppliers)", "liability", "creditors"),
    ("2210", "RCM tax payable", "liability", "rcm_payable"),
    ("2300", "TDS payable", "liability", "tds_payable"),
    ("5000", "Purchases", "expense", "purchases"),
]


def seed(apps, schema_editor):
    Account = apps.get_model("ledger", "Account")
    for code, name, group, kind in ACCOUNTS:
        Account.objects.get_or_create(code=code, defaults={"id": uuid.uuid4(), "name": name, "group": group, "kind": kind, "is_system": True})


def unseed(apps, schema_editor):
    Account = apps.get_model("ledger", "Account")
    Account.objects.filter(code__in=[a[0] for a in ACCOUNTS], is_system=True, entries__isnull=True).delete()


class Migration(migrations.Migration):
    dependencies = [("ledger", "0002_balance_trigger_and_accounts")]
    operations = [
        migrations.AlterField("account", "kind", models.CharField(choices=[
            ("cash", "Cash"), ("bank", "Bank"), ("debtors", "Sundry debtors"), ("tds_receivable", "TDS receivable"),
            ("advances", "Customer advances"), ("output_cgst", "Output CGST"), ("output_sgst", "Output SGST"),
            ("output_igst", "Output IGST"), ("income", "Income"), ("round_off", "Round off"), ("creditors", "Sundry creditors"),
            ("input_cgst", "Input CGST"), ("input_sgst", "Input SGST"), ("input_igst", "Input IGST"),
            ("supplier_adv", "Supplier advances"), ("rcm_payable", "RCM tax payable"), ("tds_payable", "TDS payable"),
            ("purchases", "Purchases"), ("other", "Other")], db_index=True, default="other", max_length=16)),
        migrations.AlterField("voucher", "voucher_type", models.CharField(choices=[
            ("invoice", "Sales invoice"), ("credit_note", "Credit note"), ("receipt", "Receipt"),
            ("adjustment", "Advance adjustment"), ("reversal", "Cancellation"), ("journal", "Journal"),
            ("purchase", "Purchase bill"), ("debit_note", "Purchase return"), ("payment", "Payment out")], max_length=12)),
        migrations.RunPython(seed, unseed),
    ]
