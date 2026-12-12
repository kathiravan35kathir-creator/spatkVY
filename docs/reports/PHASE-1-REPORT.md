# Phase 1 report — API + desktop foundation

PLAN v2 (`docs/PLAN.md` §9), approved 10 Dec 2026 with defaults D1–D10. Report date: 11 Dec 2026.
Developer: BytBeta Solution · Client: SparkVy Advanced Research & Innovations. Nothing is committed yet.

## 1. What was built

| Plan item | Status |
|---|---|
| 1A API foundation: DRF, OpenAPI, sign-in with password + authenticator code, rotating refresh tokens, rate limits, problem+json errors, `me`, `lookups`, `sync` | Done |
| 1B Custom roles: Users → Roles, module × action grid mapped onto existing permissions; Owner / Accounts / Lab Staff fixed | Done |
| 1C API endpoints: clients, catalogue, requests, counter registration, form links, samples, scan, receive, tests (status, results, files, assign), lab dashboard, file links; permission-matrix tests | Done |
| 1D Desktop app (.NET 8 WPF): generated API client, DPAPI sign-in, role-filtered shell, SQLite cache, dashboard, samples, registration, request, tests, test detail, scanner, label printing, offline banner, crash log | Done, except the items in §3 |
| 1E Lab workflow: On Hold, Rejected, priority, staff workload, client reference | Done. **Sample photos not done** (see §3) |
| 1F View-model tests, CI, installer prototype | Tests and CI done. Installer prototype is a self-contained zip; the Velopack installer is not done |

Where things are:

- Server: `labcore_django/apps/api/`, `apps/accounts/` (roles), `apps/lab/` (statuses).
- Desktop: `desktop/`, a solution with four projects; guide in `docs/DESKTOP.md`.
- API: `docs/API.md` and `docs/openapi.yaml`.
- CI: `.github/workflows/sparkvy.yml`.
- Change list: `labcore_django/CHANGELOG.md`.

## 2. Tests and results

| Check | Result |
|---|---|
| Django test suite (PostgreSQL 17, includes 20 API and 6 role tests) | **244 passed** |
| `makemigrations --check` | No changes |
| OpenAPI description validates, warnings treated as errors | Pass; identical under dev and test settings |
| Desktop tests (xUnit: sign-in, token refresh, If-Match, offline, error messages, enum mapping, scanner, form fields, cache, all view models) | **42 passed** |
| Desktop solution build | 0 warnings, 0 errors |
| Desktop core against the live dev server | Pass: sign-in, role, cache sync, lists, scan, test detail, refresh rotation, sign-out |
| Every screen rendered with live data and inspected | Pass, after the fixes below |
| `SparkVy.exe` (Debug and the packaged zip) starts and shows sign-in | Pass |

Bugs found by these checks and fixed:

1. The app crashed on start: a colour and a text style had the same name.
2. The desktop could not read the user's role grid. The API description said `{module: {action: true}}`, but the server sends `{module: [actions]}`. Fixed in the description; the server is unchanged.
3. A test with no report, or a sample not yet received, would have failed to load. Two fields can be null and were not marked so.
4. The Analyst box was blank for unassigned tests.
5. The menu highlighted the wrong section on detail screens.
6. The sample code was cut off on the label. It now shrinks to fit.
7. Staff roles were set up before a new permission existed (found earlier this phase). A regression test now covers it.
8. After a session expired, the next person to sign in could press Back and see the previous user's screens. Sign-in now starts with an empty history.

## 3. Known issues and not done

- **Not done from the Phase 1 plan:**
  - Velopack installer with auto-update, and code signing. Testers get a zip for now; Windows warns "unknown publisher".
  - Global search box (clients, samples, invoices). For now there is the code box and client search in Register.
  - Test board laid out by status columns. Tests is a filtered list.
  - Sample photos at receipt.
  - Uploading crash logs (they are kept locally).
- **Not tried on real hardware:**
  - Label printing has not been tried on a physical label printer.
  - The scanner has not been tried with a physical USB scanner; its timing logic is unit-tested only.
  - Both need the client's printer and scanner models.
