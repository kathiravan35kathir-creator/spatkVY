# SparkVy desktop API (`/api/v1/`)

The API the Windows desktop app uses. It runs inside the admin server (same process, same database, same
permission checks as the web screens). The full description is `docs/openapi.yaml`; while signed in to the web
admin you can browse it at `/api/docs/`.

## Conventions

| | |
|---|---|
| Base | `https://<admin host>/api/v1/` (dev: `http://127.0.0.1:8000/api/v1/`) |
| Format | JSON. File uploads are `multipart/form-data`. |
| Auth | `Authorization: Bearer <access token>` |
| Identity | Always from the token. No endpoint accepts a user or client id that decides *whose* data you see. |
| Errors | RFC 7807 `application/problem+json`: `title`, `detail`, and for 400 an `errors` object keyed by field. |
| Overwrite guard | Detail responses carry `version`. Send it back as `If-Match` on a save; a stale version returns **409**. |
| Paging | `?page=` and `?page_size=` (default 50, max 500); responses have `count`, `next`, `previous`, `results`. |
| Rate limits | Sign-in endpoints 10/min per IP (`API_RATE_AUTH`); everything else 1200/min per user (`API_RATE_USER`). |

## Signing in

1. `POST auth/login/` `{"username", "password"}` → `{"otp_required": true, "challenge"}`.
   Five wrong passwords lock the username + IP for 15 minutes (django-axes, same as the web).
   A user without an authenticator gets 403: they set it up once on the web first.
2. `POST auth/otp/` `{"challenge", "code"}` within 5 minutes → `{"access", "refresh", "expires_in"}`.
3. Access tokens last 15 minutes (`JWT_ACCESS_MINUTES`). `POST auth/refresh/` `{"refresh"}` returns a **new pair**;
   the old refresh token is blacklisted at once, so a copied token stops working as soon as either copy is used.
   Refresh tokens last 14 days (`JWT_REFRESH_DAYS`).
4. `POST auth/logout/` `{"refresh"}` blacklists the refresh token.

Tokens are signed with `JWT_SIGNING_KEY` (falls back to `SECRET_KEY`). Deactivating a user stops their next request.

## Endpoints

| Method and path | What | Needs |
|---|---|---|
| `GET me/` | Name, role, `modules` (`{module: [actions]}`), company | signed in |
| `GET lookups/` | States, GST rates, statuses, priorities, categories, units, staff | signed in |
| `GET sync/?since=` | Clients, contacts and test types changed since a time (desktop cache) | per list: view right |
| `GET/POST clients/`, `GET/PUT/PATCH clients/{id}/` | Clients (`?q=`) | parties view / add / change |
| `GET/POST clients/{id}/contacts/` | Contacts | parties view / add |
| `GET clients/{id}/ledger/?from=&to=` | Client ledger with running balance | billing reports |
| `GET test-types/`, `GET test-types/{id}/` | Test catalogue with SAC, rates, GST and form fields | catalogue view |
| `GET requests/`, `GET requests/{id}/` | Sample requests (`?q=&customer=&status=`) | samples view |
| `POST requests/register/` | Counter registration; `receive_now` marks samples received | form link add (+ receive) |
| `POST form-links/` | Send a form link to a client | form link add |
| `GET samples/`, `GET samples/{id}/` | Samples (`?q=&received=0|1&in_lab=1`) | samples view |
| `GET samples/by-code/{code}/` | Scanner: sample code, test code or request number → `{kind, id}` | samples view |
| `POST samples/{id}/receive/` | Mark received (`condition`, `location`) | receive sample |
| `GET tests/`, `GET tests/{id}/` | Tests (`?q=&status=open|<status>&mine=1&overdue=1&priority=&assigned_to=&customer=&test_type=&date_from=&date_to=`). Detail includes form fields, values, history, files and `next_actions` this user may take | tests view |
| `POST tests/{id}/status/` | Change status (`status`, `note`; multipart `report` PDF for Report Ready) | the transition's own right |
| `PUT tests/{id}/results/` | `{"values": {...}, "lab_notes"}` validated against the test's result form | enter results |
| `POST tests/{id}/files/` | Attach raw data or photos (multipart `file`, `visible_to_customer`) | enter results |
| `POST tests/{id}/assign/` | `assigned_to` (user id or null), `priority` | change test |
| `GET dashboard/lab/` | Counts, staff workload, overdue tests | tests view |
| `GET files/{id}/link/` | Short-lived signed download link | file view |

## Changing the API

1. Change the view or serializer; keep every rule in the existing service functions.
2. `python manage.py spectacular --file ../docs/openapi.yaml --validate --fail-on-warn`
3. `cd ../desktop; ./scripts/generate-api-client.ps1`
4. CI fails if either generated file is out of date.
