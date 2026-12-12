"""Module × action permissions (PLAN v2 §3.1, §8).

A role (a Django Group) is edited as a grid of modules and actions. Each cell expands to the Django
permissions the existing views and services already check, so every current check keeps working and
the desktop and web apply exactly the same rules.
"""
ACTIONS = ["view", "create", "edit", "delete", "export", "approve"]
ACTION_LABELS = {"view": "View", "create": "Create", "edit": "Edit", "delete": "Delete", "export": "Export", "approve": "Approve"}

# module -> (label, {action: [app_label.codename, ...]})
MODULES = {
    "samples": ("Samples and form links", {
        "view": ["intake.view_samplerequest", "intake.view_sample", "intake.view_formlink"],
        "create": ["intake.add_formlink", "intake.add_samplerequest"],
        "edit": ["intake.receive_sample", "intake.change_sample", "intake.change_formlink"],
        "delete": ["intake.delete_formlink"],
    }),
    "tests": ("Tests and results", {
        "view": ["lab.view_testjob"],
        "create": ["lab.start_test"],
        "edit": ["lab.enter_results", "lab.change_testjob", "lab.reject_testjob"],
        "delete": ["lab.cancel_testjob"],
    }),
    "reports": ("Lab reports", {
        "view": ["lab.view_testjob", "files.view_storedfile"],
        "create": ["lab.upload_report", "files.add_storedfile"],
    }),
    "clients": ("Clients and contacts", {
        "view": ["parties.view_party", "parties.view_contact"],
        "create": ["parties.add_party", "parties.add_contact"],
        "edit": ["parties.change_party", "parties.change_contact"],
        "delete": ["parties.delete_party", "parties.delete_contact"],
    }),
    "catalogue": ("Test catalogue", {
        "view": ["forms_builder.view_testtype", "items.view_item"],
        "create": ["forms_builder.add_testtype", "items.add_item"],
        "edit": ["forms_builder.change_testtype", "items.change_item"],
        "delete": ["forms_builder.delete_testtype", "items.delete_item"],
    }),
    "sales": ("Sales and receipts", {
        "view": ["billing.view_document", "billing.view_payment", "billing.view_allocation", "billing.view_share"],
        "create": ["billing.add_document", "billing.add_payment"],
        "edit": ["billing.change_document", "billing.change_payment", "billing.issue_document", "billing.verify_payment"],
        "delete": ["billing.cancel_document"],
    }),
    "purchases": ("Purchases and payments out", {
        "view": ["purchases.view_bill", "purchases.view_supplierpayment", "purchases.view_supplierallocation"],
        "create": ["purchases.add_bill", "purchases.add_supplierpayment"],
        "edit": ["purchases.change_bill", "purchases.change_supplierpayment", "purchases.post_bill"],
        "delete": ["purchases.cancel_bill"],
    }),
    "expenses": ("Expenses and other income", {
        "view": ["expenses.view_expense", "expenses.view_category"],
        "create": ["expenses.add_expense", "expenses.add_category"],
        "edit": ["expenses.change_category"],
        "delete": ["expenses.cancel_expense"],
    }),
    "stock": ("Stock", {
        "view": ["stock.view_movement", "stock.view_godown", "stock.view_batch", "stock.view_serialnumber"],
        "create": ["stock.add_godown", "stock.add_serialnumber"],
        "edit": ["stock.change_batch", "stock.change_serialnumber"],
        "approve": ["stock.adjust_stock"],
    }),
    "cash_bank": ("Cash and bank", {
        "view": ["ledger.view_account", "cash_bank.view_transfer", "cash_bank.view_chequestatus", "cash_bank.view_openingbalance"],
        "create": ["cash_bank.add_transfer", "ledger.add_account"],
        "edit": ["cash_bank.change_chequestatus"],
        "delete": ["cash_bank.cancel_transfer"],
        "approve": ["cash_bank.set_opening"],
    }),
    "accounts": ("Books and accounts", {
        "view": ["ledger.view_account", "ledger.view_voucher", "ledger.view_entry", "ledger.view_financialyear"],
        "create": ["ledger.add_account"],
        "edit": ["ledger.change_account"],
        "approve": ["ledger.lock_period"],
    }),
    "gst_reports": ("Reports and GST returns", {
        "view": ["billing.view_reports"],
        "export": ["billing.view_reports"],
    }),
    "notifications": ("Notifications", {
        "view": ["notify.view_messagelog"],
    }),
    "settings": ("Company settings and audit", {
        "view": ["core.view_auditlog"],
        "edit": ["core.change_companyprofile"],
    }),
    "users": ("Users and roles", {
        "view": ["auth.view_user", "auth.view_group"],
        "create": ["auth.add_user", "auth.add_group"],
        "edit": ["auth.change_user", "auth.change_group"],
    }),
}


def cell_perms(module: str, action: str) -> list[str]:
    return MODULES.get(module, ("", {}))[1].get(action, [])


def allowed(user, module: str, action: str = "view") -> bool:
    perms = cell_perms(module, action)
    return bool(perms) and user.has_perms(perms)


def grid_for(user) -> dict:
    """{module: [actions the user has]} for menus in the desktop and web."""
    return {module: [a for a in spec[1] if allowed(user, module, a)] for module, spec in MODULES.items()}


def grid_for_permissions(codes: set[str]) -> dict:
    """Same as grid_for but from a role's permission set ('app.codename')."""
    return {module: [a for a, perms in spec[1].items() if perms and set(perms) <= codes] for module, spec in MODULES.items()}


def permissions_for_grid(grid: dict) -> set[str]:
    codes = set()
    for module, actions in grid.items():
        for action in actions:
            codes.update(cell_perms(module, action))
    return codes
