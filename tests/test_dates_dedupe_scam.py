from datetime import date, datetime
from zoneinfo import ZoneInfo

from jobsys import dates, dedupe, scam

TODAY = date(2026, 12, 10)  # a Thursday


def test_parse_iso_and_relative():
    assert dates.parse_posted("2026-12-01", TODAY) == (date(2026, 12, 1), [])
    assert dates.parse_posted("2026-12-01T09:30:00Z", TODAY)[0] == date(2026, 12, 1)
    assert dates.parse_posted("today", TODAY)[0] == TODAY
    assert dates.parse_posted("5 hours ago", TODAY)[0] == TODAY
    assert dates.parse_posted("3 days ago", TODAY)[0] == date(2026, 12, 7)
    assert dates.parse_posted("2 weeks ago", TODAY)[0] == date(2026, 11, 26)


def test_parse_open_ended_is_flagged():
    d, flags = dates.parse_posted("30+ days ago", TODAY)
    assert d == date(2026, 11, 10) and flags


def test_parse_unknown():
    assert dates.parse_posted(None, TODAY) == (None, [])
    d, flags = dates.parse_posted("sometime", TODAY)
    assert d is None and flags


def test_age():
    assert dates.age_in_days(date(2026, 12, 3), TODAY) == 7
    assert dates.age_in_days(None, TODAY) is None


def test_working_days():
    assert dates.add_working_days(TODAY, 4) == date(2026, 12, 16)  # Thu + 4 working days -> Wed
    assert dates.working_days_between(date(2026, 12, 4), TODAY) == 4  # Fri -> Thu: Mon..Thu
    assert dates.working_days_between(TODAY, TODAY) == 0


def test_send_window(cfg):
    ist = ZoneInfo("Asia/Kolkata")
    # Thursday 09:00 IST is inside the window -> now
    now = datetime(2026, 12, 10, 9, 0, tzinfo=ist)
    assert dates.next_send_window(now, "Asia/Kolkata", cfg) == now
    # Thursday 12:00 -> next Tuesday 08:30
    nxt = dates.next_send_window(datetime(2026, 12, 10, 12, 0, tzinfo=ist), "Asia/Kolkata", cfg)
    assert (nxt.date(), nxt.hour, nxt.minute) == (date(2026, 12, 15), 8, 30)
    # recipient in London: computed in London time
    lon = dates.next_send_window(datetime(2026, 12, 10, 12, 0, tzinfo=ist), "Europe/London", cfg)
    assert lon.tzinfo.key == "Europe/London" and lon.hour == 8 and lon.minute == 30


def test_dedupe_merges_across_sources():
    jobs = [
        {"company": "Acme Analytics Pvt Ltd", "role": "Sr. SDE", "location": "Bengaluru, India", "source": "greenhouse",
         "apply_url": "https://www.boards.example.com/a/1?utm_source=li"},
        {"company": "ACME Analytics", "role": "Senior Software Development Engineer", "location": "Bangalore", "source": "naukri",
         "posted_date": "2026-12-01"},
        {"company": "Other", "role": "x", "source": "lever", "apply_url": "https://boards.example.com/a/1"},  # same URL
        {"company": "Acme Analytics", "role": "SDE II", "location": "Bangalore", "source": "lever"},
    ]
    out = dedupe.dedupe(jobs)
    assert len(out) == 2
    assert out[0]["sources"] == ["greenhouse", "naukri", "lever"]
    assert out[0]["posted_date"] == "2026-12-01"
    assert out[0]["id"].startswith("J")


def test_dedupe_keeps_different_levels():
    a = dedupe.job_key({"company": "X", "role": "SDE I", "location": "Pune"})
    b = dedupe.job_key({"company": "X", "role": "SDE II", "location": "Pune"})
    assert a != b


def test_canonical_url_strips_tracking():
    assert dedupe.canonical_url("https://WWW.Ex.com/jobs/1/?utm_source=x&gh_jid=55") == "https://ex.com/jobs/1?gh_jid=55"


def test_scam_flags(cfg):
    f = scam.flags({"description": "Pay a Registration Fee to join", "recruiter_email": "boss@gmail.com", "ctc_max_lpa": 60},
                   cfg, market_max_ctc_lpa=12)
    assert len(f) == 3
    assert scam.flags({"description": "Normal job", "recruiter_email": "hr@acme.com"}, cfg) == []
