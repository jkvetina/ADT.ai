"""One SQLite store for everything ADT.ai caches about a project's APEX apps.

Four files held this before `#369`: `apex_apps.yaml` (one row per application),
`apex_developers.yaml` (workspace to developer to mail), `apex_timers.yaml` (a
rolling per-app-per-format duration that seeds the progress bar), and the
`export_apex` branch of `recent.yaml` (one watermark per environment, app and
format). They were written by three modules, read by five, and every reader paid
for a whole YAML mapping to answer a single lookup: `patch -create` loaded every
application ADT has ever exported to learn one workspace name, and
`validate -app 100` did the same to learn one owner.

They are one subject, so they are one store. The tables below split that subject
by what a row is about rather than by which module happened to write it, which
is why the watermark left `recent.yaml`: it describes an APEX export, and
`export_db`'s watermarks (that file's only other content) describe a database
one. `recent.yaml` keeps those, and is deleted once it holds nothing.

Two properties make it safe to open on any run:

* **Opening creates, never destroys.** A schema mismatch is no reason to wipe a
  cache the user cannot rebuild without a database, so `open` lifts an older
  file in place through the shared opener's migrations (ADT #642) and leaves
  every row that still describes something alone.
* **The legacy import runs once and is idempotent.** `migrate_apex_files` reads
  whatever of the four sources is on disk, writes it in, and deletes it. A
  half-finished conversion re-runs cleanly because every write is an upsert.

The public API hands back the same shapes the YAML readers used, keyed by app id
and workspace, so a call site swaps its loader and keeps its logic.
"""

from __future__ import annotations

import contextlib
import sqlite3
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from adt_ai.shared.internal_paths import internal_path
from adt_ai.shared.queries import apex_store as queries
from adt_ai.shared.queries.sqlite_store import table_columns_query
from adt_ai.shared.sqlite_store import Migration, drop_columns, open_store
from adt_ai.shared.yaml_io import load_yaml_mapping, store_yaml_mapping

APEX_DB = "apex.db"

#: The YAML this store replaces, in the order `migrate_apex_files` drains them.
#: `recent.yaml` is absent on purpose: only one BRANCH of it moves, so it is
#: rewritten rather than deleted, and only goes when nothing is left in it.
LEGACY_APEX_FILES: tuple[str, ...] = (
    "apex_apps.yaml",
    "apex_developers.yaml",
    "apex_timers.yaml",
)

#: The `recent.yaml` key whose watermarks belong here.
RECENT_MODULE = "export_apex"

SCHEMA_VERSION = "9"

_RETIRED = ("workspace_id",)

#: Version 1 to 2 (ADT #642): `watermarks.app_id` becomes the INTEGER every
#: other table keys by, and `_meta.value` becomes NOT NULL like every store's.
#: Version 2 to 3 (ADT #725): `applications` gains the export's merge base.
#: Version 3 to 4 (ADT #873): `applications` loses the unread `workspace_id`.
#: Version 4 to 5 (ADT #925): `applications` gains when its checksum was taken.
#: Version 5 to 6 (ADT #962): `applications` gains the environment it was
#: taken from.
#: Version 6 to 7 (ADT #1062): `applications` loses every column it no longer
#: declares, which is the ref the removed export mirror recorded.
#: Version 7 to 8 (ADT #1138): `tree_files` is added, which the schema script
#: creates on its own, so the step only moves the version.
#: Version 8 to 9 (ADT #1147): `deployed_files` is added the same way.
MIGRATIONS: tuple[Migration, ...] = (
    Migration("1", "2", lambda connection: connection.executescript(queries.APEX_STORE_LIFT_1)),
    Migration("2", "3", lambda connection: connection.executescript(queries.APEX_STORE_LIFT_2)),
    Migration("3", "4", lambda connection: drop_columns(connection, "applications", _RETIRED)),
    Migration("4", "5", lambda connection: connection.executescript(queries.APEX_STORE_LIFT_4)),
    Migration("5", "6", lambda connection: connection.executescript(queries.APEX_STORE_LIFT_5)),
    Migration("6", "7", lambda connection: _drop_undeclared_columns(connection)),
    Migration("7", "8", lambda _connection: None),
    Migration("8", "9", lambda _connection: None),
)

