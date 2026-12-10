import pytest

from jobsys.scoring import Requirement, freshness, job_referral, match, priority, referral, score_job, sort_key


# ---- Freshness: spec values ----

@pytest.mark.parametrize("age,expected", [(0, 100), (7, 50), (14, 25), (30, 5), (31, 5), (400, 5)])
def test_freshness_spec_points(cfg, age, expected):
    f, flags = freshness(age, cfg)
    assert f == pytest.approx(expected)
    assert flags == []


def test_freshness_same_day_is_100(cfg):
    assert freshness(0, cfg)[0] == 100


def test_freshness_30_days_is_exactly_floor(cfg):
    # raw formula gives 5.13 at day 30; spec says 30+ days = 5
    assert freshness(30, cfg)[0] == 5


def test_freshness_floor_before_30_days(cfg):
    assert freshness(29, cfg)[0] == pytest.approx(100 * 0.5 ** (29 / 7))
    assert freshness(29, cfg)[0] > 5


def test_freshness_unknown_date_is_25_and_flagged(cfg):
    f, flags = freshness(None, cfg)
    assert f == 25
    assert flags and "unknown" in flags[0]


def test_freshness_future_date_treated_as_today(cfg):
    assert freshness(-2, cfg)[0] == 100


# ---- Match ----

def test_match_full(cfg):
    r = match([Requirement("Python"), Requirement("SQL", required=False)], {"Python": 3, "SQL": 2}, cfg)
    assert r.score == 100
    assert r.missing == []


def test_match_weights_and_partial_credit(cfg):
    # required Python needed 2, I have 1 -> credit .5 (w3); preferred Docker I have 2 -> 1 (w1)
    r = match([Requirement("Python"), Requirement("Docker", required=False)], {"Python": 1, "Docker": 2}, cfg)
    assert r.score == pytest.approx(100 * (3 * 0.5 + 1 * 1) / 4)
    assert r.missing == ["Python (1/2)"]


def test_match_needed_level_above_default(cfg):
    r = match([Requirement("Python", level=4)], {"Python": 3}, cfg)
    assert r.score == pytest.approx(75)


def test_match_synonyms_count_once(cfg):
    r = match([Requirement("JS"), Requirement("JavaScript", required=False)], {"javascript": 2}, cfg)
    assert r.score == 100
    assert r.matched == ["JavaScript"]


def test_match_synonym_in_profile(cfg):
    r = match([Requirement("Kubernetes")], {"k8s": 2}, cfg)
    assert r.score == 100


def test_match_no_skills_listed_is_unknown_and_flagged(cfg):
    r = match([], {"Python": 3}, cfg)
    assert r.score is None
    assert r.flags


# ---- Priority & tiers ----

def test_priority_formula_and_ceil(cfg):
    p, _ = priority(60, 50, cfg)  # 0.65*60 + 0.35*50 = 56.5 -> 57
    assert p == 57


def test_priority_ceil_bumps_tier(cfg):
    # 0.65*m + 0.35*f = 74.5 -> ceil 75 -> P1
    p, tier = priority(80, (74.5 - 52) / 0.35, cfg)
    assert p == 75 and tier == "P1"


def test_priority_float_noise_does_not_bump(cfg):
    p, tier = priority(100, 100, cfg)
    assert p == 100 and tier == "P1"
    p, _ = priority(60, 60, cfg)  # 60.000000000000014 in float
    assert p == 60


@pytest.mark.parametrize("m,f,tier", [(100, 100, "P1"), (70, 30, "P2"), (50, 25, "P3"), (30, 5, "P4")])
def test_tiers(cfg, m, f, tier):
    assert priority(m, f, cfg)[1] == tier


def test_low_match_is_p4_even_if_fresh(cfg):
    p, tier = priority(20, 100, cfg)  # P = 48 would be P3, but M <= 20
    assert p == 48 and tier == "P4"
    assert priority(15, 100, cfg)[1] == "P4"
    assert priority(21, 100, cfg)[1] == "P3"


def test_unknown_match_is_review(cfg):
    assert priority(None, 100, cfg) == (None, "REVIEW")


# ---- Referral ----

def test_referral_formula(cfg):
    assert referral("first", "verified", 1, 1, cfg) == 100
    assert referral("none", "none", 0, 0, cfg) == 0
    assert referral("second", "pattern", 0.5, 0, cfg) == 39  # 21 + 7.5 + 10 = 38.5 -> half-up
    assert referral("alumni", "published", 0, 1, cfg) == 59  # 14 + 25 + 20


def test_referral_clamps_inputs(cfg):
    assert referral("first", "verified", 5, -1, cfg) == 35 + 25 + 20


def test_job_referral_takes_best_contact(cfg):
    cs = [{"connection": "none", "contact": "none"}, {"connection": "first", "contact": "none"}]
    assert job_referral(cs, cfg) == 35
    assert job_referral([], cfg) == 0


# ---- Whole job & sorting ----

def test_score_job_same_day_strong_match(cfg):
    job = {"requirements": [{"skill": "Python"}, {"skill": "SQL", "required": False}]}
    s = score_job(job, {"Python": 3, "SQL": 2}, 0, cfg)
    assert (s["match"], s["freshness"], s["priority"], s["tier"]) == (100, 100, 100, "P1")


def test_score_job_30_day_old(cfg):
    s = score_job({"requirements": [{"skill": "Python"}]}, {"Python": 2}, 30, cfg)
    assert s["freshness"] == 5 and s["priority"] == 67 and s["tier"] == "P2"  # 65 + 1.75 -> 67


def test_score_job_unknown_date(cfg):
    s = score_job({"requirements": [{"skill": "Python"}]}, {"Python": 2}, None, cfg)
    assert s["freshness"] == 25 and s["priority"] == 74 and s["tier"] == "P2"  # 65 + 8.75 -> 74
    assert any("unknown" in f for f in s["flags"])


def test_score_job_low_match(cfg):
    s = score_job({"requirements": [{"skill": "Rust"}, {"skill": "Go"}]}, {"Python": 4}, 0, cfg)
    assert s["match"] == 0 and s["tier"] == "P4"


def test_sort_by_priority_then_closing_date():
    jobs = [{"priority": 60, "closing_date": "2026-12-30"}, {"priority": None}, {"priority": 60, "closing_date": "2026-12-15"},
            {"priority": 80}, {"priority": 60}]
    out = sorted(jobs, key=sort_key)
    assert [j.get("priority") for j in out] == [80, 60, 60, 60, None]
    assert out[1]["closing_date"] == "2026-12-15" and out[2]["closing_date"] == "2026-12-30" and "closing_date" not in out[3]
