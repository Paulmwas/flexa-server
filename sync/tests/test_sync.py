"""Server tests: email-code sign-in, idempotent push, last write wins, no health data, deletion."""

import json
import re

import pytest
from allauth.account.models import EmailAddress
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.test import Client

from sync.models import DeletionCode, Record

AUTH = "/_allauth/app/v1"


@pytest.fixture(autouse=True)
def _clean(settings):
    settings.ACCOUNT_RATE_LIMITS = False
    cache.clear()
    mail.outbox.clear()


def post(client, path, body, token=None):
    headers = {"HTTP_X_SESSION_TOKEN": token} if token else {}
    return client.post(path, json.dumps(body), content_type="application/json", **headers)


def code_from_last_mail() -> str:
    return re.search(r"^([A-Z0-9]{4}-[A-Z0-9]{4})$", mail.outbox[-1].body, re.M).group(1)


def sign_in(email="runner@example.com") -> str:
    """The app's flow: /api/auth/start, then allauth code request and confirm. Returns the session token."""
    c = Client()
    assert post(c, "/api/auth/start", {"email": email}).status_code == 200
    r = post(c, f"{AUTH}/auth/code/request", {"email": email})
    assert r.status_code == 401  # pending: enter the code
    pending = r.json()["meta"]["session_token"]
    r = post(c, f"{AUTH}/auth/code/confirm", {"code": code_from_last_mail()}, pending)
    assert r.status_code == 200, r.json()
    return r.json()["meta"]["session_token"]


def push(token, rows):
    return post(Client(), "/api/sync/push", {"rows": rows}, token)


def pull(token, since=0, limit=500):
    return Client().get(f"/api/sync/pull?since={since}&limit={limit}", HTTP_X_SESSION_TOKEN=token)


def row(table, id_, updated="2027-01-13T06:00:00.000Z", **fields):
    return {"table": table, "data": {"id": id_, "createdAt": "2027-01-13T05:00:00.000Z", "updatedAt": updated, "deletedAt": None, **fields}}


# ---------- sign-in ----------


@pytest.mark.django_db
def test_new_email_signs_in_with_a_code_and_no_password():
    token = sign_in("new@example.com")
    assert token
    user = get_user_model().objects.get(email="new@example.com")
    assert not user.has_usable_password()
    assert EmailAddress.objects.get(user=user).verified  # the code proved the email


@pytest.mark.django_db
def test_sign_in_email_is_plain_and_mentions_the_app():
    sign_in("words@example.com")
    m = mail.outbox[-1]
    assert m.subject == "Your Flexa sign-in code"
    assert "Type it into the app" in m.body and "browser" not in m.body


@pytest.mark.django_db
def test_returning_email_reuses_the_same_account():
    sign_in("back@example.com")
    sign_in("back@example.com")
    assert get_user_model().objects.filter(email="back@example.com").count() == 1


@pytest.mark.django_db
def test_auth_start_gives_the_same_answer_for_known_and_unknown_emails():
    sign_in("known@example.com")
    a = post(Client(), "/api/auth/start", {"email": "known@example.com"})
    b = post(Client(), "/api/auth/start", {"email": "someone-else@example.com"})
    assert a.status_code == b.status_code == 200
    assert a.json() == b.json()


@pytest.mark.django_db
def test_auth_start_rejects_a_bad_email():
    assert post(Client(), "/api/auth/start", {"email": "not-an-email"}).status_code == 400


@pytest.mark.django_db
def test_wrong_code_does_not_sign_in():
    c = Client()
    post(c, "/api/auth/start", {"email": "x@example.com"})
    pending = post(c, f"{AUTH}/auth/code/request", {"email": "x@example.com"}).json()["meta"]["session_token"]
    r = post(c, f"{AUTH}/auth/code/confirm", {"code": "AAAA-AAAA"}, pending)
    assert r.status_code != 200


# ---------- push / pull ----------


@pytest.mark.django_db
def test_sync_needs_a_session_token():
    assert push(None, []).status_code == 401
    assert push("made-up-token", []).status_code == 401
    assert pull("made-up-token").status_code == 401


@pytest.mark.django_db
def test_push_is_idempotent():
    t = sign_in()
    rows = [row("session", "s1", date="2027-01-13", kind="planned", completed=True)]
    first = push(t, rows).json()
    again = push(t, rows).json()
    assert (first["accepted"], again["accepted"], again["skipped"]) == (1, 0, 1)
    assert Record.objects.count() == 1
    assert again["cursor"] == first["cursor"]


@pytest.mark.django_db
def test_last_write_wins_on_the_phone_timestamp():
    t = sign_in()
    push(t, [row("settings", "me", "2027-01-13T06:00:00.000Z", trainTime="06:00")])
    older = push(t, [row("settings", "me", "2027-01-12T06:00:00.000Z", trainTime="05:00")]).json()
    newer = push(t, [row("settings", "me", "2027-01-14T06:00:00.000Z", trainTime="07:00")]).json()
    assert older["skipped"] == 1 and newer["accepted"] == 1
    assert Record.objects.get(row_id="me").data["trainTime"] == "07:00"


