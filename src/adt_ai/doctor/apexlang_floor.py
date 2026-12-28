"""The SQLcl version an APEXlang project has to clear (ADT #723).

SQLcl 26.2.2 fixed the overwrite default and the static-file corruption, and
both of those fail QUIETLY: an older SQLcl leaves files the export meant to
replace sitting there at their previous content, and hands back static files
that are damaged rather than absent. Nothing downstream can tell -- the export
reports success, `validate` compiles what it was given, and the first honest
signal is a deployed application behaving like an older one.

That is why this is a failure of the setup rather than another `ACTIONS:` offer.
Everything else `doctor` reports is either working or visibly missing; this one
produces wrong bytes and says nothing, so the run exits non-zero and names both
numbers, the floor and what is installed.

**The exports themselves can ask for more (ADT #1148).** Each tree records the
APEX release it was exported on, and SQLcl refuses an application from a newer
release than it knows: 26.2.2 compiles no 26.2 application. The floor is the
higher of the two numbers, this one and what the newest recorded release needs
(`shared/sqlcl_release.py`).

Only a repo that already holds `apexlang/` exports is held to it. `doctor`
diagnoses machines long before a project exists, and a project that never
exports APEXlang has no reason to care which SQLcl it has. The verdict is local
throughout, so `-offline` reports it exactly as a plain run does.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from adt_ai.doctor._base import (
    SQLCL_UPGRADE_ACTION,
    ApexlangShortfall,
    _installed_version,
    _version_key,
)
from adt_ai.shared.apex_paths import apexlang_folders
from adt_ai.shared.apex_version import tree_release
from adt_ai.shared.sqlcl_release import sqlcl_needed

#: The oldest SQLcl an APEXlang export may be taken with, whatever its release.
APEXLANG_SQLCL_FLOOR = "26.2.2"


def _floor_for(trees: Iterable[Path]) -> str:
    """The SQLcl these exports need: the floor, or more when a release asks it."""
    needed = [need for tree in trees if (need := sqlcl_needed(tree_release(tree)))]
    return max([APEXLANG_SQLCL_FLOOR, *needed], key=_version_key)


def apexlang_sqlcl_shortfall(
    root     : Path | None,
    config   : Mapping[str, Any] | None,
    installed: str,
) -> ApexlangShortfall | None:
    """Both numbers when the installed SQLcl is below the floor, else ``None``.

    Three ways to not be held to the floor, in the order they are cheapest to
    answer: no project root to look at, a value that is no version (SQLcl
    missing, or the error `sql -V` ended on, where the `CURRENT VERSIONS:` row
    already says what is wrong), and a repo that exports no APEXlang.
    """
    if root is None:
        return None
    version = _installed_version(installed)
    if not version:
        return None
    trees = apexlang_folders(Path(root), config)
    if not trees:
        return None
    needed = _floor_for(trees)
    if _version_key(version) >= _version_key(needed):
        return None
    return ApexlangShortfall(installed=version, needed=needed)


def apexlang_floor_lines(shortfall: ApexlangShortfall) -> list[str]:
    """The `ACTIONS:` rows for a project sitting below the floor.

    An SQLcl without the two silent fixes gets a row saying so, because the
    remedy alone reads as one more upgrade nag. One that has them and is only
    older than the exports' release does not: that row would be false there.
    """
    lines = [
        f"  APEXlang exports need SQLcl {shortfall.needed} or newer, "
        f"this is {shortfall.installed}."
    ]
    if _version_key(shortfall.installed) < _version_key(APEXLANG_SQLCL_FLOOR):
        lines.append(
            f"  {APEXLANG_SQLCL_FLOOR} fixed the overwrite default and the static-file corruption."
        )
    return [*lines, SQLCL_UPGRADE_ACTION]


__all__ = [
    "APEXLANG_SQLCL_FLOOR",
    "ApexlangShortfall",
    "apexlang_floor_lines",
    "apexlang_sqlcl_shortfall",
]
