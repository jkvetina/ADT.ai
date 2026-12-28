"""What `patch -deploy` writes beside an APEX application, and the keys behind it.

Split out of ``settings.py`` when ADT #726 pushed that module past the 24 KB
context guard, the same seam ADT #735 drew when it handed the stage names to
``stages.py``. What moved is one cohesive group rather than an arbitrary tail:
the artifacts an APEX deploy leaves in ``logs_<TARGET_ENV>/`` and the backup
it keeps in ``backup_<TARGET_ENV>/``, the one substitution they share, and the
three keys that decide whether each of them happens at all.

``settings`` re-exports every name here, so no caller and no test learns a new
one: `settings.apex_scan_log_name`, `settings.verify_deploy_scan` and the rest
keep working exactly as they read before the split.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

#: The scan log's name, deliberately NOT a config key and deliberately not
#: `.log`. `shared/deploy_status.DEPLOY_LOG_RE` reads every
#: `<stamp>_<stem>_<SUCCESS|ERROR>.log` for the latest script outcome. A scan
#: report is separate from that display; whole-run completion also requires
#: the verification result recorded in the target's deployment receipt.
APEX_SCAN_LOG_FILE = "{$TIMESTAMP}_apex_scan_{$APP}.txt"

#: The revert's own report, `.txt` for exactly the reason above: a `.log` here
#: would be read by `DEPLOY_LOG_RE` as a script outcome, and a revert is not a
#: script this patch installed.
APEX_REVERT_LOG_FILE = "{$TIMESTAMP}_apex_revert_{$APP}.txt"

#: Where the pre-import backup lands: the patch folder's own `backup_<ENV>/`,
#: one full SQL export per application (ADT #727, moved out of the logs by
#: #963). No `{$TIMESTAMP}`, because the file is kept from the first deploy of
#: the patch to that environment rather than taken again by every run.
#: Deliberately NOT a config key, like the three `.txt` names beside it.
APEX_BACKUP_FOLDER = "backup_{$TARGET_ENV}"
APEX_BACKUP_FILE = "f{$APP}.sql"
#: Every environment's backup folder in one patch folder, for the two readers
#: that keep them out of git and out of `patch -archive`.
APEX_BACKUP_GLOB = APEX_BACKUP_FOLDER.replace("{$TARGET_ENV}", "*")

#: The build-status timeline's own report (ADT #726), `.txt` for the same reason
#: the two above are: a `.log` here would be read by `DEPLOY_LOG_RE` as a script
#: outcome, and a lock is not a script this patch installed.
APEX_BUILD_STATUS_LOG_FILE = "{$TIMESTAMP}_apex_build_status_{$APP}.txt"

#: `deploy_build_status`, the three values it takes (ADT #726). `restore` locks
#: the application for the deploy and puts its status back afterwards,
#: `run_only` locks it and leaves it locked, `off` leaves build status alone.
BUILD_STATUS_RESTORE = "restore"
BUILD_STATUS_RUN_ONLY = "run_only"
BUILD_STATUS_OFF = "off"

#: Every accepted value, so an unknown one falls back rather than deploying
#: under a mode nobody wrote.
BUILD_STATUS_MODES = (BUILD_STATUS_RESTORE, BUILD_STATUS_RUN_ONLY, BUILD_STATUS_OFF)


def apex_scan_log_name(config: dict[str, Any], *, moment: datetime, app_id: int) -> str:
    """One application's post-deploy scan log, beside that deploy's own logs.

    Shares `today_deploy` with `deploy_log_name` so the scan and the deploy it
    verifies sort together in the folder; the rest of the name is fixed, see
    `APEX_SCAN_LOG_FILE` for why it is not configurable and not `.log`.
    """
    return apex_deploy_artifact(APEX_SCAN_LOG_FILE, config, moment=moment, app_id=app_id)


def apex_revert_log_name(config: dict[str, Any], *, moment: datetime, app_id: int) -> str:
    """One application's revert report, beside the scan that asked for it."""
    return apex_deploy_artifact(APEX_REVERT_LOG_FILE, config, moment=moment, app_id=app_id)


def apex_build_status_log_name(config: dict[str, Any], *, moment: datetime, app_id: int) -> str:
    """One application's build-status timeline, beside the deploy that held it."""
    return apex_deploy_artifact(
        APEX_BUILD_STATUS_LOG_FILE, config, moment=moment, app_id=app_id
    )


