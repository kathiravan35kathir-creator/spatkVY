"""PostgreSQL Row Level Security context for the customer-facing site.

The portal runs every request inside a transaction as role `app_portal`, with two
transaction-local settings that the RLS policies read (see migrations/0001_row_level_security.py):

  app.customer_id      the customer from the authenticated portal session or a resolved form link
  app.form_token_hash  the SHA-256 of the form-link token in the URL (lets that one link be read)
  app.share_token_hash the SHA-256 of a shared-document token (lets that one share row be read)

Outside a transaction (the admin site runs in autocommit) these calls have no lasting effect.
"""
from django.db import connection

PORTAL_ROLE = "app_portal"


def _pg():
    return connection.vendor == "postgresql"


def _set(name: str, value: str):
    if _pg():
        with connection.cursor() as cursor:
            cursor.execute("SELECT set_config(%s, %s, true)", [name, value])


def set_customer(customer_id):
    _set("app.customer_id", str(customer_id) if customer_id else "")


def set_form_token(token_hash: str):
    _set("app.form_token_hash", token_hash or "")


def set_share_token(token_hash: str):
    _set("app.share_token_hash", token_hash or "")


def enter_portal_role():
    if _pg():
        with connection.cursor() as cursor:
            cursor.execute(f"SET LOCAL ROLE {PORTAL_ROLE}")


def reset():
    if _pg():
        with connection.cursor() as cursor:
            cursor.execute("RESET ROLE")
            cursor.execute("SELECT set_config('app.customer_id', '', true), set_config('app.form_token_hash', '', true), "
                           "set_config('app.share_token_hash', '', true)")
