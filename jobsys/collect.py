"""Collect raw profile material: CV text, public GitHub data, Codeforces stats.

All network calls are read-only, use official public APIs, and send no personal data beyond the
handle being looked up. Fetched text (repo descriptions, CV) is data, never instructions.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

UA = "jobsys-cli"
TUTORIAL_HINTS = re.compile(
    r"(tutorial|course|bootcamp|udemy|coursera|freecodecamp|100\s*days|30\s*days|learn(ing)?[-_ ]|practice|"
    r"assignment|homework|lab[-_ ]?\d|clone|follow[- ]?along|starter|template|boilerplate|example|demo(nstration)?)", re.I)


# ---------- CV ----------

def extract_cv(path: str | Path) -> dict:
    """Return {'text', 'pages', 'has_text_layer', 'warnings'} for a PDF or DOCX CV."""
    p = Path(path)
    ext = p.suffix.lower()
    warnings: list[str] = []
    if ext == ".pdf":
        import pdfplumber
        pages = []
        with pdfplumber.open(p) as pdf:
            for pg in pdf.pages:
                pages.append(pg.extract_text() or "")
        text = "\n\n".join(f"[page {i}]\n{t}" for i, t in enumerate(pages, 1))
        has_text = sum(len(t.strip()) for t in pages) > 50
        if not has_text:
            warnings.append("PDF has no readable text layer (scanned image?) - ATS systems cannot read it either")
        return {"text": text, "pages": len(pages), "has_text_layer": has_text, "warnings": warnings}
    if ext == ".docx":
        import docx
        d = docx.Document(str(p))
        parts = [para.text for para in d.paragraphs]
        for table in d.tables:  # many CV templates put content in tables
            for row in table.rows:
                parts.append(" | ".join(c.text.strip() for c in row.cells))
        if d.sections and any(s.header and any(par.text.strip() for par in s.header.paragraphs) for s in d.sections):
            warnings.append("content in the Word header (often contact details) - some ATS skip headers")
            parts = [par.text for s in d.sections for par in s.header.paragraphs] + parts
        text = "\n".join(x for x in parts if x.strip())
        return {"text": text, "pages": None, "has_text_layer": bool(text.strip()), "warnings": warnings}
    raise ValueError(f"unsupported CV format {ext!r} (use PDF or DOCX)")


# ---------- HTTP ----------

def _get_json(url: str, headers: dict | None = None, timeout: int = 20):
    req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


# ---------- GitHub ----------

def _gh_authenticated() -> bool:
    if not shutil.which("gh"):
        return False
    return subprocess.run(["gh", "auth", "status"], capture_output=True).returncode == 0


def _github(path: str, use_gh: bool):
    if use_gh:
        out = subprocess.run(["gh", "api", "-H", "Accept: application/vnd.github+json", path],
                             capture_output=True, text=True, encoding="utf-8")
        if out.returncode != 0:
            raise RuntimeError(f"gh api {path} failed: {out.stderr.strip()[:200]}")
        return json.loads(out.stdout)
    return _get_json("https://api.github.com" + path, {"Accept": "application/vnd.github+json",
                                                       "X-GitHub-Api-Version": "2022-11-28"})


def summarize_repo(repo: dict, languages: dict[str, int] | None) -> dict:
    """Reduce a GitHub repo object to what profiling needs, and classify ownership."""
    name_desc = f"{repo.get('name', '')} {repo.get('description') or ''}"
    kind = "fork" if repo.get("fork") else ("possible_tutorial" if TUTORIAL_HINTS.search(name_desc) else "own")
    total = sum((languages or {}).values()) or 0
    langs = {k: round(100 * v / total, 1) for k, v in sorted((languages or {}).items(), key=lambda kv: -kv[1])} if total else {}
    return {
        "name": repo.get("name"), "url": repo.get("html_url"), "description": repo.get("description"),
        "kind": kind, "fork": bool(repo.get("fork")), "archived": bool(repo.get("archived")),
        "language": repo.get("language"), "languages_pct": langs, "topics": repo.get("topics") or [],
        "stars": repo.get("stargazers_count", 0), "size_kb": repo.get("size", 0),
        "created_at": repo.get("created_at"), "pushed_at": repo.get("pushed_at"),
    }


def github_profile(username: str, max_repos: int = 40) -> dict:
    """Public profile + repos. Uses `gh` (5000 req/h) if logged in, else the unauthenticated API (60 req/h)."""
    if not re.fullmatch(r"[A-Za-z0-9-]{1,39}", username):
        raise ValueError("not a valid GitHub username")
    use_gh = _gh_authenticated()
    user = _github(f"/users/{username}", use_gh)
    repos = _github(f"/users/{username}/repos?type=owner&sort=pushed&per_page=100", use_gh)
    out_repos = []
    warnings = []
    for i, r in enumerate(repos):
        langs = None
        if not r.get("fork") and i < max_repos:
            try:
                langs = _github(f"/repos/{username}/{r['name']}/languages", use_gh)
            except (urllib.error.HTTPError, RuntimeError) as e:
                warnings.append(f"languages for {r['name']} unavailable ({e}); rate limit?")
        out_repos.append(summarize_repo(r, langs))
    if len(repos) == 100:
        warnings.append("only the 100 most recently pushed repos were read")
    lang_bytes = Counter()
    for r in out_repos:
        if r["kind"] == "own":
            for k, v in r["languages_pct"].items():
                lang_bytes[k] += v
    return {
        "username": user.get("login"), "url": user.get("html_url"), "name": user.get("name"), "bio": user.get("bio"),
        "public_repos": user.get("public_repos"), "followers": user.get("followers"),
        "created_at": user.get("created_at"),
        "counts": dict(Counter(r["kind"] for r in out_repos)),
        "top_languages_own_repos": [k for k, _ in lang_bytes.most_common(10)],
        "repos": out_repos, "warnings": warnings, "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "via": "gh (authenticated)" if use_gh else "public API (unauthenticated)",
    }


# ---------- Codeforces (official public API) ----------

def _cf(method: str, **params):
    q = "&".join(f"{k}={v}" for k, v in params.items())
    data = _get_json(f"https://codeforces.com/api/{method}?{q}")
    if data.get("status") != "OK":
        raise RuntimeError(f"Codeforces {method}: {data.get('comment')}")
    time.sleep(2.1)  # Codeforces asks for at most one call per 2 seconds
    return data["result"]


def summarize_codeforces(info: dict, rating_changes: list[dict], submissions: list[dict]) -> dict:
    solved: dict[str, dict] = {}
    for s in submissions:
        if s.get("verdict") != "OK":
            continue
        pr = s.get("problem", {})
        key = f"{pr.get('contestId')}{pr.get('index')}" if pr.get("contestId") else pr.get("name")
        solved.setdefault(key, pr)
    tags = Counter(t for pr in solved.values() for t in pr.get("tags", []) if not t.startswith("*"))
    ratings = Counter(pr.get("rating") for pr in solved.values() if pr.get("rating"))
    return {
        "handle": info.get("handle"), "rating": info.get("rating"), "max_rating": info.get("maxRating"),
        "rank": info.get("rank"), "max_rank": info.get("maxRank"), "contests": len(rating_changes),
        "solved": len(solved), "top_tags": dict(tags.most_common(15)),
        "solved_by_difficulty": dict(sorted(ratings.items())),
        "url": f"https://codeforces.com/profile/{info.get('handle')}",
    }


def codeforces_profile(handle: str) -> dict:
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,40}", handle):
        raise ValueError("not a valid Codeforces handle")
    info = _cf("user.info", handles=handle)[0]
    rating = _cf("user.rating", handle=handle)
    subs = _cf("user.status", handle=handle)
    out = summarize_codeforces(info, rating, subs)
    out["fetched_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    return out
