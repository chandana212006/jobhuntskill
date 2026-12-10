import json
import os
import subprocess
import sys
from pathlib import Path

from jobsys import outreach
from jobsys.cli import main
from jobsys.tracker import COLUMNS, XlsxTracker

ROOT = Path(__file__).resolve().parent.parent
HOOKS = ROOT / ".claude" / "hooks"


def run_hook(name, tool, tool_input):
    ev = {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": tool_input}
    p = subprocess.run([sys.executable, str(HOOKS / name)], input=json.dumps(ev), capture_output=True, text=True,
                       env={**os.environ, "CLAUDE_PROJECT_DIR": str(ROOT)}, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)["hookSpecificOutput"]["permissionDecision"] if p.stdout.strip() else None


# ---- guard_secrets ----

def test_secrets_blocks_git_add_data_and_env():
    assert run_hook("guard_secrets.py", "Bash", {"command": "git add data/profile/skills.yaml"}) == "deny"
    assert run_hook("guard_secrets.py", "Bash", {"command": "git add .env"}) == "deny"
    assert run_hook("guard_secrets.py", "Bash", {"command": "git add -f data"}) == "deny"
    assert run_hook("guard_secrets.py", "Bash", {"command": "git add jobsys/scoring.py"}) is None


def test_secrets_blocks_reading_secret_files():
    assert run_hook("guard_secrets.py", "Read", {"file_path": "D:/x/.env"}) == "deny"
    assert run_hook("guard_secrets.py", "Read", {"file_path": "D:/x/data/gmail.token.json"}) == "deny"
    assert run_hook("guard_secrets.py", "Bash", {"command": "cat .env"}) == "deny"
    assert run_hook("guard_secrets.py", "Read", {"file_path": "D:/x/config.yaml"}) is None


def test_secrets_asks_before_push():
    assert run_hook("guard_secrets.py", "Bash", {"command": "git push origin main"}) == "ask"


# ---- guard_send ----

def _draft(tmp_path, **kw):
    d = {"kind": "hr_email", "channel": "email", "to_name": "A", "to_email": "a@acme.com", "email_status": "published",
         "job_id": "J1", "subject": "Hello", "body": "Hi A,\nbody"}
    d.update(kw)
    return outreach.save_draft(d, tmp_path)


def test_send_asks_user_with_exact_text(tmp_path):
    d = _draft(tmp_path)
    cmd = f'.venv/Scripts/python -m jobsys --data "{tmp_path}" send {d["id"]}'
    assert run_hook("guard_send.py", "Bash", {"command": cmd}) == "ask"


def test_send_denied_for_unverified_email(tmp_path):
    d = _draft(tmp_path, email_status="pattern")
    assert run_hook("guard_send.py", "Bash", {"command": f'python -m jobsys --data "{tmp_path}" send {d["id"]}'}) == "deny"


def test_send_denied_in_dry_run(tmp_path):
    d = _draft(tmp_path)
    (tmp_path / "state.json").write_text(json.dumps({"dry_run": True}))
    assert run_hook("guard_send.py", "Bash", {"command": f'python -m jobsys --data "{tmp_path}" send {d["id"]}'}) == "deny"
    # explicit --dry-run send only logs, so it passes through to normal permissions
    assert run_hook("guard_send.py", "Bash", {"command": f'python -m jobsys --data "{tmp_path}" send {d["id"]} --dry-run'}) is None


def test_send_missing_draft_fails_closed(tmp_path):
    assert run_hook("guard_send.py", "Bash", {"command": f'python -m jobsys --data "{tmp_path}" send DNOPE'}) == "deny"


def test_direct_mail_api_denied():
    assert run_hook("guard_send.py", "Bash", {"command": "curl https://gmail.googleapis.com/gmail/v1/users/me/messages/send"}) == "deny"


def test_mcp_send_asks_and_reads_pass():
    assert run_hook("guard_send.py", "mcp__gmail__send_email", {"to": "x@y.com", "body": "hi"}) == "ask"
    assert run_hook("guard_send.py", "mcp__gmail__create_draft", {"to": "x@y.com"}) is None
    assert run_hook("guard_send.py", "mcp__gmail__search_threads", {"q": "x"}) is None


# ---- tracker ----

def test_tracker_upsert_preserves_user_columns(tmp_path):
    t = XlsxTracker(tmp_path / "t.xlsx")
    job = {"id": "J1", "company": "Acme", "role": "SE", "sources": ["lever"], "match": 80, "priority": 70, "tier": "P2"}
    t.upsert_jobs([job])
    t.update_fields("J1", {"Application status": "Applied"})
    t.upsert_jobs([{**job, "priority": 72}])
    rows = t.read_jobs()
    assert len(rows) == 1
    assert rows[0]["Application status"] == "Applied" and rows[0]["Priority score"] == 72
    assert list(rows[0].keys()) == COLUMNS
    t.add_rejected([{"id": "J9", "company": "B", "role": "x", "reject_reason": "night shifts (dealbreaker)"}])
    t.add_rejected([{"id": "J9", "company": "B", "role": "x", "reject_reason": "dup"}])


# ---- CLI end to end on sample data ----

def test_cli_score_samples(tmp_path, capsys):
    out = tmp_path / "scored.json"
    rc = main(["--data", str(ROOT / "samples" / "data"), "score", str(ROOT / "samples" / "jobs.json"),
               "--today", "2026-12-10", "--out", str(out)])
    assert rc == 0
    jobs = json.loads(out.read_text(encoding="utf-8"))
    assert len(jobs) == 4  # two Acme listings merged
    acme = jobs[0]
    assert acme["company"].startswith("Acme") and acme["tier"] == "P1" and acme["sources"] == ["greenhouse", "naukri-alert-email"]
    delta = next(j for j in jobs if j["company"] == "Delta Startups")
    assert delta["tier"] == "REVIEW" and any("SCAM?" in f for f in delta["flags"])
    gamma = next(j for j in jobs if j["company"] == "Gamma Health")
    assert gamma["freshness"] == 25 and gamma["tier"] == "P4"
