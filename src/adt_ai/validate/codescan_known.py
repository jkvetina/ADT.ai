"""Codescan findings no source change can clear: known false positives (ADT #1140).

SQLcl 26.3 reports some APEX rules on an APEX 26.2 tree whatever
`application.apx` says, so before this the only way past one was a hand-written
`codescan_ignore` entry. This table names each such finding for the release
pair it was measured on and the source condition that makes it false; a
finding it names is listed with one more line under its message, never fails a
run under any `codescan_fail_on`, and never counts as new. A finding whose
release pair or condition does not match is a finding as before.

**Every row is measured, none is taken on trust.** The rows were reproduced on
SANDBOX application 100 (exported on APEX 26.2.0, scanned on SQLcl 26.3.1.0),
and each premise about what the source means was asked of the database
(`tests/tools/codescan_known_issues_probe.py`); the scan is captured in
`tests/fixtures/codescan_transcripts/known_false_positives.*`:

* APEX-002 when the application sets both an authentication and an
  authorization scheme: still reported with both at application scope.
* APEX-009 when `sessionStateProtection` sets `enabled: true`: still reported.
  Its other two shapes are not false: the database holds application 100's
  protection as Disabled, and APEX 26.2 exports that as a block naming no
  `enabled`, so an omitted `enabled` (or block) is the finding being right.
* APEX-031 when `advanced` leaves `exactSubstitutions` unset: the database
  answers `EXACT_SUBSTITUTIONS = Yes` for such an application, and setting it
  fails the compile (`Property exactSubstitutions is deprecated with a not
  allowed value`), so nothing in the source can clear it.

**Both releases are read, never assumed.** SQLcl's from the `version` line the
scan's own script asks for (`codescan.VERSION_COMMAND`), the tree's from the
`mmdVersion` its export recorded (`shared.apex_version.tree_release`), each
compared on major and minor. Either one unread matches no row.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

from adt_ai.shared.apex_version import apex_version_tuple, tree_release
from adt_ai.validate.codescan_report import Finding

#: The file every row's finding is reported on, as a component finding.
APPLICATION_FILE = "application.apx"

#: The line a known false positive gets under its message (Jan's pick on the card).
KNOWN_FALSE_POSITIVE_LINE = "KNOWN FALSE POSITIVE: {pair}"

#: How a matched row names its release pair, on screen and in `-json`.
PAIR = "SQLcl {sqlcl} on APEX {apex}"

#: The application's properties, `block.key` -> value, read off `application.apx`.
Properties = Mapping[str, str]


@dataclass(frozen=True)
class KnownFalsePositive:
    """One rule SQLcl reports wrongly on one release pair, and when it is wrong."""

    sqlcl     : str
    apex      : str
    rule      : str
    #: True when the application's source does what the rule asks for.
    condition : Callable[[Properties], bool]
    #: The condition in words, as `docs/validate_codescan.md` lists it.
    describes : str

    @property
    def pair(self) -> str:
        return PAIR.format(sqlcl=self.sqlcl, apex=self.apex)


def _both_schemes(properties: Properties) -> bool:
    return bool(properties.get("authentication.scheme")) and bool(
        properties.get("authorization.scheme")
    )


def _protection_enabled(properties: Properties) -> bool:
    return properties.get("sessionStateProtection.enabled", "").lower() == "true"


def _exact_substitutions_default(properties: Properties) -> bool:
    return "advanced.exactSubstitutions" not in properties


KNOWN_FALSE_POSITIVES: tuple[KnownFalsePositive, ...] = (
    KnownFalsePositive(
        "26.3", "26.2", "APEX-002", _both_schemes,
        "`authentication { scheme }` and `authorization { scheme }` are both set",
    ),
    KnownFalsePositive(
        "26.3", "26.2", "APEX-009", _protection_enabled,
        "`sessionStateProtection { enabled: true }`",
    ),
    KnownFalsePositive(
        "26.3", "26.2", "APEX-031", _exact_substitutions_default,
        "`advanced.exactSubstitutions` is left at its default",
    ),
)


def known_false_positives(
    findings : Iterable[Finding],
    tree     : Path,
    sqlcl    : str,
    table    : Iterable[KnownFalsePositive] = KNOWN_FALSE_POSITIVES,
) -> dict[Finding, str]:
    """Each finding a row of ``table`` names, mapped to that row's release pair.

    ``tree`` is the folder the findings' files are relative to: the scanned tree
    for `validate`, the project root for `patch`, whose stage holds every file
    at its repository path. A finding's application is the folder its
    `application.apx` sits in, and that folder's export manifest is its release.
    """
    rows = [row for row in table if _same_release(row.sqlcl, sqlcl)]
    if not rows:
        return {}
    matched: dict[Finding, str] = {}
    applications: dict[Path, tuple[str, dict[str, str] | None]] = {}
    for finding in findings:
        if Path(finding.file).name != APPLICATION_FILE:
            continue
        source = tree / finding.file
        if source not in applications:
            applications[source] = (tree_release(source.parent), _read(source))
        release, properties = applications[source]
        if properties is None:
            continue
        for row in rows:
            if (
                row.rule == finding.rule
                and _same_release(row.apex, release)
                and row.condition(properties)
            ):
                matched[finding] = row.pair
                break
    return matched


def _same_release(row: str, actual: str) -> bool:
    """Major and minor equal; an unread release matches nothing."""
    key = apex_version_tuple(actual)
    return len(key) == 2 and key == apex_version_tuple(row)


def _read(source: Path) -> dict[str, str] | None:
    """The application's properties, ``None`` when the file reads as none at all.

    ``None`` rather than empty: a row whose condition is an absence (APEX-031)
    would otherwise match a file that is gone or that this cannot read.
    """
    try:
        properties = application_properties(source.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError):
        return None
    return properties or None


_OPEN_RE     = re.compile(r"^(?P<name>[A-Za-z_][\w]*)\s*:?\s*\{$")
_PROPERTY_RE = re.compile(r"^(?P<key>[A-Za-z_][\w]*)\s*:\s*(?P<value>[^{}]*?)\s*$")


def application_properties(text: str) -> dict[str, str]:
    """`application.apx`'s properties as `block.key` -> value, one level of blocks deep.

    APEXlang writes the application as `app ALIAS ( ... )` holding one block per
    group, `authentication {` to a closing `}`, each property on its own line.
    Only those are read: a nested block's properties are keyed under their full
    path and so match no condition, and a line of any other shape is skipped,
    which leaves a condition unmet and the finding reported as it was.
    """
    properties: dict[str, str] = {}
    path: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        opened = _OPEN_RE.match(line)
        if opened:
            path.append(opened["name"])
            continue
        if line == "}" or line == "},":
            if path:
                path.pop()
            continue
        prop = _PROPERTY_RE.match(line)
        if prop and path:
            properties[".".join([*path, prop["key"]])] = prop["value"]
    return properties


def known_line(pair: str) -> str:
    return KNOWN_FALSE_POSITIVE_LINE.format(pair=pair)


__all__ = [
    "APPLICATION_FILE",
    "KNOWN_FALSE_POSITIVES",
    "KNOWN_FALSE_POSITIVE_LINE",
    "PAIR",
    "KnownFalsePositive",
    "application_properties",
    "known_false_positives",
    "known_line",
]
