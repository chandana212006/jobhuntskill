"""Skill-name canonicalisation so synonyms count as one skill."""
from functools import lru_cache
from pathlib import Path
import re

import yaml

_SYN_FILE = Path(__file__).with_name("skills_synonyms.yaml")


def _key(name: str) -> str:
    s = name.strip().lower()
    # keep + and # (C++, C#) but drop spacing/punctuation differences
    return re.sub(r"[\s.\-_/]+", "", s)


@lru_cache(maxsize=1)
def _table() -> dict[str, str]:
    with open(_SYN_FILE, encoding="utf-8") as f:
        raw = yaml.safe_load(f) or {}
    table: dict[str, str] = {}
    for canonical, aliases in raw.items():
        canonical = str(canonical)
        table[_key(canonical)] = canonical
        for a in aliases or []:
            table[_key(str(a))] = canonical
    return table


def canonical(name: str) -> str:
    """Return the canonical skill name; unknown skills are returned trimmed as-is."""
    return _table().get(_key(name), name.strip())


def same_skill(a: str, b: str) -> bool:
    return _key(canonical(a)) == _key(canonical(b))
