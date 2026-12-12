# PLAN.md — SparkVy Lab System and SparkVy Billing

Status: Phase 1 (§1–§11) **APPROVED 8 Dec 2026** and built. **§12 SparkVy Billing APPROVED 8 Dec 2026 with defaults B1–B6; Phase 2a built (see §14).**
Client: SparkVy Advanced Research & Innovations, Coimbatore (sparkvyresearchhub.com) — a research
characterisation and synthesis lab (see ANALYSIS.md §4). Phase 1 build notes and deviations: §13.
Basis: `ANALYSIS.md` (keep and extend the Django app in `labcore_django/`).

---

## 0. Decisions to approve

1. **Stack:** Django 5.2 LTS + PostgreSQL 17 + HTMX + Tailwind + Celery/Redis + S3-compatible private
   storage, in Docker Compose behind Caddy. Not Next.js. See ANALYSIS.md §3 for why.
2. **Reuse:** extend `apps/parties` (Party = customer) and `apps/items` (Item = billable test or
   consumable). Replace the 12 placeholder apps. Leave the Next.js prototype untouched.
3. **One codebase, three entry points:** admin site, customer portal (includes the public form
   links), and background worker. Admin and portal run as **separate processes with separate
   settings, URL configs and database roles**, so portal code physically cannot reach admin URLs
   and its DB user is subject to Row Level Security.
4. **Open questions in §11** must be answered before Phase 1 starts (the first 4 change the schema).

---

## 1. Architecture

```
                    Internet (HTTPS only, HSTS)
                               │
                     ┌─────────▼─────────┐
                     │   Caddy (TLS,     │  automatic Let's Encrypt certs
                     │   reverse proxy,  │  www.<domain>    → website
                     │   rate limits)    │  admin.<domain>  → web-admin
                     └──┬──────┬──────┬──┘  portal.<domain> → web-portal
                        │      │      │
        ┌───────────────┘      │      └────────────────┐
┌───────▼────────┐   ┌─────────▼────────┐   ┌──────────▼─────────┐
│ website        │   │ web-admin        │   │ web-portal         │
│ static site    │   │ gunicorn+Django  │   │ gunicorn+Django    │
│ (or existing)  │   │ settings.admin   │   │ settings.portal    │
└────────────────┘   │ urls_admin       │   │ urls_portal        │
                     │ DB role: app_admin│   │ DB role: app_portal│
                     │ (BYPASSRLS off,  │   │ RLS ENFORCED,      │
                     │  full grants)    │   │ least grants       │
                     └──┬──────┬────────┘   └──┬──────┬──────────┘
                        │      │ enqueue        │      │ enqueue
                        │   ┌──▼────────────────▼──┐   │
                        │   │ Redis (queue, rate-  │   │
                        │   │ limit & OTP counters)│   │
                        │   └──┬───────────────────┘   │
                        │   ┌──▼──────────────────┐    │
                        │   │ worker (Celery)     │    │
                        │   │ + beat (schedules)  │    │
                        │   │ messages, PDFs,     │────┼──► WhatsApp provider (Meta/Interakt/Wati)
                        │   │ reminders, expiry   │    │──► SMS provider (MSG91)
                        │   └──┬──────────────────┘    │──► Email provider (SES/Brevo)
                        │      │                       │
                    ┌───▼──────▼───────────────────────▼──┐     ┌───────────────────────┐
                    │ PostgreSQL 17 (one database)        │     │ Private object storage│
                    │ RLS on customer-owned tables        │     │ (MinIO / S3 / R2)     │
                    └───┬─────────────────────────────────┘     │ reports, uploads, PDFs│
                        │ nightly pg_dump (encrypted)            │ signed URLs ≤ 5 min   │
                    ┌───▼──────────┐                            └───────────────────────┘
                    │ backup job → │ off-server bucket, 30 daily + 12 monthly kept
                    └──────────────┘
```

### Code layout (inside `labcore_django/`)

```
config/
  settings/common.py  development.py  admin.py  portal.py  worker.py  test.py
  urls_admin.py  urls_portal.py
apps/
  core/          BusinessModel, CustomerOwnedModel, NumberSeries, CompanyProfile, audit log, exports
  accounts/      Staff users, roles, TOTP, login throttling, audit of logins
  parties/       (existing) customers & suppliers  → + contacts, ledger view
  items/         (existing) items & services       → + SAC, consumables stock fields
  forms_builder/ TestType, TestField (form builder)
  intake/        FormLink, SampleRequest, Sample, QR labels, public form views
  lab/           TestJob, TestJobStatusLog, results, staff panel, lab dashboard
  files/         StoredFile (private storage, signed URLs)
  billing/       Sales documents, lines, GST engine, payments, allocations, PDFs
  purchases/     Purchase bills, expenses, stock movements
  reports/       Sales/purchase/GSTR-1/GSTR-3B/P&L/day book/party statement
  notify/        Provider interfaces, providers, templates, MessageLog, webhooks
  portal/        Customer OTP login, customer views (read-only)
```

The existing placeholder apps (`sales`, `purchases`, `expenses`, `payments`, `samples`, `lab_tests`,
`test_reports`, `stock`, `cash_bank`, `reports`, `settings_app`) are removed or renamed into the apps
above. None has models, so no data is affected.

---

## 2. Database schema

All tables use UUID primary keys and inherit `BusinessModel` (`created_at`, `updated_at`,
`created_by`, `updated_by`, `is_active`, `is_deleted`) unless marked *(append-only)*.
**`customer_id` = FK to `parties_party`**. Money is `numeric(14,2)`; quantities `numeric(14,3)`.

### 2.1 Core

| Table | Key columns |
|---|---|
| `core_companyprofile` (singleton) | legal_name, trade_name, gstin, state_code, address, phone, email, logo (file), bank_name, account_no, ifsc, upi_id, invoice_theme, invoice_terms, fy_start_month=4 |
| `core_numberseries` | key (e.g. `sample`, `invoice`, `quotation`), fy (e.g. `2026-27`), prefix, padding, next_number. **Unique (key, fy)**. Row-locked on use → gap-free |
| `core_auditlog` *(append-only)* | at, actor_type (staff/customer/system), actor_id, ip, user_agent, action (login_ok, login_fail, otp_fail, create, update, delete, status_change, export, file_download), object_type, object_id, changes (JSON diff), request_id |

Existing `parties_partycodesequence` is migrated into `core_numberseries` (it is empty today).

### 2.2 Accounts (staff)

| Table | Key columns |
|---|---|
| `auth_user` (Django) | username, email, password (**Argon2**), is_active |
| `auth_group` | **Owner, Accounts, Lab Staff** (created by data migration with their permissions) |
| `otp_totp_totpdevice` (django-otp) | user, key (encrypted), confirmed |
| `axes_accessattempt` (django-axes) | login lockout counters |

### 2.3 Parties (existing, extended)

| Table | Change |
|---|---|
| `parties_party` | **existing**, add `state_code` (2 digits, derived from GSTIN or chosen), `portal_enabled` |
| `parties_contact` **new** | customer_id, name, mobile (unique per customer), email, is_primary, can_login_portal |

### 2.4 Items (existing, extended)

