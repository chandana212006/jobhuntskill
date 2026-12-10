"""PreToolUse hook: keep personal data and secrets out of git and out of the transcript.

- Deny `git add` of data/, .env, token/credential files, and forced adds (`git add -f`).
- Ask before `git push` (user asked not to push yet).
- Deny reading or printing .env, *.token.json, client_secret*.json, credentials*.json.
"""
import json
import re
import sys

SECRET_FILE = re.compile(r"(^|[\\/\s\"'])(\.env(\.[\w-]+)?|[\w.-]*\.token\.json|client_secret[\w.-]*\.json|credentials[\w.-]*\.json)\b", re.I)
GIT_ADD = re.compile(r"\bgit\s+add\b([^\n;&|]*)")
PRINTERS = re.compile(r"\b(cat|type|more|less|head|tail|Get-Content|gc|bat|sed|awk|grep|rg|Select-String|echo|printenv|env|set)\b", re.I)


def decide(decision: str, reason: str) -> None:
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": decision,
                                             "permissionDecisionReason": reason}}))
    sys.exit(0)


def main() -> None:
    try:
        ev = json.load(sys.stdin)
    except Exception:
        sys.exit(0)
    tool = ev.get("tool_name", "")
    ti = ev.get("tool_input", {}) or {}

    if tool in ("Read", "Edit", "Write", "NotebookEdit"):
        path = ti.get("file_path", "") or ti.get("notebook_path", "")
        if SECRET_FILE.search(" " + path):
            decide("deny", "Secret files (.env, tokens, OAuth client files) are never read or written by Claude. "
                           "Ask the user to edit them directly.")
        sys.exit(0)

    if tool in ("Bash", "PowerShell"):
        cmd = ti.get("command", "")
        for m in GIT_ADD.finditer(cmd):
            args = m.group(1)
            if re.search(r"(^|\s)(-f|--force)\b", args):
                decide("deny", "Forced git add is blocked (it would bypass .gitignore for data/ or secrets).")
            if re.search(r"(^|[\s\"'/\\])data([/\\]|\s|$)", args) or SECRET_FILE.search(" " + args):
                decide("deny", "data/ and secret files must never be committed.")
        if re.search(r"\bgit\s+push\b", cmd):
            decide("ask", "The user asked not to push to git yet. Push anyway?")
        if PRINTERS.search(cmd) and SECRET_FILE.search(" " + cmd):
            decide("deny", "Printing secret files is blocked.")
        if re.search(r"\b(printenv|Get-ChildItem\s+env:|gci\s+env:|\$env:\w*(KEY|TOKEN|SECRET))", cmd, re.I):
            decide("deny", "Printing environment secrets is blocked.")
    sys.exit(0)


if __name__ == "__main__":
    main()
