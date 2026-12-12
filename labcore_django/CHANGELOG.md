# Changelog

## Unreleased: PLAN v2, Phase 1 (API + desktop foundation)

Plan: docs/PLAN.md, approved 10 Dec 2026 with defaults D1–D10.

### Added
- **Automation and data** (PLAN §13.8), under Admin → Automation & data.
  - Payment reminders for overdue invoices on WhatsApp, SMS or email, at most once a week per invoice. "Send
    reminders now" for all, or "Remind" per invoice; `manage.py send_reminders` for a scheduled run. Wording is
    editable in Settings → Templates → Payment reminder message.
  - Recurring invoices: "Repeat this invoice" on an issued invoice (every 1, 2, 3, 6 or 12 months, optional end date,
    draft to check or issued automatically). Missed months are caught up; `manage.py make_recurring` for a scheduled run.
  - Excel import of parties and items: template download, a preview of every row, confirm to save. Duplicates
    (same phone/GSTIN, same SKU/name) are skipped, never overwritten.
  - Tally Prime / ERP 9 XML export of all vouchers with their ledgers.
  - Keyboard: `/` jumps to search; Alt+S invoice, Alt+Q quotation, Alt+R receipt, Alt+P purchase bill, Alt+E expense,
    Alt+B quick sale.
- **Integrations** (PLAN §13.7), all in test mode until keys are added to `.env`.
  - Payment links on invoices (test, Razorpay or Cashfree). A paid link records the receipt by itself through a signed
    webhook; retries never record twice. Test links open a TEST payment page.
  - GST e-invoice (IRN, INV-01 v1.1 payload) and e-way bill, with cancel (IRN within 24 hours). Test numbers start
    with TEST-.
- **Stock** (PLAN §13.5): godowns, batches with expiry (first-expiry-first-out), serial numbers, barcodes and labels,
  stock movements from invoices, challans, credit notes, bills and returns, adjustments, transfers, opening stock,
  a stock card per item, and a quick-sale (POS) screen with 58/80 mm receipts.
- **Sales orders and delivery challans** (PLAN §13.6): quotation → sale order → challan → invoice, stock shortfall
  warnings, and extra charges (freight, packing, installation, courier) on invoices and bills.
- **Profit and loss, Balance sheet, Purchase register** reports (PLAN §13.4).
  - Profit and loss splits income from testing, other income, purchases and expenses (line by line per category),
    with gross profit, net profit and margin.
  - Balance sheet shows assets against liabilities and capital, with profit to date and a "Balanced" check.
  - The purchase register lists posted bills and returns with their tax split.
  - Every report exports to Excel.
- **GSTR-3B** now adds 3.1(d) inward supplies under reverse charge and table 4 eligible ITC (purchases plus
  expenses), and estimates the tax left to pay per head.
- **Cash and bank** (PLAN §13.3).
  - One page with total money, cash in hand, bank balance and cheques not yet cleared.
  - Add more bank accounts or petty-cash boxes; each has a passbook (statement with running balance, Excel export).
  - Transfers between your own accounts: cash deposit, cash withdrawal, bank to bank. Numbered TR/…; cancelling
    reverses the entry.
  - Opening balances for cash and bank accounts (including overdraft) and for customers and suppliers, taken from
    the figure on each party's profile. Saving again reverses the old entry and posts the new one; nothing is deleted.
    Owner only.
  - Cheque register for cheques on receipts, payments out and expenses. Mark them cleared, or bounced, which cancels
    the entry and reopens the invoice or bill.
  - Migrations `ledger 0005` (adds the "Opening balances (capital)" account 3000) and `cash_bank 0001`.
