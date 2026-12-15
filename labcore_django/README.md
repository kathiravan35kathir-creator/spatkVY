# SparkVy Lab System

Sample intake, lab tracking and (next) billing for **SparkVy Advanced Research & Innovations**,
Coimbatore, a research characterisation and synthesis lab. Django 5.2 LTS + PostgreSQL 17.

- Design and decisions: [`../PLAN.md`](../PLAN.md). Code review and client analysis: [`../ANALYSIS.md`](../ANALYSIS.md)
- **Built (Phase 1):** staff login with authenticator-app OTP, roles, form builder, one-time sample
  form links, public sample form, QR labels, sample receipt, lab panel and tracker, results and report
  upload, dashboard, message log, audit log, private files, PostgreSQL row-level security for the portal.
- **Next:** SparkVy Billing (PLAN.md §12, awaiting approval), then the customer portal and deployment (Phase 3).

## Two web processes

| Process | Settings | URL (dev) | Who uses it |
|---|---|---|---|
| Admin | `config.settings.development` (default) | http://127.0.0.1:8000 | Staff: Owner, Accounts, Lab Staff |
| Portal | `config.settings.portal_development` | http://127.0.0.1:8001 | Customers: public sample form links (`/f/<token>/`), later the portal |

Each process has its own URL config, session cookie and CSRF cookie. The portal runs every request
as the database role `app_portal`, so row-level security limits it to the current customer.

## Setup (Windows, PowerShell)

Requirements: Python 3.12, PostgreSQL 17 (Windows installer: `winget install PostgreSQL.PostgreSQL.17`; it runs as the
service `postgresql-x64-17` on port 5432 and starts with the PC). Docker is optional (see below).

```powershell
cd labcore_django
# optional, instead of installed PostgreSQL: docker compose -f docker-compose.dev.yml up -d   (Postgres on 5433, Redis on 6379)
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env                              # then edit .env: SECRET_KEY, DEV_*_PASSWORD
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py seed_test_types --retire-old-examples
.\.venv\Scripts\python.exe manage.py seed_dev_users      # DEBUG only: owner, accounts, labstaff
.\.venv\Scripts\python.exe -m playwright install chromium   # PDF engine for invoices and statements
```

If `pip` fails with a TLS / certificate error, check the `CURL_CA_BUNDLE` environment variable: on this
machine it points to a missing PostgreSQL CA file. Clear it for the session with `Remove-Item Env:CURL_CA_BUNDLE`.

Run both servers (two terminals):

```powershell
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8001 --settings=config.settings.portal_development
```

Optional worker (only when `REDIS_URL` is set and `CELERY_TASK_ALWAYS_EAGER=False`):

```powershell
.\.venv\Scripts\celery.exe -A config worker -l info -P solo
.\.venv\Scripts\celery.exe -A config beat -l info
```

First login: sign in as `owner` with `DEV_OWNER_PASSWORD`, scan the QR code with an authenticator
app (Google Authenticator, Microsoft Authenticator), and keep the backup codes.

## Seed data

| Command | What it does |
|---|---|
| `seed_test_types` | 16 SparkVy analyses with customer and result fields, published: CV, LSV, OCP, DPV, CA, Tafel, EIS, GCD, coin cell, UV-Vis, photocatalytic, solar cell I–V, hydrothermal / solvothermal / sol-gel / green synthesis. Each gets a billable item `TST-<code>` (SAC 998346, GST 18 %, price ₹0 placeholder) |
| `seed_test_types --retire-old-examples` | Also marks the old civil-lab examples (CCS, SSA, STT) inactive. Nothing is deleted |
| `seed_dev_users` | Dev users `owner`, `accounts`, `labstaff` with passwords from `.env` |

Set real prices under **Items & Services**: the sale price is the **Industry** price; the **Academy**
price is optional (blank = same as Industry).

## Tests

```powershell
.\.venv\Scripts\python.exe manage.py test
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
.\.venv\Scripts\python.exe manage.py check --settings=config.settings.portal_development
```

