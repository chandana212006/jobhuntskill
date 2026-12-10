from datetime import date, datetime
from zoneinfo import ZoneInfo

from jobsys import outreach

IST = ZoneInfo("Asia/Kolkata")
NOW = datetime(2026, 12, 10, 9, 30, tzinfo=IST)  # Thursday


def draft(**kw):
    d = {"id": "D1", "kind": "hr_email", "channel": "email", "to_name": "A", "to_email": "a@acme.com",
         "email_status": "published", "job_id": "J1", "subject": "s", "body": "Hi A,\nunique body for A"}
    d.update(kw)
    return d


def sent(person, kind="hr_email", job="J1", ts="2026-12-10T08:00:00+05:30", body_hash="x"):
    return {"event": "sent", "person": person, "kind": kind, "job_id": job, "channel": "email", "ts": ts, "body_hash": body_hash}


def test_ok(cfg):
    assert outreach.check_send(draft(), NOW, [], set(), cfg) == []


def test_unverified_email_blocked(cfg):
    assert outreach.check_send(draft(email_status="pattern"), NOW, [], set(), cfg)
    assert outreach.check_send(draft(email_status="verified"), NOW, [], set(), cfg) == []


def test_daily_cap(cfg):
    log = [sent(f"p{i}@x.com") for i in range(10)]
    r = outreach.check_send(draft(), NOW, log, set(), cfg)
    assert any("daily cap" in x for x in r)
    log_yesterday = [sent(f"p{i}@x.com", ts="2026-12-09T10:00:00+05:30") for i in range(10)]
    assert outreach.check_send(draft(), NOW, log_yesterday, set(), cfg) == []


def test_stop_on_reply_and_dnc(cfg):
    log = [{"event": "reply", "person": "a@acme.com", "ts": "2026-12-09T10:00:00+05:30"}]
    assert any("replied" in x for x in outreach.check_send(draft(), NOW, log, set(), cfg))
    assert any("do-not-contact" in x for x in outreach.check_send(draft(), NOW, [], {"a@acme.com"}, cfg))


def test_no_duplicate_cold_email(cfg):
    log = [sent("a@acme.com", ts="2026-12-01T10:00:00+05:30")]
    assert any("already contacted" in x for x in outreach.check_send(draft(), NOW, log, set(), cfg))


def test_followup_spacing_and_max(cfg):
    fu = draft(kind="followup", body="Hi A,\nfollowing up")
    # last message 3 working days ago (Mon) -> too soon
    log = [sent("a@acme.com", ts="2026-12-07T10:00:00+05:30")]
    assert any("working days" in x for x in outreach.check_send(fu, NOW, log, set(), cfg))
    # 4 working days ago (Fri 4th) -> ok
    log = [sent("a@acme.com", ts="2026-12-04T10:00:00+05:30")]
    assert outreach.check_send(fu, NOW, log, set(), cfg) == []
    # already 2 follow-ups
    log = [sent("a@acme.com", ts="2026-11-10T10:00:00+05:30"), sent("a@acme.com", "followup", ts="2026-11-17T10:00:00+05:30"),
           sent("a@acme.com", "followup", ts="2026-11-24T10:00:00+05:30")]
    assert any("follow-ups" in x for x in outreach.check_send(fu, NOW, log, set(), cfg))


def test_identical_message_blocked(cfg):
    d = draft()
    log = [sent("b@acme.com", job="J2", body_hash=outreach.body_hash("Hello B,\nunique body for A"))]
    assert any("identical" in x for x in outreach.check_send(d, NOW, log, set(), cfg))


def test_linkedin_note_length(cfg):
    d = draft(channel="linkedin", kind="linkedin_note", to_email=None, body="x" * 201)
    assert any("chars" in x for x in outreach.check_send(d, NOW, [], set(), cfg))


def test_followups_due(cfg):
    log = [sent("a@acme.com", ts="2026-12-04T10:00:00+05:30"),
           sent("b@acme.com", ts="2026-12-09T10:00:00+05:30"),
           sent("c@acme.com", ts="2026-12-01T10:00:00+05:30"), {"event": "reply", "person": "c@acme.com", "ts": "2026-12-02T10:00:00+05:30"}]
    due = outreach.followups_due(date(2026, 12, 10), log, set(), cfg)
    assert [d["person"] for d in due] == ["a@acme.com"]


def test_draft_roundtrip(tmp_path):
    d = outreach.save_draft({"kind": "hr_email", "body": "x"}, tmp_path)
    assert outreach.load_draft(d["id"], tmp_path)["body"] == "x"