- **Desktop saves on the live server:** receive, register, status, results, assign and attach were not run against the dev server, so test data would not be left in it. The server side of each is covered by the Django tests, and the desktop side by view-model tests.
- **File fields:** result fields of type "file" are filled on the web; on the desktop, attach the file to the test instead.
- **CI** has not run on GitHub yet, because nothing is committed or pushed.
- **Docker Desktop on this PC** fails after a reboot because of leftover socket files. The workaround is in README → "Docker Desktop will not start". The renamed `*.stale-*` folders in `%LOCALAPPDATA%` can be deleted.
- **Still waiting on SparkVy:**
  - GSTIN and state.
  - Real test list and prices.
  - Domain.
  - WhatsApp and email providers.
  - Scanner and label-printer models.
  - Whether to switch off the retired CCS/SSA/STT invoice items. This changes data, so it needs your approval.

## 4. Manual test steps

### Prepare (developer PC)

1. Start PostgreSQL and Redis: `cd labcore_django; docker compose -f docker-compose.dev.yml up -d`.
2. Start the admin server: `.venv\Scripts\python manage.py runserver 127.0.0.1:8000`.
3. Sign in once on the web (`http://127.0.0.1:8000/`) as each test user and link the authenticator app.

### Browser (web admin)

1. **Roles.** Users → Roles → New role.
   - Name it "Front desk" and tick Samples view/create/edit, Clients view and Catalogue view. Save.
   - Owner, Accounts and Lab Staff show as fixed and cannot be edited.
2. **Users.** Give a user the "Front desk" role. Sign in as them: only those modules appear.
3. **Lab.**
   - Open a test and choose **Put on hold**. A reason is required. Then **Release hold**.
   - **Reject** another test with a reason. It leaves the lab board and is never offered for billing.
4. **API description.** While signed in, `http://127.0.0.1:8000/api/docs/` shows every endpoint.

### Windows (desktop app)

1. Unzip `desktop\publish\SparkVy-0.1.0-win-x64.zip` and run `SparkVy.exe`. Or, from source: `dotnet run --project src/SparkVy.Desktop` in `desktop`.
2. **Sign-in.**
   - A wrong password shows the server's message.
   - The right password asks for the 6-digit code. A wrong code is refused; the right code opens the app.
3. **Menu by role.**
   - Owner sees Dashboard, Samples, Register samples and Tests.
   - Front desk sees Samples and Register samples.
   - Accounts sees an empty menu.
4. **Register at the counter.**
   - Register samples → search the client → pick the contact.
   - Add two samples. Tick a test; its questions appear, and the required ones are checked.
   - Tick "mark them received" → **Register**. You get the request number and sample codes, and an offer to print labels.
5. **Labels.** Print to a label printer, or to "Microsoft Print to PDF" with a 50 × 25 mm page. Check the QR and the full sample code.
6. **Scanner.** Scan the label (or type the code into the top-right box and press Enter). The sample opens. A test code opens the test.
7. **Test flow.**
   - Open a test → **Start test** → enter results → **Save results**.
   - **Complete** → **Report Ready**, then pick a PDF → **Open signed report**.
   - **Put on hold** needs a reason. Assign an analyst and set priority to Urgent.
8. **Overwrite guard.**
   - Open the same test on the web and on the desktop. Save results on the web.
   - Then save on the desktop: you see "Someone else changed this record…". F5 shows the web change.
9. **Offline.**
   - Stop the server. Press F5: the orange banner appears. Register and status buttons refuse to save; client search still works.
   - Start the server and press F5: the banner goes.
10. **Stay signed in.** Close and reopen the app: no sign-in is needed. **Sign out** → reopen: sign-in is asked again.
11. **Session ended.** Deactivate the user on the web. The desktop's next action returns to sign-in. Sign in as another user: Back does not show the previous user's screens.

## 5. Next

Phase 2 (`docs/PLAN.md` §9): reports, notifications and the client portal. The Phase 1 items above that are not done can come first if you prefer.
