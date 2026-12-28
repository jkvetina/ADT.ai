"""The loop that actually runs a patch folder's install scripts.

Split out of ``runner.py`` when ADT #434 pushed that module past the 20 KB
context guard. The seam is one the ``patch`` package already draws around this
work: ``deploy.py`` owns the payload, the log and the transcript parsing,
``deploy_progress.py`` owns the counting, and the loop that drives both was the
only piece still living on ``PatchWorkspace``. A module that crosses the guard is
split, never registered as debt.

``PatchWorkspace.deploy_patch`` stays as the entry point and delegates here, so
no caller and no test learns a new name.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import datetime
from functools import partial
from typing import Any

from adt_ai.patch import settings
from adt_ai.patch.apex_app_lock import PageLock
from adt_ai.patch.apex_backup import ApexBackup, back_up_targets, revert_failed_scans
from adt_ai.patch.apex_deploy import ApexImportItem, prepare_apex_imports, run_apex_imports
from adt_ai.patch.apex_import import ApexTarget
from adt_ai.patch.apex_lock import build_status_lock, release_targets
from adt_ai.patch.apex_readback import Readback
from adt_ai.patch.apex_release import deploy_release_drifts
from adt_ai.patch.apex_scan import scanned_app_ids
from adt_ai.patch.apex_validate import ApexlangValidation
from adt_ai.patch.deploy import (
    _deployment_error_excerpt,
    _deployment_payload,
    _deployment_succeeded,
    _invalid_objects,
    _not_deployed_result,
    _recompile_invalid_objects,
    _verify_view_columns,
    _write_deployment_log,
    reset_deployment_spool,
)
from adt_ai.patch.deploy_post import (
    EarlyRelease,
    HeldLastRow,
    gateway_for_app,
    scan_labels,
    verify_streamed,
)
from adt_ai.patch.deploy_progress import (
    _countable_references,
    _deploy_progress_reader,
    _deployment_progress,
)
from adt_ai.patch.deploy_receipt import installed_app_id
from adt_ai.patch.deploy_sequence import deployment_sequence
from adt_ai.patch.layout import deploy_log_folder, ensure_deploy_log_folder
from adt_ai.patch.models import DeploymentPlanItem, DeploymentResult, DeploymentRunResult
from adt_ai.patch.templates import for_target
from adt_ai.shared.sqlcl_errors import SqlclNotConnectedError, SqlclScriptError, SqlclTimeoutError


def run_deployment(
    workspace: Any,
    config: dict[str, Any],
    *,
    ref: str | None,
    target_env: str,
    gateway_factory: Callable[[str], Any],
    dev_gateway_factory: Callable[[str], Any] | None = None,
    force: bool = False,
    continue_on_error: bool = False,
    reporter: Any = None,
    apex_target: ApexTarget | None = None,
    apex_version: str | None = None,
    apex_account: str = "",
    signature_gateway_factory: Callable[[str, str], Any] | None = None,
    validation: ApexlangValidation | None = None,
) -> DeploymentRunResult:
    """Deploy every script in the patch folder, reporting progress as it goes.

    ``reporter`` is the console's hook into the loop (ADT #273). Without it the
    whole run was silent until it finished and the caller printed the finished
    table, so a 42-file deploy looked stuck on the connection block for its
    entire duration. It is optional and duck-typed, ``begin_deploy(plan)`` before
    the first script, ``begin_script(item)`` before each blocking
    ``sqlcl_request``, ``end_script(result)`` after it, ``end_deploy(results)`` at
    the close, so every existing caller and test keeps working unchanged.
    ADT #434 adds one more in the same shape, ``advance(deployed, total)`` while a
    script is still running, and looks for it the same optional way.

    ``apex_target`` is `-app` (ADT #592), and ``None`` is every run that did not
    pass it: no APEXlang tree is staged, no signature is read, and the loop below
    is byte for byte the deploy it has always been. When it IS passed, the
    application trees are staged and gated BEFORE the first install script, so a
    refusal costs no database write at all, and each tree is imported between
    its application's `init` and `end` scripts (ADT #735, `deployment_sequence`).

    ``apex_version`` is the release the connection block already probed, handed
    down rather than probed again, and it gates the post-deploy scan (ADT #676).

    ``apex_account`` travels the same way and stamps a retargeted import as the
    developer who deployed it (ADT #682), and is who a 26.2+ target's
    application lock is held as (#1056); it reaches the run from the CLI edge
    because that is where `-config-dir` is known.

    ``signature_gateway_factory`` is the cross-environment check's own
    connection (ADT #962), read on the export's recorded environment rather
    than ``target_env`` when the two differ.

    ``validation`` is the compile gate `prepare_apex_imports` asks before the
    first script (ADT #964), shared with a `-create` in the same run.
    """
    folder, plan = workspace.deployment_plan(config, ref=ref)
    target = target_env.upper()
    log_folder = folder.path / deploy_log_folder(config, target)
    # **One reading of the clock for the whole run** (`#929`). The scan report,
    # the revert report and the build-status timeline promise to sort together
    # in `logs_<TARGET_ENV>/`, and each of them used to render its name from its
    # own `datetime.now()`. Those moments are minutes apart on a real deploy --
    # the scan after the last script, the revert after the scan, the release in
    # the `finally` -- so the promise held only for a fixture that ran inside one
    # second, and CI eventually caught even that (`...220555` against
    # `...220556`). The backup carries no stamp since `#963`. Read here
    # because this is where the run begins for everything it writes; the per-file
    # deployment log keeps its own reading, see `settings.deploy_log_name`.
    moment = datetime.now()
    # Before the first script runs, never after: `_write_deployment_log`
    # also creates this folder, but only once SQLcl has already failed to
    # open its spool. Git does not track an empty directory, so a patch
    # folder that arrives by clone has none even when `-create` seeded one
    # (ADT #270).
    ensure_deploy_log_folder(folder.path, config, target)
    gateways = {
        schema: gateway_factory(schema)
        for schema in sorted({item.schema for item in plan})
    }
    # **The whole body sits inside the lock's `with`, so the release is a
    # `finally`** (ADT #726): a stranded `RUN_ONLY` does not heal on the next
    # deploy. The schemas come off the plan rather than off the prepared items,
    # because the release has to work on the path where `prepare_apex_imports`
    # raised and there are no items to read.
    lock_schemas = {app_id: item.schema for item in plan if (app_id := item.app_id) is not None}
    with build_status_lock(
        gateways,
        gateway_factory,
        root       = workspace.root,
        config     = config,
        schemas    = lock_schemas,
        target_env = target,
        log_folder = log_folder,
        moment     = moment,
    ) as apex_locks:
        releases = EarlyRelease(apex_locks, partial(
            release_targets,
            gateway_factory = lambda schema: gateways.get(schema) or gateway_factory(schema),
            root = workspace.root, config = config, schemas = lock_schemas,
            target_env = target, log_folder = log_folder, moment = moment,
        ))
        # Before `begin_deploy`, so the streamed table sizes itself on every row it
        # is going to show, and before the first script, so a refused signature check
        # leaves the database untouched (ADT #592).
        page_locks: list[PageLock] = []
        apex_items, apex_notes = prepare_apex_imports(
            workspace.root,
            config,
            sorted({item.app_id for item in plan if item.app_id}),
            list(folder.files),
            apex_target,
            gateway_factory,
            force = force,
            locks = apex_locks,
            target_env = target,
            signature_gateway_factory = signature_gateway_factory,
            validation = validation,
            account = apex_account, patch_name = folder.path.name, page_locks = page_locks,
            file_rows = getattr(reporter, "file_rows", None),  # ADT #1138
        )
        for imported in apex_items:
            if imported.schema not in gateways:
                gateways[imported.schema] = gateway_factory(imported.schema)
        # One sequence for the whole run (ADT #735): the scripts in plan order, and
        # each application's import right after its `init` half, so the table reads
        # `init`, `> BUILDING APP`, `end`. The import used to sit after the LAST
        # script, which put the `apex_end` template, the version stamp and the build
        # status in front of the import they exist to follow.
        sequence = deployment_sequence(plan, apex_items, config, commits=len(folder.commits))
        results: list[DeploymentResult] = []
        apex_backups: dict[int, ApexBackup] = {}
        if reporter is not None:
            # What the imports are about to unlock, warned before they run (#1056).
            if page_locks and (warn := getattr(reporter, "page_locks", None)) is not None:
                warn(page_locks)
            # A drift no imported file carries, which therefore deploys (#1138).
            passed = [item for item in apex_items if item.drift_judged]
            if passed and (warn := getattr(reporter, "drifts_passed", None)) is not None:
                warn(passed)
            # Trees older than this target's APEX (#1064); the import succeeds anyway.
            if drifts := deploy_release_drifts(reporter, apex_items, apex_version, gateways):
                reporter.apex_releases(drifts)
            reporter.begin_deploy([step.plan_item for step in sequence])
            # The table's last row stays open over the post-deploy reads (ADT #988).
            reporter = HeldLastRow(reporter)
        for position, step in enumerate(sequence):
            if step.imported is not None:
                # A tree imports onto the objects its pages query, so an import
                # behind any error is NOT RUN rather than imported over a
                # half-deployed schema, under `-continue` too. The row stays in the
                # table either way (`#254`'s rule, one step out).
                if any(result.status == "ERROR" for result in results):
                    skipped = _not_deployed_result(step.plan_item)
                    results.append(skipped)
                    if reporter is not None:
                        reporter.end_script(skipped)
                else:
                    # **Immediately before the import, and only then** (`#727`).
                    # Earlier is a round trip per application on every run refused
                    # by a gate or stopped by a failed script, none of which wrote
                    # anything to put back; later is a copy of the tree this patch
                    # just landed. One application per step since `#735`, so the
                    # copy is taken once its `init` half has run and before the
                    # first byte of the import is written. Into the patch's own
                    # `backup_<ENV>/`, where a file an earlier deploy of this
                    # patch kept is left as it is (`#963`). Taken under the
                    # import's own open row (ADT #988): the `init` row above
                    # has finished, and a finished row announces nothing.
                    def back_up(item: ApexImportItem) -> None:
                        apex_backups.update(
                            back_up_targets(
                                [item],
                                gateway_factory,
                                folder     = folder.path,
                                target_env = target,
                            )
                        )

                    results.extend(
                        run_apex_imports(
                            [step.imported],
                            workspace.root,
                            gateway_factory,
                            lambda file, status, output: _write_deployment_log(
                                config, folder.path, target, file, status, output
                            ),
                            order_from = position,
                            commits    = len(folder.commits),
                            force      = force,
                            reporter   = reporter,
                            account    = apex_account,
                            backups    = (
                                apex_backups if settings.revert_on_scan_failure(config) else None
                            ),
                            locks      = apex_locks,
                            before_import = (
                                back_up if settings.revert_on_scan_failure(config) else None
                            ),
                        )
                    )
            else:
                result = _run_install_script(
                    step.plan_item,
                    workspace         = workspace,
                    folder            = folder,
                    config            = config,
                    target            = target,
                    gateways          = gateways,
                    apex_items        = apex_items,
                    continue_on_error = continue_on_error,
                    reporter          = reporter,
                )
                results.append(result)
                if reporter is not None:
                    reporter.end_script(result)
            if results[-1].status == "ERROR" and not continue_on_error:
                # Report the steps the run never reached instead of dropping them
                # from the table entirely (ADT #254).
                unrun = [
                    _not_deployed_result(later.plan_item)
                    for later in sequence[position + 1 :]
                ]
                results.extend(unrun)
                if reporter is not None:
                    # They still belong in the streamed table: a run that died on
                    # script 1 of 3 has to show the two it never reached, or the
                    # table reads as a one-script patch that failed.
                    for skipped in unrun:
                        reporter.end_script(skipped)
                break
        # **The post-deploy reads run under the table's LAST row, held open**
        # (ADT #988, Jan's call): recompiling what the scripts invalidated and
        # checking the view columns print no row of their own. `#372` held the
        # whole table open for them, which the tightened guard no longer counts
        # once its rows have finished; `#360`'s `FINISHING THE DEPLOY:`,
        # `RECOMPILING INVALID OBJECTS` and `VERIFYING VIEW COLUMNS` stay deleted.
        try:
            recompiled = _recompile_invalid_objects(gateways)
            # **What the pass FIXED is a second read, never the worklist** (`#658`):
            # a COMPILE that fails raises nothing. Skipped when nothing was invalid.
            still_invalid = _invalid_objects(gateways) if recompiled else []
            view_mismatches = (
                _verify_view_columns(folder.files, config, gateways, dev_gateway_factory)
                if dev_gateway_factory
                else []
            )
            # A lock no scan row will cover is released under this row (ADT #988).
            landed = scanned_app_ids(results)
            scanning = set(landed) if settings.verify_deploy_scan(config) else set()
            releases(set(apex_locks) - scanning)
        finally:
            if isinstance(reporter, HeldLastRow):
                reporter.release()
        if reporter is not None:
            reporter.end_deploy(results)
            # What the table's own sections say, printed before the scan opens
            # its section so the screen keeps its order (optional hook).
            deployed = getattr(reporter, "deployed", None)
            if deployed is not None:
                deployed(results, view_mismatches, still_invalid)
        # **The application is asked whether its own SQL still parses** (`#676`),
        # once per application this run landed, each under its own streamed row
        # (ADT #988). **The write a failed scan condemns is undone** (`#727`)
        # inside that same row: only an application THIS run imported has a
        # backup, and under `-continue` nothing is reverted -- the backup is
        # still the way back if the waived findings turn out to matter. Its
        # build-status lock is released last, after any revert has imported.
        apex_reverts: list[Any] = []
        # ADT #1139: each in-place import read back once its lock is released.
        readback = Readback(apex_items, workspace.root, config, target,
                            gateway_for_app(results, gateways), results, apex_reverts, apex_account)

        def revert(report: Any) -> list[str]:
            if apex_backups and not continue_on_error:
                apex_reverts.extend(revert_failed_scans(
                    [report], apex_backups, gateway_for_app(results, gateways),
                    root=workspace.root, log_folder=log_folder, config=config, moment=moment,
                ))
            releases([report.app_id])
            if not report.failed:
                readback.after_release(report.app_id)
            return releases.note(report)

        apex_scans = (
            verify_streamed(
                landed,
                gateway_for_app(results, gateways),
                rows         = getattr(reporter, "scan_rows", None),
                labels       = scan_labels(workspace.root, landed, apex_items),
                root         = workspace.root,
                after_scan   = revert,
                apex_version = apex_version,
                log_folder   = log_folder,
                config       = config,
                moment       = moment,
            )
            if settings.verify_deploy_scan(config)
            else []
        )
        readback.remaining(getattr(reporter, "scan_rows", None))
        # **`-continue` waives the verdict** (`#749`), computed once so the console
        # and the status cannot disagree about whether a waiver happened.
        scan_waived = continue_on_error and any(report.failed for report in apex_scans)
        # A findings row fails the run (Jan, 2026-09-02). Unlike `still_invalid`
        # beside it, this IS patch-scoped -- the scan reads one application, the one
        # this patch just deployed -- so it cannot fail a deploy over somebody
        # else's month-old debt, which is the reason that one deliberately does not.
        #
        # `-continue` waives that clause and only that clause (`#749`): Jan chose
        # SUCCESS with chips, so a pipeline gating on the exit code is not blocked
        # by findings the operator asked to carry on past. The SCRIPT clause is
        # deliberately not guarded -- `-continue` has never laundered a failed
        # install script into SUCCESS and still does not.
        status = (
            "ERROR"
            if any(result.status == "ERROR" for result in results)
            or (not continue_on_error and any(report.failed for report in apex_scans))
            or readback.differs
            else "SUCCESS"
        )
        return DeploymentRunResult(
            folder          = folder,
            # The APEX rows belong to the plan, not beside it: the finished table is
            # rendered from `plan` when nothing streamed, so a plan short of them
            # would print an import that ran and a table that does not mention it.
            plan            = [step.plan_item for step in sequence],
            results         = results,
            status          = status,
            view_mismatches = view_mismatches,
            recompiled      = recompiled,
            still_invalid   = still_invalid,
            apex_notes      = apex_notes,
            apex_scans      = apex_scans,
            apex_reverts    = apex_reverts,
            apex_backups    = apex_backups,
            apex_locks      = releases.ledger(),
            scan_waived     = scan_waived,
            apex_readbacks  = readback.reports,
        )



def _run_install_script(
    item: DeploymentPlanItem,
    *,
    workspace: Any,
    folder: Any,
    config: dict[str, Any],
    target: str,
    gateways: dict[str, Any],
    apex_items: list[ApexImportItem],
    continue_on_error: bool,
    reporter: Any,
) -> DeploymentResult:
    """Run one install script through SQLcl and read its outcome into a row.

    The body of the deploy loop as it stood before ADT #735 interleaved the
    imports; lifted out unchanged so the loop reads as the sequence it walks.
    """
    if reporter is not None:
        reporter.begin_script(item)
    started_at = time.monotonic()
    reset_deployment_spool(config, folder.path, target, item.file)
    # Read BEFORE the call, not after (ADT #434). These are the same two
    # numbers the result below records; a live reader needs them while the
    # script is running, and reading the install script twice to get them at
    # two different times is how the two answers start to differ. Read as this
    # target runs it (#924 F33).
    deployed_total, allowed = _countable_references(
        for_target(item.path.read_text(encoding="utf-8", errors="replace"), config, target),
        workspace.root,
        folder.path,
        config,
    )
    # Passed only when there is a reader, the convention `OracleGateway._run`
    # already applies to `oci` for the same reason: a gateway that never
    # serves a live console is called with the exact arguments it always was.
    reader = _deploy_progress_reader(allowed, deployed_total, reporter)
    execution_failed = False
    try:
        output = gateways[item.schema].sqlcl_request(
            _deployment_payload(
                item.path, continue_on_error=continue_on_error, config=config, target_env=target,
            ),
            folder.path,
            **({"on_line": reader} if reader is not None else {}),
        )
    except (SqlclScriptError, SqlclNotConnectedError, SqlclTimeoutError) as error:
        execution_failed = True
        output = str(error)
    # Measured around the SQLcl call alone, the log write and the
    # transcript parsing below are ADT.ai's own bookkeeping, and folding
    # them in would report the tool's overhead as the script's cost.
    seconds = time.monotonic() - started_at
    status = "SUCCESS" if not execution_failed and _deployment_succeeded(output) else "ERROR"
    log_path = _write_deployment_log(
        config, folder.path, target, item.file, status, output,
        retain_output=execution_failed,
    )
    return DeploymentResult(
        order   = item.order,
        file    = item.file,
        schema  = item.schema,
        app_id  = installed_app_id(item, apex_items, workspace.root, config, target),
        files   = item.files,
        commits = item.commits,
        status  = status,
        log_path= log_path,
        # Still read off the transcript the run kept, never off the live
        # counter beside it: what a deploy REPORTS is a property of its own
        # log, and a display counter that drifted would take the record with
        # it. The two agree by construction, both filter on `allowed`.
        deployed= _deployment_progress(output, allowed),
        deployed_total = deployed_total,
        error_excerpt  = (
            tuple(_deployment_error_excerpt(output)) if status == "ERROR" else ()
        ),
        seconds = seconds,
    )


__all__ = ["run_deployment"]
