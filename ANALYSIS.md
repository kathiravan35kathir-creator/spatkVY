# ANALYSIS.md — Existing codebase review and reuse verdict

Reviewed: 8 Dec 2026. Repository: `Spark VY` (branch `main`).

The repository holds **two separate applications** for the same lab-business idea. Only one of them
stores real data.

## 1. `app/` — Next.js prototype ("LabCore ERP + LIMS")

| Area | State |
|---|---|
| Stack | vinext (Next.js 16 on Vite / Cloudflare Workers), React 19, Tailwind 4, Drizzle (D1) |
| Code | One 182-line client component, `app/labcore-app.tsx` |
| Data | All hardcoded arrays. `db/schema.ts` is empty. Nothing persists past a page refresh |
| Auth | None (the `chatgpt-auth.ts` helper and README are untouched starter template) |
| Features | Dashboard mock, 6 module tables with client-side add/search/CSV, Reports/Settings that only show a toast |
| Tests | One test that the starter's loading skeleton renders |

**Verdict: RETIRE as code, KEEP as visual reference.** It has no backend, no schema, no auth and no
business logic to extend. Its layout (sidebar, stat cards, sample-tracking table, low-stock panel)
is a good design reference for the new admin screens. It is left in place untouched; removing it is
a separate decision for the owner.

## 2. `labcore_django/` — Django app ("LabBiz")

| Area | State |
|---|---|
| Stack | Django 5.2.4 LTS, django-environ, psycopg 3, gunicorn, WhiteNoise |
| Database | PostgreSQL-ready; SQLite fallback for dev. **The local SQLite DB is empty** (0 users, 0 parties, 0 items) |
| Tests | 19 tests, all passing (`python manage.py test`) |

### Sound — extend

- **Settings split** (`config/settings/common|development|production.py`): env-driven, production
  sets Secure/HSTS/SSL-redirect cookies. Extend with per-subdomain settings.
- **`BusinessModel`** (`apps/core/models.py`): UUID PK, created/updated by/at, `is_active`,
  `is_deleted`. Good base for every new table.
- **Login-required middleware** (`apps/accounts/middleware.py`): deny-by-default. Keep for admin.
- **Parties** (`apps/parties`): complete customer/supplier master with GSTIN/PAN/mobile/pincode
  validation, safe sequential codes (`PartyCodeSequence` with `select_for_update`), search, filters,
  pagination, permission-checked class views, admin, seed command, tests. **This becomes the
  `customer` that every customer-owned row points to.**
- **Items** (`apps/items`): product / service / lab-test-service with SKU, HSN/SAC, GST rate,
  prices, reorder level. Becomes the billable item behind each test type and each consumable.

### Weak — refactor

| Weakness | Fix |
|---|---|
| Party balance is only a static `opening_balance`; nothing posts to it | Derive balances and ledgers from documents + payments (Phase 2) |
| `PartyCodeSequence` is party-specific | Generalise into `NumberSeries` (party codes, sample IDs, invoice series per financial year) |
| `ItemDeleteView` uses `.get()` → 500 error on a missing ID | `get_object_or_404` |
| Company name is hardcoded in a context processor | `CompanyProfile` settings model |
| Hand-written CSS in 4 files, no design system | Move to Tailwind (standalone CLI, no Node needed at runtime) |
| Dashboard figures are hardcoded except the party counts | Replace with live queries |
| No password-hasher config, no OTP, no rate limiting, no audit log | Argon2 hasher, TOTP, django-axes, audit log (Phase 1) |
| Django-admin `/admin/` reachable at a guessable path | Keep for Owner only, behind OTP, on the admin host only |

### Replace

- 12 placeholder apps (`sales`, `purchases`, `expenses`, `payments`, `samples`, `lab_tests`,
  `test_reports`, `stock`, `cash_bank`, `reports`, `settings_app`, and `accounts` beyond login)
  contain only a "coming soon" route. They are replaced by the real apps in PLAN.md. They have no
  models or migrations, so nothing is lost.

## 3. Stack verdict

**Keep Django + PostgreSQL. Do not move to Next.js + Node.**

The brief prefers Next.js/TypeScript "unless ANALYSIS.md justifies keeping the existing one". Reasons
to keep Django:

1. **It is the only real code.** Parties and Items are working, validated and tested. The Next.js
   side has nothing to keep but its look.
