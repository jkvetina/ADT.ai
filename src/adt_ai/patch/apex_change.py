"""Who changed a live application since the export a deploy is based on (ADT #1147).

A refused deploy has to say whose work it would overwrite. Until this it printed
APEX's newest author of the whole application (ADT #925), which is the wrong
person as soon as somebody changed another page last, and the refused developer
once they had deployed anything in between.

**Three records answer it, each for what it can prove:**

* ``last``, the author the application or one of its pages still carries, read
  before the deploy's own lock writes. An import outside ADT leaves none, and no
  row in the log either, so then nobody is named.
* ``logged``, every change since the export (`queries.APEX_CHANGES_QUERY`). A
  save in the App Builder names its page. A `patch -deploy` names its developer,
  never the files it imported.
* ``deployed``, what this checkout deployed and as whom
  (`ApexStore.deployed_files`), which tells the developer's own file from a
  colleague's when both have deployed.

**A name is printed only when the record leaves one answer.** Two colleagues who
both deployed since the export are two answers for a page, so its row reads
`(not recorded)`.

**A colleague comes before the developer deploying.** The refusal is about work
that would be lost, so the developer's own name, and the line about their own
deploys under it, stand only when every changed file is theirs.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from adt_ai.patch import queries
from adt_ai.shared.apex_store import ApexStore, DeployedFile
from adt_ai.shared.row_values import row_value

#: What a row says when APEX kept no value, which is every row an import wrote.
NOT_RECORDED = "(not recorded)"

#: What the log calls the stamp every `patch -deploy` ends its import on.
DEPLOY_COMPONENT = "Application Attributes"


@dataclass(frozen=True)
class LastChange:
    """Who last moved a live application and when, as APEX recorded it.

    Empty on an application nobody has touched since it was imported: an import
    leaves every row's author and date blank, measured on APEX 26.1.0.
    """

    by : str = ""
    on : str = ""

    @property
    def known(self) -> bool:
        return bool(self.by or self.on)

    def describe(self) -> str:
        """`by JAN on 2026-09-23 16:55`, the log row's one-line form."""
        return f"by {self.by or NOT_RECORDED} on {self.on or NOT_RECORDED}"


@dataclass(frozen=True)
class LoggedChange:
    """One change APEX recorded: who, when, and the page when it was made on one."""

    by        : str
    on        : str
    page_id   : int | None = None
    component : str = ""

    def reaches(self, page_id: int | None) -> bool:
        """Can this change have written the file of page ``page_id``, or of none?

        A deploy can have written any file. A save in the App Builder wrote its
        own page, or a shared component when it names no page.
        """
        if self.page_id is not None or page_id is None:
            return self.page_id == page_id
        return self.component == DEPLOY_COMPONENT


@dataclass(frozen=True)
class ChangeRecord:
    """What is on record about the changes to one application since its export."""

    last     : LastChange
    account  : str = ""
    logged   : tuple[LoggedChange, ...] = ()
    deployed : tuple[DeployedFile, ...] = ()

    def application(self) -> LastChange:
        """Who changed the application last, a colleague before ``account``."""
        if not self.last.known:
            return self.last
        theirs = [change for change in self.logged if not self._own(change.by)]
        for newest in theirs or self.logged:
            return LastChange(newest.by, newest.on)
        return self.last

    def files(self, names: Sequence[str], live: Mapping[str, str]) -> LastChange:
        """Who changed one of ``names`` last, a colleague before ``account``.

        ``live`` is each file's hash on the target, absent when it holds none. A
        file nobody can be named for counts as a colleague's.
        """
        held = {row.path: row for row in self.deployed}
        authors = [self._author(name, live.get(name), held.get(name)) for name in names]
        theirs = [author for author in authors if not self._own(author.by)]
        return max(theirs or authors, key=lambda author: author.on)

    def _author(self, name: str, live: str | None, held: DeployedFile | None) -> LastChange:
        """Who wrote ``name`` as the target holds it, or an empty answer."""
        if held is not None and held.hash == live:
            return LastChange(held.by, held.at)
        if not self.last.known:
            return LastChange()
        page_id = _page_id(name)
        # This checkout's own deploys are known by their files, and none of them
        # wrote this one; a deploy of it is the earliest anybody else can have.
        found = [
            change for change in self.logged
            if change.reaches(page_id) and not self._recorded(change)
            and (held is None or change.on >= held.at)
        ]
        theirs = [change for change in found if not self._own(change.by)]
        if theirs:
            one = theirs[0].page_id is not None or len({row.by.casefold() for row in theirs}) == 1
            return LastChange(theirs[0].by, theirs[0].on) if one else LastChange()
        if found:
            return LastChange(found[0].by, found[0].on)
        # Deployed from here, and the last write on record: APEX dropped the
        # attributes at their default, so the file reads back different.
        if held is not None and held.at == self.last.on:
            return LastChange(held.by, held.at)
        return LastChange()

    def _own(self, by: str) -> bool:
        return same_developer(by, self.account)

    def _recorded(self, change: LoggedChange) -> bool:
        return change.page_id is None and any(
            row.at == change.on and same_developer(row.by, change.by) for row in self.deployed
        )


