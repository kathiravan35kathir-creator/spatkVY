"""Row Level Security for billing tables (portal role `app_portal`; see apps/portal/migrations/0001).

The portal may only READ a customer's own documents, lines, receipts and allocations. A share link
row is visible only when its token hash is in the transaction setting `app.share_token_hash`.
Ledger tables are never granted to the portal.
"""
from django.db import migrations

CUSTOMER = "customer_id = nullif(current_setting('app.customer_id', true), '')::uuid"
SHARE = "token_hash = nullif(current_setting('app.share_token_hash', true), '')"
TABLES = ["billing_document", "billing_line", "billing_payment", "billing_allocation"]


def forward():
    sql = []
    for table in TABLES:
        sql += [f"GRANT SELECT ON {table} TO app_portal", f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY",
                f"CREATE POLICY portal_select ON {table} FOR SELECT TO app_portal USING ({CUSTOMER})"]
    sql += [
        "GRANT SELECT, UPDATE (opened_at, updated_at) ON billing_share TO app_portal",
        "ALTER TABLE billing_share ENABLE ROW LEVEL SECURITY",
        f"CREATE POLICY portal_select ON billing_share FOR SELECT TO app_portal USING ({SHARE})",
        f"CREATE POLICY portal_update ON billing_share FOR UPDATE TO app_portal USING ({SHARE}) WITH CHECK ({SHARE})",
    ]
    return sql


def backward():
    sql = []
    for table in TABLES + ["billing_share"]:
        sql += [f"DROP POLICY IF EXISTS portal_select ON {table}", f"DROP POLICY IF EXISTS portal_update ON {table}",
                f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY", f"REVOKE ALL ON {table} FROM app_portal"]
    return sql


def run(sqls):
    def apply(apps, schema_editor):
        if schema_editor.connection.vendor != "postgresql":
            return
        for statement in sqls():
            schema_editor.execute(statement, params=None)
    return apply


class Migration(migrations.Migration):
    dependencies = [("billing", "0001_initial"), ("portal", "0001_row_level_security")]
    operations = [migrations.RunPython(run(forward), run(backward))]
