"""
Delete accounts made by /api/auth/start whose code was never entered (no verified email),
older than a day. Run daily, e.g. from the host's scheduler: python manage.py purge_unconfirmed
"""

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.utils import timezone


class Command(BaseCommand):
    help = "Delete never-confirmed accounts older than --hours (default 24)."

    def add_arguments(self, parser):
        parser.add_argument("--hours", type=int, default=24)

    def handle(self, *args, hours: int, **options):
        cutoff = timezone.now() - timedelta(hours=hours)
        stale = get_user_model().objects.filter(date_joined__lt=cutoff, is_staff=False).exclude(emailaddress__verified=True)
        count = stale.count()
        stale.delete()
        self.stdout.write(f"Deleted {count} unconfirmed account(s).")
