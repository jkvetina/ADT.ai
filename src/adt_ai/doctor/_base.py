from __future__ import annotations

import re
import urllib.error
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from html import unescape
from importlib.resources.abc import Traversable
from pathlib import Path
from typing import Any, Protocol

from adt_ai.shared.env_check import CheckResult, _first_line, _instant_client_version
from adt_ai.shared.file_list import file_rows

CommandRunner = Callable[[Sequence[str], Path | None, Mapping[str, str]], str]
ExecutableResolver = Callable[[str], str | None]
OraclePageFetcher = Callable[[str], str]
FileDownloader = Callable[[str, Path], None]
LineCallback = Callable[[str], None]
LatestVersionFetcher = Callable[[str], str]


class ActionReporter:
    """Streams a single action line in two halves: the label/prefix is printed the
    moment the work starts, and the dots + outcome are appended once it finishes.
    Lets the console show what's running before the result is known."""

    def begin(self, label: str) -> None:  # pragma: no cover - interface
        ...

    def end(self, label: str, outcome: str) -> None:  # pragma: no cover - interface
        ...

SQLCL_DOWNLOAD_PAGE = "https://www.oracle.com/database/sqldeveloper/technologies/sqlcl/download/"
# The SQLcl zip link is scraped from a remote HTML page, so a spoofed or
# tampered page could point the download at an attacker-controlled host. Only
# Oracle's official download host is trusted for the binary itself.
SQLCL_DOWNLOAD_HOST = "download.oracle.com"
PYPI_PACKAGE_URL = "https://pypi.org/pypi/{package}/json"
ADT_AI_GITHUB_LATEST_RELEASE_URL = "https://api.github.com/repos/jkvetina/ADT.ai/releases/latest"
# Where a pinned `-update <version>` looks for the release when the install is a
# plain package rather than a git checkout. The public repo carries a `v<version>`
# tag per release, so one ref names every version in both directions.
ADT_AI_GITHUB_REPO_URL = "https://github.com/jkvetina/ADT.ai"

# Each action renders as a single line: a two-space indent, the label, a run of
# dots, and the outcome whose final character lands on column 72.
ACTION_LINE_WIDTH = 72
STATUS_LINE_WIDTH = 78
STATUS_LABEL_WIDTH = 20

# The one spelling of the SQLcl-only offer. Two sections reach for it and they
# are different questions: the staleness rows offer it when a newer release
# exists, and the APEXlang floor when the installed one is too old to export
# correctly (ADT #723). A machine can be both at once, so the row is deduplicated
# rather than printed twice, which only one spelling makes possible.
SQLCL_UPGRADE_ACTION = "  Run `adtai doctor -sqlcl` to upgrade SQLcl only."

PROJECT_CONFIG_TEMPLATE = """
# ADT.ai project override config.
#
# Defaults are loaded from the ADT.ai repository first. Keep this file small and
# store only project-specific overrides here.
#
# Keep sensitive connection files and wallets outside the project repo.

# Default export layout:
# path_objects: database/<schema>/<object_type>

# Alternative export layout example:
# path_objects: <schema>/database/<object_type>

# Optional external connection and wallet locations:
# connections:
#   path: /secure/path/connections
#   file: SALES.yaml
#   wallet_path: /secure/path/connections/wallets
""".lstrip()

def format_action_line(label: str, outcome: str) -> str:
    prefix = f"  {label} "
    suffix = f" {outcome}"
    dots = max(1, ACTION_LINE_WIDTH - len(prefix) - len(suffix))
    return f"{prefix}{'.' * dots}{suffix}"


def format_status_line(label: str, value: str, status: str | None = None) -> str:
    line = f"  {label:<{STATUS_LABEL_WIDTH}} | {value or '<empty>'}"
    if not status:
        return line
    suffix = f" {status}"
    dots = max(1, STATUS_LINE_WIDTH - len(line) - 1 - len(suffix))
    return f"{line} {'.' * dots}{suffix}"