#: The application columns, in the order a row is written and read back. This
#: tuple is the single source: recording one more fact about an application
#: means adding it here and in `SCHEMA`, never at each call site.
APPLICATION_FIELDS: tuple[str, ...] = (
    "owner",
    "workspace",
    "app_group",
    "app_alias",
    "app_name",
    "pages",
    "updated_at",
    "checksum",
    "checksum_at",
    "base_commit",
    "checksum_env",
)


@dataclass(frozen=True)
class DeployedFile:
    """One file this checkout deployed onto an application's own id (ADT #1147)."""

    path : str
    hash : str
    by   : str
    at   : str


def _drop_undeclared_columns(connection: sqlite3.Connection) -> None:
    """Drop every `applications` column outside ``APPLICATION_FIELDS`` (ADT #1062).

    By what the store still declares rather than by a list of retired names, so
    the step reads off the one source of truth the comment on that tuple names.
    """
    cursor = connection.cursor()
    cursor.row_factory = None
    present = [row[1] for row in cursor.execute(table_columns_query("applications"))]
    declared = {"app_id", *APPLICATION_FIELDS}
    drop_columns(connection, "applications", [name for name in present if name not in declared])


def apex_store_path(root: Path | str) -> Path:
    """Where the store for ``root`` lives."""
    return internal_path(root, APEX_DB)


def _app_key(app_id: Any) -> int | None:
    """An application id as the store keys it, or None when it is not one.

    APEX app ids are integers, but they reach this module as YAML keys, CLI
    strings and database values, so every spelling is normalized once here. A
    value that is not an id at all is dropped rather than stored under a key
    nothing will ever look up again.
    """
    try:
        return int(str(app_id).strip())
    except (TypeError, ValueError):
        return None


