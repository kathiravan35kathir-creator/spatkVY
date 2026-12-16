"""The three staff roles and their permissions. Kept in code and synced after every migrate.

Every admin view checks one of these permissions; see tests/test_permissions.py for the matrix.
"""
from django.contrib.auth.models import Group, Permission

OWNER, ACCOUNTS, LAB_STAFF, RECEPTION = "Owner", "Accounts", "Lab Staff", "Reception"
ROLE_NAMES = [OWNER, ACCOUNTS, LAB_STAFF, RECEPTION]

OWNER_APPS = ["core", "accounts", "parties", "items", "files", "notify", "forms_builder", "intake", "lab", "ledger", "billing", "purchases", "expenses", "cash_bank", "stock", "integrations", "tools"]
OWNER_EXTRA = ["auth.view_user", "auth.add_user", "auth.change_user", "auth.view_group", "auth.add_group", "auth.change_group", "auth.delete_group"]

ACCOUNTS_PERMS = [
    "parties.view_party", "parties.add_party", "parties.change_party",
    "parties.view_contact", "parties.add_contact", "parties.change_contact",
    "items.view_item", "items.add_item", "items.change_item", "items.delete_item",
    "forms_builder.view_testtype",
    "intake.view_formlink", "intake.add_formlink", "intake.view_samplerequest", "intake.view_sample",
    "lab.view_testjob", "files.view_storedfile", "notify.view_messagelog",
    # SparkVy Billing: everything except locking the books and deleting.
    "billing.view_document", "billing.add_document", "billing.change_document",
    "billing.issue_document", "billing.cancel_document", "billing.view_reports",
    "billing.view_payment", "billing.add_payment", "billing.change_payment", "billing.verify_payment",
    "billing.view_allocation", "billing.view_share",
    "purchases.view_bill", "purchases.add_bill", "purchases.change_bill", "purchases.post_bill", "purchases.cancel_bill",
    "purchases.view_supplierpayment", "purchases.add_supplierpayment", "purchases.change_supplierpayment",
    "purchases.view_supplierallocation",
    "expenses.view_expense", "expenses.add_expense", "expenses.cancel_expense",
    "expenses.view_category", "expenses.add_category", "expenses.change_category",
    "cash_bank.view_transfer", "cash_bank.add_transfer", "cash_bank.view_chequestatus", "cash_bank.change_chequestatus",
    "cash_bank.view_openingbalance",
    "stock.view_movement", "stock.adjust_stock", "stock.view_godown", "stock.add_godown", "stock.view_batch", "stock.change_batch",
    "stock.view_serialnumber", "stock.add_serialnumber", "stock.change_serialnumber",
    "tools.view_recurringinvoice", "tools.add_recurringinvoice", "tools.change_recurringinvoice", "tools.run_automation",
    "ledger.view_account", "ledger.view_voucher", "ledger.view_entry", "ledger.view_financialyear",
]
LAB_STAFF_PERMS = [
    "parties.view_party", "parties.view_contact", "stock.view_movement", "stock.view_batch",
    "items.view_item",
    "forms_builder.view_testtype",
    "intake.view_formlink", "intake.add_formlink", "intake.view_samplerequest", "intake.view_sample",
    "intake.receive_sample",
    "lab.view_testjob", "lab.start_test", "lab.enter_results", "lab.upload_report", "lab.reject_testjob", "lab.change_testjob",
    "lab.take_testjob",
    "files.view_storedfile", "files.add_storedfile",
]
# Front desk: enters arriving parcels (the old Excel ledger). No billing, no test results.
RECEPTION_PERMS = [
    "parties.view_party", "parties.add_party", "parties.change_party",
    "parties.view_contact", "parties.add_contact", "parties.change_contact",
    "forms_builder.view_testtype",
    "intake.view_samplerequest", "intake.view_sample", "intake.receive_sample", "intake.record_inward",
]


def _perms(labels):
    result = []
    for label in labels:
        app_label, codename = label.split(".")
        perm = Permission.objects.filter(content_type__app_label=app_label, codename=codename).first()
        if perm:
            result.append(perm)
    return result


DESCRIPTIONS = {
    OWNER: "Everything, including settings, users, roles and locking the books",
    ACCOUNTS: "Billing, receipts and reports; can see samples and tests but not edit results",
    LAB_STAFF: "Samples, tests, results and lab reports; no billing amounts or accounts",
    RECEPTION: "Enters arriving samples and the tests wanted; no test results, billing or accounts",
}


def sync_roles():
    from .models import RoleProfile
    owner, _ = Group.objects.get_or_create(name=OWNER)
    owner_perms = list(Permission.objects.filter(content_type__app_label__in=OWNER_APPS)) + _perms(OWNER_EXTRA)
    owner.permissions.set(owner_perms)
    accounts, _ = Group.objects.get_or_create(name=ACCOUNTS)
    accounts.permissions.set(_perms(ACCOUNTS_PERMS))
    lab, _ = Group.objects.get_or_create(name=LAB_STAFF)
    lab.permissions.set(_perms(LAB_STAFF_PERMS))
    reception, _ = Group.objects.get_or_create(name=RECEPTION)
    reception.permissions.set(_perms(RECEPTION_PERMS))
    for group in (owner, accounts, lab, reception):
        RoleProfile.objects.update_or_create(group=group, defaults={"is_system": True, "description": DESCRIPTIONS[group.name]})


def sync_roles_after_migrate(sender, **kwargs):
    # post_migrate fires once per app; permissions for later apps only exist after their turn,
    # so sync on the LAST app's signal, when every permission has been created.
    from django.apps import apps
    with_models = [a for a in apps.get_app_configs() if a.models_module is not None]  # only these get the signal
    if sender.label == with_models[-1].label:
        sync_roles()


def role_of(user) -> str:
    if user.is_superuser:
        return OWNER
    names = list(user.groups.filter(role_profile__isnull=False).order_by("-role_profile__is_system", "name").values_list("name", flat=True))
    for name in ROLE_NAMES:
        if name in names:
            return name
    return names[0] if names else ""