- **Expenses and other income** (PLAN §13.2).
  - Record an expense in one screen: category, amount, who was paid, and cash or bank.
  - GST is optional and only allowed with the supplier's GSTIN. The amount can include GST, which is split out
    automatically; same state gives CGST + SGST, another state gives IGST.
  - Claim the input tax credit or keep the tax as cost. Expense ITC is added to the purchases ITC summary.
  - Other income (interest, refunds, grants) goes straight into cash or bank and never carries GST; taxable sales
    still go on a tax invoice.
  - 19 starter categories. Each category is its own ledger account (expenses 5100–5999, income 4100–4899), so the
    P&L will show them line by line.
  - Add categories, or hide them from new entries.
  - "Save and add another" and Ctrl+Enter for fast entry.
  - Month-by-category totals, filters, and Excel export.
  - Cancelling keeps the number and reverses the entries.
  - Migrations `ledger 0004` (voucher types) and `expenses 0001`. Lab Staff cannot see expenses.
- **Purchases** (PLAN §13.1, first part of the Vyapar-level release).
  - Purchase bills copied from the supplier's bill, using the same GST engine as sales:
    - CGST + SGST or IGST from the supplier's state
    - no GST from unregistered suppliers
    - reverse charge, where the supplier is paid the value and we owe the tax
    - claim or skip input tax credit
  - The supplier's bill number is required and cannot be entered twice for the same supplier.
  - Purchase returns (debit notes) against a bill.
  - Payment-Out with TDS deducted, split across bills; any unallocated amount becomes a supplier advance that can be
    applied later.
  - Supplier statement, purchases overview (what you owe, overdue, due this week, input tax credit this month),
    and Excel export of bills and payments.
  - Posting goes only through the ledger. Cancelling keeps the number and posts a reversal; nothing is deleted.
  - New system accounts: creditors, input CGST/SGST/IGST, supplier advances, RCM payable, TDS payable, purchases.
  - Migrations `ledger 0003` (adds accounts only) and `purchases 0001`.
  - Owner and Accounts roles get purchase permissions; Lab Staff gets none.
- **Live sample tracker** on the web and desktop dashboards.
  - It lists every sample in the lab, or touched in the last 3 days, with a 5-step stage bar (Submitted → Received →
    Testing → Report due → Report ready) and each test's status.
  - Beside it is a **Latest activity** stream of stage changes and receipts.
  - Both refresh every 15 seconds. The desktop gets them from the new `GET /api/v1/dashboard/live/`.
- **Sign-in PIN.** After one full sign-in (password + authenticator), a browser or desktop computer can be given a
  4–6 digit PIN and then opened with just that PIN for 14 days (`PIN_DEVICE_DAYS`).
  - The PIN only works together with a random device secret held on that computer: an HttpOnly cookie, or a
    DPAPI-protected file on the desktop. The server keeps only hashes.
  - Easy PINs like 1111 and 1234 are refused.
  - PIN sign-in ends after 5 wrong PINs, on any password change or Owner password reset, when the account is disabled,
    or when the device is removed. People remove their own devices under Settings → Sign-in PIN; the Owner removes
    staff devices on the staff user's page.
  - With a PIN set, the desktop app no longer keeps the session between runs: it asks for the PIN at every start.
  - New endpoints: `auth/pin/setup/`, `auth/pin/login/` and `auth/pin/forget/`. New table `accounts.TrustedDevice`
    (migration 0003).
- **Settings and Templates.** The sidebar's **Settings** page now leads to Company, Templates, Users, Roles, Test types and
  the activity log.
  - **Settings → Templates** covers tax invoices, quotations, proformas, credit notes, payment receipts, test reports,
    sample labels and three customer messages (form link, report ready, invoice share).
  - Each kind of document or message has 2–4 built-in designs. The Owner can pick the default, make copies and customise
    them with guided options: colour, font, paper size, title, header note, footer, which parts and columns show, the
    signature caption, and the wording of messages using `{placeholders}`. A live preview shows changes before they are
    saved. Built-in templates can be reset; copies can be deleted.
  - Pages that print (invoice, receipt, test report, labels) have a template picker for one-off prints.
  - **New: payment receipt PDF.**
  - **New: test report PDF**, printed from the entered results for signing. Uploading the signed PDF works as before.
  - Desktop labels follow the default label template, which the server sends in `/api/v1/lookups/` as `label_template`.
  - Only the Owner can change templates; everyone's prints and messages use them.
  - New table `core.DocumentTemplate` (migration 0005). The built-ins are added after `migrate`; existing rows are never
    changed. The invoice design chosen earlier under Company settings became the default invoice template. Company
    settings no longer shows the old theme field.
