"""Which files of an APEXlang tree are compared, and their hashes (ADT #1138).

Moved here from `patch/apex_readback.py` (ADT #1139) because `export_apex` now
records one hash per file it wrote, and the deploy that judges a drift per file
compares a live export against it: the two sides have to agree on which files
count and on the bytes a file is reduced to, so they read both from one place.

`deployments/` is never compared: the import stamps
`sessionStateProtection.allowUrlsCreatedAfter` with its own time into
`deployments/default.json`, measured on the 26.2 PDB, so that file differs after
every import. The static-file payloads are not compared either, since the export
omits them (`export_apex -files` owns them). A hash is `file_payload_hash`, the
canonical form (CRLF collapsed, payload trimmed once) `tree_signature` hashes.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from pathlib import Path, PurePosixPath

from adt_ai.shared.apex_payloads import IGNORE_NAME, PAYLOAD_DIR
from adt_ai.shared.git_files import file_payload_hash

#: What the import rewrites on its own, so it can never read back the same.
SKIPPED_ROOTS = ("deployments",)


def compared(relative: str) -> bool:
    """Is this tree path one a readback or a per-file drift check compares at all?"""
    parts = PurePosixPath(relative).parts
    if not parts or parts[-1] == IGNORE_NAME or parts[0] in SKIPPED_ROOTS:
        return False
    return tuple(parts[: len(PAYLOAD_DIR)]) != PAYLOAD_DIR


def tree_hashes(tree: Path) -> dict[str, str]:
    """``{tree path: hash}`` for every compared file under ``tree``."""
    if not tree.is_dir():
        return {}
    hashes: dict[str, str] = {}
    for path in sorted(tree.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(tree).as_posix()
        if compared(relative):
            hashes[relative] = file_payload_hash(path.read_bytes())
    return hashes


def payload_hashes(
    files: Mapping[str, bytes], names: Iterable[str] | None = None
) -> dict[str, str]:
    """``{tree path: hash}`` of an export's files, only ``names`` when given."""
    wanted = None if names is None else set(names)
    return {
        name: file_payload_hash(payload)
        for name, payload in files.items()
        if compared(name) and (wanted is None or name in wanted)
    }


__all__ = ["SKIPPED_ROOTS", "compared", "payload_hashes", "tree_hashes"]