def _init_group_lines(
    label: str, paths: Sequence[str], *, nested: bool, ordered: bool = False
) -> list[str]:
    """One `doctor -init` group (`CREATED:`, `SKIPPED (use -force to overwrite):`, ...).

    The rows go through the shared renderer since ADT #504, at the depth below
    the group label, so this block and the `patch` sections share one indent rule.
    Root-relative and grouped by folder like every other file list, under the
    project's `nested_files` (ADT #944). Jan, on `APEXDEV_JANK/.gitattributes`
    rows: nothing above and including the project folder is printed, since the
    reader is already standing in it; and the flat list this used to be hid
    the folder structure the rest of ADT shows.

    Sorted here, case-insensitively with a leading dot stripped, so a folder's
    files arrive together and the renderer prints each folder once. A caller
    that has already put the rows in the order it means passes ``ordered``.
    """
    if not paths:
        return []
    if not ordered:
        paths = sorted(paths, key=lambda path: path.lstrip(".").lower())
    return ["", f"  {label}:", *file_rows(paths, nested=nested, depth=2)]


@dataclass(frozen=True)
class DoctorRequest:
    update: bool = False
    # The release `-update` was asked to land on, or None for the latest one.
    # It scopes to the ADT.ai step alone; requirements and SQLcl are unaffected.
    update_version: str | None = None
    sqlcl : bool = False
    offline: bool = False
    init  : bool = False
    # `doctor -init -sync` (ADT #938): also syncs the ADT-owned block in the
    # root `.gitattributes`/`.gitignore` and renormalizes tracked files under
    # it. The CLI refuses `-sync` without `-init` before this is ever built.
    sync  : bool = False
    root  : Path | None = None
    force : bool = False
    # The project config, when the caller could load one. Doctor diagnoses a
    # setup before any config exists, so this stays optional and a check reading
    # it reports nothing rather than failing when it is absent.
    config: dict[str, Any] | None = None


@dataclass(frozen=True)
class DoctorResult:
    lines            : list[str]
    performed_actions: list[str]
    exit_code        : int = 0
    # The checks the run judged, as data: the lines above are their rendering,
    # and `-json` reads the verdicts rather than parsing a row back (ADT #1070).
    # Empty for `-init` and for the per-action results, which judge none.
    checks           : tuple[CheckResult, ...] = ()


@dataclass(frozen=True)
class ApexlangShortfall:
    """An installed SQLcl below what the project's APEXlang exports need."""

    installed : str
    needed    : str


class DoctorHost(Protocol):
    """The concrete runner surface consumed by the Doctor mixins."""

    command_runner        : CommandRunner
    executable_resolver   : ExecutableResolver
    env                   : Mapping[str, str]
    package_version       : str
    oracledb_version      : str | None
    oracle_mode           : str | None
    instant_client        : str | None
    package_root          : Path
    resource_root         : Traversable
    python_executable     : str
    oracle_page_fetcher   : OraclePageFetcher
    file_downloader       : FileDownloader
    latest_version_fetcher: LatestVersionFetcher | None
    line_callback         : LineCallback | None
    action_reporter       : ActionReporter | None
    version_cache_dir     : Path | None
    version_cache_ttl     : float
    _package_root_is_checkout: bool
    _stale_components     : set[str]
    # Both numbers when this project's APEXlang exports outrank the installed
    # SQLcl, else None. Resolved once per run, before the version rows stream, so the
    # SQLcl row and the `ACTIONS:` section report one verdict rather than two.
    _apexlang_sqlcl_shortfall: ApexlangShortfall | None
    # The installed version, else "", for a project gating on `validate -codescan` (ADT #1026).
    _codescan_sqlcl_shortfall: str

    def _add(self, lines: list[str], line: str) -> None: ...
    def _extend(self, lines: list[str], new_lines: Iterable[str]) -> None: ...
    def _begin_action(self, label: str) -> None: ...
    def _end_action(self, lines: list[str], label: str, outcome: str) -> str: ...
    def _fail_action(self, lines: list[str], label: str, detail: str) -> DoctorResult: ...
    def _command_env(self) -> dict[str, str]: ...
    def _check_results(self) -> list[CheckResult]: ...
    def _adt_ai_version(self, repo_root: Path | None) -> str: ...
    def _is_git_repo(self) -> bool: ...
    def _git_repo_root(self) -> Path: ...
    def _git_head(self, repo_root: Path) -> str: ...
    def _latest_sqlcl_release(self) -> SqlclRelease: ...
    def _sqlcl_home(self) -> Path: ...
    def _sqlcl_version(self) -> str: ...