- **Office network mode.** `run-office-server.ps1` runs the main system with Waitress (`config.settings.lan`: debug
  off, `LAN_HOSTS` from `.env`). Staff PCs use the web or the desktop app against it. Guide: `docs/OFFICE-SETUP.md`.
- **Change password.** It is in the name menu. A password someone else chose (a new account, or a reset by the Owner)
  must be replaced at the first web sign-in. Until then the desktop app refuses that account. Changing the password
  signs out the user's desktop sessions. New table `accounts.StaffProfile` (migration 0002; no existing rows
  changed).
- **Desktop API** `/api/v1/` (Django REST Framework). The OpenAPI 3 spec is at `/api/schema/` (Swagger UI at `/api/docs/`
  for signed-in staff) and is exported to `docs/openapi.yaml`.
  - Sign-in: password, then authenticator code, then a 15-minute access token and a 14-day refresh token. The refresh
    token rotates on every use and the old one is blacklisted. Login is rate limited and locks out after 5 failures.
    Staff must link an authenticator on the web first.
  - Endpoints: me (role and allowed modules), lookups, sync (changed masters for the desktop cache),
    clients and contacts, client ledger, test catalogue, sample requests, counter registration (optionally
    received at once), form links, samples, scan by code, receive, tests (filter, status, results, files,
    assign and priority), lab dashboard with staff workload, and signed file links.
  - Errors use RFC 7807 problem+json. `If-Match` with the record's `version` returns 409 instead of silently
    overwriting someone else's change.
- **Custom roles** (Users → Roles): a module × action grid (view, create, edit, delete, export, approve) that maps
  onto the permissions every screen already checks. Owner, Accounts and Lab Staff are system roles and cannot be edited.
- **Lab workflow**:
  - New statuses: **On Hold** (reason needed; can resume) and **Rejected** (reason needed; never billed).
  - **Priority** per test (normal or urgent).
  - Statuses are relabelled In Progress and Report Ready. The stored values are unchanged, so no data was rewritten.
