"""A drift judged on the files a deploy imports, not the whole application.

ADT #1138. A `patch -deploy -app` refused whenever the application's checksum
moved since the export (`apex_signature.py`, ADT #592), also when the change sat
on a page the patch does not carry, although on APEX 26.2 an import into the
application's own id writes only the patch's `.apx` files (`apex_files.py`, ADT
#1068). Under `deploy_drift_scope: files`, Jan's pick and the shipped value, a
drifted deploy of that kind exports the application and compares only the files
it is about to import: it is refused only when one of them changed on the
target, with today's screen, and a change anywhere else passes. `app` refuses
any change, as before. A whole-tree import, a retarget, a working copy, a
promotion across environments and a target below 26.2 judge the whole
application under either value.

**What a file is compared with.** The version the last export recorded, one hash
per file in `apex.db` (`tree_files`, written by `export_apex -apexlang` and by a
matching readback, ADT #1139). Neither git nor the checksum could say it: the
merge base is the commit the export was taken AT, before its files were written.
A file is unchanged when its live copy matches that version, or matches the
file being deployed (an earlier deploy of this patch landed it: nothing would be
lost), or when neither the target nor the record holds it (a new page). A file
with no recorded version that the target holds in another form cannot be
judged, and is changed: a store written before ADT #1138 refuses as before
until the next export fills it.

**Why the whole application is exported.** SQLcl exports a part of an
application only by component (`apex export-components -expcomponents
TYPE:ID`), never by file, so this is `apex_readback.exported_files`, the one
`APEX_EXPORT.GET_APPLICATION` call, of which only the imported files are read.

Jan's console picks, 2026-12-10: the export runs under a row of its own
(`CHECKING YOUR FILES ON THE TARGET:`), a drift that passed is a WARNING before
the deploy table, and the import log gains a `DRIFT JUDGED` row.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from adt_ai.patch.apex_change import change_record, same_developer
from adt_ai.patch.apex_files import candidate_files, files_only
from adt_ai.patch.apex_readback import exported_files
from adt_ai.patch.apex_signature import DRIFTED, ApexSignatures, change_rows, drift_message
from adt_ai.patch.deploy_settings import DRIFT_SCOPE_FILES, drift_scope, verify_readback
from adt_ai.shared.apex_store import ApexStore
from adt_ai.shared.apexlang_hashes import payload_hashes
from adt_ai.shared.git_files import file_payload_hash
from adt_ai.validate.files import app_label

#: The section the export's rows stream under (Jan, 2026-12-10).
CHECKING_HEADER = "CHECKING YOUR FILES ON THE TARGET:"

#: The warning a drift that passed prints before the deploy table, per app.
PASSED_HEADER = "WARNING - APP {app_id} CHANGED OUTSIDE YOUR FILES:"

#: Its first line, saying why the deploy runs on.
PASSED_LINE = "  none of the files this patch imports changed, so it deploys"


@dataclass(frozen=True)
class FileDrift:
    """The files one deploy judged, and those of them that changed on the target."""

    app_id  : int
    checked : tuple[str, ...] = ()
    changed : tuple[str, ...] = ()
    #: The hash of each changed file on the target, to tell whose it is (#1147).
    live    : Mapping[str, str] = field(default_factory=dict, compare=False)

    @property
    def passed(self) -> bool:
        return not self.changed


def import_files(
    root        : Path,
    config      : Mapping[str, Any],
    signatures  : ApexSignatures,
    tree        : Path,
    patch_files : list[str],
    gateway     : Any,
    *,
    force       : bool,
    created     : bool,
    alias       : str = "",
    rows        : Any = None,
    account     : str = "",
) -> tuple[tuple[Path, ...], bool]:
    """The files the import names alone, and whether a drift was judged on them.

    The signature gate `apex_deploy.prepare_apex_imports` ran inline before ADT
    #1138, raising ``PatchError`` with today's refusal screen. A drifted deploy
    is refused unless `judged_per_file` hands it to the files and none of them
    moved; then it imports exactly those files. ``-force`` overwrites, which a
    subset would not, so it imports the whole tree as it always has.
    ``rows`` is `file_rows`, which streams the export under `CHECKING_HEADER`.
    ``account`` is the developer deploying, whose own change the refusal says so.
    """
    from adt_ai.patch.runner import PatchError

    in_place = signatures.target_id == signatures.app_id
    if not signatures.refused or force:
        only = files_only(
            root, tree, patch_files, in_place=in_place, signatures=signatures, gateway=gateway
        )
        return only, False
    only = candidate_files(
        root, tree, patch_files, in_place=in_place, signatures=signatures, gateway=gateway
    )
    drift = None
    if judged_per_file(config, signatures, only, created=created):
        drift = judge_drift(
            gateway, root, config, signatures, tree, only,
            label=app_label(signatures.app_id, alias), rows=rows,
        )
    if drift is None or not drift.passed:
        raise PatchError(_refusal(gateway, root, config, signatures, drift, account))
    return only, True


def _refusal(
    gateway    : Any,
    root       : Path,
    config     : Mapping[str, Any],
    signatures : ApexSignatures,
    drift      : FileDrift | None,
    account    : str,
) -> str:
    """The refusal's screen: the changed files, and whose change it is (ADT #1147).

    The setting is offered only where it would have helped: `deploy_verify_readback`
    records a base for an import onto the application's own id, never for a retarget
    or a promotion, whose refusal is about the source.
    """
    if signatures.on_source is not None:
        return drift_message(replace(signatures, last_change=signatures.source_change))
    if signatures.target_id != signatures.app_id or signatures.verdict != DRIFTED:
        return drift_message(signatures)
    signatures = attributed(gateway, root, signatures, drift, account)
    own = same_developer(signatures.last_change.by, account)
    return drift_message(
        signatures,
        drift.changed if drift is not None else (),
        own_deploy = own and not verify_readback(dict(config)),
    )


def attributed(
    gateway    : Any,
    root       : Path,
    signatures : ApexSignatures,
    drift      : FileDrift | None,
    account    : str,
) -> ApexSignatures:
    """``signatures`` naming who changed what this deploy would overwrite.

    The files ``drift`` found changed, or the application when none were judged.
    Shared with the `-create` warning, so both screens name the same person.
    """
    record = change_record(
        gateway, root, signatures.app_id,
        since=signatures.based_at, last=signatures.last_change, account=account,
    )
    change = (
        record.application() if drift is None else record.files(drift.changed, drift.live)
    )
    return replace(signatures, last_change=change)


def judged_per_file(
    config     : Mapping[str, Any],
    signatures : ApexSignatures,
    candidates : Sequence[Path],
    *,
    created    : bool = False,
) -> bool:
    """Is this drift one the files decide, rather than the whole application?

    ``candidates`` is `apex_files.candidate_files`, which is already empty for a
    retarget, a target below 26.2 and a patch the subset import cannot carry.
    """
    return (
        drift_scope(dict(config)) == DRIFT_SCOPE_FILES
        and signatures.verdict == DRIFTED
        and signatures.on_source is None
        and signatures.target_id == signatures.app_id
        and not created
        and bool(candidates)
    )


def judge_drift(
    gateway    : Any,
    root       : Path,
    config     : Mapping[str, Any],
    signatures : ApexSignatures,
    tree       : Path,
    candidates : Sequence[Path],
    *,
    label      : str,
    rows       : Any = None,
) -> FileDrift | None:
    """The files' verdict under the application's own row, or None to judge the app.

    None also when the export cannot be read: the refusal then stands exactly as
    it did before ADT #1138, which loses nothing.
    """
    if rows is not None:
        rows.begin(label)
    try:
        return judge_files(gateway, signatures.app_id, tree, candidates, root, config)
    except Exception:  # noqa: BLE001 - an unread export judges the whole application
        return None
    finally:
        if rows is not None:
            rows.finish(label, "")


def judge_files(
    gateway : Any,
    app_id  : int,
    tree    : Path,
    files   : Sequence[Path],
    root    : Path,
    config  : Mapping[str, Any],
) -> FileDrift:
    """Export ``app_id`` and name which of ``files`` changed since the last export."""
    exported = exported_files(gateway, app_id, config)
    with ApexStore.load(root) as store:
        recorded = store.file_hashes(app_id)
    names = tuple(sorted(path.relative_to(tree).as_posix() for path in files))
    changed = tuple(
        name for name in names
        if not unchanged(tree / name, exported.get(name), recorded.get(name))
    )
    return FileDrift(app_id, names, changed, payload_hashes(exported, changed))


def unchanged(mine: Path, live: bytes | None, recorded: str | None) -> bool:
    """One file's verdict: would importing ``mine`` overwrite somebody's work?"""
    if live is None:
        # Absent then and now is a new page; recorded and now gone, a deletion.
        return recorded is None
    live_hash = file_payload_hash(live)
    if recorded is not None and live_hash == recorded:
        return True
    return mine.is_file() and file_payload_hash(mine.read_bytes()) == live_hash


def drift_judged_lines(item: Any) -> list[str]:
    """The import log's `DRIFT JUDGED` row, under the signature rows (Jan's pick).

    The two checksum rows above it differ on a drift that passed, and without
    this row the log of a deploy that went ahead reads like one that should
    have been refused. None for every other import.
    """
    if not item.drift_judged:
        return []
    count = len(item.files_only)
    files = "file is" if count == 1 else "files are"
    return [
        f"--   DRIFT JUDGED     | per file: the {count} imported {files} unchanged on the target"
    ]


def passed_drift_lines(signatures: ApexSignatures) -> list[str]:
    """The rows under `PASSED_HEADER`: why it deploys, then who moved the app."""
    return [PASSED_LINE, "", *change_rows(signatures)]


__all__ = [name for name in globals() if not name.startswith("_")]