| Table | Change |
|---|---|
| `items_item` | **existing**; `item_type=lab_test` items are billed via test types; products get `current_stock` (maintained from stock movements) |

### 2.5 Form builder

| Table | Key columns |
|---|---|
| `forms_testtype` | code, name, description, material_category, **item_id** (FK items, gives rate / GST% / SAC), turnaround_days, sort_order, current_version |
| `forms_testfield` | test_type_id, key (slug, unique per type), label, help_text, **field_type** (text, textarea, number, select, multiselect, date, checkbox, file), **audience** (`intake` = customer fills, `result` = lab fills), required, options (JSON), unit, min_value, max_value, max_file_mb, allowed_ext, sort_order |
| `forms_testtypeversion` *(append-only)* | test_type_id, version, fields_snapshot (JSON), published_at, published_by |

Editing a test type creates a new version on **Publish**. Every submission stores the version it was
filled against, so old samples keep their original field labels and meaning.

### 2.6 Intake (Module A)

| Table | Key columns |
|---|---|
| `intake_formlink` | **token_hash** (SHA-256; raw token never stored), customer_id, contact_name, mobile, email, test_types (M2M), allow_add_forms, expires_at, status (sent, opened, submitted, expired, revoked), opened_at, submitted_at, sent_by |
| `intake_samplerequest` | request_no, **customer_id**, form_link_id (nullable for staff-entered), source (link / staff), submitted_at, contact snapshot (name, mobile, email), courier details, notes, status (submitted, partly_received, received, closed) |
| `intake_sample` | **sample_code** (e.g. `SVY-2612-0001`), **customer_id**, request_id, material, description, quantity, unit, received_at, received_by, condition_on_receipt, storage_location, qr_payload (opaque, not the UUID) |

### 2.7 Lab tracker (Module C)

| Table | Key columns |
|---|---|
| `lab_testjob` | job_code (`SVY-2612-0001-T1`), **customer_id**, sample_id, test_type_id, test_type_version, intake_data (JSON, validated against version), result_data (JSON), **status** (pending, in_testing, completed, report_uploaded, cancelled), assigned_to, due_date (= received_at + turnaround_days), started_at, completed_at, report_uploaded_at, invoice_line_id (Phase 2) |
| `lab_testjobstatuslog` *(append-only)* | job_id, **customer_id**, old_status, new_status, changed_by, changed_at, note, ip |
| `lab_testjobattachment` | job_id, **customer_id**, file_id, kind (raw_data, photo, report), visible_to_customer |

Status changes only go through one service function (`lab.services.change_status`) that checks the
allowed transition, writes the log row and the audit row in the same transaction.
Allowed: pending→in_testing→completed→report_uploaded; any→cancelled (Owner only);
completed→in_testing (re-test, needs a note).

### 2.8 Files

| Table | Key columns |
|---|---|
| `files_storedfile` | **customer_id** (nullable for company files such as the logo), storage_key (random path, not guessable, no customer name), original_name, mime, size, sha256, uploaded_by_type, uploaded_by_id, scanned (bool) |

### 2.9 Billing (Module B — Phase 2) — *superseded by §12*

| Table | Key columns |
|---|---|
| `billing_salesdocument` | **doc_type** (quotation, proforma, invoice, credit_note), number, series_id, date, due_date, **customer_id**, billing/shipping snapshot, customer_gstin, **place_of_supply** (state code), is_interstate, subtotal, discount, taxable, cgst, sgst, igst, round_off, total, amount_paid, **balance_due**, status (draft, issued, partly_paid, paid, cancelled, converted), converted_from_id, original_invoice_id (for credit notes), sample_request_id, theme, notes, terms |
| `billing_salesline` | document_id, item_id, test_job_id (nullable), description, sac_hsn, qty, unit, rate, discount_pct, taxable, gst_rate, cgst, sgst, igst, line_total |
| `billing_payment` | **customer_id** (party), direction (in/out), date, mode (cash, upi, bank, cheque), reference, cheque_no, cheque_date, cheque_status, amount, unallocated, notes |
| `billing_paymentallocation` | payment_id, document_id (invoice or purchase bill), amount |
| `billing_reminder` | document_id, scheduled_for, sent_message_id, status |

GST engine (`billing.gst`): company state = `CompanyProfile.state_code`; place of supply = customer
state (GSTIN prefix, else billing state). Same state → CGST = SGST = rate/2; otherwise IGST = rate.
Computed per line, rounded to 2 dp; invoice rounded to the rupee with `round_off`. Unit-tested
against worked examples.

### 2.10 Purchases, expenses, stock (Phase 2)

| Table | Key columns |
|---|---|
| `purchases_purchasebill` | supplier_id (party), bill_no, bill_date, supplier_gstin, place_of_supply, taxable, cgst, sgst, igst, total, balance_due, itc_eligible |
| `purchases_purchaseline` | bill_id, item_id, qty, rate, gst_rate, taxes, total |
| `purchases_expensecategory` | name |
| `purchases_expense` | category_id, date, party_id (optional), amount, gst_rate, gst_amount, mode, reference, notes, receipt_file_id |
| `purchases_stockmovement` *(append-only)* | item_id, date, qty (+in / −out), reason (purchase, consumption, adjustment, opening), ref_type, ref_id, test_job_id (optional), note |

### 2.11 Ledgers and reports

No duplicate balance columns that can drift. **Party ledger** and **day book** are PostgreSQL views
over opening balance, invoices, credit notes, purchase bills, payments and expenses. Party balance =
sum of the ledger view, cached on `parties_party.current_balance` and refreshed in the same
transaction as any posting.

### 2.12 Notifications

| Table | Key columns |
|---|---|
| `notify_messagetemplate` | key (form_link, payment_reminder, report_ready, invoice_share, otp), channel, provider_template_name, language, body (email HTML / SMS DLT text), variables |
| `notify_messagelog` | **customer_id** (nullable), channel (whatsapp, sms, email), provider, template_key, to_masked, to_hash, context_type, context_id, status (queued, sent, delivered, read, failed), provider_message_id, error, attempts, fallback_of_id, queued_at, sent_at, updated_at |

### 2.13 Portal

| Table | Key columns |
|---|---|
| `portal_otpchallenge` | contact_id, channel, code_hash, expires_at (5 min), attempts (max 5), consumed_at, ip |
| `portal_customersession` | uses Django sessions with a separate cookie name; session stores `customer_id` + `contact_id` only |

---

## 3. Row Level Security design

- Customer-owned tables: `intake_samplerequest`, `intake_sample`, `lab_testjob`,
  `lab_testjobstatuslog`, `lab_testjobattachment`, `files_storedfile`, `billing_salesdocument`,
  `billing_salesline` (via document), `billing_payment`, `notify_messagelog`.
- Migration enables `ALTER TABLE … ENABLE ROW LEVEL SECURITY; FORCE ROW LEVEL SECURITY;` and adds,
  for role `app_portal`:
  `USING (customer_id = current_setting('app.customer_id', true)::uuid)`.
  `app_portal` gets `SELECT` only, plus `INSERT` on the intake tables for form submission.
- Portal middleware wraps each request in a transaction and runs
  `SELECT set_config('app.customer_id', <id from session>, true)` (transaction-local). If there is no
  customer in the session the setting is empty → every RLS query returns zero rows.
