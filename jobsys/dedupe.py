"""Cross-source job de-duplication."""
from __future__ import annotations

import hashlib
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

_COMPANY_SUFFIX = re.compile(
    r"\b(private|pvt|limited|ltd|inc|incorporated|llc|llp|corp|corporation|co|company|gmbh|plc|technologies|"
    r"technology|tech|labs|india|software|solutions|services)\b\.?")
_ROLE_SUBS = [
    (r"\bsr\b\.?", "senior"), (r"\bjr\b\.?", "junior"), (r"\bsde\b", "software development engineer"),
    (r"\bswe\b", "software engineer"), (r"\bdev\b", "developer"), (r"\bengg?\b\.?", "engineer"),
]  # level numbers (SDE I vs SDE II) are deliberately kept: they are different jobs
_TRACKING = re.compile(r"^(utm_|ref|refid|src|source|trk|trackingid|gh_src|lever-source|from)", re.I)


def norm_company(name: str) -> str:
    s = re.sub(r"[^\w\s]", " ", name.lower())
    s = _COMPANY_SUFFIX.sub(" ", s)
    return re.sub(r"\s+", " ", s).strip()


def norm_role(title: str) -> str:
    s = title.lower()
    s = re.sub(r"\(.*?\)", " ", s)  # drop parentheticals like (Remote)
    for pat, rep in _ROLE_SUBS:
        s = re.sub(pat, rep, s)
    s = re.sub(r"[^\w\s]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def norm_location(loc: str | None) -> str:
    if not loc:
        return ""
    s = loc.lower()
    s = s.replace("bengaluru", "bangalore").replace("gurugram", "gurgaon").replace("bombay", "mumbai")
    s = re.sub(r",?\s*\b(india|in|karnataka|maharashtra|telangana|haryana|tamil nadu)\b", "", s)
    return re.sub(r"[^\w]+", " ", s).strip()


def canonical_url(url: str | None) -> str:
    if not url:
        return ""
    p = urlsplit(url.strip())
    q = [(k, v) for k, v in parse_qsl(p.query) if not _TRACKING.match(k)]
    path = p.path.rstrip("/")
    return urlunsplit((p.scheme.lower() or "https", p.netloc.lower().removeprefix("www."), path, urlencode(q), ""))


def job_key(job: dict) -> str:
    return "|".join([norm_company(job.get("company", "")), norm_role(job.get("role", "")),
                     norm_location(job.get("location"))])


def job_id(job: dict) -> str:
    """Stable short ID from the normalised key."""
    return "J" + hashlib.sha1(job_key(job).encode()).hexdigest()[:6].upper()


def dedupe(jobs: list[dict]) -> list[dict]:
    """Merge jobs that share a canonical apply URL or company|role|location key.

    Keeps the first occurrence, unions `sources`, prefers known dates/apply links from later duplicates.
    """
    out: list[dict] = []
    by_key: dict[str, dict] = {}
    by_url: dict[str, dict] = {}
    for j in jobs:
        j = dict(j)
        j.setdefault("sources", [j["source"]] if j.get("source") else [])
        k = job_key(j)
        u = canonical_url(j.get("apply_url"))
        hit = by_key.get(k) or (by_url.get(u) if u else None)
        if hit is None:
            j["id"] = j.get("id") or job_id(j)
            out.append(j)
            by_key[k] = j
            if u:
                by_url[u] = j
            continue
        for s in j["sources"]:
            if s not in hit["sources"]:
                hit["sources"].append(s)
        for field in ("posted_date", "closing_date", "apply_url", "ctc"):
            if not hit.get(field) and j.get(field):
                hit[field] = j[field]
        if u and u not in by_url:
            by_url[u] = hit
    return out