def same_developer(by: str, account: str) -> bool:
    """APEX keeps names as they were typed, so case never tells two people apart."""
    return bool(account) and by.casefold() == account.casefold()


def change_record(
    gateway : Any,
    root    : Path,
    app_id  : int,
    *,
    since   : str,
    last    : LastChange,
    account : str,
) -> ChangeRecord:
    """Everything on record about ``app_id`` since ``since``, the export's own time.

    An export that recorded no time cannot say which changes came after it, so
    only ``last`` is left.
    """
    if not since:
        return ChangeRecord(last, account)
    with ApexStore.load(root) as store:
        deployed = store.deployed_files(app_id, since=since)
    return ChangeRecord(last, account, read_changes(gateway, app_id, since), deployed)


def read_changes(
    gateway : Any,
    app_id  : int,
    since   : str,
    *,
    now     : datetime | None = None,
) -> tuple[LoggedChange, ...]:
    """Every change to ``app_id`` on record since ``since``, newest first.

    The database is asked for the last so many minutes, which needs no time zone.
    A log that cannot be read is an empty answer, for `read_last_change`'s reason.
    """
    moment = now or datetime.now()
    try:
        age = moment - datetime.strptime(since, _EXPORT_FORMAT)
        rows = gateway.fetch_all(
            queries.APEX_CHANGES_QUERY,
            {"app_id": app_id, "minutes": math.ceil(age / timedelta(minutes=1))},
        )
    except Exception:  # noqa: BLE001 - attribution never fails a deploy
        return ()
    changes = [
        LoggedChange(
            by        = str(row_value(row, "CHANGED_BY") or "").strip(),
            on        = _changed_on(row, moment),
            page_id   = None if (page := row_value(row, "PAGE_ID")) is None else int(page),
            component = str(row_value(row, "COMPONENT") or "").strip(),
        )
        for row in rows
    ]
    return tuple(change for change in changes if change.on >= since)


def read_last_change(
    gateway : Any,
    app_id  : int,
    *,
    now     : datetime | None = None,
) -> LastChange:
    """Who last moved ``app_id`` and when, or an empty answer when nobody can say.

    Every failure is the empty answer, not only a missing application: the name
    is a courtesy on a refusal the checksums already decided, and a view a
    grant hides must not turn that refusal into a database error.
    """
    try:
        rows = gateway.fetch_all(queries.APEX_LAST_CHANGE_QUERY, {"app_id": app_id})
    except Exception:  # noqa: BLE001 - attribution never fails a deploy
        return LastChange()
    for row in rows:
        return LastChange(
            by = str(row_value(row, "CHANGED_BY") or "").strip(),
            on = _changed_on(row, now or datetime.now()),
        )
    return LastChange()


def _page_id(name: str) -> int | None:
    """The page ``pages/p00004-monthly-report.apx`` holds, ``None`` for every other file."""
    match = re.match(r"pages/p(\d+)\b", name)
    return int(match.group(1)) if match else None


def _changed_on(row: Any, now: datetime) -> str:
    return _local_minute(
        str(row_value(row, "CHANGED_ON") or "").strip(),
        str(row_value(row, "DB_NOW") or "").strip(),
        now,
    )


#: The database clock and this machine's differ by whole time zones plus a few
#: seconds of round trip, so the offset is snapped to the quarter hour every
#: real zone sits on.
_ZONE_STEP = timedelta(minutes=15)

_DB_FORMAT = "%Y-%m-%d %H:%M:%S"

#: How `ApexStore.store_checksum` writes the export's own time.
_EXPORT_FORMAT = "%Y-%m-%d %H:%M"


def _local_minute(changed_on: str, db_now: str, now: datetime) -> str:
    """``changed_on`` moved from the database's clock onto this machine's.

    The export stamp YOUR BASE prints is local, so CHANGED ON has to be too or
    the two cannot be read against each other. A value that does not parse is
    printed as APEX gave it, to the minute, rather than dropped.
    """
    try:
        changed = datetime.strptime(changed_on, _DB_FORMAT)
        offset = now - datetime.strptime(db_now, _DB_FORMAT)
    except ValueError:
        return changed_on[:16]
    snapped = round(offset / _ZONE_STEP) * _ZONE_STEP
    return (changed + snapped).strftime(_EXPORT_FORMAT)


__all__ = [
    "DEPLOY_COMPONENT",
    "NOT_RECORDED",
    "ChangeRecord",
    "LastChange",
    "LoggedChange",
    "change_record",
    "read_changes",
    "read_last_change",
    "same_developer",
]