- Public form-link submission: the token resolves the customer server-side, then the same
  transaction-local setting is applied before inserts, so RLS also guards the write.
- `app_admin` (staff) is a separate role without RLS policies restricting it; staff access is
  controlled by role permissions in Django.
- Application layer is the first guard (every portal query filters `customer_id=request.customer_id`
  from the session); RLS is the second. Tests prove each layer independently.

---

## 4. Security design (requirements → mechanism)

| Requirement | Mechanism |
|---|---|
| Identity only from session | Portal views read `request.customer_id` set by middleware from the session; no view accepts a customer ID parameter. A lint test fails the build if a portal view reads `customer` from GET/POST/URL |
| Passwords | `Argon2PasswordHasher` first in `PASSWORD_HASHERS`; Django password validators, min length 12 |
| Admin OTP | TOTP (authenticator app) via django-otp; required for every staff login; backup codes |
| Rate limiting | django-axes (5 failed logins → 15 min lock per user+IP); Redis counters on OTP send (3 per 10 min per mobile, 10 per hour per IP) and OTP verify (5 tries per challenge); Caddy per-IP request limit on `/f/` and `/login` |
| Cookies | `HttpOnly`, `Secure`, `SameSite=Lax`; host-only (no shared domain cookie); different cookie names for admin and portal; admin session 8 h, idle timeout 30 min |
| Form links | 32-byte `secrets.token_urlsafe` token, only its SHA-256 stored; expiry (default 72 h); single use (submitted → dead); can be revoked; `Referrer-Policy: no-referrer` on form pages |
| Validation | Django forms / pydantic schemas on every endpoint; dynamic form data validated against the stored field definitions (type, required, min/max, options, file type/size) |
| Files | Private bucket, no public ACL; random storage keys; download view checks ownership then redirects to a **presigned URL valid 5 min**; content-type and size checked on upload; `Content-Disposition: attachment` |
| Audit | `core_auditlog` for logins, OTP failures, all create/update/delete on business models (signals + service layer), status changes, exports, file downloads |
| Backups | Nightly `pg_dump` → gzip → encrypt (age) → off-server bucket; retention 30 daily + 12 monthly; monthly restore test script |
| Headers | CSP (no inline script), HSTS preload, X-Frame-Options DENY, nosniff |
| Secrets | `.env` only; `.env.example` documents every key; nothing in code or git |

---

## 5. Routes / API list

`P` = permission required. Roles: **O** Owner, **A** Accounts, **L** Lab Staff, **C** customer
(portal session), **T** valid form-link token.

### 5.1 Admin host (`admin.<domain>`)

| Method | Path | Purpose | P |
|---|---|---|---|
| GET/POST | `/login`, `/login/otp`, `/logout` | Staff login + TOTP | public |
| GET | `/` | Dashboard (live counters via HTMX polling every 15 s) | O A L |
| GET/POST | `/users/`, `/users/new`, `/users/<id>/edit` | Staff users and roles | O |
| GET/POST | `/settings/company` | Company profile, logo, themes, series | O |
| GET/POST | `/parties/…` | **existing** list/add/edit/detail/deactivate + contacts | O A (L read) |
| GET/POST | `/items/…` | **existing** items & services | O A |
| GET/POST | `/test-types/`, `/test-types/new`, `/test-types/<id>/edit`, `/test-types/<id>/fields` (HTMX add/reorder/remove), `/test-types/<id>/publish`, `/test-types/<id>/preview` | Form builder | O |
| GET/POST | `/form-links/`, `/form-links/new` (Send), `/form-links/<id>/resend`, `/form-links/<id>/revoke` | Form links | O A L |
| GET | `/requests/`, `/requests/<id>` | Submitted sample requests | O A L |
| POST | `/requests/new` | Staff-entered request (walk-in) | O L |
| POST | `/samples/<id>/receive` | Mark sample physically received (starts turnaround clock) | O L |
| GET | `/samples/<id>/label` | Printable QR label (PDF/HTML at label size) | O L |
| GET | `/lab/` | Lab staff panel (mobile-first): scan / search | O L |
| GET | `/lab/scan/<qr_payload>` | Resolve QR → sample page | O L |
| GET/POST | `/lab/jobs/<id>`, `/lab/jobs/<id>/status`, `/lab/jobs/<id>/results`, `/lab/jobs/<id>/files` | Start, enter results, upload, complete, upload report | O L |
| GET | `/lab/board` | Tracker board with filters (date, customer, test type, status, overdue) | O A L |
| GET | `/files/<id>/download` | Ownership/role check → 5-min signed URL | O A L |
| GET | `*/export.xlsx` on every list | Excel export of the current filter | per list |
| GET | `/audit/` | Audit log viewer | O |
| GET | `/messages/` | Message log with status | O A |
| **Phase 2** | | | |
| GET/POST | `/sales/<doc_type>/…` list/new/edit/detail/issue/cancel | Quotation, proforma, invoice, credit note | O A |
| POST | `/sales/<id>/convert` | Quotation/proforma → invoice | O A |
| GET | `/sales/new?from_request=<id>` | Invoice pre-filled with the request's tests | O A |
| GET | `/sales/<id>/pdf?theme=` | Branded PDF | O A |
| POST | `/sales/<id>/share` | WhatsApp/email with PDF link | O A |
| GET/POST | `/payments/…`, `/payments/<id>/allocate` | Receipts/payments, partial allocation | O A |
| GET | `/dues/`, POST `/dues/remind` | Due list, send reminders | O A |
| GET/POST | `/purchases/…`, `/expenses/…`, `/stock/…` | Purchases, expenses, consumable stock | O A (L stock consume) |
| GET | `/reports/<name>?from&to&format=xlsx|pdf` | sales, purchase, party-statement, gstr1, gstr3b, pnl, daybook | O A |

### 5.2 Portal host (`portal.<domain>`)

| Method | Path | Purpose | P |
|---|---|---|---|
| GET/POST | `/f/<token>` | Public sample form (mobile-first), add form, submit | T |
| GET | `/f/<token>/done` | Confirmation with request number | T (just used) |
| GET/POST | `/login`, `/login/verify` | Mobile OTP (WhatsApp/SMS), email OTP fallback | public, rate-limited |
| GET | `/` | My samples and status | C |
| GET | `/samples/<code>` | One sample, jobs, status history (customer-safe fields) | C |
| GET | `/invoices/`, `/invoices/<id>` | My invoices (Phase 3) | C |
| GET | `/files/<id>/download` | Own report/invoice PDF via signed URL | C |
| POST | `/logout` | | C |

### 5.3 Machine endpoints

| Method | Path | Purpose |
|---|---|---|
| POST | `/hooks/whatsapp/<provider>` | Delivery status webhooks (signature verified) |
| POST | `/hooks/email/<provider>` | Bounce/delivery webhooks (signature verified) |
| GET | `/healthz` | Liveness for Docker |

---

## 6. Screen list

