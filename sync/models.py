"""
Synced rows (research/F-tech-research.md §3 "Sync strategy").

One generic table: each row is (user, table, row_id) with the phone's JSON for that row.
- `updated_at` is the phone's timestamp, used for last-write-wins.
- `seq` is the server's own counter per user, the cursor for pulls (phone clocks can be wrong).
- Health answers and pain notes are never stored: see sync/rules.py.
"""

from django.conf import settings
from django.db import models


class SyncCounter(models.Model):
    """Highest `seq` handed out for this user. Locked during a push so cursors never repeat."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="sync_counter")
    last_seq = models.BigIntegerField(default=0)


class Record(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="sync_records")
    table = models.CharField(max_length=32)
    row_id = models.CharField(max_length=64)
    data = models.JSONField()
    updated_at = models.CharField(max_length=32)
    deleted_at = models.CharField(max_length=32, null=True, blank=True)
    seq = models.BigIntegerField()
    received_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "table", "row_id"], name="one_row_per_user_table_id")]
        indexes = [models.Index(fields=["user", "seq"])]

    def __str__(self) -> str:
        return f"{self.table}:{self.row_id}"


class DeletionCode(models.Model):
    """A one-time code for deleting an account from the web page (Google Play needs a web route)."""

    email = models.EmailField(db_index=True)
    code_hash = models.CharField(max_length=128)
    expires_at = models.DateTimeField()
    attempts = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
