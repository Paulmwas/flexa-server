# Flexa sync server

Optional backup and sync for the Flexa app (BUILD_PROMPT.md phase 5). The app works fully
without it. Django 5.2 LTS, Django Ninja, django-allauth headless (email code, no passwords).

## What it stores, and what it never stores

| Synced | Never leaves the phone |
|---|---|
| Workouts (sessions, sets), how a session felt | Health check answers, "cleared by a clinician" |
| Settings, goals, coach style, training levels | Pain reports (what hurt, where) |
| | The "avoid this exercise" list made from pain reports |
| | The exercise catalogue (it ships with the app) |

The allow-list is in `sync/rules.py`. The server drops anything not on it, even if a phone sends it.

## Run it locally

```bash
cd server
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements-dev.txt     # macOS/Linux: .venv/bin/python
set DJANGO_DEBUG=1                                              # PowerShell: $env:DJANGO_DEBUG="1"
.venv/Scripts/python manage.py migrate
.venv/Scripts/python manage.py runserver 0.0.0.0:8000
```

With `DJANGO_DEBUG=1` the database is SQLite and sign-in codes are printed in this terminal
instead of emailed. To test from a phone on the same Wi-Fi, add your computer's LAN address
to `DJANGO_ALLOWED_HOSTS` and set the app's `EXPO_PUBLIC_SYNC_URL` to `http://<that address>:8000`.

Tests: `.venv/Scripts/python -m pytest`

## API

| Method | Path | Auth | What it does |
|---|---|---|---|
| GET | `/api/ping` | none | Is the server up |
| POST | `/api/auth/start` | none | `{email}`: make sure an account exists. Same answer either way. |
| POST | `/_allauth/app/v1/auth/code/request` | none | `{email}`: email a sign-in code (allauth) |
| POST | `/_allauth/app/v1/auth/code/confirm` | pending token | `{code}`: returns `meta.session_token` |
| POST | `/api/sync/push` | `X-Session-Token` | `{rows:[{table,data}]}`, up to 500. Idempotent, last write wins on `updatedAt`. |
| GET | `/api/sync/pull?since=N&limit=500` | `X-Session-Token` | Rows with server cursor `seq > N`, plus `cursor` and `more` |
| DELETE | `/api/account` | `X-Session-Token` | Delete the account and every synced row, now |
| GET/POST | `/delete-account/` | none | Web page to delete an account with an emailed code (Google Play requirement) |

Sync rules (research/F-tech-research.md §3): IDs are made on the phone, the newer `updatedAt`
wins, deletes travel as `deletedAt` tombstones, and the pull cursor is the server's own counter
because phone clocks can be wrong.

## Housekeeping

`python manage.py purge_unconfirmed` deletes accounts whose sign-in code was never entered,
older than a day. Run it daily from the host's scheduler.

## Deploying on Railway

Railway's config file (`railway.toml`/`railway.json`) is deprecated and only read until
1 Jan 2027, so these settings are entered once in the Railway dashboard instead.
The server reads Railway's own variables (`DATABASE_URL`, `PORT`, `RAILWAY_PUBLIC_DOMAIN`) by itself.

### 1. Email first (Resend)

Railway blocks SMTP below its Pro plan, so sign-in codes go through [Resend](https://resend.com)'s
HTTPS API (Railway's recommendation). Make a Resend account, verify a domain you own, and create
an API key. Without a verified domain Resend only delivers to your own address, which is enough for testing.

### 2. Project and database

1. On railway.com: **New project → Database → PostgreSQL.**
2. In the same project: **New → Empty service**, name it `flexa-api`.

### 3. Send the code

Either connect this GitHub repo, `Paulmwas/flexa-server` (**Settings → Source**; no root
directory needed, the repo is the server), so every push redeploys, or upload from this folder with the CLI:

```bash
cd server
npx @railway/cli@latest login
npx @railway/cli@latest link            # pick the project
npx @railway/cli@latest up --service flexa-api
```

Railway builds it with Railpack: `requirements.txt` makes it a Python app, `.python-version` pins 3.12.

### 4. Variables on `flexa-api` (**Variables** tab)

| Name | Value |
|---|---|
| `DATABASE_URL` | `${{Postgres.DATABASE_URL}}` (a reference to the database service) |
| `DJANGO_SECRET_KEY` | 50 random characters: `python -c "import secrets; print(secrets.token_urlsafe(50))"` |
| `RESEND_API_KEY` | from Resend |
| `DJANGO_FROM_EMAIL` | `Flexa <no-reply@your-verified-domain>` |

`DJANGO_DEBUG` stays unset (off). Allowed hosts and HTTPS origins are filled from Railway's domain.

### 5. Settings on `flexa-api` (**Settings** tab)

| Setting | Value |
|---|---|
| Custom start command | `gunicorn flexa_server.wsgi --workers 2 --access-logfile -` |
| Pre-deploy command | `python manage.py migrate` |
| Healthcheck path | `/api/ping` |
| Networking | **Generate domain** (gives `something.up.railway.app`, HTTPS) |

gunicorn listens on Railway's `$PORT` by itself.

### 6. Daily clean-up (optional)

**New → Empty service** `flexa-cleanup`, same code and the same `DATABASE_URL` and
`DJANGO_SECRET_KEY` variables. Start command `python manage.py purge_unconfirmed`,
**Cron schedule** `0 3 * * *` (UTC, once a day).

### 7. Check it

- `https://<your-domain>/api/ping` shows `{"ok": true}`.
- `https://<your-domain>/delete-account/` shows the deletion page.

Then tell the app where the server is: set `EXPO_PUBLIC_SYNC_URL=https://<your-domain>` for the
EAS build profile (see app/README.md) and build a new APK.

Before opening sync to other people, get the short legal check noted in F-tech-research §10
(Kenya Data Protection Act, cross-border transfer: Railway hosts outside Kenya).

### Tests on Postgres

`FLEXA_TEST_DATABASE_URL=postgresql://user:pass@localhost:5432/db .venv/Scripts/python -m pytest`
runs the same tests on Postgres instead of SQLite.
