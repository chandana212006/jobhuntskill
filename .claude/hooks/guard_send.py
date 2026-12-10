"""PreToolUse hook: nothing leaves the machine without the user's approval.

- `python -m jobsys send <id>`: denied in dry-run (unless --dry-run) or if the draft breaks a limit;
  otherwise turned into a permission prompt ("ask") showing the exact recipient and text.
- Direct calls to mail APIs / SMTP from the shell are denied: sends must go through jobsys.
- MCP tools that send, reply, invite, post or message (Gmail, Calendar, Composio, LinkedIn...):
  denied in dry-run, otherwise a permission prompt showing the full tool input.
Fails closed: if anything goes wrong while checking a send, the send is denied.
"""
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path(__file__).resolve().parents[2])
sys.path.insert(0, str(ROOT))

SEND_CMD = re.compile(r"\bjobsys\b(?P<pre>(?:\s+--data\s+(?P<data>\"[^\"]+\"|\S+))?)\s+send\s+(?P<id>[A-Za-z0-9_-]+)(?P<rest>[^\n;&|]*)")
DIRECT_MAIL = re.compile(r"(gmail\.googleapis\.com|smtp\.|smtplib|messages/send|sendmail|Send-MailMessage|"
                         r"api\.linkedin\.com|composio\b.*\b(execute|send))", re.I)
MCP_SENDY = re.compile(r"(send|reply|forward|invite|post|message|publish|share|connect|create_event|insert_event|"
                       r"add_attendee|apply)", re.I)


def decide(decision: str, reason: str) -> None:
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": decision,
                                             "permissionDecisionReason": reason}}))
    sys.exit(0)


def dry_run(base: Path) -> bool:
    from jobsys import state
    return state.is_dry_run(base)


def check_jobsys_send(m: re.Match) -> None:
    from datetime import datetime
    from jobsys import outreach

    data = m.group("data")
    base = Path(data.strip('"')).resolve() if data else ROOT / "data"
    flagged_dry = "--dry-run" in (m.group("rest") or "")
    if flagged_dry:
        sys.exit(0)  # dry-run send only logs; normal permission rules apply
    if dry_run(base):
        decide("deny", "Dry run is ON: nothing may be sent. Re-run with --dry-run, or turn dry run off with the user's OK.")
    d = outreach.load_draft(m.group("id"), base)
    reasons = outreach.check_send(d, datetime.now().astimezone(), outreach.load_log(base), outreach.load_dnc(base))
    if reasons:
        decide("deny", "Send blocked by outreach rules:\n- " + "\n- ".join(reasons))
    body = d.get("body", "")
    decide("ask", "APPROVE THIS ONE SEND?\n"
                  f"To: {d.get('to_name', '')} <{d.get('to_email', '')}> (email {d.get('email_status')})\n"
                  f"Subject: {d.get('subject', '')}\n"
                  f"Attachments: {', '.join(d.get('attachments', [])) or 'none'}\n"
                  f"---\n{body}\n---\nDraft {d['id']} for job {d.get('job_id')}. Approval covers this item only.")


def main() -> None:
    try:
        ev = json.load(sys.stdin)
    except Exception:
        sys.exit(0)
    tool = ev.get("tool_name", "")
    ti = ev.get("tool_input", {}) or {}
    try:
        if tool in ("Bash", "PowerShell"):
            cmd = ti.get("command", "")
            m = SEND_CMD.search(cmd)
            if m:
                check_jobsys_send(m)
            if DIRECT_MAIL.search(cmd):
                decide("deny", "Direct mail/LinkedIn API calls are not allowed; send only via `python -m jobsys send <draft_id>`.")
            sys.exit(0)
        if tool.startswith("mcp__"):
            action = tool.split("__", 2)[-1]
            if MCP_SENDY.search(action) and not re.search(r"(draft|list|get|search|read|fetch)", action, re.I):
                if dry_run(ROOT / "data"):
                    decide("deny", f"Dry run is ON: {tool} would send/publish, so it is blocked.")
                shown = json.dumps(ti, indent=2, ensure_ascii=False)[:3000]
                decide("ask", f"APPROVE THIS ONE OUTGOING ACTION?\nTool: {tool}\n{shown}\nApproval covers this item only.")
    except SystemExit:
        raise
    except Exception as e:  # fail closed for anything that looked like a send
        decide("deny", f"Send guard could not verify this action ({type(e).__name__}: {e}); blocked.")
    sys.exit(0)


if __name__ == "__main__":
    main()
