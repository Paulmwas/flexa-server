"""
Entry point for hosts whose default start command is `gunicorn app:app` (Render's default).

It also applies any pending database migrations once at startup, so the host's default build
command (`pip install -r requirements.txt`) is enough. Migrating is quick when there is nothing
to do. Set RUN_MIGRATIONS_ON_START=0 to turn this off (for example if build.sh already migrates).
The preferred start command is still `gunicorn flexa_server.wsgi`.
"""

import os

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "flexa_server.settings")

from flexa_server.wsgi import application  # noqa: E402

if os.environ.get("RUN_MIGRATIONS_ON_START", "1").strip().lower() not in {"0", "false", "no", "off"}:
    from django.core.management import call_command

    call_command("migrate", interactive=False, verbosity=1)

app = application
