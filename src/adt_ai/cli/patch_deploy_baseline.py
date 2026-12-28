"""The hash baseline's half of `adtai patch -deploy`.

Split out of `commands_patch_deploy.py` by ADT #1142, when binding the baseline
to its database pushed that module against the 24 KB context guard. The seam:
that module opens databases and runs the deploy, this one decides what the
deploy says about the baseline and what it records in it. `advance_baseline`
is re-exported there, so its pre-split import path still works.
"""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from adt_ai.cli.constants import PatchError, PatchWorkspace, print_adt_header
from adt_ai.cli.context import _project_relative
from adt_ai.cli.patch_hash_mode import BASELINE_STAMP_FORMAT, print_baseline_stats
from adt_ai.patch.baseline_advance import merge_landed_files
from adt_ai.patch.baseline_identity import (
    DatabaseIdentity,
    mismatched,
    read_baseline_identity,
    warning_rows,
)
from adt_ai.patch.hashes import (
    read_baseline,
    read_patch_deletions,
    read_patch_hashes,
    resolve_baseline_path,
)
from adt_ai.patch.models import DeploymentResult
from adt_ai.shared.file_list import print_file_rows

ANOTHER_DATABASE_HEADER = "WARNING - BASELINE RECORDED ON ANOTHER DATABASE:"


def hash_built(workspace: PatchWorkspace, config: dict[str, object], ref: str | None) -> bool:
    """Whether this deploy advances a baseline at all: its folder's `hashes.log`."""
    try:
        folder, _plan = workspace.deployment_plan(config, ref=ref)
    except PatchError:
        return False
    shipped, _commits = read_patch_hashes(folder.path)
    return bool(shipped or read_patch_deletions(folder.path))


def print_another_database(
    root: Path,
    config: dict[str, object],
    target_env: str,
    identity: DatabaseIdentity | None,
) -> None:
    """Name a baseline recorded on another database, before anything is written.

    Jan's pick (ADT #1142): a warning naming both databases, and the patch is
    still deployed. Only the default baseline is read, since that is the one
    the deploy advances, whatever `-hash FILE` the build compared against.
    """
    recorded = read_baseline_identity(resolve_baseline_path(root, config, target_env, None))
    if recorded is None or identity is None or not mismatched(recorded, identity):
        return
    print_adt_header(ANOTHER_DATABASE_HEADER)
    for row in warning_rows(recorded, identity, target_env):
        print(row)
    print()


def advance_baseline(
    root: Path,
    config: dict[str, object],
    args: argparse.Namespace,
    workspace: PatchWorkspace,
    *,
    ref: str | None,
    results: list[DeploymentResult],
    scans: Sequence[Any] = (),
    reverts: Sequence[Any] = (),
    identity: DatabaseIdentity | None = None,
) -> None:
    """Record what this deploy actually landed, for a hash-built patch (ADT #447).

    Three rules, and each one is a way the baseline could otherwise start lying:

    * **Only a hash-built patch advances anything.** The marker is the folder's
      own `hashes.log`, which only `-create -hash` writes, so a commit-built
      patch is untouched. Jan, 2026-08-21: *"For normal patches you dont touch
      it. User should not be mixing these modes."*
    * **Only the files that patch shipped move**, so work done between `-create`
      and `-deploy` stays pending instead of being recorded as deployed.
    * **Only the files whose own step SUCCEEDED**: a database file's install
      script, and for an APEXlang file the import that landed its application in
      place and was neither reverted nor failed by the scan (``scans``,
      ``reverts``, ADT #923). `patch/baseline_advance.py` owns the rules and the
      write; this owns when they run and what the console says.

    ``identity`` is the database the connection blocks read (ADT #1142).
    """
    try:
        folder, _plan = workspace.deployment_plan(config, ref=ref)
    except PatchError:
        return
    merged = merge_landed_files(
        root,
        config,
        folder.path,
        results,
        target_env = args.target or "-",
        stamp      = datetime.now().strftime(BASELINE_STAMP_FORMAT),
        scans      = scans,
        reverts    = reverts,
        identity   = identity,
    )
    if merged is None:
        return
    path, advanced, removed = merged
    total = len(read_baseline(path))
    print_adt_header("UPDATING BASELINE:")
    # One row, and flat: a baseline file is named rather than listed, so there is
    # nothing for a folder line to group (ADT #504). Through the shared renderer
    # all the same, so the dash and the indent have one home.
    print_file_rows([_project_relative(path, root)], nested=False)
    # `ADVANCED` is the files whose hash actually moved; everything else in the
    # baseline is untouched by design, and saying so is what makes the number
    # readable rather than a riddle beside the header (`#453`). `REMOVED` is
    # the deletions this deploy landed, which left the baseline (`#983`); they
    # are no longer in `TOTAL`, so `UNCHANGED` is counted without them.
    print_baseline_stats(
        {
            "ADVANCED" : advanced,
            "REMOVED"  : removed,
            "UNCHANGED": total - advanced,
            "TOTAL"    : total,
        },
        total = total,
    )


__all__ = [
    "ANOTHER_DATABASE_HEADER",
    "advance_baseline",
    "hash_built",
    "print_another_database",
]
