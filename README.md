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

## Deploying on Render (free plan)

Same pattern as JaliMind's backend: GitHub repo, `build.sh`, database on Neon, settings in the
Render dashboard. Render Free facts (checked 30 Dec 2026): 512 MB RAM, sleeps after 15 idle
minutes and takes about a minute to wake, 750 free hours a month, **SMTP blocked**,
**no pre-deploy step**, and free Render Postgres is deleted after 30 days (so use Neon).

### 1. Database on Neon

neon.tech > New project `flexa` > Connect > copy the connection string
(`postgresql://...neon.tech/neondb?sslmode=require`).

### 2. Email on Resend

Render Free blocks SMTP, so sign-in codes go through Resend's HTTPS API. resend.com >
API Keys > create one (`re_...`). To test, send from `onboarding@resend.dev` (Resend then only
delivers to your own sign-up email); for everyone, verify a domain under Domains.

### 3. Create the service

Either **New > Blueprint** and pick `Paulmwas/flexa-server` (it reads `render.yaml` and asks for
the secret values), or **New > Web Service** with:

| Setting | Value |
|---|---|
| Repository / Branch | `Paulmwas/flexa-server` / `main` |
| Root Directory | leave blank (the repo is the server) |
| Runtime | Python 3 (`.python-version` pins 3.12) |
| Build Command | `./build.sh` (installs packages, runs migrations) |
| Start Command | `gunicorn flexa_server.wsgi --workers 2` |
| Instance type | Free |
| Health Check Path (Advanced) | `/api/ping` |

### 4. Environment variables

| Key | Value |
|---|---|
| `DATABASE_URL` | the Neon string |
| `DJANGO_SECRET_KEY` | `python -c "import secrets; print(secrets.token_urlsafe(50))"` (the Blueprint makes one) |
| `RESEND_API_KEY` | `re_...` |
| `DJANGO_FROM_EMAIL` | `Flexa <onboarding@resend.dev>` for testing |

Leave `DJANGO_DEBUG` and allowed hosts unset: the server trusts Render's `RENDER_EXTERNAL_HOSTNAME` itself.

### 5. Check it

- `https://flexa-api.onrender.com/api/ping` shows `{"ok":true}` (your name may differ).
- `https://flexa-api.onrender.com/delete-account/` shows the deletion page.

### 6. Stop it sleeping (optional, as JaliMind does)

A free [UptimeRobot](https://uptimerobot.com) HTTP monitor on `https://<your service>.onrender.com/api/ping`
every 10 minutes keeps it awake. One service awake all month uses about 744 of the 750 free hours,
so only do this for one free Render service. Without it, the app waits up to 90 seconds for a wake-up.

### 7. Housekeeping

Cron jobs aren't free on Render. Every few weeks, run `python manage.py purge_unconfirmed` from
the service's **Shell** tab or locally with `DATABASE_URL` set to the Neon string.

Then set `EXPO_PUBLIC_SYNC_URL=https://<your service>.onrender.com` for the app build (app/README.md).

Before opening sync to other people, get the short legal check noted in F-tech-research §10
(Kenya Data Protection Act, cross-border transfer: Render and Neon host outside Kenya).

Railway also works: the settings read `DATABASE_URL` and `RAILWAY_PUBLIC_DOMAIN` too.

### Tests on Postgres

`FLEXA_TEST_DATABASE_URL=postgresql://user:pass@localhost:5432/db .venv/Scripts/python -m pytest`
runs the same tests on Postgres instead of SQLite.