@pytest.mark.django_db
def test_deletes_travel_as_tombstones():
    t = sign_in()
    push(t, [row("goal", "g1", type="core", priority=1)])
    push(t, [row("goal", "g1", "2027-01-14T06:00:00.000Z", type="core", priority=1, deletedAt="2027-01-14T06:00:00.000Z")])
    rows = pull(t).json()["rows"]
    assert len(rows) == 1 and rows[0]["data"]["deletedAt"] == "2027-01-14T06:00:00.000Z"


@pytest.mark.django_db
def test_health_answers_are_never_stored():
    t = sign_in()
    push(
        t,
        [
            row("profile", "me", startingPoint="returning", coachStyle="neutral", healthStatus="see_clinician", clearedByClinician=True, healthCheckedAt="2027-01-01T00:00:00.000Z"),
            row("feedback", "f1", sessionId="s1", feeling="hard", pain="sharp", bodyArea="knee", exerciseId="squat.chair"),
            row("training_state", "me", json=json.dumps({"slots": {"push": {"level": 2}}, "avoid": {"squat.chair": 2}})),
        ],
    )
    stored = {r.table: r.data for r in Record.objects.all()}
    assert set(stored["profile"]) == {"id", "createdAt", "updatedAt", "deletedAt", "startingPoint", "coachStyle"}
    assert "pain" not in stored["feedback"] and "bodyArea" not in stored["feedback"] and "exerciseId" not in stored["feedback"]
    assert json.loads(stored["training_state"]["json"]) == {"slots": {"push": {"level": 2}}}
    assert "see_clinician" not in json.dumps(stored) and "knee" not in json.dumps(stored)


@pytest.mark.django_db
def test_pain_only_feedback_and_unknown_tables_are_rejected():
    t = sign_in()
    r = push(
        t,
        [
            row("feedback", "f2", sessionId="s1", feeling=None, pain="cardiac"),
            row("exercise", "push.wall", name="Wall push-up"),
            row("health_check", "h1"),
            {"table": "session", "data": {"id": "s9", "updatedAt": "yesterday"}},
        ],
    ).json()
    assert r["accepted"] == 0 and len(r["rejected"]) == 4
    assert Record.objects.count() == 0


@pytest.mark.django_db
def test_pull_pages_with_a_server_cursor():
    t = sign_in()
    push(t, [row("set_log", f"l{i}", sessionId="s1", exerciseId="push.wall", setNo=i, reps=8) for i in range(5)])
    page1 = pull(t, 0, 2).json()
    page2 = pull(t, page1["cursor"], 2).json()
    page3 = pull(t, page2["cursor"], 2).json()
    ids = [r["data"]["id"] for p in (page1, page2, page3) for r in p["rows"]]
    assert ids == [f"l{i}" for i in range(5)]
    assert page1["more"] and page2["more"] and not page3["more"]
    assert pull(t, page3["cursor"]).json() == {"rows": [], "cursor": page3["cursor"], "more": False}


@pytest.mark.django_db
def test_people_only_see_their_own_rows():
    a = sign_in("a@example.com")
    b = sign_in("b@example.com")
    push(a, [row("session", "shared-id", date="2027-01-13", kind="planned")])
    push(b, [row("session", "shared-id", date="2027-01-14", kind="seven")])
    assert [r["data"]["date"] for r in pull(a).json()["rows"]] == ["2027-01-13"]
    assert [r["data"]["date"] for r in pull(b).json()["rows"]] == ["2027-01-14"]


@pytest.mark.django_db
def test_push_size_is_limited():
    t = sign_in()
    rows = [row("set_log", f"x{i}", sessionId="s1", exerciseId="e", setNo=1) for i in range(501)]
    assert push(t, rows).status_code == 422


# ---------- account deletion ----------


@pytest.mark.django_db
def test_deleting_the_account_in_the_app_removes_everything():
    t = sign_in("gone@example.com")
    other = sign_in("stays@example.com")
    push(t, [row("session", "s1", date="2027-01-13", kind="planned")])
    push(other, [row("session", "s2", date="2027-01-13", kind="planned")])
    r = Client().delete("/api/account", HTTP_X_SESSION_TOKEN=t)
    assert r.status_code == 200
    assert not get_user_model().objects.filter(email="gone@example.com").exists()
    assert not EmailAddress.objects.filter(email="gone@example.com").exists()
    assert list(Record.objects.values_list("row_id", flat=True)) == ["s2"]
    assert pull(t).status_code == 401  # the old token is dead


@pytest.mark.django_db
def test_web_deletion_with_an_emailed_code():
    t = sign_in("web@example.com")
    push(t, [row("session", "s1", date="2027-01-13", kind="planned")])
    mail.outbox.clear()
    c = Client()
    assert c.get("/delete-account/").status_code == 200
    r = c.post("/delete-account/", {"step": "email", "email": "web@example.com"})
    assert b"emailed it a 6-digit code" in r.content
    code = re.search(r"Your code is (\d{6})", mail.outbox[-1].body).group(1)
    r = c.post("/delete-account/", {"step": "code", "code": "000000" if code != "000000" else "111111"})
    assert b"didn" in r.content and get_user_model().objects.filter(email="web@example.com").exists()
    r = c.post("/delete-account/", {"step": "code", "code": code})
    assert b"are deleted" in r.content
    assert not get_user_model().objects.filter(email="web@example.com").exists()
    assert Record.objects.count() == 0 and DeletionCode.objects.count() == 0