@dataclass(frozen=True)
class SqlclRelease:
    version     : str
    download_url: str


def _normalize_git_version(value: str) -> str:
    return re.sub(r"^git version\s+", "", value, flags=re.IGNORECASE)


def _normalize_java_version(value: str) -> str:
    return re.sub(r"^(?:java|openjdk)\s+", "", value, flags=re.IGNORECASE)


def _normalize_oracledb_version(value: str) -> str:
    return re.sub(r"^oracledb\s+", "", value, flags=re.IGNORECASE)


def _version_key(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in re.findall(r"\d+", version))


def _installed_version(value: str) -> str:
    """The text a version check returned, or "" when it is no version.

    A failed `sql -V` leaves its error here, and `_version_key` reads the digits
    of any text: "exit status 1" would compare as release 1 (ADT #1153).
    """
    text = str(value or "").strip()
    return text if re.match(r"\d+\.\d", text) else ""


# A release number, optionally spelled with the tag's own `v` prefix.
_TARGET_VERSION_RE = re.compile(r"^v?\d+(?:\.\d+)*$", re.IGNORECASE)


def _normalize_target_version(value: str) -> str:
    """The bare release number `-update <version>` asked for, or "" when the
    value is not a version at all.

    The empty return is what keeps a typo (`-update latest`) from reaching git as
    a ref: the value becomes an argument to `git checkout`, so a token starting
    with a dash would be read as a flag, and a token naming a branch would move
    the checkout somewhere no release lives.
    """
    text = str(value).strip()
    if not _TARGET_VERSION_RE.match(text):
        return ""
    return text.removeprefix("v").removeprefix("V")


def _is_newer_version(latest: str, current: str) -> bool:
    latest_key = _version_key(latest)
    current_key = _version_key(current)
    return bool(latest_key and current_key and latest_key > current_key)


def _is_certificate_error(error: urllib.error.URLError) -> bool:
    message = str(error)
    return (
        "CERTIFICATE_VERIFY_FAILED" in message
        or "unable to get local issuer certificate" in message
    )


def _certificate_error(url: str, error: Exception) -> RuntimeError:
    """Build a remediation error for a TLS certificate-verification failure.

    Previously the fetch/download helpers retried with ``curl --location`` on a
    cert failure, quietly routing around Python's own certificate validation.
    Instead we surface the failure with a fix: the usual cause is that this
    Python has no root certificates installed, not a genuinely bad server cert.
    """
    return RuntimeError(
        f"TLS CERTIFICATE VERIFICATION FAILED FOR {url}\n\n"
        f"{error}. Python could not verify the server's certificate,\n"
        "and ADT.ai will not bypass it:\n\n"
        '1) install root certificates for this Python: "Install Certificates.command"\n'
        "   on macOS, or pip install --upgrade certifi\n"
        "2) retry"
    )


# unescape is re-exported so version_check.py can import it from here
__all__ = [
    "ActionReporter",
    "ADT_AI_GITHUB_LATEST_RELEASE_URL",
    "ADT_AI_GITHUB_REPO_URL",
    "ACTION_LINE_WIDTH",
    "STATUS_LINE_WIDTH",
    "STATUS_LABEL_WIDTH",
    "SQLCL_DOWNLOAD_PAGE",
    "SQLCL_DOWNLOAD_HOST",
    "PYPI_PACKAGE_URL",
    "PROJECT_CONFIG_TEMPLATE",
    "SQLCL_UPGRADE_ACTION",
    "CommandRunner",
    "ExecutableResolver",
    "OraclePageFetcher",
    "FileDownloader",
    "LineCallback",
    "LatestVersionFetcher",
    "DoctorRequest",
    "DoctorResult",
    "DoctorHost",
    "SqlclRelease",
    "format_action_line",
    "format_status_line",
    "_init_group_lines",
    "_first_line",
    "_instant_client_version",
    "_normalize_git_version",
    "_normalize_java_version",
    "_normalize_oracledb_version",
    "_version_key",
    "_installed_version",
    "_normalize_target_version",
    "_is_newer_version",
    "_is_certificate_error",
    "_certificate_error",
    "unescape",
]