2. **The security requirements map onto built-ins.** Argon2 hashing, session auth with HttpOnly
   cookies, CSRF, a model-level permission system (Owner / Accounts / Lab Staff as groups),
   schema-validated forms, and reversible migrations all ship with Django. In Next.js each is a
   separate library to choose, wire up and audit.
3. **This is a forms-and-records ERP.** Django's ORM, forms and admin fit a form builder, a
   ledger and report exports with less code than a split SPA + API.
4. **One language and one process model** (Python web + Celery worker) is easier for a small team to
   run on one VPS.

What changes versus the brief's preferred stack:

| Brief | This plan |
|---|---|
| Next.js + Node API | Django 5.2 LTS server-rendered pages + **HTMX** for live parts; a small JSON API (Django Ninja, pydantic schemas) only where browser JS needs it (QR lookup, live counters, OTP) |
| Prisma / Drizzle | Django ORM + migrations |
| Tailwind | Tailwind (standalone CLI) |
| S3 private storage | Same (django-storages; MinIO on the VPS or any S3-compatible bucket) |
| Job queue | Celery + Redis |
| Docker on VPS | Same (Docker Compose + Caddy for automatic SSL) |

This is the main decision PLAN.md asks the owner to approve.

## 4. Client website review — sparkvyresearchhub.com (8 Dec 2026)

SparkVy Advanced Research & Innovations, Coimbatore ("A Hub of Interdisciplinary Science"). A static
Netlify site with Netlify Forms. **It is a research characterisation and synthesis lab, not a civil
(concrete / steel) testing lab.** The three seeded test types (CCS, SSA, STT) do not match it and
must be replaced.

### What the lab offers (from the site menus and pages)

| Group | Items found |
|---|---|
| Electrochemical studies | Cyclic Voltammetry (CV), Linear Sweep Voltammetry, Open Circuit Potential, Differential Pulse Voltammetry (DPV), Chronoamperometry, Tafel Slope, EIS, Galvanostatic Charge-Discharge (GCD), Coin Cell Fabrication |
| Nanomaterial synthesis | Hydrothermal, Solvothermal, Sol-Gel, Green synthesis |
| Energy conversion | Solar-cell I–V characteristics (Isc, Voc, Pmax, fill factor, efficiency) |
| Optical / Morphological / Structural / Photocatalytic studies | Pages exist but are **empty** |
| Biological, Simulation studies, Products, About us | **404** |
| Facilities | UV-Visible spectrophotometer, Electrochemical workstation |
| Training | One-day and two-day hands-on training |
| Internships | B.Sc/B.E/B.Tech, M.Sc/M.E/M.Tech, Ph.D (full time / part time) |
| Charges page | **Empty** — no price list published |
| Downloads | Photocatalytic, Supportive Analysis, Supercapacitor/Battery job-requisition forms — all **404** |

### Current registration flow (Netlify form, `/registration`)

Fields: applicant name, category (**Academy / Industry**), designation, department, institute/industry,
email (results are sent here), contact no, WhatsApp no, billing address, characterisation required
(free text), no. of samples, elements present (e.g. Mg, Ti, S), nature of sample (**Powder / Film /
Liquid**), amount (Rs), transaction no, **upload of payment slip**, remarks.
Rules stated: sample must be dry; send the sample with the analysis-wise requisition form; mention
sample safety information; pay by UPI / net banking **before** testing.

Also: a feedback form (name, email, organisation, feedback, suggestions), a careers page, and
WhatsApp +91 77082 14927.

### Gaps the new system fixes

- Submissions land in a Netlify inbox: no sample IDs, no status tracking, no invoices, no portal.
- The requisition forms are broken links, and "characterisation required" is free text.
- Payment proof is a screenshot with no reconciliation against an invoice.
- Results go by plain email; nothing is access-controlled.

### Impact on PLAN.md

| Plan item | Change |
|---|---|
| Seed test types | Replace CCS/SSA/STT with this lab's analyses (CV, EIS, GCD, UV-Vis, solar I–V, …), grouped by study |
| Intake form | Add applicant category (Academy/Industry), designation, department, institute, elements present, sample nature, safety information |
| Pricing | Two price levels per test: Academy and Industry |
| Payment | Pay-before-test: payment reference + slip upload on the form, verified by Accounts |
| Extra intake types | Hands-on training and internship applications (not sample tests) — scope to confirm |
