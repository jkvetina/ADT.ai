"""Reading an imported application back, and recording the base it now stands on.

ADT #1139. Only `export_apex` used to record an application's checksum, so a
`patch -deploy -app` moved the live checksum and the next deploy from the same
tree was refused as drift until somebody exported again. Measured on the 26.2
PDB, 2026-12-09: the second deploy of one patch, right after the first, printed
`APP 115 CHANGED SINCE YOUR EXPORT` with `CHANGED BY` naming the deploy itself.

With `deploy_verify_readback` on, the deploy closes that loop itself: once the
import has landed and the application's lock is released, it exports the
application as APEXlang, the read `export_apex -apexlang` takes, compares the
files it imported with the tree, and on a match records the checksum it read
just before that export as the new base. Jan's picks, 2026-12-09:

* a readback that differs fails the deploy with a non-zero exit; the
  application stays as imported, nothing is reverted and nothing is recorded;
* the key ships `False`, and off a deploy is exactly what it was;
* a match prints nothing new: it runs inside the application's own
  `VERIFYING APPLICATIONS:` row, which opens for it when no scan does.

**Only where the base belongs to this target.** The recorded checksum is what
the next deploy compares, and on a promotion across environments it is the
SOURCE's (ADT #962). So the base moves only for an import onto the
application's own id in the environment the export recorded: a retarget,
`-app 0` and a promotion leave it alone, and so does an export that recorded
no environment, which cannot say whose base it is.

**What is compared.** A narrowed import (`apex import -files`, ADT #1068) is
compared on the files it named; a whole-tree import on every file of the tree
and of the export. `deployments/` is never compared: measured on the same PDB,
the import stamps `sessionStateProtection.allowUrlsCreatedAfter` with its own
time into `deployments/default.json`, so that file differs after every import.
The static-file payloads are not compared either, since the export omits them
(`export_apex -files` owns them). Two files match when their
`file_payload_hash` does, the canonical form `tree_signature` hashes; which
files count lives in `shared/apexlang_hashes` since ADT #1138.

**A match also records each file's version** (ADT #1138), the one a drift judged
per file compares with: the imported files of a narrowed import, every file of
a whole-tree one. **After a drift that passed per file, only those versions are
recorded, never the checksum**: the application's checksum then carries the
other developer's change, which this tree does not hold, and recording it as
the base would let the next deploy overwrite that change unseen.

**Why the whole application is exported.** SQLcl exports a part of an
application only by component, `apex export-components -expcomponents
TYPE:ID` (`Help.properties` in `dbtools-apex.jar`), never by file, and a tree
file maps to no component id the deploy holds. The export is one
`APEX_EXPORT.GET_APPLICATION` call either way.
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from adt_ai.export_apex import queries as export_queries
from adt_ai.export_apex.one_request import collection_gateway
from adt_ai.export_apex.postprocess import (
    _bind_params,
    _blob_bytes,
    _export_options,
    apexlang_payload,
)
from adt_ai.patch.apex_change import read_last_change, same_developer
from adt_ai.patch.apex_signature import FETCH_COMMAND, recorded_export
from adt_ai.patch.deploy_settings import verify_readback
from adt_ai.shared.apex_checksum import read_apex_checksum
from adt_ai.shared.apex_store import ApexStore
from adt_ai.shared.apexlang_hashes import compared as compared
from adt_ai.shared.apexlang_hashes import payload_hashes, tree_hashes
from adt_ai.shared.apexlang_line_endings import lf_bytes
from adt_ai.shared.git_files import file_payload_hash
from adt_ai.shared.row_values import row_value
from adt_ai.validate.files import app_label

#: The step after the fetch: the tree takes what APEX wrote.
COMMIT_STEP = "commit what APEX wrote"


@dataclass(frozen=True)
class ApexReadback:
    """One application read back: the files that differ, empty when it matched."""

    app_id    : int
    differing : tuple[str, ...] = ()
    checksum  : str = ""

    @property
    def differs(self) -> bool:
        return bool(self.differing)


class Readback:
    """The deploy's readback, one application at a time, under a row that is open.

    Built once per deploy over the prepared imports. ``results`` is the deploy's
    own result list, read when an application is reached, by which time its
    `> BUILDING APP` row has finished; ``reverts`` is the revert list, read the
    same way. An application is read back at most once.

    With the key off nothing is read back, and the deploy still remembers what it
    imported as ``account`` (`record_deploys`), once every application is done.
    """

    def __init__(
        self,
        items      : Sequence[Any],
        root       : Path,
        config     : dict[str, Any],
        target_env : str,
        gateway_for: Callable[[int], Any],
        results    : Sequence[Any],
        reverts    : Sequence[Any],
        account    : str = "",
    ) -> None:
        self.imported = items
        self.account = account
        self.root = root
        self.config = config
        self.target_env = target_env
        self.gateway_for = gateway_for
        self.results = results
        self.reverts = reverts
        self.items = {
            item.target_id: item for item in items
            if verify_readback(config) and owns_base(item, root, target_env)
        }
        self.reports: list[ApexReadback] = []

    @property
    def differs(self) -> bool:
        return any(report.differs for report in self.reports)

    def after_release(self, app_id: int) -> None:
        """Read ``app_id`` back, if it is due, inside the scan row still open."""
        item = self.items.pop(app_id, None)
        if item is not None and landed(item, self.results, self.reverts):
            self.reports.append(self._read(item))

    def remaining(self, rows: Any) -> None:
        """Every application no scan row covered, each under a row of its own.

        The `VERIFYING APPLICATIONS:` rows `deploy_verify_scan` streams, opened
        here when no scan ran (Jan, 2026-12-09), so the wait has a row.
        """
        for app_id in sorted(self.items):
            item = self.items.pop(app_id)
            if not landed(item, self.results, self.reverts):
                continue
            label = app_label(item.target_id, item.alias_for_target)
            if rows is not None:
                rows.begin(label)
            try:
                report = self._read(item)
            finally:
                if rows is not None:
                    rows.finish(label, "")
            self.reports.append(report)
        record_deploys(
            self.imported, self.results, self.reverts, self.root, self.target_env,
            self.gateway_for, self.account,
        )

    def _read(self, item: Any) -> ApexReadback:
        """The readback, or a match recording nothing when the export cannot be read.

        A read that fails (a grant, a transport with no session) leaves the base
        where `export_apex` put it, which is the deploy with the key off: the
        next deploy is refused as drift exactly as before, so nothing is lost.
        """
        try:
            return read_back(
                self.gateway_for(item.target_id), item, self.root, self.config, self.target_env
            )
        except Exception:  # noqa: BLE001 - an unread readback is the key off
            return ApexReadback(item.app_id)


def landed(item: Any, results: Sequence[Any], reverts: Sequence[Any]) -> bool:
    """Its import row succeeded and no revert put the old application back."""
    from adt_ai.patch.apex_deploy import BUILDING_APP_ROW

    imported = any(
        result.file == BUILDING_APP_ROW and result.app_id == item.target_id
        and result.status == "SUCCESS"
        for result in results
    )
    reverted = any(getattr(revert, "app_id", None) == item.target_id for revert in reverts)
    return imported and not reverted


def record_deploys(
    items       : Sequence[Any],
    results     : Sequence[Any],
    reverts     : Sequence[Any],
    root        : Path,
    target_env  : str,
    gateway_for : Callable[[int], Any],
    account     : str,
) -> None:
    """Remember what each import put on its own application, and as whom (ADT #1147).

    APEX records a deploy by its developer and never by its files, so without this
    the next refusal could not tell the developer's own file from a colleague's
    (`apex_change.py`). The time is the one APEX gave the import's stamp, which is
    what recognises the deploy in its log. Nothing here can fail a deploy that landed.
    """
    for item in items:
        if not (account and landed(item, results, reverts) and owns_base(item, root, target_env)):
            continue
        with contextlib.suppress(Exception):
            stamp = read_last_change(gateway_for(item.target_id), item.target_id)
            hashes = tree_hashes(item.staged)
            names = imported_names(item) or tuple(hashes)
            with ApexStore.load(root) as store:
                store.store_deployed_files(
                    item.app_id,
                    {name: hashes[name] for name in names if name in hashes},
                    by = account,
                    at = (
                        stamp.on if same_developer(stamp.by, account)
                        else datetime.now().strftime("%Y-%m-%d %H:%M")
                    ),
                )


def owns_base(item: Any, root: Path, target_env: str) -> bool:
    """Is this import the one whose base the store records?

    Its own id, never a retarget or a working copy, and the environment the
    export recorded, never a promotion or an export that recorded none.
    """
    if item.target_id != item.app_id:
        return False
    recorded = recorded_export(root, item.app_id).checksum_env
    return bool(recorded and target_env) and recorded.upper() == target_env.upper()


def read_back(
    gateway    : Any,
    item       : Any,
    root       : Path,
    config     : Mapping[str, Any],
    target_env : str,
) -> ApexReadback:
    """Export ``item``'s application, compare, and record its checksum on a match.

    The checksum is read first, as `export_apex` reads it: the export's own APEX
    session moves the value on some instances (ADT #962).
    """
    checksum = read_apex_checksum(gateway, item.target_id)
    exported = exported_files(gateway, item.target_id, config)
    names = imported_names(item)
    differing = differences(item.staged, names, exported)
    if not differing:
        with ApexStore.load(root) as store:
            store.store_file_hashes(
                item.app_id, payload_hashes(exported, names or None), replace=not names
            )
            if checksum and not getattr(item, "drift_judged", False):
                store.store_checksum(item.app_id, checksum, env=target_env)
    return ApexReadback(item.app_id, differing, checksum)


def exported_files(gateway: Any, app_id: int, config: Mapping[str, Any]) -> dict[str, bytes]:
    """The application as `export_apex -apexlang` would write it, keyed by tree path."""
    session = collection_gateway(gateway, "patch", export_queries.EXPORT_START_QUERY)
    session.execute(export_queries.EXPORT_START_QUERY, {"app_id": app_id})
    sql = export_queries.EXPORT_APEXLANG_QUERY
    session.execute(sql, _bind_params(sql, {"app_id": app_id, **_export_options(config)}))
    files: dict[str, bytes] = {}
    for row in session.fetch_all(export_queries.FETCH_FILES_QUERY):
        relative = str(row_value(row, "FILE_NAME") or "").removeprefix(f"f{app_id}/")
        if not compared(relative):
            continue
        blob = row_value(row, "BLOB_CONTENT")
        if blob is not None:
            files[relative] = _blob_bytes(blob)
        else:
            text = str(row_value(row, "CLOB_CONTENT") or "")
            files[relative] = lf_bytes(apexlang_payload(text, relative))
    return files


def imported_names(item: Any) -> tuple[str, ...]:
    """What the import wrote: the named files, else every file of the tree."""
    if item.files_only:
        return tuple(sorted(path.relative_to(item.staged).as_posix() for path in item.files_only))
    return ()


def differences(
    tree     : Path,
    names    : Sequence[str],
    exported : Mapping[str, bytes],
) -> tuple[str, ...]:
    """The tree paths whose bytes the export does not reproduce.

    ``names`` empty means the whole tree was imported, so every compared file
    on either side counts, and one only APEX holds differs too.
    """
    if names:
        wanted = set(names)
    else:
        on_disk = {
            path.relative_to(tree).as_posix()
            for path in tree.rglob("*") if path.is_file()
        }
        wanted = {name for name in on_disk | set(exported) if compared(name)}
    differing = []
    for name in sorted(wanted):
        path = tree / name
        theirs = exported.get(name)
        mine = path.read_bytes() if path.is_file() else None
        if mine is None or theirs is None or file_payload_hash(mine) != file_payload_hash(theirs):
            differing.append(name)
    return tuple(differing)


def readback_lines(report: ApexReadback) -> list[str]:
    """Jan's pick A: headline, what was left as it is, the files, the way out.

    The rows under the header `cli/patch_revert_render` prints.
    """
    return [
        f"  APP {report.app_id} READS BACK DIFFERENT FROM YOUR TREE",
        "",
        "  The application stays as imported, its base is not recorded.",
        "",
        *(f"  {name}" for name in report.differing),
        "",
        f"  1) {FETCH_COMMAND.format(app_id=report.app_id)}",
        f"  2) {COMMIT_STEP}",
    ]


__all__ = [name for name in globals() if not name.startswith("_")]