- **Windows desktop app** (`desktop/`, .NET 8 WPF; guide in `docs/DESKTOP.md`):
  - Sign-in with password and authenticator code; stays signed in up to 14 days (refresh token encrypted with
    Windows DPAPI); signs out cleanly when the session ends.
  - Menu follows the user's role. Screens: lab dashboard, samples (search, filters, receive, label), counter
    registration (client search from the local cache, each test's own questions, receive now, print all labels),
    request, tests (filters), test (allowed next steps, results built from the test's form, files, assignment and
    priority, history, signed report upload and download).
  - USB scanner anywhere in the app opens the sample, test or request; 50 × 25 mm QR labels.
  - Offline banner; saves are blocked while offline, never queued. Overwrite guard on every save (409 message).
  - Local crash log in `%LOCALAPPDATA%\SparkVy\logs`.
  - Packaged as a self-contained zip (`desktop/scripts/publish.ps1`); no installer or auto-update yet.
- **CI** (`.github/workflows/sparkvy.yml`): server tests on PostgreSQL 17, migration check, API description
  up to date; desktop build, tests, generated client up to date, and a tester zip as a build artifact.
- `docs/API.md` (API conventions and endpoint list).

### Fixed
- The billing and reports overview cards were stacked one per row (wrong CSS class); they now sit in a row.
- Item and party names typed by staff can no longer break out of the editor's JSON data block.

### Changed
- API description: typed responses for me, lookups, sync, scan, dashboard, file and form links; list filters
  documented; `received_at` and `report_file_id` marked nullable (they are null before a sample arrives or a
  report exists). Responses themselves are unchanged.
- Counter registration: `applicant_category` may be left out (uses the client's own category, as before).


## Unreleased: Phase 2a, SparkVy Billing (first billing release)

Plan: PLAN.md §12, approved 8 Dec 2026 with defaults B1–B6 (Regular GST; 18 % SAC 998346; no
block before payment, only a warning; TDS on receipts; `SVY/26-27/0001`; Playwright PDFs).

### Added
- **GST engine** (`apps/gst`): GSTIN checksum, state codes, CGST + SGST vs IGST by place of supply,
  per-line rounding, bill discount spread over lines, tax-inclusive prices, round-off line, bill of
  supply when the company does not charge GST, amount in words (Indian system). 47 tests.
- **Books** (`apps/ledger`): double-entry vouchers, April–March financial years with a period lock,
  seeded chart of accounts (cash, bank, debtors, TDS receivable, customer advances, output CGST/SGST/IGST,
  income, round off). The database rejects unbalanced vouchers and any edit or delete of posted entries.
- **Billing** (`apps/billing`): quotations, proformas, tax invoices and credit notes.
  - Lifecycle: draft, then issue (gap-free number per FY), then partly paid or paid.
  - Cancel keeps the number and reverses the books.
  - Convert quotation → proforma → invoice.
  - A credit note is limited to what is left on its invoice.
  - "Create invoice / proforma" from a sample request: one line per analysis, at the customer's Academy or Industry price.
  - An analysis can be billed only once (database constraint).
- **Receipts**: UPI, bank, cash, cheque and card.
  - TDS deducted by the customer, split allocation across invoices; the remainder is kept as an advance.
  - Apply an advance later, or cancel a receipt (for example a bounced cheque).
  - "Verify payment" from the payment the customer declared on the sample form (amount, UTR, slip).
  - **Money verified for a sample request is applied to that request's invoice automatically when the invoice is issued.**
- **PDF** (Playwright Chromium, offline, scripts off): A4 classic, A4 modern and A5 compact themes.
  - Original, duplicate and triplicate copies; logo, signature and a UPI QR for the balance.
  - Tax summary by rate; amount in words.
- **Share**: the PDF is stored privately and the link sent by WhatsApp or email.
  - The link `portal/i/<token>/` expires after 30 days; only the token's SHA-256 is stored.
  - The share records when the link was opened.
- **Reports** (`apps/reports`), every one with Excel export:
  - Sales register.
  - GSTR-1: B2B, B2CL, B2CS, CDNR, CDNUR, nil rated, HSN/SAC and document summary, with JSON in the GSTN offline-tool layout.
  - GSTR-3B: 3.1(a), 3.1(c) and 3.2.
  - HSN/SAC summary; outstanding and ageing (not due, 1–30, 31–60, 61–90, 90+ days).
  - Customer ledger with a statement PDF; day book; trial balance.
- **Company settings**:
  - GST type, GSTIN (checksum; must match the state), PAN (must match the GSTIN), state, bank details, UPI ID.
  - Invoice prefix and theme, due days, quotation validity, default terms.
  - Logo and signature uploads.
- **Navigation and roles**:
  - The sidebar has a Billing section. Owner gets every billing and books permission.
  - Accounts can bill, receive, cancel and see reports, but cannot lock the books.
  - Lab Staff gets no billing access.
- **Lab**: the sample request page shows the payment badge, the receipts and the invoices. The lab sample page warns when payment is not verified (B3: warning only, no block).

### Security
- Portal RLS on billing tables: the portal can only read its own customer's documents, lines, receipts
  and allocations, and a share row only by its token hash. The portal gets no ledger tables.
- Tests: customer A/B isolation for billing rows, forged token (404), expired link (410), portal cannot
  write billing rows or read the ledger, and the role × URL matrix for every billing and report screen.

### Changed
- The placeholder Sales and Payments modules are replaced by Billing and Receipts; Reports is now real.
- Company settings page is grouped into Company, GST, Bank and UPI, Invoices, Laboratory.

### Not in this release (Phase 2b, separate approval)
Purchases and input tax credit (GSTR-3B table 4), expenses, P&L, balance sheet, automatic overdue
reminders, online payment links, Tally export, e-invoice (IRN) and e-way bill.

## Phase 1: lab system (8 Dec 2026)
Form links, public sample form, sample requests and labels, lab panel, test jobs and reports,
notifications, audit log, customer isolation (RLS), staff roles with authenticator login.