def apex_backup_path(folder: Path, target_env: str, app_id: int) -> Path:
    """`<patch folder>/backup_<ENV>/f<app>.sql`, one application's backup (ADT #963).

    Per environment, because each target held its own application before the
    patch reached it, and the environment is upper-cased the way `-target`
    names every other per-environment artifact.
    """
    return (
        folder
        / APEX_BACKUP_FOLDER.replace("{$TARGET_ENV}", target_env.upper())
        / APEX_BACKUP_FILE.replace("{$APP}", str(app_id))
    )


def apex_deploy_artifact(
    template: str,
    config  : dict[str, Any],
    *,
    moment  : datetime,
    app_id  : int,
) -> str:
    """The `{$TIMESTAMP}`/`{$APP}` substitution the APEX deploy artifacts share.

    Three names render from one pair of tokens, so the stamp they sort on is
    read from `today_deploy` in one place rather than in copies that can drift
    on the next format added.

    ``moment`` is the run's own reading of the clock, taken once in `deploy_run`
    (`#929`). One format read in one place was never enough on its own: the
    events are minutes apart on a real deploy, so callers reading the clock for
    themselves sorted together only on a run that finished inside a second.
    """
    from adt_ai.patch.settings import text_value

    stamp = moment.strftime(text_value(config, "today_deploy"))
    name = template
    for token, value in (("TIMESTAMP", stamp), ("APP", str(app_id))):
        name = name.replace(f"{{${token}}}", value).replace(f"#{token}#", value)
    return name


def apex_terminal_status(config: dict[str, Any], target_env: str) -> str:
    """`patch_apex_build_status` for one environment, read as the template reads it.

    A key reader, so it belongs beside the other three rather than inside the
    lock that asks the question (`#929`): `templates` renders a block per
    configured environment from the same map, and a second reading of that map
    living in `apex_lock` was one more place for the two to drift apart.

    Anything that is not a per-environment map answers "", which is the
    unconfigured case: locking an application is never a tool default.
    """
    statuses = config.get("patch_apex_build_status") or {}
    if not isinstance(statuses, dict):
        return ""
    return str(statuses.get(target_env or "") or "")


def verify_deploy_scan(config: dict[str, Any]) -> bool:
    """`deploy_verify_scan`: ask the application whether its own SQL still parses.

    On by default. After a deploy lands an APEX application, as a per-app install
    script or as an APEXlang import, ADT runs the APEX dependency scan against it
    and reads back every component property the scan could not compile. Findings
    are written to a log beside the deploy's own and mark the deploy ERROR,
    because an application that imported cleanly and cannot run a region query
    has not been deployed, it has been installed.

    False skips the scan entirely: no scan, no log, no effect on the status. For
    a target where the extra minute per application is not wanted, or an APEX
    older than 24.2, where the dictionary cannot answer.
    """
    from adt_ai.patch.settings import flag_value

    return flag_value(config, "deploy_verify_scan")


def revert_on_scan_failure(config: dict[str, Any]) -> bool:
    """`deploy_revert_on_scan_failure`: put the target back when the scan fails.

    On by default, and it only ever acts on a `patch -deploy -app` run. Before
    the APEXlang import writes, the live target is exported as one full SQL
    file into the patch's `backup_<TARGET_ENV>/f<app>.sql`, unless an earlier
    deploy of the patch already kept one there, and the import log names it on
    a `BACKUP` row; when `deploy_verify_scan` then reports a failing outcome for
    that application, the file is run back and a `REVERTED` row records the
    export the target carries afterwards.

    False keeps the backup step too: no export, no folder, and a failed scan
    leaves the imported tree in place, which is what every release before ADT
    #727 did. It also does nothing at all when `deploy_verify_scan` is off,
    because there is then no verdict for it to act on.
    """
    from adt_ai.patch.settings import flag_value

    return flag_value(config, "deploy_revert_on_scan_failure")


