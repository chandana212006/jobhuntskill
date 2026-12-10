"""Resumable state in data/state.json (phase progress, answers, pending items)."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from jobsys import DATA, load_config


def _path(base: Path | None = None) -> Path:
    return (base or DATA) / "state.json"


def load(base: Path | None = None) -> dict:
    p = _path(base)
    if not p.exists():
        return {"phase": "profile", "completed": [], "answers": {}, "pending": [], "dry_run": False}
    return json.loads(p.read_text(encoding="utf-8"))


def save(state: dict, base: Path | None = None) -> None:
    p = _path(base)
    p.parent.mkdir(parents=True, exist_ok=True)
    state["updated_at"] = datetime.now().isoformat(timespec="seconds")
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(p)  # atomic: a crash never leaves half a file


def set_path(state: dict, dotted: str, value) -> dict:
    cur = state
    keys = dotted.split(".")
    for k in keys[:-1]:
        cur = cur.setdefault(k, {})
    cur[keys[-1]] = value
    return state


def get_path(state: dict, dotted: str, default=None):
    cur = state
    for k in dotted.split("."):
        if not isinstance(cur, dict) or k not in cur:
            return default
        cur = cur[k]
    return cur


def is_dry_run(base: Path | None = None, cfg: dict | None = None) -> bool:
    return bool((cfg or load_config()).get("dry_run")) or bool(load(base).get("dry_run"))
