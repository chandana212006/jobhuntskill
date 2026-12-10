"""Drafts, send log and outreach limits.

Every outgoing item is a draft file in data/outreach/drafts/<id>.json. Sending is only ever done by
`python -m jobsys send <id>`, which re-checks these limits; the guard hook shows the draft to the
user as a permission prompt before that command can run.
"""
from __future__ import annotations

import hashlib
import json
import re
import uuid
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from jobsys import DATA, load_config
from jobsys.dates import working_days_between

COLD_KINDS = {"hr_email", "recruiter_email", "founder_email", "referral_request", "cold_email"}
FOLLOWUP_KINDS = {"followup"}
EMAIL_OK_STATUS = {"published", "verified"}  # never send to pattern-guessed / unverified addresses


def _dir(base: Path | None) -> Path:
    return (base or DATA) / "outreach"


def person_key(d: dict) -> str:
    return (d.get("to_email") or d.get("to_profile_url") or d.get("to_name") or "").strip().lower()


def body_hash(body: str) -> str:
    """Hash of the body with greeting line and whitespace normalised, to catch mass identical messages."""
    lines = [l for l in body.strip().splitlines() if l.strip()]
    if lines and re.match(r"^(hi|hello|dear|hey)\b", lines[0].strip(), re.I):
        lines = lines[1:]
    norm = re.sub(r"\s+", " ", " ".join(lines)).strip().lower()
    return hashlib.sha256(norm.encode()).hexdigest()


# ---------- storage ----------

def save_draft(d: dict, base: Path | None = None) -> dict:
    d = dict(d)
    d.setdefault("id", "D" + uuid.uuid4().hex[:8].upper())
    d.setdefault("status", "draft")
    d.setdefault("created_at", datetime.now().isoformat(timespec="seconds"))
    p = _dir(base) / "drafts"
    p.mkdir(parents=True, exist_ok=True)
    (p / f"{d['id']}.json").write_text(json.dumps(d, indent=2, ensure_ascii=False), encoding="utf-8")
    return d


def load_draft(draft_id: str, base: Path | None = None) -> dict:
    if not re.fullmatch(r"[A-Za-z0-9_-]+", draft_id):
        raise ValueError("bad draft id")
    return json.loads((_dir(base) / "drafts" / f"{draft_id}.json").read_text(encoding="utf-8"))


def load_log(base: Path | None = None) -> list[dict]:
    p = _dir(base) / "log.jsonl"
    if not p.exists():
        return []
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]


