"""
Sends Django email through Resend's HTTPS API (Railway blocks SMTP below its Pro plan:
docs.railway.com/reference/outbound-networking). Standard library only, no extra package.

Set RESEND_API_KEY. The From address must be on a domain verified in Resend.
"""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request

from django.conf import settings
from django.core.mail.backends.base import BaseEmailBackend

log = logging.getLogger(__name__)

RESEND_URL = "https://api.resend.com/emails"


class ResendEmailBackend(BaseEmailBackend):
    def send_messages(self, email_messages) -> int:
        sent = 0
        for message in email_messages:
            payload = {
                "from": message.from_email or settings.DEFAULT_FROM_EMAIL,
                "to": list(message.to),
                "subject": message.subject,
                "text": message.body,
            }
            if message.cc:
                payload["cc"] = list(message.cc)
            if message.bcc:
                payload["bcc"] = list(message.bcc)
            request = urllib.request.Request(
                RESEND_URL,
                data=json.dumps(payload).encode("utf-8"),
                headers={
                    "Authorization": f"Bearer {settings.RESEND_API_KEY}",
                    "Content-Type": "application/json",
                    "User-Agent": "flexa-sync/1",
                },
                method="POST",
            )
            try:
                with urllib.request.urlopen(request, timeout=15) as response:  # noqa: S310 - fixed https URL
                    if 200 <= response.status < 300:
                        sent += 1
                        continue
                    log.error("Resend refused an email: HTTP %s", response.status)
            except urllib.error.HTTPError as e:
                # Log the status and Resend's reason, never the message body (it holds a sign-in code).
                log.error("Resend refused an email: HTTP %s %s", e.code, e.read()[:300].decode("utf-8", "replace"))
            except (urllib.error.URLError, TimeoutError) as e:
                log.error("Could not reach Resend: %s", e)
            if not self.fail_silently:
                raise RuntimeError("Email could not be sent")
        return sent