@pytest.mark.django_db
def test_web_deletion_does_not_reveal_unknown_emails():
    c = Client()
    r = c.post("/delete-account/", {"step": "email", "email": "nobody@example.com"})
    assert b"emailed it a 6-digit code" in r.content
    assert mail.outbox == []


@pytest.mark.django_db
def test_web_deletion_code_stops_after_too_many_tries():
    sign_in("tries@example.com")
    c = Client()
    c.post("/delete-account/", {"step": "email", "email": "tries@example.com"})
    code = re.search(r"Your code is (\d{6})", mail.outbox[-1].body).group(1)
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(5):
        c.post("/delete-account/", {"step": "code", "code": wrong})
    c.post("/delete-account/", {"step": "code", "code": code})
    assert get_user_model().objects.filter(email="tries@example.com").exists()


@pytest.mark.django_db
def test_purge_removes_only_old_unconfirmed_accounts():
    from datetime import timedelta

    from django.core.management import call_command
    from django.utils import timezone

    sign_in("confirmed@example.com")
    post(Client(), "/api/auth/start", {"email": "never@example.com"})
    post(Client(), "/api/auth/start", {"email": "fresh@example.com"})
    User = get_user_model()
    User.objects.filter(email__in=["confirmed@example.com", "never@example.com"]).update(date_joined=timezone.now() - timedelta(days=2))
    call_command("purge_unconfirmed")
    assert set(User.objects.values_list("email", flat=True)) == {"confirmed@example.com", "fresh@example.com"}


def test_database_url_from_railway_is_understood():
    from flexa_server.settings import _postgres_from_url

    db = _postgres_from_url("postgresql://flexa:p%40ss@postgres.railway.internal:5432/railway")
    assert db["ENGINE"] == "django.db.backends.postgresql"
    assert (db["USER"], db["PASSWORD"], db["HOST"], db["PORT"], db["NAME"]) == ("flexa", "p@ss", "postgres.railway.internal", "5432", "railway")
    with pytest.raises(RuntimeError):
        _postgres_from_url("mysql://x@y/z")


@pytest.mark.django_db
def test_ping_is_not_redirected_to_https(settings):
    settings.SECURE_SSL_REDIRECT = True
    assert Client().get("/api/ping").status_code == 200
    assert Client().get("/delete-account/").status_code == 301


def test_resend_backend_posts_plain_text_over_https(settings, monkeypatch):
    import urllib.request

    from django.core.mail import EmailMessage

    from sync.email_backend import ResendEmailBackend

    settings.RESEND_API_KEY = "re_test"
    seen = {}

    class Resp:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(req, timeout):
        seen["url"], seen["auth"], seen["body"] = req.full_url, req.get_header("Authorization"), json.loads(req.data)
        return Resp()

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    n = ResendEmailBackend().send_messages([EmailMessage("Your Flexa sign-in code", "ABCD-EFGH", "Flexa <no-reply@example.com>", ["me@example.com"])])
    assert n == 1
    assert seen["url"] == "https://api.resend.com/emails" and seen["auth"] == "Bearer re_test"
    assert seen["body"] == {"from": "Flexa <no-reply@example.com>", "to": ["me@example.com"], "subject": "Your Flexa sign-in code", "text": "ABCD-EFGH"}


def test_resend_backend_raises_when_sending_fails(settings, monkeypatch):
    import urllib.error
    import urllib.request

    from django.core.mail import EmailMessage

    from sync.email_backend import ResendEmailBackend

    settings.RESEND_API_KEY = "re_test"

    def boom(req, timeout):
        raise urllib.error.URLError("no network")

    monkeypatch.setattr(urllib.request, "urlopen", boom)
    with pytest.raises(RuntimeError):
        ResendEmailBackend().send_messages([EmailMessage("s", "b", "a@example.com", ["b@example.com"])])
    assert ResendEmailBackend(fail_silently=True).send_messages([EmailMessage("s", "b", "a@example.com", ["b@example.com"])]) == 0


@pytest.mark.django_db
def test_health_check_answers_any_host_over_plain_http(settings):
    settings.SECURE_SSL_REDIRECT = True
    r = Client().get("/api/ping", HTTP_HOST="10.0.0.7:10000")
    assert r.status_code == 200 and r.json() == {"ok": True}
    assert Client().get("/delete-account/", HTTP_HOST="10.0.0.7:10000").status_code == 400  # other pages still check the host


@pytest.mark.django_db
def test_default_render_entry_point_serves_the_app(monkeypatch):
    import importlib
    import sys

    monkeypatch.setenv("RUN_MIGRATIONS_ON_START", "0")
    sys.modules.pop("app", None)
    entry = importlib.import_module("app")
    from flexa_server.wsgi import application

    assert entry.app is application