def append_log(event: dict, base: Path | None = None) -> None:
    p = _dir(base)
    p.mkdir(parents=True, exist_ok=True)
    event = {"ts": datetime.now().astimezone().isoformat(timespec="seconds"), **event}
    with open(p / "log.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(event, ensure_ascii=False) + "\n")


def load_dnc(base: Path | None = None) -> set[str]:
    p = _dir(base) / "do_not_contact.json"
    return set(json.loads(p.read_text(encoding="utf-8"))) if p.exists() else set()


def add_dnc(person: str, base: Path | None = None) -> None:
    s = load_dnc(base) | {person.strip().lower()}
    p = _dir(base)
    p.mkdir(parents=True, exist_ok=True)
    (p / "do_not_contact.json").write_text(json.dumps(sorted(s), indent=2), encoding="utf-8")


# ---------- limits ----------

def _local_date(ts: str, tz: str) -> date:
    return datetime.fromisoformat(ts).astimezone(ZoneInfo(tz)).date()


def check_send(d: dict, now: datetime, log: list[dict], dnc: set[str], cfg: dict | None = None) -> list[str]:
    """Return reasons this draft must NOT be sent now (empty list = allowed)."""
    cfg = cfg or load_config()
    oc = cfg["outreach"]
    tz = cfg["timezone"]
    today = now.astimezone(ZoneInfo(tz)).date()
    who = person_key(d)
    kind = d.get("kind", "")
    channel = d.get("channel", "email")
    reasons: list[str] = []

    if d.get("status") in ("sent", "skipped"):
        reasons.append(f"draft already {d['status']}")
    if who in dnc:
        reasons.append("recipient is on the do-not-contact list")
    mine = [e for e in log if e.get("person") == who]
    if any(e.get("event") == "reply" for e in mine):
        reasons.append("recipient has replied - stop automated outreach and handle the reply by hand")

    if channel == "email":
        if not d.get("to_email"):
            reasons.append("no email address")
        elif d.get("email_status") not in EMAIL_OK_STATUS:
            reasons.append(f"email status is '{d.get('email_status', 'unknown')}' - only published or verified addresses")
    if kind == "linkedin_note" and len(d.get("body", "")) > oc["linkedin_note_max_chars"]:
        reasons.append(f"LinkedIn note is {len(d['body'])} chars (max {oc['linkedin_note_max_chars']})")

    sent = [e for e in log if e.get("event") == "sent"]
    if kind in COLD_KINDS:
        today_cold = [e for e in sent if e.get("kind") in COLD_KINDS and e.get("channel", "email") == "email"
                      and _local_date(e["ts"], tz) == today]
        if channel == "email" and len(today_cold) >= oc["max_cold_emails_per_day"]:
            reasons.append(f"daily cap reached ({oc['max_cold_emails_per_day']} cold emails today)")
        if any(e.get("kind") in COLD_KINDS and e.get("job_id") == d.get("job_id") for e in mine
               if e.get("event") == "sent"):
            reasons.append("already contacted this person about this job - use a follow-up instead")

    if kind in FOLLOWUP_KINDS:
        prior = sorted((e for e in mine if e.get("event") == "sent" and e.get("job_id") == d.get("job_id")),
                       key=lambda e: e["ts"])
        n_follow = sum(1 for e in prior if e.get("kind") in FOLLOWUP_KINDS)
        if not prior:
            reasons.append("follow-up with no earlier message")
        elif n_follow >= oc["max_followups"]:
            reasons.append(f"already sent {n_follow} follow-ups (max {oc['max_followups']})")
        else:
            gap = working_days_between(_local_date(prior[-1]["ts"], tz), today)
            if gap < oc["followup_gap_working_days"][0]:
                reasons.append(f"only {gap} working days since last message (min {oc['followup_gap_working_days'][0]})")

    h = body_hash(d.get("body", ""))
    if any(e.get("body_hash") == h and e.get("person") != who for e in sent):
        reasons.append("identical message already sent to someone else - personalise it")
    return reasons


def followups_due(today: date, log: list[dict], dnc: set[str], cfg: dict | None = None) -> list[dict]:
    """People whose last message is >= min gap working days old, with no reply and follow-ups left."""
    cfg = cfg or load_config()
    oc = cfg["outreach"]
    tz = cfg["timezone"]
    threads: dict[tuple, list[dict]] = {}
    for e in log:
        threads.setdefault((e.get("person"), e.get("job_id")), []).append(e)
    due = []
    for (who, job), evs in threads.items():
        if who in dnc or any(e.get("event") == "reply" for e in log if e.get("person") == who):
            continue
        sent = sorted((e for e in evs if e.get("event") in ("sent", "manual_sent")), key=lambda e: e["ts"])
        if not sent:
            continue
        n_follow = sum(1 for e in sent if e.get("kind") in FOLLOWUP_KINDS)
        if n_follow >= oc["max_followups"]:
            continue
        gap = working_days_between(_local_date(sent[-1]["ts"], tz), today)
        lo, hi = oc["followup_gap_working_days"]
        if gap >= lo:
            due.append({"person": who, "job_id": job, "working_days_since": gap, "followups_sent": n_follow,
                        "overdue": gap > hi, "channel": sent[-1].get("channel", "email")})
    return sorted(due, key=lambda x: -x["working_days_since"])
