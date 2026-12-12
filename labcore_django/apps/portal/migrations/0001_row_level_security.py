"""PostgreSQL Row Level Security for the customer-facing role `app_portal`.

The admin site connects as the table owner (RLS does not restrict it; staff access is enforced by
role permissions). The portal connects as a login role that is a member of `app_portal` and also
runs `SET LOCAL ROLE app_portal` on every request (apps/portal/middleware.py), so every query it
makes is filtered by these policies, independently of the application's own customer filters.
"""
from django.db import migrations

CUSTOMER = "customer_id = nullif(current_setting('app.customer_id', true), '')::uuid"
TOKEN = "token_hash = nullif(current_setting('app.form_token_hash', true), '')"

# table -> privileges the portal needs; RLS policy per privilege uses the customer predicate
CUSTOMER_TABLES = {
    "intake_samplerequest": ["SELECT", "INSERT"],
    "intake_sample": ["SELECT", "INSERT"],
    "lab_testjob": ["SELECT", "INSERT"],
    "lab_testjobstatuslog": ["SELECT", "INSERT"],
    "lab_testjobattachment": ["SELECT"],
    "files_storedfile": ["SELECT", "INSERT"],
    "notify_messagelog": ["SELECT"],
}
PLAIN_GRANTS = [
    "GRANT SELECT ON forms_builder_testtype, forms_builder_testtypeversion, core_companyprofile, django_content_type TO app_portal",
    "GRANT SELECT, INSERT, UPDATE ON core_numberseries TO app_portal",
    "GRANT USAGE, SELECT ON SEQUENCE core_numberseries_id_seq, core_auditlog_id_seq TO app_portal",
    "GRANT INSERT ON core_auditlog TO app_portal",
    "GRANT SELECT (id) ON core_auditlog TO app_portal",  # INSERT ... RETURNING id
    "GRANT SELECT, INSERT, UPDATE, DELETE ON django_session TO app_portal",
]


def forward_sql():
    sql = [
        """DO $$ BEGIN
             IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_portal') THEN CREATE ROLE app_portal NOLOGIN; END IF;
           END $$;""",
        """DO $$ BEGIN
             EXECUTE format('GRANT app_portal TO %I', current_user);
           EXCEPTION WHEN insufficient_privilege OR invalid_grant_operation THEN
             RAISE NOTICE 'Could not grant app_portal to %; grant it manually so tests can SET ROLE', current_user;
           END $$;""",
        "GRANT USAGE ON SCHEMA public TO app_portal",
        *PLAIN_GRANTS,
    ]
    for table, privileges in CUSTOMER_TABLES.items():
        sql.append(f"GRANT {', '.join(privileges)} ON {table} TO app_portal")
        sql.append(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        for privilege in privileges:
            clause = f"USING ({CUSTOMER})" if privilege == "SELECT" else f"WITH CHECK ({CUSTOMER})"
            sql.append(f"CREATE POLICY portal_{privilege.lower()} ON {table} FOR {privilege} TO app_portal {clause}")
    sql += [
        "GRANT SELECT, UPDATE ON intake_formlink TO app_portal",
        "ALTER TABLE intake_formlink ENABLE ROW LEVEL SECURITY",
        f"CREATE POLICY portal_select ON intake_formlink FOR SELECT TO app_portal USING ({TOKEN})",
        f"CREATE POLICY portal_update ON intake_formlink FOR UPDATE TO app_portal USING ({TOKEN}) WITH CHECK ({TOKEN})",
        "GRANT SELECT ON intake_formlink_test_types TO app_portal",
        "ALTER TABLE intake_formlink_test_types ENABLE ROW LEVEL SECURITY",
        "CREATE POLICY portal_select ON intake_formlink_test_types FOR SELECT TO app_portal USING (formlink_id IN (SELECT id FROM intake_formlink))",
    ]
    return sql


def reverse_sql():
    sql = []
    for table, privileges in CUSTOMER_TABLES.items():
        for privilege in privileges:
            sql.append(f"DROP POLICY IF EXISTS portal_{privilege.lower()} ON {table}")
        sql.append(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
        sql.append(f"REVOKE ALL ON {table} FROM app_portal")
    for table in ("intake_formlink", "intake_formlink_test_types"):
        sql += [f"DROP POLICY IF EXISTS portal_select ON {table}", f"DROP POLICY IF EXISTS portal_update ON {table}",
                f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY", f"REVOKE ALL ON {table} FROM app_portal"]
    sql += ["REVOKE ALL ON forms_builder_testtype, forms_builder_testtypeversion, core_companyprofile, django_content_type, core_numberseries, core_auditlog, django_session FROM app_portal",
            "REVOKE ALL ON SEQUENCE core_numberseries_id_seq, core_auditlog_id_seq FROM app_portal"]
    return sql


def apply(sqls):
    def run(apps, schema_editor):
        if schema_editor.connection.vendor != "postgresql":
            return  # SQLite dev fallback has no RLS; tests and production use PostgreSQL
        for statement in sqls():
            schema_editor.execute(statement, params=None)
    return run


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0002_company_profile_row"), ("files", "0001_initial"), ("notify", "0001_initial"),
        ("forms_builder", "0001_initial"), ("intake", "0001_initial"), ("lab", "0001_initial"),
        ("sessions", "0001_initial"), ("contenttypes", "0002_remove_content_type_name"),
    ]
    operations = [migrations.RunPython(apply(forward_sql), apply(reverse_sql))]
