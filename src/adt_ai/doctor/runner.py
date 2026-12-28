from __future__ import annotations

import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterable, Mapping, Sequence
from functools import partial
from importlib import resources
from importlib.resources.abc import Traversable
from pathlib import Path
from typing import Any, cast

from adt_ai.doctor._base import (
    ADT_AI_GITHUB_LATEST_RELEASE_URL,
    ActionReporter,
    CommandRunner,
    DoctorRequest,
    DoctorResult,
    ExecutableResolver,
    FileDownloader,
    LatestVersionFetcher,
    LineCallback,
    OraclePageFetcher,
    SqlclRelease,
    _certificate_error,
    _is_certificate_error,
    format_action_line,
    format_status_line,
)
from adt_ai.doctor.apexlang_floor import ApexlangShortfall, apexlang_sqlcl_shortfall
from adt_ai.doctor.codescan_floor import codescan_sqlcl_shortfall
from adt_ai.doctor.init import DoctorInitMixin
from adt_ai.doctor.layout_check import schema_case_action_lines
from adt_ai.doctor.upgrade import DoctorUpgradeMixin
from adt_ai.doctor.version_check import DoctorVersionMixin
from adt_ai.shared import env_check, run_report
from adt_ai.shared.subprocess_env import safe_subprocess_environment

__all__ = [
    "DoctorRequest",
    "DoctorResult",
    "DoctorRunner",
    "ActionReporter",
    "format_action_line",
    "ADT_AI_GITHUB_LATEST_RELEASE_URL",
    "default_resource_root",
]

# Doctor stays project-config-free by design, it must diagnose broken setups
# before any config exists, so its network timeouts are constants, not keys.
_FETCH_TIMEOUT_SECONDS = 30
_DOWNLOAD_TIMEOUT_SECONDS = 120


def _default_package_root() -> Path:
    """Source checkout root when editable, package folder when installed."""
    module = Path(__file__).resolve()
    for candidate in module.parents:
        if (candidate / "pyproject.toml").is_file() and (candidate / "src" / "adt_ai").is_dir():
            return candidate
    return module.parent


def _is_source_checkout(root: Path) -> bool:
    return (root / "pyproject.toml").is_file() and (root / "src" / "adt_ai").is_dir()


def default_resource_root() -> Traversable:
    """Where doctor's own scaffold resources live: a source checkout when this
    process runs from one, the wheel-bundled `resources/` folder otherwise.

    Factored out of `DoctorRunner.__init__` so a caller that only needs a
    resource, not a whole runner (an export's `auto_sync_git` hook, ADT #938),
    can read one without constructing an instance to get at it.
    """
    package_root = _default_package_root()
    if _is_source_checkout(package_root):
        return package_root
    return resources.files("adt_ai.doctor").joinpath("resources")


def _run_command(
    command: Sequence[str],
    cwd    : Path | None = None,
    env    : Mapping[str, str] | None = None,
    timeout: float | None = None,
) -> str:
    completed = subprocess.run(
        command,
        cwd            = cwd,
        env            = safe_subprocess_environment(env),
        check          = True,
        capture_output = True,
        text           = True,
        # A version banner is the one thing `doctor` exists to read, so it is
        # the worst place to let the console codepage decide (ADT #743, and
        # `shared/git_files.py`'s module docstring for the whole rule).
        encoding       = "utf-8",
        errors         = "replace",
        timeout        = timeout,
    )
    return (completed.stdout or completed.stderr).strip()


def _run_probe(
    command: Sequence[str],
    cwd    : Path | None = None,
    env    : Mapping[str, str] | None = None,
) -> str:
    """`_run_command` for a version probe, bounded (#1094).

    `#670` gave `shared/env_check._run_command` a timeout and left this runner,
    the one every `git --version`, `java --version` and `sql -V` actually goes
    through, without one, so a wedged JVM or a stalled mount still hung the
    whole screen. The limit is env_check's constant, read at call time so a
    test can shorten it, and the `TimeoutExpired` reaches the callers as any
    failing probe does: a FAIL or WARN row naming what gave up. `-update`'s
    installers (`pip install`, `git`) keep `_run_command`'s unbounded run, since
    a real install outlasts any probe.
    """
    return _run_command(command, cwd, env, timeout=env_check.COMMAND_TIMEOUT_SECONDS)