class ApexStore:
    """Read and write access to one project's APEX cache."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection = connection

    # -- lifecycle ---------------------------------------------------------

    @classmethod
    def open(cls, db_path: Path | str) -> ApexStore:
        # Setup can raise, and until ADT #510 nothing closed the connection when
        # it did: `sqlite3.connect` succeeds against any readable path and only
        # the first statement discovers the bytes are not a database. The caller
        # that finds this is `migrate_apex_files`, which catches `sqlite3.Error`
        # by design so a corrupt cache never stops a command, so the failure was
        # handled, the run continued, and the connection stayed open until the
        # collector reached it and reported an unclosed database against whatever
        # test was running by then. The shared opener carries that guard for
        # every store now.
        connection = open_store(
            db_path,
            schema     = queries.APEX_STORE_SCHEMA,
            version    = SCHEMA_VERSION,
            migrations = MIGRATIONS,
        )
        return cls(connection)

    @classmethod
    def load(cls, root: Path | str) -> ApexStore:
        return cls.open(apex_store_path(root))

    def close(self) -> None:
        self.connection.close()

    def __enter__(self) -> ApexStore:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    # -- applications ------------------------------------------------------

    def applications(self) -> dict[int, dict[str, Any]]:
        """Every recorded application, keyed by app id.

        The shape `apex_apps.yaml` handed back, `app_id` included in the value,
        so a reader that walked that mapping keeps walking this one.
        """
        rows = self.connection.execute(queries.APEX_APPLICATIONS_QUERY).fetchall()
        return {row["app_id"]: _application_row(row) for row in rows}

    def application(self, app_id: Any) -> dict[str, Any] | None:
        """One application, or None when this project never exported it."""
        key = _app_key(app_id)
        if key is None:
            return None
        row = self.connection.execute(queries.APEX_APPLICATION_QUERY, (key,)).fetchone()
        return _application_row(row) if row is not None else None

    def store_applications(self, payloads: Iterable[Mapping[str, Any]]) -> int:
        """Upsert one row per application; returns how many were written.

        An upsert rather than a replace because the checksum arrives on its own
        pass, after the export that computes it, so a plain insert would drop
        the fingerprint of every application a later run re-lists.
        """
        rows = []
        for payload in payloads:
            key = _app_key(payload.get("app_id"))
            if key is None:
                continue
            rows.append((key, *(payload.get(field) for field in APPLICATION_FIELDS)))
        if not rows:
            return 0
        with self.connection:
            self.connection.executemany(
                queries.apex_application_upsert(APPLICATION_FIELDS), rows
            )
        return len(rows)

    def store_checksum(self, app_id: Any, checksum: str, *, at: str = "", env: str = "") -> None:
        """Record one application's fingerprint, when and where it was taken.

        The time is what a drift refusal prints as the developer's base, so it
        is the export's own moment, local and to the minute like APEX's dates
        (ADT #925).

        ``env`` is the environment the export connected to, written verbatim
        beside the checksum rather than merged like ``store_applications``'
        metadata fields (ADT #962): a checksum is only meaningful against the
        environment it was taken from, so a re-export from a different one must
        overwrite it, blank included, the same way `store_merge_base` overwrites
        a stale commit rather than leaving one standing that no longer applies.
        """
        key = _app_key(app_id)
        if key is None or not checksum:
            return
        stamp = at or datetime.now().strftime("%Y-%m-%d %H:%M")
        with self.connection:
            self.connection.execute(
                queries.APEX_CHECKSUM_UPSERT, (key, checksum, stamp, str(env or ""))
            )

    def store_merge_base(self, app_id: Any, base_commit: str) -> None:
        """Record what this export was based on: the commit it was taken at.

        Written as given, blank included, because it describes the export that
        just ran. The checksum beside it says whether the target moved; this
        says which commit the tree on disk descends from, so a stale commit left
        standing after a re-export outside git would be worse than no commit at
        all (ADT #725).
        """
        key = _app_key(app_id)
        if key is None:
            return
        with self.connection:
            self.connection.execute(
                queries.APEX_MERGE_BASE_UPSERT, (key, str(base_commit or ""))
            )

    # -- per-file versions (ADT #1138) -------------------------------------

    def file_hashes(self, app_id: Any) -> dict[str, str]:
        """``{tree path: hash}`` of the version each APEXlang file was last recorded at."""
        key = _app_key(app_id)
        if key is None:
            return {}
        rows = self.connection.execute(queries.APEX_TREE_FILES_QUERY, (key,))
        return {row["path"]: row["hash"] for row in rows}

    def store_file_hashes(
        self, app_id: Any, hashes: Mapping[str, str], *, replace: bool = False
    ) -> None:
        """Record the version of each file in ``hashes``; ``replace`` drops the rest.

        An export writes the whole tree, so it replaces the application's set and
        a page APEX no longer holds loses its row. A readback confirms only the
        files it imported, so it merges.
        """
        key = _app_key(app_id)
        if key is None:
            return
        with self.connection:
            if replace:
                self.connection.execute(queries.APEX_TREE_FILES_CLEAR, (key,))
            self.connection.executemany(
                queries.APEX_TREE_FILE_UPSERT,
                [(key, str(path), str(value)) for path, value in hashes.items()],
            )

    # -- this checkout's own deploys (ADT #1147) ---------------------------

    def deployed_files(self, app_id: Any, *, since: str = "") -> tuple[DeployedFile, ...]:
        """What this checkout deployed onto ``app_id`` from ``since`` on, oldest first."""
        key = _app_key(app_id)
        rows = self.connection.execute(queries.APEX_DEPLOYED_FILES_QUERY, (key, since))
        return tuple(
            DeployedFile(row["path"], row["hash"], row["deployed_by"], row["deployed_at"])
            for row in rows
        )

    def store_deployed_files(
        self, app_id: Any, hashes: Mapping[str, str], *, by: str, at: str
    ) -> None:
        """Record one deploy's files, dropping the deploys the last export took in."""
        key = _app_key(app_id)
        if key is None:
            return
        with self.connection:
            self.connection.execute(queries.APEX_DEPLOYED_FILES_PRUNE, (key, key))
            self.connection.executemany(
                queries.APEX_DEPLOYED_FILE_UPSERT,
                [(key, str(path), str(value), by, at) for path, value in hashes.items()],
            )

    # -- developers --------------------------------------------------------

    def developers(self) -> dict[str, dict[str, str]]:
        """``{workspace: {user_name: user_mail}}``, the old file's shape."""
        result: dict[str, dict[str, str]] = {}
        for row in self.connection.execute(queries.APEX_DEVELOPERS_QUERY):
            result.setdefault(row["workspace"], {})[row["user_name"]] = row["user_mail"] or ""
        return result

    def store_developers(self, developers: Mapping[str, Mapping[str, str]]) -> None:
        """Merge a ``{workspace: {user: mail}}`` mapping into the store."""
        rows = [
            (str(workspace), str(user_name), str(user_mail or ""))
            for workspace, members in developers.items()
            for user_name, user_mail in (members or {}).items()
            if str(workspace) and str(user_name)
        ]
        if not rows:
            return
        with self.connection:
            self.connection.executemany(queries.APEX_DEVELOPER_UPSERT, rows)

    # -- timers ------------------------------------------------------------

    def timers(self) -> dict[int, dict[str, float]]:
        """``{app_id: {action: seconds}}``, the old file's shape."""
        result: dict[int, dict[str, float]] = {}
        for row in self.connection.execute(queries.APEX_TIMERS_QUERY):
            result.setdefault(row["app_id"], {})[row["action"]] = row["seconds"]
        return result

    def store_timer(self, app_id: Any, action: str, seconds: float) -> None:
        key = _app_key(app_id)
        if key is None or not action:
            return
        with self.connection:
            self.connection.execute(
                queries.APEX_TIMER_UPSERT, (key, str(action), float(seconds))
            )

    def roll_timer(self, app_id: Any, action: str, elapsed: float) -> None:
        """Fold one measured run into the stored estimate, the export timers' way.

        The same half-and-half rolling average `export_apex` keeps per format
        (`export_apex/progress._update_timer`), so a compile's countdown settles
        the way every export row's does (ADT #973).
        """
        previous = float(self.timers().get(_app_key(app_id) or 0, {}).get(action) or 0)
        timer = (elapsed + previous) / 2 if previous > 0 else elapsed
        self.store_timer(app_id, action, round(timer, 2))

    def store_timers(self, timers: Mapping[Any, Mapping[str, Any]]) -> None:
        """Write a whole ``{app_id: {action: seconds}}`` mapping."""
        for app_id, actions in timers.items():
            if not isinstance(actions, Mapping):
                continue
            for action, seconds in actions.items():
                with contextlib.suppress(TypeError, ValueError):
                    self.store_timer(app_id, action, float(seconds))

    # -- watermarks --------------------------------------------------------

    def watermark(self, environment: str, app_id: Any, action: str) -> str | None:
        """The last covering export of one app's one format, or None."""
        key = _app_key(app_id)
        if key is None:
            return None
        row = self.connection.execute(
            queries.APEX_WATERMARK_QUERY,
            (str(environment), key, str(action)),
        ).fetchone()
        return str(row["exported_at"]) if row is not None else None

    def set_watermark(self, environment: str, app_id: Any, action: str, stamp: str) -> None:
        key = _app_key(app_id)
        if key is None:
            return
        with self.connection:
            self.connection.execute(
                queries.APEX_WATERMARK_UPSERT,
                (str(environment), key, str(action), str(stamp)),
            )

    def watermarks(self) -> dict[str, dict[int, dict[str, str]]]:
        """Every watermark, in the nested shape `recent.yaml` used, keyed by app id."""
        result: dict[str, dict[int, dict[str, str]]] = {}
        for row in self.connection.execute(queries.APEX_WATERMARKS_QUERY):
            environment = result.setdefault(row["environment"], {})
            environment.setdefault(row["app_id"], {})[row["format"]] = row["exported_at"]
        return result


def _application_row(row: sqlite3.Row) -> dict[str, Any]:
    payload: dict[str, Any] = {"app_id": row["app_id"]}
    for field in APPLICATION_FIELDS:
        value = row[field]
        if value is not None:
            payload[field] = value
    return payload


def migrate_apex_files(root: Path | str) -> list[str]:
    """Fold the legacy APEX caches into ``apex.db`` and delete them.

    Returns the file names actually converted, empty on a root that has none.
    Never raises and never prints: it runs from the same early CLI hook as
    :func:`~adt_ai.shared.internal_paths.migrate_internal_files`, before the
    command banner, where a failure would be worse than a stale cache. Every
    read is ``quiet`` for that reason: the loud one printed `UNREADABLE FILES`
    above the banner and let a non-UTF-8 file raise out of ``main`` (ADT #923).
    """
    converted: list[str] = []
    sources = {name: internal_path(root, name) for name in LEGACY_APEX_FILES}
    recent_path = internal_path(root, "recent.yaml")
    try:
        recent = load_yaml_mapping(recent_path, quiet=True)
    except OSError:
        # Outside the conversion's own `try` below, so the same posture here:
        # a watermark file it cannot open leaves the whole root as found.
        return []
    has_recent_apex = isinstance(recent.get(RECENT_MODULE), dict)
    if not any(path.is_file() for path in sources.values()) and not has_recent_apex:
        return []
    try:
        with ApexStore.load(root) as store:
            if sources["apex_apps.yaml"].is_file():
                _import_applications(
                    store, load_yaml_mapping(sources["apex_apps.yaml"], quiet=True)
                )
                converted.append("apex_apps.yaml")
            if sources["apex_developers.yaml"].is_file():
                developers = load_yaml_mapping(sources["apex_developers.yaml"], quiet=True)
                store.store_developers(_string_mapping(developers))
                converted.append("apex_developers.yaml")
            if sources["apex_timers.yaml"].is_file():
                store.store_timers(load_yaml_mapping(sources["apex_timers.yaml"], quiet=True))
                converted.append("apex_timers.yaml")
            if has_recent_apex:
                _import_watermarks(store, recent[RECENT_MODULE])
                converted.append("recent.yaml")
    except (OSError, sqlite3.Error):
        # Same posture as every other early sweep: a root ADT.ai cannot write is
        # left exactly as found and the command proceeds on what it still has.
        return []
    for name in LEGACY_APEX_FILES:
        if name in converted:
            with contextlib.suppress(OSError):
                sources[name].unlink()
    if has_recent_apex:
        _drain_recent_apex(recent_path, recent)
    return converted


def _import_applications(store: ApexStore, payload: Mapping[Any, Any]) -> None:
    rows = []
    for app_id, entry in payload.items():
        if not isinstance(entry, Mapping):
            continue
        row = dict(entry)
        row.setdefault("app_id", app_id)
        rows.append(row)
    store.store_applications(rows)


def _import_watermarks(store: ApexStore, payload: Mapping[Any, Any]) -> None:
    for environment, apps in payload.items():
        if not isinstance(apps, Mapping):
            continue
        for app_id, formats in apps.items():
            if not isinstance(formats, Mapping):
                continue
            for action, stamp in formats.items():
                if isinstance(stamp, str) and stamp:
                    store.set_watermark(str(environment), app_id, str(action), stamp)


def _string_mapping(payload: Mapping[Any, Any]) -> dict[str, dict[str, str]]:
    return {
        str(workspace): {str(user): str(mail or "") for user, mail in members.items()}
        for workspace, members in payload.items()
        if isinstance(members, Mapping)
    }


def _drain_recent_apex(path: Path, payload: dict[Any, Any]) -> None:
    """Take `export_apex` out of `recent.yaml`, and the file with it when empty.

    The file's other key is `export_db`, whose watermarks describe a database
    export and stay exactly where they are. A root that only ever exported APEX
    is left holding an empty mapping, which is a file that answers nothing, so
    it goes rather than sitting there as one more thing to explain.
    """
    payload.pop(RECENT_MODULE, None)
    with contextlib.suppress(OSError):
        if payload:
            store_yaml_mapping(path, payload)
        else:
            path.unlink(missing_ok=True)


__all__ = [
    "APEX_DB",
    "APPLICATION_FIELDS",
    "LEGACY_APEX_FILES",
    "MIGRATIONS",
    "RECENT_MODULE",
    "SCHEMA_VERSION",
    "ApexStore",
    "apex_store_path",
    "migrate_apex_files",
]