def verify_readback(config: dict[str, Any]) -> bool:
    """`deploy_verify_readback`: read an in-place import back and record its base.

    Off by default (Jan, 2026-12-09), and then a deploy is what it was before
    ADT #1139. On, a `patch -deploy -app` that landed an application on its own
    id, in the environment its tree was exported from, exports the files it
    imported and compares them with the tree: a match records the
    application's new checksum as the base the next deploy compares against,
    and a difference fails the deploy, leaving the application as imported.
    """
    from adt_ai.patch.settings import flag_value

    return flag_value(config, "deploy_verify_readback")


#: `deploy_drift_scope`'s two values (ADT #1138, Jan's pick, 2026-12-09).
DRIFT_SCOPE_FILES = "files"
DRIFT_SCOPE_APP   = "app"
DRIFT_SCOPES      = (DRIFT_SCOPE_FILES, DRIFT_SCOPE_APP)


def drift_scope(config: dict[str, Any]) -> str:
    """`deploy_drift_scope`: what a `patch -deploy -app` judges when the app moved.

    `files` by default: when the application's checksum moved since the export,
    an import of only the patch's files into the application's own id on APEX
    26.2 is refused only when one of THOSE files changed on the target since the
    last export recorded it, so a change somebody made to another page passes.
    `app` refuses any change to the application, which is every release before
    ADT #1138. A whole-tree import, a retarget and a target below 26.2 judge the
    whole application under either value.

    An unknown value falls back to `files`, the shipped default, for the reason
    `deploy_build_status` gives.
    """
    value = str(config.get("deploy_drift_scope") or "").strip().lower()
    return value if value in DRIFT_SCOPES else DRIFT_SCOPE_FILES


def deploy_build_status(config: dict[str, Any]) -> str:
    """`deploy_build_status`: hold the application shut while the deploy runs.

    `restore` by default, and it only ever acts on a `patch -deploy -app` run
    landing on an application's OWN id. Before the target's signature is read the
    application is set to `RUN_ONLY`, which refuses Builder ENTRY for the length
    of the window between that read and the import; afterwards the status the
    application carried is put back. `run_only` leaves it locked instead, for a
    target nobody develops on, and `off` leaves build status untouched, which is
    what every release before ADT #726 did.

    A retargeted import is never locked whatever this says: a task sandbox is a
    throwaway id nobody is editing (Jan, 2026-09-07), and `apex_deploy` is where
    that rule is applied because `retargeted` is a property of the item.

    **A bare `off` in YAML is the boolean False, not the string.** YAML 1.1
    spells booleans `off`/`on`/`no`/`yes` as well as `false`/`true`, so
    `deploy_build_status: off` arrives here as `False` and a plain string read
    would answer `restore`, locking every application for a project that had
    written the word for "do not". Measured on SANDBOX, 2026-09-07: the run wrote
    `MODE | restore` under exactly that config line. `False` is therefore `off`
    and `True` is `restore`, which is what a reader writing either word means,
    and no project has to learn to quote it.

    An unknown value falls back to `restore` rather than raising, the rule
    `archive_format` already follows: a typo in config must not stop a deploy
    that built correctly, and falling back to the shipped default is the reading
    that surprises nobody.
    """
    raw = config.get("deploy_build_status")
    if isinstance(raw, bool):
        return BUILD_STATUS_OFF if not raw else BUILD_STATUS_RESTORE
    value = str(raw or "").strip().lower()
    return value if value in BUILD_STATUS_MODES else BUILD_STATUS_RESTORE


__all__ = [
    "APEX_BACKUP_FILE",
    "APEX_BACKUP_FOLDER",
    "APEX_BACKUP_GLOB",
    "APEX_BUILD_STATUS_LOG_FILE",
    "APEX_REVERT_LOG_FILE",
    "APEX_SCAN_LOG_FILE",
    "BUILD_STATUS_MODES",
    "BUILD_STATUS_OFF",
    "BUILD_STATUS_RESTORE",
    "BUILD_STATUS_RUN_ONLY",
    "DRIFT_SCOPES",
    "DRIFT_SCOPE_APP",
    "DRIFT_SCOPE_FILES",
    "apex_backup_path",
    "apex_build_status_log_name",
    "apex_deploy_artifact",
    "apex_revert_log_name",
    "apex_scan_log_name",
    "apex_terminal_status",
    "deploy_build_status",
    "drift_scope",
    "revert_on_scan_failure",
    "verify_deploy_scan",
    "verify_readback",
]
