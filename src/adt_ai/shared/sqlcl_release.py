"""Which SQLcl each APEX release needs (ADT #1141).

A tree's `.apex/apexlang.json` records the APEX release that described it, and
SQLcl is what reads that tree back: `apex validate` compiles it and `apex
import` deploys it. An SQLcl older than the release refuses the application
with an upgrade message of its own, so no command repeats it. `doctor` is where
a project learns it before a run does (`doctor/apexlang_floor.py`, ADT #1148).

**The table is stated once, with its evidence, in `docs/doctor.md` §APEXlang
SQLcl floor**; `tests/shared/test_sqlcl_release.py` holds the page and this
tuple to the same rows. No Oracle page states a minimum SQLcl per APEX release
(searched 10.12.2026), so every row names the source it rests on.

A release newer than the last row needs at least an SQLcl of its own number and
never less than the last row does, since SQLcl has shipped each APEXlang
release's compiler under that release's number so far. A release older than
APEXlang (26.1), or one that cannot be read, needs nothing.
"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class SqlclNeed:
    """One APEX release and the SQLcl its trees need."""

    apex  : str
    sqlcl : str


#: Oldest first. The evidence for each row is in `docs/doctor.md`.
SQLCL_FOR_APEX: tuple[SqlclNeed, ...] = (
    SqlclNeed(apex="26.1", sqlcl="26.1.2"),
    SqlclNeed(apex="26.2", sqlcl="26.3"),
)


def _key(version: str | None) -> tuple[int, ...]:
    """A dotted version as numbers, ``()`` when it carries none.

    Only the dotted number at the front is read, so `26.2.0+3479` and
    `26.3.0.260.1620` compare as release numbers and a build suffix is ignored.
    """
    match = re.match(r"\s*v?(\d+(?:\.\d+)*)", str(version or ""))
    return tuple(int(part) for part in match.group(1).split(".")) if match else ()


def _spelled(key: tuple[int, ...]) -> str:
    return ".".join(str(part) for part in key)


def sqlcl_needed(release: str | None) -> str:
    """The SQLcl a tree recorded on APEX ``release`` needs, ``""`` for none."""
    major_minor = _key(release)[:2]
    if len(major_minor) < 2 or major_minor < _key(SQLCL_FOR_APEX[0].apex):
        return ""
    for row in SQLCL_FOR_APEX:
        if _key(row.apex) == major_minor:
            return row.sqlcl
    newest = SQLCL_FOR_APEX[-1].sqlcl
    if major_minor < _key(SQLCL_FOR_APEX[-1].apex):
        return ""
    return max(newest, _spelled(major_minor), key=_key)


__all__ = ["SQLCL_FOR_APEX", "SqlclNeed", "sqlcl_needed"]
