"""Skill ratings (0-4) with evidence caps, computed confidence and check flags.

Claude proposes a level per skill from the evidence; this module enforces the rules:
  0 none · 1 coursework only · 2 used in a project · 3 substantial (2+ projects or internship/job)
  · 4 deep (production use with a stated measurable result)
A certificate or course alone never exceeds 1. Forks and tutorial repos never count.
Files: data/profile/evidence.yaml (facts with sources) and data/profile/skills.yaml (ratings).
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

import yaml

from jobsys import DATA, load_config
from jobsys.taxonomy import _key, canonical

LEARNING = {"coursework", "certificate", "online_course"}
PROJECT = {"own_project", "team_project", "hackathon", "open_source", "competition"}
WORK = {"internship", "job"}
DSA_PLATFORM = {"dsa_platform"}
IGNORED = {"fork", "tutorial"}
TYPES = LEARNING | PROJECT | WORK | DSA_PLATFORM | IGNORED
CONF = ["low", "medium", "high"]
DSA_NAMES = {_key("Data Structures and Algorithms"), _key("Competitive Programming")}


def _dir(base: Path | None) -> Path:
    return (base or DATA) / "profile"


def load(base: Path | None = None) -> tuple[list[dict], list[dict]]:
    d = _dir(base)
    ev = yaml.safe_load((d / "evidence.yaml").read_text(encoding="utf-8")) if (d / "evidence.yaml").exists() else {}
    sk = yaml.safe_load((d / "skills.yaml").read_text(encoding="utf-8")) if (d / "skills.yaml").exists() else {}
    return (ev or {}).get("evidence", []), (sk or {}).get("skills", [])


def save_skills(skills: list[dict], base: Path | None = None, extra: dict | None = None) -> Path:
    p = _dir(base) / "skills.yaml"
    p.parent.mkdir(parents=True, exist_ok=True)
    doc = {"note": "INTERNAL - never print these ratings on a resume or cover letter.",
           "updated": date.today().isoformat(), **(extra or {}), "skills": skills}
    p.write_text(yaml.safe_dump(doc, sort_keys=False, allow_unicode=True, width=120), encoding="utf-8")
    return p


def _dsa_ceiling(item: dict, cfg: dict) -> int:
    t = cfg["profile"]["dsa"]
    st = item.get("stats") or {}
    plat = str(st.get("platform", "")).lower()
    def num(v):  # "unknown" or blanks -> None
        try:
            return float(v)
        except (TypeError, ValueError):
            return None

    solved = num(st.get("solved")) or 0
    rating = num(st.get("max_rating")) or num(st.get("rating"))
    c = 1 if solved > 0 else 0
    if solved >= t["solved_for_2"]:
        c = 2
    if solved >= t["solved_for_3"] or (rating and plat in t["rating_for_3"] and rating >= t["rating_for_3"][plat]):
        c = 3
    if rating and plat in t["rating_for_4"] and rating >= t["rating_for_4"][plat]:
        c = 4
    return c


def ceiling(items: list[dict], skill_name: str, cfg: dict) -> tuple[int, str]:
    """Highest level the evidence allows, and a short reason."""
    usable = [i for i in items if i.get("type") not in IGNORED and i.get("own_work", True) is not False]
    if not usable:
        return 0, "no usable evidence (forks/tutorials do not count)"
    c, why = 0, []
    if any(i["type"] in LEARNING for i in usable):
        c, why = 1, ["coursework/certificate"]
    projects = [i for i in usable if i["type"] in PROJECT]
    if len(projects) == 1:
        c, why = max(c, 2), why + ["1 project"]
    elif len(projects) >= 2:
        c, why = max(c, 3), why + [f"{len(projects)} projects"]
    if any(i["type"] in WORK for i in usable):
        c, why = max(c, 3), why + ["internship/job"]
    if any(i.get("production") and i.get("metrics") and i["type"] in WORK | PROJECT for i in usable):
        c, why = 4, why + ["production use with measurable result"]
    if _key(canonical(skill_name)) in DSA_NAMES:
        for i in usable:
            if i["type"] in DSA_PLATFORM | {"competition"}:
                d = _dsa_ceiling(i, cfg)
                if d > c:
                    c, why = d, why + [f"DSA stats ({(i.get('stats') or {}).get('platform', '?')})"]
    elif all(i["type"] in DSA_PLATFORM for i in usable):
        c, why = max(c, 1), why + ["practice platform only"]
    return min(c, 4), ", ".join(why)


def validate(skills: list[dict], evidence: list[dict], cfg: dict | None = None) -> tuple[list[dict], list[str]]:
    """Apply caps, compute confidence and needs_check. Returns (updated skills, problems)."""
    cfg = cfg or load_config()
    by_id = {e["id"]: e for e in evidence}
    problems: list[str] = []
    for e in evidence:
        if e.get("type") not in TYPES:
            problems.append(f"{e.get('id')}: unknown evidence type {e.get('type')!r}")
        if not e.get("source"):
            problems.append(f"{e.get('id')}: no source - every fact must be traceable")
    out = []
    for s in skills:
        s = dict(s)
        refs = s.get("evidence", [])
        missing = [r for r in refs if r not in by_id]
        if missing:
            problems.append(f"{s['name']}: evidence {missing} not found")
        items = [by_id[r] for r in refs if r in by_id]
        cap, why = ceiling(items, s["name"], cfg)
        cap_v, _ = ceiling([i for i in items if i.get("verified")], s["name"], cfg)
        proposed = int(s.get("proposed_level", s.get("level", 0)))
        s["proposed_level"] = proposed
        level = proposed
        ov = s.get("user_override")
        if ov and ov.get("level") is not None:
            level = int(ov["level"])
        s["ceiling"] = cap
        s["ceiling_reason"] = why
        if level > cap:
            s["capped"] = f"{level} -> {cap}: evidence allows at most {cap} ({why or 'none'}). Add evidence to rate higher."
            level = cap
        else:
            s.pop("capped", None)
        s["level"] = level
        n_verified = sum(1 for i in items if i.get("verified") and i.get("type") not in IGNORED)
        if level == 0:
            conf = "high" if not items else "medium"
        elif level <= cap_v and n_verified >= 2:
            conf = "high"
        elif level <= cap_v:
            conf = "medium"
        else:
            conf = "low"  # rating rests on the user's word alone
        chk = s.get("check") or {}
        if chk.get("result") == "pass":
            conf = CONF[max(CONF.index(conf), 1)]
        elif chk.get("result") == "fail":
            s["level"] = min(level, cap_v)
            conf = "low"
        s["confidence"] = conf
        s["needs_check"] = not chk.get("result") and (conf == "low" or (level >= 3 and n_verified < 2))
        out.append(s)
    return out, problems


def table(skills: list[dict]) -> str:
    """Plain-text table grouped by field, for showing the user."""
    rows = sorted(skills, key=lambda s: (s.get("field") or "Other", -s.get("level", 0), s["name"].lower()))
    lines = [f"{'Field':22} {'Skill':26} {'Lvl':>3} {'Cap':>3}  {'Conf':6} {'Check':5}  Evidence"]
    for s in rows:
        flag = "yes" if s.get("needs_check") else ""
        note = f"  [capped {s['capped'].split(':')[0]}]" if s.get("capped") else ""
        lines.append(f"{(s.get('field') or 'Other')[:22]:22} {s['name'][:26]:26} {s['level']:>3} {s.get('ceiling', ''):>3}  "
                     f"{s.get('confidence', ''):6} {flag:5}  {', '.join(s.get('evidence', []))}{note}")
    return "\n".join(lines)


def levels(base: Path | None = None) -> dict[str, int]:
    _, skills = load(base)
    return {s["name"]: int(s.get("level", 0)) for s in skills}