def _request(url: str) -> urllib.request.Request:
    """The one place doctor builds a network request, and the scheme gate (`#705`).

    `urlopen` honours every scheme urllib knows -- `file://` and `ftp://`
    included -- so a helper that hands it an unchecked string reads a local file
    as readily as it fetches a page. Only one value reaching here is dynamic:
    `_download_file`'s caller passes `release.download_url`, scraped out of
    Oracle's SQLcl HTML rather than written down anywhere.

    `version_fetch._latest_sqlcl_release` already pins that link to https on
    `SQLCL_DOWNLOAD_HOST`, so this is not a hole being closed so much as the
    same guarantee stated where the request is built. That matters for the
    caller nobody has written yet: a second `_download_file` user would inherit
    the check here, where it cannot inherit one that lives in another module's
    scraper. `_fetch_text`'s callers all pass https module constants, and get it
    for free.

    Oracle publishes no checksum for the SQLcl archive by any route -- not on
    the download page, and not as a sidecar beside the zip -- so the scheme and
    the host together, plus the launcher validation the upgrade already does
    before promoting, are the whole of what the download can be held to.

    The error names the URL, because a refusal means Oracle's page changed shape
    and the link it grew is the only useful thing to print.
    """
    scheme = urllib.parse.urlsplit(url).scheme.lower()
    if scheme != "https":
        raise ValueError(
            f"refusing to fetch a URL that is not https (scheme {scheme or 'missing'!r}): {url}"
        )
    return urllib.request.Request(url, headers={"User-Agent": "ADT.ai doctor"})


class _HttpsRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Keep TLS and the archive's trusted origin across every redirect hop."""

    def __init__(self, download_url: str | None = None) -> None:
        super().__init__()
        parsed = urllib.parse.urlsplit(download_url) if download_url else None
        self.origin = (
            (parsed.hostname, parsed.port if parsed.port is not None else 443)
            if parsed else None
        )

    def redirect_request(
        self, req: urllib.request.Request, fp: Any, code: int, msg: str,
        headers: Any, newurl: str,
    ) -> urllib.request.Request | None:
        # Check before urllib follows the redirect, not after downloading from
        # a different server. Metadata may redirect across HTTPS hosts; the
        # executable archive must stay on its original trusted host and port.
        # urllib closes only the answers it follows, so a refused one is
        # closed here (#1094).
        try:
            _request(newurl)
            parsed = urllib.parse.urlsplit(newurl)
            origin = (parsed.hostname, parsed.port if parsed.port is not None else 443)
            if self.origin is not None and origin != self.origin:
                raise ValueError(
                    f"refusing a download redirect to a different host or port: {newurl}"
                )
        except ValueError:
            fp.close()
            raise
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _fetch_text(url: str) -> str:
    request = _request(url)
    opener = urllib.request.build_opener(_HttpsRedirectHandler())
    try:
        with opener.open(request, timeout=_FETCH_TIMEOUT_SECONDS) as response:
            return cast(bytes, response.read()).decode("utf-8", errors="replace")
    except urllib.error.URLError as error:
        if _is_certificate_error(error):
            raise _certificate_error(url, error) from error
        raise


def _download_file(url: str, target: Path) -> None:
    request = _request(url)
    opener = urllib.request.build_opener(_HttpsRedirectHandler(url))
    try:
        with opener.open(request, timeout=_DOWNLOAD_TIMEOUT_SECONDS) as response:
            target.write_bytes(response.read())
    except urllib.error.URLError as error:
        if _is_certificate_error(error):
            raise _certificate_error(url, error) from error
        raise


#: A check's verdict as a `-json` severity (ADT #1070). FAIL is what sets the
#: exit code, WARN never does, and OK and INFO are not findings at all.
_CHECK_SEVERITY = {"FAIL": "error", "WARN": "warning"}


def _record(result: DoctorResult) -> None:
    """The judged checks and the actions taken, where the runner evaluated them.

    Recorded here rather than by the command, so every caller of `run` reports
    the same verdicts, and a no-op outside a `-json` run.
    """
    for check in result.checks:
        severity = _CHECK_SEVERITY.get(check.status)
        if severity is not None:
            run_report.diagnostic(severity, check.status, f"{check.name}: {check.detail}")
    run_report.result(
        checks            = len(result.checks),
        failed            = sum(check.status == "FAIL" for check in result.checks),
        warnings          = sum(check.status == "WARN" for check in result.checks),
        performed_actions = list(result.performed_actions),
    )