Tests run on PostgreSQL (needed for the row-level security tests) with `config.settings.test`.
The suite includes the customer A / customer B isolation tests: through the RLS layer alone, by ID
swaps, with forged customer fields, and through signed file URLs (tampered and expired).

## Manual test (Phase 1 flow)

1. Admin → **+ Send form link** → new customer, contact, mobile → tick e.g. CV and UV-Vis → **Create and fill here**.
   (**Send link** sends it by WhatsApp/SMS/email; with the `console` providers the message is shown in **Message log**.)
2. Open the link (portal, port 8001): fill sample name, nature, safety info, the analysis fields,
   applicant category (Academy/Industry), institute, billing address, optionally the UPI transaction
   number and slip → **Submit request**. The link now shows as used.
3. Admin → **Sample requests** → open the request: applicant, declared payment and slip, samples with safety notes.
   **Print all labels**, then **Mark received** (starts the turnaround clock).
4. **Lab panel** → scan or type the Sample ID → open a job → **Start** → **Enter results** → **Complete** → upload the signed PDF report.
5. Check the job's status history, **Message log** (report-ready message) and **Audit log**.

## Manual test (billing flow)

1. **Company** settings: set GST registration *Regular*, the GSTIN (the checksum and state are checked), bank details,
   UPI ID, and optionally a logo and signature. Set real Academy / Industry prices under **Items & Services**.
2. Customer submits a sample form with a UPI transaction number and slip (Phase 1 flow, step 2).
3. **Billing → Payments to verify**, or the request page → **Verify payment**. Check the slip and amount, then **Save receipt**.
   With no invoice yet, the money is kept as an advance.
4. Request page → **Create invoice**. One line per analysis at the customer's price. Check it, then **Issue**:
   it gets `SVY/26-27/0001` and the verified advance is applied automatically.
5. Invoice page → **PDF** (and **Duplicate copy**), **Send PDF link** (see **Message log**), **Credit note**, or **Cancel** (a reason is needed).
6. **Receipts → + Receipt** for later payments: allocate across invoices, enter any TDS, and keep the rest as an advance.
7. **Reports**:
   - **GSTR-1** for the month: check that its tables add up to the **Sales register**, then download the JSON
     and validate it in the GST offline tool before filing.
   - Also look at **Outstanding**, **Customer ledger → Statement PDF** and **Trial balance** (debits = credits).
8. **Books**: Owner can lock the books up to a date; after that, nothing dated on or before it can be issued or cancelled.

Quotations and proformas: **Billing → + Quotation**. When the customer accepts, **Convert to proforma/invoice**.

## Desktop API (Phase 1)

- Spec: `docs/openapi.yaml` (regenerate with `manage.py spectacular --file ../docs/openapi.yaml`); browse it at
  `http://127.0.0.1:8000/api/docs/` while signed in.
- Quick check from PowerShell (dev):
  1. `POST /api/v1/auth/login/` with `{"username","password"}` returns a `challenge`.
  2. `POST /api/v1/auth/otp/` with `{"challenge","code"}` returns `access` and `refresh`.
  3. Call any endpoint with `Authorization: Bearer <access>`. When the access token expires, `POST /api/v1/auth/refresh/`.
- Users → **Roles** to create custom roles.
- Conventions and the endpoint list: `../docs/API.md`.

## Desktop app (Windows)

The lab-desk app lives in `../desktop` (.NET 8 WPF). With this server running on :8000:

```powershell
cd ..\desktop
dotnet test tests/SparkVy.Tests
dotnet run --project src/SparkVy.Desktop
```

Tester build, setup and screen guide: `../docs/DESKTOP.md`.

### Docker Desktop will not start (dev PC)

If Docker Desktop fails after a reboot with a socket error under `AppData\Local\Docker\run` or
`AppData\Local\docker-secrets-engine`, quit Docker, run `wsl --shutdown`, rename those two folders (for
example add `.stale`), start Docker again, then `docker compose -f docker-compose.dev.yml up -d`.

## Environment variables

