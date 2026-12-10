"""Rule-based scam red flags. Flags are shown to the user; they never auto-reject on their own."""
from __future__ import annotations

import re

from jobsys import load_config


def flags(job: dict, cfg: dict | None = None, market_max_ctc_lpa: float | None = None) -> list[str]:
    """Return human-readable red flags for a job dict.

    Uses: description, recruiter_email, ctc_max_lpa (number, optional).
    market_max_ctc_lpa: a researched upper bound for this role/level; pay above 2x it is flagged.
    """
    c = (cfg or load_config())["scam"]
    text = " ".join(str(job.get(k, "")) for k in ("description", "role", "notes")).lower()
    out: list[str] = []
    for p in c["fee_phrases"]:
        if p in text:
            out.append(f"asks for money: '{p}'")
    for p in c["other_phrases"]:
        if p in text:
            out.append(f"suspicious wording: '{p}'")
    email = (job.get("recruiter_email") or "").lower()
    m = re.search(r"@([\w.-]+)$", email)
    if m and m.group(1) in c["personal_email_domains"]:
        out.append(f"recruiter uses a personal email domain ({m.group(1)})")
    ctc = job.get("ctc_max_lpa")
    if ctc is not None and market_max_ctc_lpa:
        if float(ctc) > 2 * market_max_ctc_lpa:
            out.append(f"pay {ctc} LPA is over 2x the researched market maximum ({market_max_ctc_lpa} LPA)")
    return out
