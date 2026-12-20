# SparkVy

Lab management for **SparkVy Advanced Research & Innovations**: sample intake and reception, lab testing,
reports, billing (GST), purchases, stock, cash and bank, and reports. Django 5.2 LTS + PostgreSQL 17.

## What is in this repository

| Folder | What it is |
|---|---|
| [`labcore_django/`](labcore_django/) | The system: staff web app and customer form site. Setup, settings and commands: [`labcore_django/README.md`](labcore_django/README.md) |
| [`labcore_django/packaging/`](labcore_django/packaging/) | Builds the installable zip: unzip on any Windows PC, double-click `SparkVy.exe` |
| [`desktop/`](desktop/) | Optional Windows desktop client that talks to the server API ([`docs/DESKTOP.md`](docs/DESKTOP.md)) |
| [`docs/`](docs/) | Office setup, API, plans and reviews ([`docs/reports/`](docs/reports/)) |
| `vercel.json` | Optional cloud deployment of the two Django services |

The old Next.js prototype lives on the branch `archive/nextjs-site`.

## Ways to run it

- **Office server (this PC):** `labcore_django\run-office-server.ps1`. Staff PCs open `http://<this PC>:8000/`.
  The nightly backup and daily jobs run from `labcore_django\nightly-backup.ps1` (Windows scheduled task, 2 AM;
  backups in `C:\SparkVy-Backups`, last 30 kept). See [`docs/OFFICE-SETUP.md`](docs/OFFICE-SETUP.md).
- **Installed copy on another PC:** build with `labcore_django\packaging\build.ps1`, give the zip,
  extract, run `SparkVy.exe` (own database, daily backups, first-run setup page).
- **Development:** see [`labcore_django/README.md`](labcore_django/README.md). Tests:
  `python manage.py test --settings=config.settings.test` (also run by GitHub Actions on every push).

## Messages and payments

WhatsApp, SMS, email and online payments work only after their keys are set in `labcore_django/.env`
(`WHATSAPP_PROVIDER`, `EMAIL_PROVIDER`, `PAYMENT_PROVIDER` and their keys; see `.env.example`).
Until then the system says "not set up, nothing was sent" and shows links to send by hand.
Automatic nightly payment reminders: `AUTO_REMINDERS=True` (off by default).