class DoctorRunner(DoctorVersionMixin, DoctorUpgradeMixin, DoctorInitMixin):
    def __init__(
        self,
        command_runner     : CommandRunner | None = None,
        executable_resolver: ExecutableResolver | None = None,
        env                : Mapping[str, str] | None = None,
        package_version    : str = "",
        oracledb_version   : str | None = None,
        oracle_mode        : str | None = None,
        instant_client     : str | None = None,
        package_root       : Path | None = None,
        resource_root      : Traversable | None = None,
        python_executable  : str | None = None,
        oracle_page_fetcher: OraclePageFetcher | None = None,
        file_downloader    : FileDownloader | None = None,
        latest_version_fetcher: LatestVersionFetcher | None = None,
        line_callback      : LineCallback | None = None,
        action_reporter    : ActionReporter | None = None,
        version_cache_dir  : Path | None = None,
        version_cache_ttl  : float = 3600,
    ) -> None:
        self.command_runner      = command_runner or _run_command
        self.probe_runner        = command_runner or _run_probe
        self.executable_resolver = executable_resolver or shutil.which
        self.env                 = env or os.environ
        self.package_version     = package_version
        self.oracledb_version    = oracledb_version
        self.oracle_mode         = oracle_mode
        self.instant_client      = instant_client
        self.package_root        = package_root or _default_package_root()
        self._package_root_is_checkout = package_root is not None or _is_source_checkout(
            self.package_root
        )
        # Tests and editable installs intentionally keep using a supplied/source
        # root. A wheel has no repository beside it, so Hatch places the same
        # files under this package-owned resource folder instead.
        if resource_root is not None:
            self.resource_root = resource_root
        elif self._package_root_is_checkout:
            self.resource_root = self.package_root
        else:
            self.resource_root = resources.files("adt_ai.doctor").joinpath("resources")
        self.python_executable   = python_executable or sys.executable
        self.oracle_page_fetcher = oracle_page_fetcher or _fetch_text
        self.file_downloader     = file_downloader or _download_file
        self.latest_version_fetcher = latest_version_fetcher
        self.line_callback       = line_callback
        self.action_reporter     = action_reporter
        # When set, latest-version lookups are memoized to disk with a short TTL so
        # repeated `doctor` runs within the window skip the network entirely. Left
        # unset (None) by tests, which inject deterministic fetchers instead.
        self.version_cache_dir   = version_cache_dir
        self.version_cache_ttl   = version_cache_ttl
        # Rewritten by every `run()`, before the version rows stream.
        self._apexlang_sqlcl_shortfall: ApexlangShortfall | None = None
        self._codescan_sqlcl_shortfall = ""

    def run(self, request: DoctorRequest) -> DoctorResult:
        result = self._run(request)
        _record(result)
        return result

    def _run(self, request: DoctorRequest) -> DoctorResult:
        if request.init:
            return self._init_project(request)

        lines: list[str] = []
        check_results = self._check_results()
        checks = tuple(check_results)
        # Resolved before the rows stream, because the SQLcl row's status word
        # and the `ACTIONS:` section both read it and must agree (ADT #723).
        installed_sqlcl = self._check_value(self._checks_by_name(check_results), "SQLcl")
        self._apexlang_sqlcl_shortfall = apexlang_sqlcl_shortfall(
            request.root,
            request.config,
            installed_sqlcl,
        )
        # The same verdict for a project gating on `validate -codescan` (ADT #1026).
        self._codescan_sqlcl_shortfall = codescan_sqlcl_shortfall(
            request.root,
            request.config,
            installed_sqlcl,
        )
        self._extend(
            lines,
            self._version_lines(
                check_results,
                online=not request.offline and not request.update and not request.sqlcl,
            ),
        )
        self._add(lines, "")
        self._extend(lines, self._environment_lines(check_results))
        performed_actions: list[str] = []
        exit_code = 1 if any(result.status == "FAIL" for result in check_results) else 0

        if request.sqlcl:
            self._begin_actions_section(lines)
            sqlcl_result = self._upgrade_sqlcl(lines)
            performed_actions.extend(sqlcl_result.performed_actions)
            exit_code = max(exit_code, sqlcl_result.exit_code)
            return DoctorResult(lines, performed_actions, exit_code, checks)

        if not request.update:
            # Read-only run: the section exists to offer upgrades, so with
            # nothing stale it is not an empty section, it is no section. The
            # layout rows join it because a rename is an offer too, and the
            # section is already the place a read-only run puts its offers.
            action_lines = self._status_action_lines()
            action_lines.extend(self._apexlang_floor_action_lines(action_lines))
            action_lines.extend(self._codescan_floor_action_lines(action_lines))
            action_lines.extend(self._layout_action_lines(request))
            # A floor breach is the one thing here that is not an offer: the
            # exports on disk were taken, or will be taken, with a SQLcl that
            # gets them wrong silently, so the run reports a failure (ADT #723).
            # A codescan gate below its floor is the same kind of failure.
            if self._apexlang_sqlcl_shortfall or self._codescan_sqlcl_shortfall:
                exit_code = max(exit_code, 1)
            if action_lines:
                self._begin_actions_section(lines)
                self._extend(lines, action_lines)
            return DoctorResult(lines, performed_actions, exit_code, checks)

        self._begin_actions_section(lines)
        for action in (
            partial(self._upgrade_adt_ai, target_version=request.update_version),
            self._install_requirements,
            self._upgrade_sqlcl,
        ):
            action_result = action(lines)
            performed_actions.extend(action_result.performed_actions)
            exit_code = max(exit_code, action_result.exit_code)

        return DoctorResult(lines, performed_actions, exit_code, checks)

    def _layout_action_lines(self, request: DoctorRequest) -> list[str]:
        """Rows offering the rename when the repo tree disagrees with the template.

        Empty whenever there is no config, no schema level, or no folder whose
        case the next export would change, which is every setup that has not hit
        this. See `doctor/layout_check.py` for why a switch alone leaves work.
        """
        if request.root is None:
            return []
        return schema_case_action_lines(request.root, request.config)

    def _begin_actions_section(self, lines: list[str]) -> None:
        """Open `ACTIONS:` with the blank line that separates it from ENVIRONMENT.

        Header and separator move together so a run with nothing to offer leaves
        neither behind, the shared timer footer then owns the trailing spacing.
        """
        self._add(lines, "")
        self._add(lines, "ACTIONS:")

    def _command_env(self) -> dict[str, str]:
        env = safe_subprocess_environment(self.env)
        java_options = env.get("JAVA_TOOL_OPTIONS", "").strip()
        if "-Duser.language=en" not in java_options:
            java_options = f"{java_options} -Duser.language=en".strip()
        env["JAVA_TOOL_OPTIONS"] = java_options
        env["LANG"] = "en_US.UTF-8"
        env["NLS_LANG"] = "AMERICAN_AMERICA.AL32UTF8"
        env["PYTHONIOENCODING"] = "utf-8"
        env["SQLCL_HOME"] = str(self._sqlcl_home())
        env.pop("LC_MESSAGES", None)
        env.pop("LC_ALL", None)
        env.pop("PYTHONUTF8", None)
        return env

    def _begin_action(self, label: str) -> None:
        if self.action_reporter:
            self.action_reporter.begin(label)

    def _end_action(self, lines: list[str], label: str, outcome: str) -> str:
        line = format_action_line(label, outcome)
        lines.append(line)
        if self.action_reporter:
            self.action_reporter.end(label, outcome)
        elif self.line_callback:
            self.line_callback(line)
        return line

    def _fail_action(self, lines: list[str], label: str, detail: str) -> DoctorResult:
        self._end_action(lines, label, "FAILED")
        for line in detail.splitlines():
            self._add(lines, f"    {line}".rstrip())
        return DoctorResult(lines=[], performed_actions=[], exit_code=1)

    def _add(self, lines: list[str], line: str) -> None:
        lines.append(line)
        if self.line_callback:
            self.line_callback(line)

    def _extend(self, lines: list[str], new_lines: Iterable[str]) -> None:
        for line in new_lines:
            self._add(lines, line)


# Re-export names used by other modules / tests but defined in _base:
# SqlclRelease and format_status_line are not in __all__ but may be used indirectly.
_reexport = (SqlclRelease, format_status_line)