**Admin (desktop-first unless noted)**
1. Login, OTP setup, OTP verify
2. Dashboard: materials in lab, jobs pending / in testing / completed / report uploaded, overdue list, today's submissions, (Phase 2) receivables & sales
3. Form links: list with status; "Send form link" dialog (customer search-or-create, mobile, email, choose tests, expiry)
4. Sample requests: list (Excel export), detail with each sample, receive button, print labels, (Phase 2) "Create invoice"
5. QR label print page
6. **Lab panel (phone/tablet-first):** camera QR scan, Sample ID search, sample card with jobs, job screen (start, result fields, file upload, complete, upload report)
7. Tracker board: table + Kanban by status, filters, overdue highlight
8. Test types (form builder): list, editor with live preview, publish, versions
9. Parties (existing) + contacts tab + (Phase 2) ledger tab
10. Items (existing)
11. Users & roles, Company settings, Message log, Audit log
12. Phase 2: quotations, proforma, invoices, credit notes (editor + PDF preview with theme), payments, due list, purchases, expenses, stock, reports (7 reports)

**Customer (mobile-first)**
13. Form link page: test forms stacked as cards, "Add another test", file upload, review, submit
14. Submitted confirmation (request number, what to courier, print summary)
15. Portal login (mobile → OTP), portal home (my samples), sample detail with status timeline, report downloads, invoices (Phase 3)

---

## 7. Integrations (provider interface)

```python
class WhatsAppProvider(Protocol):
    def send_template(self, to: str, template: str, lang: str, params: list[str],
                      document_url: str | None = None) -> SendResult: ...
    def parse_webhook(self, request) -> list[StatusUpdate]: ...

class SmsProvider(Protocol):
    def send(self, to: str, dlt_template_id: str, text: str) -> SendResult: ...

class EmailProvider(Protocol):
    def send(self, to: str, subject: str, html: str, text: str,
             attachments: list[Attachment] = ()) -> SendResult: ...
```

- Implementations: `MetaCloudWhatsApp`, `InteraktWhatsApp`, `Msg91Sms`, `SesEmail`, `BrevoEmail`,
  and `ConsoleProvider` (dev/tests; writes to log). Chosen by env vars `WHATSAPP_PROVIDER`,
  `SMS_PROVIDER`, `EMAIL_PROVIDER`.
- `notify.send(template_key, to_contact, context, channels=["whatsapp","email"], fallback={"whatsapp":"sms"})`
  creates `MessageLog` rows and enqueues Celery tasks; retries with backoff (3 attempts); on final
  WhatsApp failure, enqueues SMS.
- Events: form link sent, OTP, report uploaded (auto), invoice shared, payment reminder (manual +
  scheduled), sample received (optional).

---

## 8. Testing strategy

- Unit: GST engine, number series under concurrency, status transitions, form-schema validation,
  token expiry/single-use, provider fallback.
- **Isolation suite (required, runs on PostgreSQL, not SQLite)**, customer A vs customer B:
  1. Portal list/detail views never show B's samples, jobs, reports, invoices.
  2. Changing IDs/codes in URLs (`/samples/<B code>`, `/files/<B file id>/download`,
     `/invoices/<B id>`) → 404, and an audit row is written.
  3. Supplying `customer_id` in query string or body is ignored.
  4. File download: A cannot obtain a signed URL for B's file; a signed URL expires after 5 min;
     direct bucket URL without signature → 403.
  5. **RLS layer alone:** with application filters bypassed, raw queries as `app_portal` with A's
     `app.customer_id` return zero B rows; with no setting, zero rows.
  6. Form link token for A cannot read or write anything of B; reused/expired token → 410.
- Permission suite: every admin URL is hit by every role; expected allow/deny matrix asserted.
- CI command: `python manage.py test` against a Postgres service (Docker), plus `makemigrations --check`.

---

## 9. Phases and tasks

Each phase ends with: app running in Docker, full test suite green, a written summary of what was
built, what is pending, and manual test steps.

### Phase 1 — Intake (A) + Lab tracker (C) + auth, roles, form builder, dashboard