All configuration comes from the environment (`.env` in dev). See [`.env.example`](.env.example) for the full list:

| Group | Variables |
|---|---|
| Core | `SECRET_KEY`, `DEBUG`, `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS`, `TIME_ZONE`, `LOG_LEVEL`, `SECURE_SSL_REDIRECT` |
| Database | `USE_SQLITE` (keep False), `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT`, `DB_CONN_MAX_AGE`, `DB_PORTAL_USER`, `DB_PORTAL_PASSWORD` |
| Hosts | `ADMIN_BASE_URL`, `PORTAL_BASE_URL` |
| Jobs | `REDIS_URL`, `CELERY_TASK_ALWAYS_EAGER` |
| Security | `OTP_REQUIRED`, `OTP_TOTP_ISSUER`, `AXES_FAILURE_LIMIT`, `AXES_COOLOFF_MINUTES`, `AXES_PROXY_COUNT`, `SESSION_IDLE_TIMEOUT_SECONDS`, `SIGNED_URL_TTL_SECONDS`, `PUBLIC_FORM_RATE_LIMIT_PER_MINUTE`, `FORM_LINK_DEFAULT_HOURS`, `MAX_UPLOAD_MB` |
| Files | `PRIVATE_MEDIA_ROOT`, or S3: `S3_BUCKET`, `S3_ENDPOINT_URL`, `S3_REGION`, `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY` |
| WhatsApp | `WHATSAPP_PROVIDER` (`console`/`meta`), `META_WA_TOKEN`, `META_WA_PHONE_NUMBER_ID`, `META_WA_API_VERSION`, `WA_TEMPLATE_LANGUAGE`, `WA_TEMPLATE_FORM_LINK`, `WA_TEMPLATE_REPORT_READY` |
| SMS | `SMS_PROVIDER` (`console`/`msg91`), `MSG91_AUTH_KEY`, `MSG91_SENDER_ID`, `MSG91_TEMPLATE_FORM_LINK`, `MSG91_TEMPLATE_REPORT_READY` |
| Email | `EMAIL_PROVIDER` (`console`/`django`), `DEFAULT_FROM_EMAIL`, `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `EMAIL_USE_TLS` |
| Dev only | `DEV_OWNER_PASSWORD`, `DEV_ACCOUNTS_PASSWORD`, `DEV_LAB_PASSWORD` |

## Deploy (Phase 3 — summary)

Production settings: `config.settings.production` (admin) and `config.settings.portal_production`
(portal), each run by gunicorn on its own subdomain behind Caddy (automatic SSL), plus a Celery worker
and beat, PostgreSQL, Redis and S3-compatible private storage. Before going live:

1. `DEBUG=False`, a new `SECRET_KEY`, real `ALLOWED_HOSTS` / `CSRF_TRUSTED_ORIGINS`, `SECURE_SSL_REDIRECT=True`.
2. `manage.py check --deploy` for both settings modules.
3. `manage.py migrate` (creates the `app_portal` role and the RLS policies), then `collectstatic`.
4. Daily database backup with 30-day retention, and a restore drill.

The full Docker Compose stack, DNS and backup scripts are Phase 3 work (PLAN.md §9).

## Code layout

```text
apps/
  core/          company profile, NumberSeries, audit log, security headers, exports, dashboard
  accounts/      staff login, TOTP setup/verify, roles (Owner, Accounts, Lab Staff), users
  parties/       customers/suppliers (+ Academy/Industry category, contacts)
  items/         billable items (Industry + Academy price, SAC, GST)
  forms_builder/ test types, fields, published versions, seed_test_types
  intake/        form links, public form, sample requests, samples, QR labels, receipt
  lab/           test jobs, status service + log, results, reports, tracker, panel
  files/         private storage, upload validation, signed downloads
  notify/        WhatsApp / SMS / email providers, message log, Celery delivery
  portal/        portal middleware (RLS session), RLS migration, isolation tests
config/settings/ common, admin, portal, development, portal_development, production, portal_production, test
```
