"""
Delete my account on the web (Google Play requires a web route as well as the in-app button).

Step 1: enter your email. If an account exists we email a 6-digit code; the page says the
        same thing either way, so it doesn't reveal who uses Flexa.
Step 2: enter the code. The account and all synced data are deleted at once.
"""

from __future__ import annotations

import secrets
from datetime import timedelta

from allauth.account.models import EmailAddress
from django.contrib.auth.hashers import check_password, make_password
from django.core.mail import send_mail
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from .models import DeletionCode

CODE_TTL = timedelta(minutes=15)
MAX_ATTEMPTS = 5
MAX_CODES_PER_HOUR = 3


def _new_code() -> str:
    return f"{secrets.randbelow(10**6):06d}"


@require_http_methods(["GET", "POST"])
def delete_account(request):
    step = request.POST.get("step", "email")
    ctx: dict = {"step": "email"}

    if request.method == "POST" and step == "email":
        email = request.POST.get("email", "").strip().lower()
        if "@" not in email or len(email) > 254:
            ctx["error"] = "Enter the email you use to sign in to Flexa."
            return render(request, "sync/delete_account.html", ctx)
        recent = DeletionCode.objects.filter(email=email, created_at__gte=timezone.now() - timedelta(hours=1)).count()
        address = EmailAddress.objects.filter(email__iexact=email).first()
        if address and recent < MAX_CODES_PER_HOUR:
            code = _new_code()
            DeletionCode.objects.filter(email=email).delete()
            DeletionCode.objects.create(email=email, code_hash=make_password(code), expires_at=timezone.now() + CODE_TTL)
            send_mail(
                "Flexa: your code to delete your account",
                f"Your code is {code}\n\nEnter it on the Flexa page to delete your account and all backed-up data. "
                "It works for 15 minutes.\n\nIf you didn't ask for this, ignore this email. Nothing changes.",
                None,
                [address.email],
            )
        request.session["delete_email"] = email
        return render(request, "sync/delete_account.html", {"step": "code", "email": email})

    if request.method == "POST" and step == "code":
        email = request.session.get("delete_email", "")
        code = request.POST.get("code", "").strip()
        entry = DeletionCode.objects.filter(email=email).first()
        valid = (
            entry is not None
            and entry.expires_at > timezone.now()
            and entry.attempts < MAX_ATTEMPTS
            and check_password(code, entry.code_hash)
        )
        if not valid:
            if entry:
                entry.attempts += 1
                entry.save(update_fields=["attempts"])
            return render(
                request,
                "sync/delete_account.html",
                {"step": "code", "email": email, "error": "That code didn't work. Check the latest email, or start again."},
            )
        address = EmailAddress.objects.filter(email__iexact=email).select_related("user").first()
        if address:
            address.user.delete()
        DeletionCode.objects.filter(email=email).delete()
        request.session.pop("delete_email", None)
        return render(request, "sync/delete_account.html", {"step": "done"})

    return render(request, "sync/delete_account.html", ctx)