1. Postgres in Docker Compose for dev; switch dev off SQLite; split settings into admin/portal/test
2. Tailwind setup; new base layout (admin, portal) reusing the prototype's look
3. Core: `NumberSeries`, `CompanyProfile`, `CustomerOwnedModel`, audit log, Excel export helper; fix the `ItemDeleteView` 404 bug
4. Accounts: Argon2, roles via data migration, TOTP login, django-axes, user management, session hardening
5. Parties: contacts, state code
6. Form builder: test types, fields, versions, preview, publish; seed command for the 20 test types (from the owner's list)
7. Files: private storage (MinIO in dev), upload validation, signed-URL download
8. Notify: provider interface, console + Meta WhatsApp + MSG91 + email provider, MessageLog, Celery worker
9. Intake: send form link, public form page (multi-form, file fields), submit → request + samples + jobs, QR labels, receive sample
10. Lab: staff panel with camera QR scan, job status service + log, results entry, file/report upload, report-ready notification
11. Dashboard + tracker board with filters, overdue logic, live polling; Excel export on all lists
12. RLS migration + portal DB role (portal UI itself is Phase 3, but isolation tests start here)
13. Tests: unit, permission matrix, isolation suite; README update

**Demo:** owner sends a link → customer fills 2 forms on a phone → request appears on dashboard →
label printed → staff scans QR on a tablet → starts, completes, uploads report → status log shown.

### Phase 2 — Billing and accounts (B), linked to A and C — *superseded by §12*

1. Company profile: GSTIN, state, logo, bank, 3 invoice themes, numbering series per FY
2. Sales documents: quotation/estimate, proforma, invoice, credit note; conversion; GST engine
3. "Create invoice from request": lines from the request's test jobs (item rate, GST, SAC)
4. Payments (cash/UPI/bank/cheque), partial allocation, unallocated advances, due list
5. Reminders: manual + scheduled WhatsApp/email; invoice share with PDF link
6. Purchases, expenses by category, consumable stock (in via purchase, out via consumption/adjust), low-stock alerts
7. Ledger + day book views; party statement
8. Reports: sales, purchase, party statement, GSTR-1 (B2B, B2CS, B2CL, CDNR, HSN/SAC summary, docs), GSTR-3B summary, P&L, day book — Excel and PDF
9. Branded invoice PDFs (WeasyPrint), 3 themes
10. Tests: GST worked examples, rounding, conversion, allocation, report totals tie-out, permissions

### Phase 3 — Customer portal (D), integrations polish, deployment (E)

1. Portal: mobile OTP login (WhatsApp → SMS fallback), email OTP fallback, home, sample detail with timeline, report and invoice downloads
2. Auto WhatsApp + email on report upload; delivery webhooks; message log statuses
3. Provider swap tested (second WhatsApp provider adapter)
4. Docker Compose production stack: Caddy, web-admin, web-portal, worker, beat, Postgres, Redis, MinIO (or external S3), backup job
5. DNS + SSL for `www`, `admin`, `portal`; company website deployment
6. Security pass: headers, CSP, dependency audit, isolation suite re-run on production config
7. Backup + restore drill; monitoring (uptime check, error emails)
8. README: setup, every env variable, deploy and update steps, backup/restore

---

## 10. Defaults I will use unless you say otherwise

| Topic | Default |
|---|---|
| Sample ID | `SVY-YYMM-NNNN`, resets monthly; job ID adds `-T1`, `-T2` |
| Form link expiry | 72 hours; single use; staff can resend (new token) or revoke |
| Turnaround | Calendar days from **sample received**, per test type; overdue = past due date and not completed |
| Who fills what | Customer fills `intake` fields; lab fills `result` fields; final signed report is a **PDF uploaded by the lab** (system does not generate the test report in these phases) |
| Customer record | Sending a link to a new mobile creates the Party (customer) automatically, marked "unverified" until staff review |
| Admin OTP | Authenticator app (TOTP) |
| Rates | Standard rate from the test's item; editable per invoice line; no per-customer price lists yet |
| Financial year | April–March; invoice series `SVY/26-27/0001` |
| Labels | 50 × 25 mm thermal label, plus A4 sheet option |
| Language | English UI |

---

## 11. Owner decisions (8 Dec 2026)

| # | Question | Decision |
|---|---|---|
| 1 | Stack | **Keep Django** (plan approved) |
| 2 | Sample vs form | **Group by material**: each form names its material; forms for the same material share one Sample ID / QR label; each test is a test job |
| 3 | Test types | ~~Seed 3 examples~~ → **replaced 8 Dec 2026** by SparkVy's 16 analyses and synthesis services from their website (old examples marked inactive, not deleted) |
| 9 | Scope | **Billing software + lab system for SparkVy only** (single business, no SaaS), **Django**, product name **SparkVy Billing** |
| 10 | Prices | **Placeholders** (₹0); Industry price + optional Academy price per item, edited by staff |
| 11 | Training / internships | **Later phase** |
| 12 | First billing release | GST invoice from a sample, payments and outstanding, quotation/proforma, GST reports |
| 4 | Report | **Lab uploads a signed PDF**; result values are entered for tracking only |
| — | Admin OTP | **Authenticator app (TOTP)** |

Still open (needed by Phase 3, not Phase 1): 5 providers, 6 domain/hosting, 7 courier slip
(default yes), 8 payment gate (default none).

### Original questions

1. **Stack:** do you approve keeping Django (ANALYSIS.md §3) instead of rewriting in Next.js?
2. **Sample vs form:** when a customer fills 3 test forms, is that **3 separate material samples**,
   or can **one sample get several tests**? (Default plan: each form says which material it is for,
   and forms for the same material are grouped under one Sample ID.)
3. **Test types:** can you share the list of ~20 tests with their parameters (the current website
   form / Excel sheet)? I will seed them so the form builder starts full.
4. **Reports:** is the final test report always prepared outside (Word/Excel) and uploaded as PDF,
   or should the system generate the report PDF from the entered result values?
5. **Providers and accounts:** which WhatsApp provider (Meta Cloud API directly, Interakt, Wati), SMS
   (MSG91?) and email (SES, Brevo?) do you have or prefer? Note: WhatsApp templates need Meta approval
   and Indian SMS needs DLT-registered templates; both take days, so start these early.
6. **Domain and hosting:** what is the domain, where is the current company website hosted, and do
   you want it moved onto the VPS or left where it is? Which VPS provider (or should I recommend one)?
7. **Courier/receipt step:** should the customer still print a summary to send with the sample?
   (Default: yes, a printable summary with the request number and QR.)
8. **Payment before testing:** do any customers have to pay (or get a quotation approved) before the
   lab starts? (Default: no gate; billing is independent.)


---

## 12. SparkVy Billing — Phase 2 plan (APPROVED with defaults B1–B6)

Source: the owner's "GST billing software" brief (Vyapar / myBillBook level), cut down to what a
**single research lab** needs, per decisions 9–12 in §11. Everything is built inside the existing
Django app, reusing auth + TOTP, roles, audit log, NumberSeries, private files, notify and RLS.

### 12.1 What from the brief is in, later, or out

| Brief module | First release (Phase 2a) | Later (Phase 2b+) | Out (single business) |
|---|---|---|---|
| 1 Business & settings | Company GSTIN (format + checksum), PAN, state, address, bank, **UPI ID**, logo, signature, terms; FY April–March, **FY lock**; series per document type and FY | Custom fields on invoice | Multiple firms per account |
| 2 Users, roles, audit | Existing Owner / Accounts / Lab Staff + billing permissions; existing audit log covers every billing change | Custom roles UI; device sessions + remote logout | Salesman "own only" |
| 3 Parties | Existing parties + **Academy/Industry category**, state code, credit days; ledger, statement PDF, outstanding, **ageing 0–30/31–60/61–90/90+** | Excel import with duplicate check, party groups | — |
| 4 Items | Existing items: SAC/HSN, GST rate, **Industry + Academy price**, tax-inclusive flag | Cess, secondary units, wholesale price | Barcode, godowns, batches, serials, valuation (lab sells services) |
| 5 Sales | **Quotation, Proforma, Tax Invoice, Credit Note, Payment-In**; Quotation → Proforma → Invoice with links; line + bill discount; CGST/SGST vs IGST; reverse-charge flag; round-off; amount in words; due date; **cancel keeps the number and reverses the ledger** | Delivery challan, sale order, additional charges, SEZ/export | POS screen, thermal print |
| 6 Purchases | — | Purchase bill / return, Payment-Out, ITC | Purchase orders |
| 7 Payments, cash, bank | Cash / UPI / bank / cheque; split across invoices; **advances**; **TDS deducted** (194J, common with industry clients); cash and bank accounts; **verify the payment slip customers upload on the sample form** | Cheque register statuses, bank transfers, Razorpay/Cashfree payment link + webhook | Loans |
| 8 Expenses | — | Expense categories with GST/ITC, other income | Recurring expenses |
| 9 Reports | Sales register, **GSTR-1 (B2B, B2CL, B2CS, CDNR, CDNUR, HSN/SAC, docs) + JSON**, **GSTR-3B 3.1 summary**, HSN/SAC summary, receivables + ageing, party statement, day book, trial balance; Excel + PDF | P&L and balance sheet (need expenses), GSTR-9 summary, GSTR-2 | Stock reports |
| 10 Design & sharing | **3 PDF themes** (A4 classic, A4 modern, A5); Original/Duplicate copies; bank + UPI QR block; share by **email and WhatsApp** with a short-lived signed link | Automatic overdue reminders, more themes | Thermal 58/80 mm |
| 11 Dashboard | Today / month billed, received, outstanding, top debtors, cash/bank balances, unverified payments, quick actions | — | Low stock |
| 12 Data | Existing daily DB backup (Phase 3 deploy); Excel export on every list | Tally XML export; opening balances import | E-invoice/e-way bill unless turnover requires it |
| 13 SaaS | — | — | **Out** (decision 9) |
| UX | English UI, Indian number format (1,23,456.00), ₹, DD/MM/YYYY, keyboard shortcuts on the invoice screen (Alt+N new line, Ctrl+S save) | **Tamil UI** (i18n strings prepared now) | — |

### 12.2 Architecture (additions only)

```
 Admin site (staff)                                  Portal (customers, Phase 3)
 ├─ billing/  documents, payments, PDF, share  ──┐    └─ invoice list + download (RLS: customer_id)
 ├─ ledger/   chart of accounts, vouchers         │
 ├─ gst/      tax engine (pure functions)  ◄──────┤
 └─ reports/  registers, GSTR-1 / 3B, ageing      │
                                                  ▼
 PostgreSQL: billing_* (customer_id + RLS), ledger_* (staff only), existing intake/lab/parties
 Celery: PDF render, share messages      Storage: PDFs, logos, signatures (private, signed URLs)
```

- `gst` is a pure-Python module (no DB): input lines + supplier/recipient state → taxes. It is
  where the 30+ worked examples run, at > 90 % coverage.
- `ledger.post(voucher_lines)` is the **only** way to write ledger rows. It refuses an unbalanced
  voucher; a PostgreSQL deferred constraint trigger checks the same at COMMIT, so no code path can
  leave debits ≠ credits.
- Billing documents are customer-owned (`customer_id`) and join the Phase 1 RLS policies so the
  portal can show a customer their own invoices only. Ledger tables are never granted to the portal role.
- PDF: **Playwright (headless Chromium)** renders the same HTML template used for on-screen
  preview. It works on Windows dev and in the Linux Docker image without GTK (WeasyPrint needs GTK on
  Windows).

### 12.3 Database schema (new tables; money = NUMERIC(14,2), quantities NUMERIC(14,3), never float)

| Table | Columns (all have the BusinessModel id / created / updated / by fields) | Indexes / constraints |
|---|---|---|
| `core_companyprofile` *(extend)* | + gst_type (regular/composition/unregistered), state_code, pan, bank_name, bank_account_no, ifsc, upi_id, logo_file_id, signature_file_id, default_terms, invoice_theme, decimal_places | — |
| `parties_party` *(extend)* | + state_code (from GSTIN prefix, else billing state), credit_days | idx state_code |
| `items_item` *(extend)* | + price_includes_tax (bool) | — |
| `ledger_financialyear` | code (`26-27`), start, end, **locked_until** (date), locked_by | unique code |
| `ledger_account` | code, name, group (asset, liability, income, expense, equity), kind (cash, bank, debtors, gst_output_cgst/sgst/igst, tds_receivable, income, round_off, discount, advance), bank details, is_system, opening_balance | unique code |
| `ledger_voucher` | fy_id, voucher_type (invoice, credit_note, receipt, cancel, journal), number, date, source_type + source_id, narration, posted_at, reversed_by_id | idx (source_type, source_id); idx date |
| `ledger_entry` *(append-only)* | voucher_id, account_id, party_id (nullable, for debtor sub-ledger), debit, credit, CHECK (debit ≥ 0 AND credit ≥ 0 AND (debit = 0) <> (credit = 0)) | idx (account_id, voucher date); idx party_id; **deferred trigger: Σdebit = Σcredit per voucher** |
| `billing_document` | **customer_id**, doc_type (quotation, proforma, invoice, credit_note), status (draft, issued, partly_paid, paid, cancelled, converted, expired), number (null while draft), series_key, fy_id, date, due_date, valid_until, party snapshot (name, GSTIN, address, state), **place_of_supply**, is_interstate, reverse_charge, price_includes_tax, subtotal, line_discount, bill_discount, taxable, cgst, sgst, igst, round_off, total, amount_paid, balance_due, amount_in_words, sample_request_id, converted_from_id, original_invoice_id (credit notes), cancel_reason, cancelled_at/by, theme, terms, notes, voucher_id | unique (doc_type, number); idx (customer_id, date); idx status |
| `billing_line` | document_id, position, item_id, test_job_id (nullable), description, sac_hsn, qty, unit, rate, discount_pct / discount_amount, taxable, gst_rate, cgst, sgst, igst, total | **unique test_job_id among lines of non-cancelled invoices** (no double billing); idx document_id |
| `billing_payment` | **customer_id**, number (`RC/26-27/0001`), date, mode (cash, upi, bank, cheque), account_id (cash/bank ledger account), reference, cheque_no/date, amount_received, **tds_amount**, unallocated, sample_request_id (when verifying a declared payment), slip_file_id, status (posted, cancelled), voucher_id | idx (customer_id, date) |
| `billing_allocation` | payment_id, document_id, amount | CHECK amount > 0; Σ per payment ≤ amount + tds |
| `billing_share` | document_id, channel (email, whatsapp), message_log_id, link_expires_at | — |

Numbering via the existing `NumberSeries` (gap-free, `select_for_update`), keyed per document type
and FY: `SVY/26-27/0001` (invoice), `QT/…`, `PI/…`, `CN/…`, `RC/…`. Drafts have **no number**; the
number is taken at **issue**, so cancelled drafts never leave gaps, and a cancelled invoice keeps its number.

### 12.4 Chart of accounts and postings (seeded, system accounts locked)

| Event | Debit | Credit |
|---|---|---|
| Tax invoice issued | Sundry debtors (party) — total | Testing & analysis income (taxable, per item's income account); Output CGST + SGST **or** Output IGST; Round-off (± as needed) |
| Credit note | Income; Output GST; Round-off | Sundry debtors (party) |
| Receipt (cash/UPI/bank) | Cash / Bank — amount received; **TDS receivable** — TDS | Sundry debtors (party) — allocated; Customer advances — unallocated |
| Advance later allocated to an invoice | Customer advances | Sundry debtors (party) |
| Cancel invoice / receipt | Exact reverse of the original voucher, dated on the cancel date (blocked if the original FY period is locked) |
| Quotation / proforma | **No posting** (not accounting documents) |

Party balance = Σ debtor entries for the party + advances; no stored balance column that can drift.

### 12.5 GST rules (enforced in `gst`, unit-tested)

1. Line taxable = qty × rate − line discount; bill discount is apportioned to lines pro-rata **before** tax.
2. Tax-inclusive rate: taxable = price ÷ (1 + rate/100).
3. Supplier state = company state (Tamil Nadu, 33). **Place of supply for these services** (IGST Act s.12(2)):
   registered recipient → GSTIN state; unregistered → billing-address state if known, else supplier state.
   Same state → CGST = SGST = rate/2; otherwise IGST.
4. GST per line, rounded to 2 dp (half-up); invoice total rounded to the nearest rupee with a
   separate round-off ledger line.
5. Credit note references an issued invoice; it cannot exceed what is left to credit, and it reverses tax with the
   invoice's place of supply and rates.
6. Composition / unregistered company setting → **Bill of Supply** with no tax lines (in case GST status changes).
7. GSTR-1 buckets: B2B (recipient GSTIN), B2CL (inter-state, unregistered, invoice value > ₹1,00,000),
   B2CS (rest of unregistered), CDNR / CDNUR, HSN/SAC summary, document summary. **Automated test:
   GSTR-1 totals = sales register totals for the same period.**

Tests: ≥ 30 worked examples (intra/inter-state, inclusive, line + bill discount, multiple rates,
round-off up/down, credit note partial/full, TDS receipt, advance allocation), "every posted voucher
balances", FY lock, cancel reversal, no double billing of a test job, permission matrix, portal
isolation (customer A cannot see B's invoices or payment PDFs by ID or file URL).

### 12.6 Screens and routes (admin host)

| Screen | Route | Notes |
|---|---|---|
| Billing dashboard | `/billing/` | Billed / received today and this month, outstanding, top debtors, **payments to verify** |
| Documents list (tabs: Quotations, Proformas, Invoices, Credit notes) | `/billing/<type>/` | Filters, search, Excel export |
| New / edit document | `/billing/<type>/new/`, `/billing/doc/<id>/edit/` | Party type-ahead, item type-ahead (recent first), live tax preview; Academy/Industry price picked from the party |
| From a sample request | `/billing/from-request/<request_id>/?type=proforma|invoice` | One line per test job (qty = 1 per sample), job codes in the description; button on the request page replaces "Create invoice (Phase 2)" |
| Document view / issue / convert / cancel / PDF / share | `/billing/doc/<id>/…` | Issue takes the number and posts; convert keeps a link; cancel asks for a reason |
| Payments list, new receipt | `/billing/payments/`, `/billing/payments/new/` | Allocate across invoices, TDS, advance |
| Verify declared payment | `/billing/verify/<request_id>/` | Shows the uploaded slip; creates the receipt (advance or allocated) |
| Party ledger / statement PDF | `/parties/<id>/ledger/` | Running balance, date filter |
| Outstanding + ageing | `/reports/outstanding/` | Buckets 0–30 / 31–60 / 61–90 / 90+ from due date |
| Reports | `/reports/sales-register/`, `/reports/gstr1/` (+ `?format=json`), `/reports/gstr3b/`, `/reports/hsn/`, `/reports/day-book/`, `/reports/trial-balance/` | Date + party filters, Excel and PDF |
| Settings | `/settings/company/` (GST, bank, UPI, logo, signature, terms, theme), `/settings/financial-years/` (lock) | Owner only |

### 12.7 Permission matrix

| Action | Owner | Accounts | Lab Staff |
|---|---|---|---|
| View quotations / proformas / invoices | ✓ | ✓ | — (sees "Invoiced / Paid" badge on the request only) |
| Create / edit drafts | ✓ | ✓ | — |
| Issue, convert | ✓ | ✓ | — |
| Cancel invoice / receipt | ✓ | ✓ (reason required, audited) | — |
| Record / verify payments | ✓ | ✓ | — |
| GST and accounting reports, exports | ✓ | ✓ | — |
| Company GST / bank settings, FY lock | ✓ | — | — |
| Edit chart of accounts | ✓ | — | — |

### 12.8 Phase 2a tasks (first billing release) — estimate ≈ 15 working days

| # | Task | Days |
|---|---|---|
| 1 | Company billing settings (GSTIN checksum, state, bank, UPI, logo, signature, terms), party state code + credit days, FY model + lock | 1 |
| 2 | Ledger: chart of accounts seed, voucher/entry, `post()` service, deferred balance trigger, reversal | 1.5 |
| 3 | GST engine + 30+ worked-example tests | 1.5 |
| 4 | Documents: quotation, proforma, invoice, credit note; draft → issue (numbering) → convert → cancel; edit rules after issue + FY lock | 2.5 |
| 5 | Proforma/invoice from a sample request with Academy/Industry pricing; no double billing; billing badge on request and lab pages | 1 |
| 6 | Payments: receipts, split allocation, advances, TDS, cash/bank accounts, verify declared payment + slip | 2 |
| 7 | PDF (Playwright) with 3 themes, copies, UPI QR, amount in words; share by email / WhatsApp via notify | 1.5 |
| 8 | Party ledger + statement PDF, outstanding + ageing | 1 |
| 9 | Sales register, GSTR-1 (+ JSON), GSTR-3B summary, HSN/SAC summary, day book, trial balance; Excel/PDF | 2 |
| 10 | Billing dashboard, permissions, audit coverage, portal RLS for billing tables + isolation tests, README + CHANGELOG | 1 |

**Demo at the end:** academic customer submits a sample form with a UPI slip → Accounts verifies the
payment (advance receipt) → lab completes the analysis → "Create invoice from request" uses the
Academy price → invoice issued `SVY/26-27/0001`, advance auto-allocated → PDF shared → GSTR-1 JSON and
sales register for the month match.

**Phase 2b (later, separate approval):** purchases + ITC, expenses, P&L and balance sheet, automatic
overdue reminders, payment links with webhook reconciliation, Tally XML export, Tamil UI.

### 12.9 Decisions needed before coding Phase 2a

| # | Question | Default if you agree |
|---|---|---|
| B1 | Is SparkVy **GST-registered (Regular)**, and what is the GSTIN? (Composition/unregistered means a Bill of Supply with no GST) | Regular; GSTIN entered in settings |
| B2 | GST rate and SAC for analyses **and** synthesis services | 18 %, SAC 998346 for all; please confirm with their accountant |
| B3 | Pay before testing: should the lab be **blocked** from starting a test until payment is verified? | No block; a "Payment not verified" warning on the lab panel |
| B4 | Do industry customers deduct **TDS**? | Yes, support a TDS amount on receipts |
| B5 | Invoice number format | `SVY/26-27/0001`, resets each FY |
| B6 | PDF engine | Playwright (Chromium) |

---

## 13. Phase 1 build notes (deviations from the approved plan)

| Planned | Built | Why |
|---|---|---|
| Tailwind | Existing CSS design system extended (`lab.css`, `portal.css`, `labels.css`) | No Node toolchain needed; consistent with existing screens. Tailwind can still be introduced later |
| `FORCE ROW LEVEL SECURITY` | RLS enabled, not forced; the portal runs every request as role `app_portal` (`SET LOCAL ROLE`) and policies apply to it; the admin (table owner) is not subject to RLS | Admin needs full access; the portal can never act as owner |
| Message templates table | Templates in code (`apps/notify/templates.py`, env overrides for provider template IDs) | WhatsApp/SMS templates must be pre-approved by Meta/DLT anyway |
| `PartyCodeSequence` → `NumberSeries` | Kept `PartyCodeSequence` for party codes; `NumberSeries` used for everything new | Avoids rewriting existing party data |
| MinIO in dev | Local private folder with signed, expiring app URLs; S3 presigned URLs in production | Simpler dev setup; same interface |
| Camera QR scan | `BarcodeDetector` API in the browser; fallback: phone camera opens the label URL | No extra JS library |
| 20 test types from owner | 16 SparkVy analyses from their website (decision 3 update) | Owner list not available; website used |
| `Referrer-Policy: no-referrer` on form links | `same-origin` | Browsers send `Origin: null` with no-referrer, which fails CSRF; same-origin still never leaks the token to other sites |


---

## 14. Phase 2a build notes (deviations from §12)

| Planned | Built | Why |
|---|---|---|
| Reports in Excel **and PDF** | Excel for every report; PDF only for the customer statement | Statements are what customers receive; the other reports go to the accountant as Excel |
| GSTR-1 JSON for upload | JSON in the GSTN offline-tool layout; it must be imported and validated in the offline tool | The GST portal schema changes; the offline tool is the authority. Not tested against the live portal |
| GSTR-3B summary | Tables 3.1(a), 3.1(c), 3.2 only | Table 4 (input tax credit) needs purchases (Phase 2b) |
| B2CL threshold | Inter-state invoice to an unregistered buyer over ₹1,00,000 | Current rule (was ₹2,50,000 before Aug 2024) |
| CDNUR | Only for credit notes against B2CL invoices; other unregistered credit notes reduce B2CS | How the GST portal expects small B2C credit notes |
| Advance auto-allocation | When an invoice made from a sample request is issued, receipts verified for that request are applied first | As in the §12.8 demo; other advances are applied by hand from the receipt page |
| Sales / Payments placeholder modules | Removed; replaced by Billing / Receipts | Avoid two menus for the same thing |

## 13. Vyapar-level release (Owner decisions, 11 Dec 2026)

The Owner asked for everything a paid GST billing app offers, with a better experience. Decisions:

- **Order: money flow first.**
  - 13.1 Purchases: purchase bill, purchase return (debit note), Payment-Out, input tax credit.
  - 13.2 Expenses and other income.
  - 13.3 Cash and bank: accounts, transfers, cheque register, opening balances.
  - 13.4 P&L, Balance Sheet, purchase register, GSTR-3B table 4 (ITC), GSTR-2 view.
  - 13.5 Full stock.
  - 13.6 Sales extras: delivery challan, sale order, additional charges.
  - 13.7 Integrations.
  - 13.8 Experience items.
- **Stock: full, Vyapar-style.** Supersedes "Out" in §12.1. Covers barcode, godowns, batches with expiry, serial
  numbers, POS screen, and thermal 58/80 mm print.
- **Integrations: build them with a test mode.** Razorpay/Cashfree payment links, WhatsApp Business API, and
  e-invoice / e-way bill via a GSP, each behind a provider interface. Real keys go only in `.env`.
- **Experience:**
  - Keyboard-first billing: item search as you type, quick actions, shortcuts everywhere.
  - Automatic overdue reminders and recurring invoices.
  - Excel import (parties, items) with duplicate check, Excel export on every list, Tally XML export.
- **Not now:** Tamil UI, and multiple firms / SaaS (decision 9 stands).

### 13.1 Purchases: design

- **Tables.** Supplier-side rows are staff-only (`BusinessModel`, not customer-owned; the portal never sees them).
  - `purchases.Bill`, type `bill` or `return`. Holds:
    - our own number: `PB/26-27/0001` for bills, `DN/26-27/0001` for returns
    - the supplier's invoice number and date (unique per supplier unless cancelled)
    - a supplier snapshot, the tax position, `itc_eligible`, `reverse_charge`
    - totals from `gst.engine`, paid / returned / balance, and the voucher
  - `purchases.BillLine`.
  - `purchases.SupplierPayment` (Payment-Out, `PY/26-27/0001`): mode, from account, amount, TDS deducted.
    Allocations go to bills; any unallocated part becomes a supplier advance.
  - `purchases.SupplierAllocation`.
- **New system accounts.**
  - Sundry creditors 2000
  - Input CGST / SGST / IGST 1300–1302
  - Supplier advances 1310
  - RCM tax payable 2210
  - TDS payable 2300
  - Purchases 5000
- **Postings.** Each goes only through `ledger.post`.
  - **Bill:** Dr Purchases (taxable), Dr Input taxes (or added to Purchases when ITC is not eligible),
    ± round off, Cr Creditors (total).
  - **Reverse charge:** the supplier charges no tax. Dr Input taxes, Cr RCM tax payable.
  - **Return:** the mirror image, Dr Creditors.
  - **Payment-Out:** Dr Creditors (allocated) + Dr Supplier advances (rest), Cr Bank/Cash (paid), Cr TDS payable.
  - **Cancel** keeps the number and posts a reversal. Nothing is deleted.

### 13.2–13.4 Built (12 Dec 2026)

- **13.2 Expenses and other income.** Each category is its own ledger account.
- **13.3 Cash and bank.** Covers transfers (TR/…), opening balances (account 3000 "Opening balances (capital)") and
  the cheque register (bounce = cancel the source entry).
- **13.4 Reports.** Profit & loss and Balance sheet come only from ledger entries, with profit to date added to
  capital. Also built: the purchase register and GSTR-3B 3.1(d) plus table 4 ITC.

### 13.5 Full stock: design

- **`stock.Godown`.** "Main" is seeded and is the default.
- **`stock.Batch`.** Item, batch number, expiry and MRP.
- **`stock.SerialNumber`.** Item and serial; status in stock / sold / returned.
- **`stock.Movement`.** Append-only; never edited or deleted.
  - Fields: item, godown, batch, signed qty, rate, kind, source type + id, date.
  - Kinds: opening, purchase, purchase_return, sale, sale_return, adjustment, transfer_in / transfer_out.
  - A cancel writes reversing movements.
- **What gets tracked.** Only items with `item_type=product` and `track_inventory=True`. Test and service lines are
  never touched.
- **Hooks**, each inside the same transaction as the document:
  - `purchases.post` / `cancel`
  - `billing.issue` (invoice: out; credit note: in) / `cancel`
- **Negative stock warns and never blocks**, so existing billing keeps working.
- **No stock in the ledger.** Purchases already expense to 5000. Stock value is a report only, at weighted average
  purchase rate.
- **Opening stock.** Posted when the Owner clicks "Post opening stock" from `Item.opening_stock`, the same pattern
  as party openings.
- **Screens:**
  - stock summary (qty by godown, value, low stock)
  - item stock card (movements with running qty)
  - adjustment
  - godown transfer
  - batches with expiry, expiring in 30 days
  - serials
  - barcode labels (Code128 SVG, pure Python)
  - POS quick-sale screen (scan or search → cash invoice)
  - 58/80 mm thermal print CSS for invoices

### 13.6 Sales extras: design

- **New `Document.Type` values.** `sale_order` (SO/…) and `delivery_challan` (DC/…).
  - Neither posts to the ledger.
  - Convert to an invoice through the existing `convert`.
  - A challan moves stock out; converting it to an invoice does not move stock again.
- **Additional charges** (freight, packing, installation) are real `Line`s with their own SAC and GST rate, so the
  GST returns include them.

### 13.7 Integrations (test mode): design

- **`apps/integrations`** holds three provider interfaces, chosen by environment variables:
  - payment links: test / razorpay / cashfree
  - WhatsApp: test / meta cloud
  - e-invoice and e-way bill: test / GSP
- **The default `test` provider makes no network calls.**
  - Its IRN and e-way numbers start with `TEST-`.
  - Its payment links point to a local test page that can mark a link paid. That records a receipt through
    `billing.record_payment`.
- **Webhooks** are verified with HMAC-SHA256 using the secret from the environment.
- **Keys** live only in `.env`; placeholders go in `.env.example`.
- **WhatsApp** goes through the existing `apps.notify` message log.

### 13.8 Experience: design

- **Overdue reminders.**
  - Management command `send_reminders`, plus a "Run now" button.
  - One reminder per invoice per 7 days, through notify.
- **Recurring invoices.**
  - `billing.RecurringInvoice`: party, lines (JSON), every N months, next date, active.
  - Management command `make_recurring` creates drafts, or issues them if `auto_issue` is set.
  - Scheduling the commands with Windows Task Scheduler needs the Owner's yes.
- **Excel import** for parties and items.
  - Upload → preview with errors and duplicates (GSTIN/phone for parties, SKU for items) → confirm.
  - Existing rows are never overwritten. Each import is audited.
- **Tally XML export.** Day book vouchers in Tally's import format, standard library only.
- **Keyboard billing.** Alt+N new line, Ctrl+S save, F2 item search, and a `/` shortcut to focus search on every
  list.
