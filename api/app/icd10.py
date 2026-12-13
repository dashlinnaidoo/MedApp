"""ICD-10 code lookup.

Ships with a short list of codes common in general practice so the app works
out of the box. For production, load the full South African ICD-10 Master
Industry Table (published by the National Department of Health) with
``load_csv`` and keep it updated.
"""

import csv
import json
from functools import lru_cache
from pathlib import Path

_DEFAULT = Path(__file__).parent / "data" / "icd10_common.json"
_extra: list[tuple[str, str]] = []


@lru_cache
def _codes() -> list[tuple[str, str]]:
    base = [tuple(x) for x in json.loads(_DEFAULT.read_text())]
    return base + _extra


def load_csv(path: str) -> int:
    """Load a CSV with columns: code, description."""
    with open(path, newline="", encoding="utf-8") as f:
        rows = [(r[0].strip(), r[1].strip()) for r in csv.reader(f) if len(r) >= 2]
    _extra.extend(rows)
    _codes.cache_clear()
    return len(rows)


def search(q: str, limit: int = 20) -> list[dict]:
    q = q.strip().lower()
    hits = [
        {"code": c, "description": d}
        for c, d in _codes()
        if c.lower().startswith(q) or q in d.lower()
    ]
    return hits[:limit]


def is_valid(code: str) -> bool:
    return any(c == code for c, _ in _codes())
