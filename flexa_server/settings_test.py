"""Test settings: production settings (DEBUG off) with a throwaway key and no HTTPS redirect."""

import os

os.environ.setdefault("DJANGO_SECRET_KEY", "test-only-not-secret")
os.environ.setdefault("DJANGO_SSL_REDIRECT", "0")
os.environ.setdefault("DJANGO_ALLOWED_HOSTS", "testserver,localhost")
os.environ.pop("POSTGRES_DB", None)
# Set FLEXA_TEST_DATABASE_URL to run the tests on Postgres instead of SQLite.
if os.environ.get("FLEXA_TEST_DATABASE_URL"):
    os.environ["DATABASE_URL"] = os.environ["FLEXA_TEST_DATABASE_URL"]
else:
    os.environ.pop("DATABASE_URL", None)
os.environ.pop("RAILWAY_PUBLIC_DOMAIN", None)
os.environ.pop("RAILWAY_ENVIRONMENT", None)
os.environ.pop("RENDER_EXTERNAL_HOSTNAME", None)
os.environ.pop("EMAIL_HOST", None)
os.environ.pop("RESEND_API_KEY", None)
os.environ.pop("DEFAULT_FROM_EMAIL", None)

from .settings import *  # noqa: E402,F403

PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]  # fast hashing of the 6-digit codes in tests
