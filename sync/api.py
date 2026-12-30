"""
Flexa API (Django Ninja). Sign-in itself is allauth headless at /_allauth/app/v1/.

GET    /api/ping          is the server up (no auth)
POST   /api/auth/start    make sure an account exists for an email, then the app asks allauth for a code
POST   /api/sync/push     upload changed rows (idempotent, last write wins)
GET    /api/sync/pull     download rows changed since a cursor
DELETE /api/account       delete the account and every synced row, now
"""

from __future__ import annotations

import uuid

from allauth.account.models import EmailAddress
from allauth.headless.contrib.ninja.security import x_session_token_auth
from django.contrib.auth import get_user_model
from django.db import transaction
from ninja import NinjaAPI, Query, Schema
from ninja.throttling import AnonRateThrottle
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from ninja.errors import HttpError
from pydantic import Field

from .models import Record, SyncCounter
from .rules import RejectedRow, clean_row

api = NinjaAPI(title="Flexa sync", version="1", urls_namespace="flexa")

MAX_PUSH_ROWS = 500
MAX_PULL_ROWS = 1000


# ---------- schemas ----------


class StartIn(Schema):
    email: str = Field(max_length=254)


class OkOut(Schema):
    ok: bool = True


class RowIn(Schema):
    table: str = Field(max_length=32)
    data: dict


class PushIn(Schema):
    rows: list[RowIn] = Field(max_length=MAX_PUSH_ROWS)


class Rejected(Schema):
    table: str
    id: str | None
    reason: str


class PushOut(Schema):
    accepted: int
    skipped: int
    rejected: list[Rejected]
    cursor: int


class PullQuery(Schema):
    since: int = Field(0, ge=0)
    limit: int = Field(500, ge=1, le=MAX_PULL_ROWS)


class RowOut(Schema):
    table: str
    data: dict
    seq: int


class PullOut(Schema):
    rows: list[RowOut]
    cursor: int
    more: bool


# ---------- endpoints ----------


@api.get("/ping", response=OkOut)
def ping(request):
    return {"ok": True}


@api.post("/auth/start", response=OkOut, throttle=[AnonRateThrottle("20/h")])
def auth_start(request, body: StartIn):
    """
    Same answer whether or not the email has an account, so nobody can use this to learn
    who uses Flexa. A new account has no password and an unverified email until the emailed
    code is entered (allauth's login by code then marks the email verified).
    """
    email = body.email.strip().lower()
    try:
        validate_email(email)
    except ValidationError as e:
        raise HttpError(400, "Enter a valid email address.") from e
    with transaction.atomic():
        if not EmailAddress.objects.filter(email__iexact=email).exists():
            User = get_user_model()
            user = User.objects.create(username=f"u{uuid.uuid4().hex[:24]}", email=email)
            user.set_unusable_password()
            user.save(update_fields=["password"])
            EmailAddress.objects.create(user=user, email=email, primary=True, verified=False)
    return {"ok": True}


@api.post("/sync/push", response=PushOut, auth=x_session_token_auth)
def push(request, body: PushIn):
    user = request.auth
    accepted = skipped = 0
    rejected: list[dict] = []
    with transaction.atomic():
        counter, _ = SyncCounter.objects.select_for_update().get_or_create(user=user)
        for row in body.rows:
            try:
                data = clean_row(row.table, row.data)
            except RejectedRow as e:
                rid = row.data.get("id") if isinstance(row.data, dict) else None
                rejected.append({"table": row.table, "id": str(rid) if rid is not None else None, "reason": str(e)})
                continue
            existing = Record.objects.filter(user=user, table=row.table, row_id=data["id"]).first()
            # Last write wins on the phone's timestamp; an equal timestamp is a repeat, so skip it.
            if existing and existing.updated_at >= data["updatedAt"]:
                skipped += 1
                continue
            counter.last_seq += 1
            Record.objects.update_or_create(
                user=user,
                table=row.table,
                row_id=data["id"],
                defaults={
                    "data": data,
                    "updated_at": data["updatedAt"],
                    "deleted_at": data.get("deletedAt"),
                    "seq": counter.last_seq,
                },
            )
            accepted += 1
        counter.save(update_fields=["last_seq"])
    return {"accepted": accepted, "skipped": skipped, "rejected": rejected, "cursor": counter.last_seq}


@api.get("/sync/pull", response=PullOut, auth=x_session_token_auth)
def pull(request, q: Query[PullQuery]):
    rows = list(
        Record.objects.filter(user=request.auth, seq__gt=q.since).order_by("seq")[: q.limit + 1].values("table", "data", "seq")
    )
    more = len(rows) > q.limit
    rows = rows[: q.limit]
    return {"rows": rows, "cursor": rows[-1]["seq"] if rows else q.since, "more": more}


@api.delete("/account", response=OkOut, auth=x_session_token_auth)
def delete_account(request):
    """Hard delete: the user, their email address, sign-in sessions and every synced row."""
    request.auth.delete()
    return {"ok": True}
