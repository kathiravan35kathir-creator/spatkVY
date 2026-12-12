"""Second line of defence for the ledger, plus the seeded chart of accounts.

1. A deferred constraint trigger: at COMMIT, every voucher touched must have Σdebit = Σcredit.
2. Entries and vouchers cannot be updated or deleted (append-only), even by raw SQL from the app.
3. System accounts used by automatic postings.
"""
import uuid

from django.db import migrations

TRIGGERS = [
    """CREATE OR REPLACE FUNCTION ledger_check_voucher_balanced() RETURNS trigger AS $$
       DECLARE d numeric; c numeric;
       BEGIN
         SELECT coalesce(sum(debit), 0), coalesce(sum(credit), 0) INTO d, c FROM ledger_entry WHERE voucher_id = NEW.voucher_id;
         IF d <> c THEN
           RAISE EXCEPTION 'Ledger voucher % is unbalanced (debit %, credit %)', NEW.voucher_id, d, c USING ERRCODE = 'check_violation';
         END IF;
         RETURN NULL;
       END $$ LANGUAGE plpgsql""",
    """CREATE CONSTRAINT TRIGGER ledger_entry_balanced AFTER INSERT ON ledger_entry
       DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION ledger_check_voucher_balanced()""",
    """CREATE OR REPLACE FUNCTION ledger_append_only() RETURNS trigger AS $$
       BEGIN RAISE EXCEPTION '% rows are append-only; post a reversal instead', TG_TABLE_NAME; END $$ LANGUAGE plpgsql""",
    "CREATE TRIGGER ledger_entry_append_only BEFORE UPDATE OR DELETE ON ledger_entry FOR EACH ROW EXECUTE FUNCTION ledger_append_only()",
    "CREATE TRIGGER ledger_voucher_append_only BEFORE UPDATE OR DELETE ON ledger_voucher FOR EACH ROW EXECUTE FUNCTION ledger_append_only()",
]
DROP = [
    "DROP TRIGGER IF EXISTS ledger_voucher_append_only ON ledger_voucher",
    "DROP TRIGGER IF EXISTS ledger_entry_append_only ON ledger_entry",
    "DROP FUNCTION IF EXISTS ledger_append_only()",
    "DROP TRIGGER IF EXISTS ledger_entry_balanced ON ledger_entry",
    "DROP FUNCTION IF EXISTS ledger_check_voucher_balanced()",
]

ACCOUNTS = [
    ("1000", "Cash in hand", "asset", "cash"),
    ("1010", "Bank account", "asset", "bank"),
    ("1100", "Sundry debtors (customers)", "asset", "debtors"),
    ("1200", "TDS receivable", "asset", "tds_receivable"),
    ("2100", "Customer advances", "liability", "advances"),
    ("2200", "Output CGST", "liability", "output_cgst"),
    ("2201", "Output SGST", "liability", "output_sgst"),
    ("2202", "Output IGST", "liability", "output_igst"),
    ("4000", "Testing and analysis income", "income", "income"),
    ("4900", "Round off", "income", "round_off"),
]


def run(sqls):
    def apply(apps, schema_editor):
        if schema_editor.connection.vendor != "postgresql":
            return
        for statement in sqls:
            schema_editor.execute(statement, params=None)
    return apply


def seed_accounts(apps, schema_editor):
    Account = apps.get_model("ledger", "Account")
    for code, name, group, kind in ACCOUNTS:
        Account.objects.get_or_create(code=code, defaults={"id": uuid.uuid4(), "name": name, "group": group, "kind": kind, "is_system": True})


def unseed_accounts(apps, schema_editor):
    Account = apps.get_model("ledger", "Account")
    Account.objects.filter(code__in=[a[0] for a in ACCOUNTS], is_system=True, entries__isnull=True).delete()


class Migration(migrations.Migration):
    dependencies = [("ledger", "0001_initial")]
    operations = [
        migrations.RunPython(run(TRIGGERS), run(DROP)),
        migrations.RunPython(seed_accounts, unseed_accounts),
    ]
