"""Priority and referral scoring. Pure functions; weights come from config.yaml."""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from jobsys import load_config
from jobsys.taxonomy import canonical, _key


def _cfg(cfg: dict | None) -> dict:
    return (cfg or load_config())["scoring"]


# ---------- Freshness ----------

def freshness(age_days: float | None, cfg: dict | None = None) -> tuple[float, list[str]]:
    """F = max(floor, 100 * 0.5^(age/half_life)); age >= floor_from_day -> floor; unknown -> 25 + flag."""
    c = _cfg(cfg)["freshness"]
    if age_days is None:
        return float(c["unknown_date"]), ["posting date unknown"]
    age = max(0.0, float(age_days))
    if age >= c["floor_from_day"]:
        return float(c["floor"]), []
    return max(float(c["floor"]), 100.0 * 0.5 ** (age / c["half_life_days"])), []


# ---------- Match ----------

@dataclass
class Requirement:
    skill: str
    required: bool = True
    level: int | None = None  # needed level; None -> default (2)


def _my_level(skill: str, my_levels: dict[str, int]) -> int:
    k = _key(canonical(skill))
    for name, lvl in my_levels.items():
        if _key(canonical(name)) == k:
            return int(lvl or 0)
    return 0


@dataclass
class MatchResult:
    score: float | None
    matched: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)


def match(reqs: list[Requirement], my_levels: dict[str, int], cfg: dict | None = None) -> MatchResult:
    """M = 100 * sum(w * min(1, mine/needed)) / sum(w). Synonyms merged (required wins, higher level wins)."""
    c = _cfg(cfg)["match"]
    merged: dict[str, Requirement] = {}
    for r in reqs:
        name = canonical(r.skill)
        k = _key(name)
        needed = r.level if r.level is not None else c["default_needed_level"]
        if k in merged:
            prev = merged[k]
            prev.required = prev.required or r.required
            prev.level = max(prev.level, needed)
        else:
            merged[k] = Requirement(name, r.required, needed)

    if not merged:
        return MatchResult(None, flags=["no skills listed in posting - review manually"])

    num = den = 0.0
    res = MatchResult(None)
    for r in merged.values():
        w = c["required_weight"] if r.required else c["preferred_weight"]
        mine = _my_level(r.skill, my_levels)
        credit = min(1.0, mine / r.level) if r.level > 0 else 1.0
        num += w * credit
        den += w
        if credit >= 1.0:
            res.matched.append(r.skill)
        elif mine == 0:
            res.missing.append(r.skill)
        else:  # partially met: show my level vs needed
            res.missing.append(f"{r.skill} ({mine}/{r.level})")
    res.score = 100.0 * num / den
    return res


# ---------- Priority ----------

def priority(m: float | None, f: float, cfg: dict | None = None) -> tuple[int | None, str]:
    """P = ceil(0.65*M + 0.35*F); tier from config; M <= cap -> P4; M unknown -> (None, 'REVIEW')."""
    c = _cfg(cfg)
    if m is None:
        return None, "REVIEW"
    pc = c["priority"]
    raw = pc["match_weight"] * m + pc["freshness_weight"] * f
    p = math.ceil(round(raw, 6))  # round first so float noise (74.0000000001) doesn't bump a tier
    if m <= c["low_match_cap"]:
        return p, "P4"
    for tier in ("P1", "P2", "P3"):
        if p >= c["tiers"][tier]:
            return p, tier
    return p, "P4"


def sort_key(job: dict):
    """Sort by P desc (unscored last), then closing date asc (unknown last)."""
    p = job.get("priority")
    closing = job.get("closing_date") or "9999-12-31"
    return (p is None, -(p or 0), closing)


# ---------- Referral ----------

def referral(connection: str, contact: str, common_ground: float, hiring_signal: float,
             cfg: dict | None = None) -> int:
    """R = 35*connection + 25*contact + 20*common_ground + 20*hiring_signal (inputs 0..1)."""
    c = _cfg(cfg)["referral"]
    w = c["weights"]
    conn = c["connection"][connection]
    cont = c["contact"][contact]
    cg = min(1.0, max(0.0, float(common_ground)))
    hs = min(1.0, max(0.0, float(hiring_signal)))
    raw = w["connection"] * conn + w["contact"] * cont + w["common_ground"] * cg + w["hiring_signal"] * hs
    return math.floor(round(raw, 6) + 0.5)  # half-up (Python's round() is half-to-even)


def job_referral(contacts: list[dict], cfg: dict | None = None) -> int:
    """A job's referral score is its best contact's score (0 if none)."""
    scores = [referral(c["connection"], c["contact"], c.get("common_ground", 0), c.get("hiring_signal", 0), cfg)
              for c in contacts]
    return max(scores, default=0)


# ---------- Whole job ----------

def score_job(job: dict, my_levels: dict[str, int], age_days: float | None, cfg: dict | None = None) -> dict:
    """job['requirements'] = [{skill, required, level?}]; returns scoring fields to merge into the job."""
    reqs = [Requirement(r["skill"], r.get("required", True), r.get("level")) for r in job.get("requirements", [])]
    m = match(reqs, my_levels, cfg)
    f, fflags = freshness(age_days, cfg)
    p, tier = priority(m.score, f, cfg)
    return {
        "match": None if m.score is None else round(m.score, 1),
        "matched_skills": m.matched,
        "missing_skills": m.missing,
        "freshness": round(f, 1),
        "priority": p,
        "tier": tier,
        "referral": job_referral(job.get("contacts", []), cfg),
        "flags": m.flags + fflags,
    }
