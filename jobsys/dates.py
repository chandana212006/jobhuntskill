"""Date helpers: parse posting dates, compute age, working days, send windows."""
from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from jobsys import load_config

_DAYS = {"Mon": 0, "Tue": 1, "Wed": 2, "Thu": 3, "Fri": 4, "Sat": 5, "Sun": 6}


def parse_posted(text: str | None, today: date) -> tuple[date | None, list[str]]:
    """Parse ISO dates and relative strings ('today', '3 days ago', '30+ days ago', '2 weeks ago').

    Returns (date or None, flags). Open-ended values like '30+ days' are flagged as lower bounds.
    """
    if not text:
        return None, []
    raw = text.strip()
    s = raw.lower()
    try:  # ISO date or datetime, e.g. 2026-12-01 or 2026-12-01T09:30:00Z
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).date(), []
    except ValueError:
        pass
    for fmt in ("%d %b %Y", "%d %B %Y", "%b %d, %Y", "%B %d, %Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(raw, fmt).date(), []
        except ValueError:
            pass
    if s in ("today", "just now", "just posted") or re.fullmatch(r"\d+\s*(hours?|hrs?|minutes?|mins?)\s*ago", s):
        return today, []
    if s == "yesterday":
        return today - timedelta(days=1), []
    m = re.fullmatch(r"(\d+)\s*(\+)?\s*(days?|d|weeks?|w|months?|mo)\s*ago", s)
    if m:
        n = int(m.group(1))
        unit = m.group(3)
        days = n * (7 if unit.startswith("w") else 30 if unit.startswith("mo") else 1)
        flags = [f"posted date is a lower bound ('{text}')"] if m.group(2) else []
        return today - timedelta(days=days), flags
    return None, [f"could not parse posted date '{text}'"]


def age_in_days(posted: date | None, today: date) -> int | None:
    return None if posted is None else max(0, (today - posted).days)


def add_working_days(start: date, n: int, holidays: set[date] | None = None) -> date:
    holidays = holidays or set()
    d = start
    while n > 0:
        d += timedelta(days=1)
        if d.weekday() < 5 and d not in holidays:
            n -= 1
    return d


def working_days_between(a: date, b: date, holidays: set[date] | None = None) -> int:
    """Working days after a up to and including b."""
    holidays = holidays or set()
    if b <= a:
        return 0
    return sum(1 for i in range(1, (b - a).days + 1)
               if (a + timedelta(days=i)).weekday() < 5 and (a + timedelta(days=i)) not in holidays)


def next_send_window(now: datetime, recipient_tz: str | None, cfg: dict | None = None) -> datetime:
    """Next moment inside the configured send window in the recipient's time zone (aware datetime).

    If recipient_tz is unknown, the user's own time zone is used.
    """
    cfg = cfg or load_config()
    win = cfg["outreach"]["send_window"]
    tz = ZoneInfo(recipient_tz or cfg["timezone"])
    days = {_DAYS[d] for d in win["days"]}
    start = time.fromisoformat(win["start"])
    end = time.fromisoformat(win["end"])
    local = now.astimezone(tz)
    for i in range(0, 8):
        d = local.date() + timedelta(days=i)
        if d.weekday() not in days:
            continue
        s = datetime.combine(d, start, tz)
        e = datetime.combine(d, end, tz)
        if local < s:
            return s
        if s <= local < e:
            return local
    raise RuntimeError("send window config has no valid days")
