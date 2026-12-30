"""
What may be synced, field by field. Anything not listed here is dropped on the server too,
even if a phone sends it (defence in depth; the app strips the same fields).

Never synced (research/F-tech-research.md §3 rule 7 and §10):
- profile health answers: healthStatus, healthCheckedAt, clearedByClinician
- pain reports: feedback.pain, feedback.bodyArea, feedback.exerciseId
- the pain-based "avoid" list inside the training state
- the exercise catalogue (it is app content, not user data)
"""

import json
import re

TIMESTAMPS = ("id", "createdAt", "updatedAt", "deletedAt")

ALLOWED_FIELDS: dict[str, tuple[str, ...]] = {
    "profile": TIMESTAMPS + ("startingPoint", "coachStyle", "ifThenCue", "onboardedAt"),
    "goal": TIMESTAMPS + ("type", "priority"),
    "settings": TIMESTAMPS
    + (
        "daysOfWeek",
        "trainTime",
        "sessionMinutes",
        "equipment",
        "smallSpace",
        "noJumping",
        "remindersOn",
        "reminderTime",
        "voiceOn",
        "hapticsOn",
    ),
    "session": TIMESTAMPS
    + ("startedAt", "endedAt", "minutes", "date", "kind", "label", "variant", "completed"),
    "set_log": TIMESTAMPS + ("sessionId", "exerciseId", "setNo", "reps", "seconds", "swappedFrom"),
    "feedback": TIMESTAMPS + ("sessionId", "feeling"),
    "training_state": TIMESTAMPS + ("json",),
}

MAX_ROW_BYTES = 16_000
ID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")
ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,6})?Z$")


class RejectedRow(ValueError):
    pass


def clean_row(table: str, data: dict) -> dict:
    """Returns only the allowed fields of a row, or raises RejectedRow."""
    if table not in ALLOWED_FIELDS:
        raise RejectedRow(f"unknown table {table!r}")
    if not isinstance(data, dict):
        raise RejectedRow("row must be an object")
    out = {k: v for k, v in data.items() if k in ALLOWED_FIELDS[table]}
    if not ID_RE.match(str(out.get("id", ""))):
        raise RejectedRow("bad id")
    if not ISO_RE.match(str(out.get("updatedAt", ""))):
        raise RejectedRow("bad updatedAt")
    if out.get("deletedAt") is not None and not ISO_RE.match(str(out["deletedAt"])):
        raise RejectedRow("bad deletedAt")
    if table == "feedback" and out.get("feeling") is None:
        raise RejectedRow("feedback without a feeling (pain-only rows stay on the phone)")
    if table == "training_state":
        out["json"] = _without_avoid(out.get("json"))
    if len(json.dumps(out)) > MAX_ROW_BYTES:
        raise RejectedRow("row too large")
    return out


def _without_avoid(raw) -> str:
    try:
        state = json.loads(raw) if isinstance(raw, str) else raw
    except (TypeError, ValueError) as e:
        raise RejectedRow("bad training state") from e
    if not isinstance(state, dict):
        raise RejectedRow("bad training state")
    state.pop("avoid", None)
    return json.dumps(state, separators=(",", ":"))
