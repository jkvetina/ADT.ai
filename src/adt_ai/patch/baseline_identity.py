"""Which database a hash baseline was recorded on (ADT #1142).

`patch_hashes/baseline.<ENV>.log` is keyed on the environment name alone, so a
TEST refreshed from PROD keeps its name and its stale baseline, and the next
`-create -hash` diffs against content the database no longer holds. APEXREST
binds its migration history to the parsing schema's creation time; this binds
the baseline to the database the same way, with the identity Jan picked from
what the deploying schema could read with no grant on SANDBOX (2026-12-09):

* **the PDB's DBID**, `SYS_CONTEXT('USERENV', 'CON_DBID')`: 927120869 on
  FREEPDB262 and 3959306637 on its clone FREEPDB262LANE, so a clone or a
  duplicate moves it. The CDB's own `DBID` read 1510161217 in both, and every
  dynamic performance view holding a DBID or a PDB GUID was refused, ORA-00942;
* **each schema's creation time**, `all_users.created`: the clone carried
  `2026-08-30 06:07:11` unchanged, so alone it misses a clone, but it moves when
  a schema is dropped and imported again into the same PDB.

The identity rides the baseline's header as `# database <dbid> <name>` and one
`# schema <name> <created>` line per schema. A row parser that predates it
skips both, since neither carries a `|`.

**It enters at the first write that holds a connection**: a deploy's advance and
`export_db -baseline`. `patch -baseline` needs no database and records none, so
the next connected write adopts one. A baseline with no identity, which is every
one written before this card, is accepted and gains one; it never warns.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from adt_ai.patch.queries.baseline_identity import IDENTITY_QUERY

_DATABASE = "# database "
_SCHEMA = "# schema "


@dataclass(frozen=True)
class DatabaseIdentity:
    dbid: str
    name: str
    #: Schema -> creation time, for every schema a connected write has seen.
    schemas: Mapping[str, str] = field(default_factory=dict)


def read_identity(gateway: Any, schema: str) -> DatabaseIdentity | None:
    """This schema's database, or None when the read answers nothing.

    A refusal is no identity rather than a failed deploy: the version probe
    that follows in the same block is what reports a connection that is down.
    """
    try:
        rows = gateway.fetch_all(IDENTITY_QUERY, {"schema": schema.upper()})
    except KeyboardInterrupt:
        raise
    except Exception:
        return None
    if not rows:
        return None
    row = {str(key).upper(): value for key, value in rows[0].items()}
    if not row.get("CON_DBID"):
        return None
    return DatabaseIdentity(
        str(row["CON_DBID"]),
        str(row.get("CON_NAME") or ""),
        {schema.upper(): str(row.get("CREATED") or "")},
    )


def combine_identities(
    identities: Iterable[DatabaseIdentity | None],
) -> DatabaseIdentity | None:
    """One identity for the run: the first database, every schema's time."""
    known = [identity for identity in identities if identity is not None]
    if not known:
        return None
    schemas: dict[str, str] = {}
    for identity in known:
        schemas.update(identity.schemas)
    return DatabaseIdentity(known[0].dbid, known[0].name, schemas)


def identity_header_lines(identity: DatabaseIdentity | None) -> list[str]:
    if identity is None:
        return []
    return [
        f"{_DATABASE}{identity.dbid} {identity.name}".rstrip(),
        *(f"{_SCHEMA}{name} {created}" for name, created in sorted(identity.schemas.items())),
    ]


def read_baseline_identity(path: Path) -> DatabaseIdentity | None:
    """The identity a baseline's header records, or None (no file, no lines)."""
    if not path.is_file():
        return None
    dbid = name = ""
    schemas: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.startswith("#"):
            break
        if line.startswith(_DATABASE):
            dbid, _, name = line[len(_DATABASE):].partition(" ")
        elif line.startswith(_SCHEMA):
            schema, _, created = line[len(_SCHEMA):].partition(" ")
            schemas[schema] = created
    return DatabaseIdentity(dbid, name, schemas) if dbid else None


def _moved_schemas(recorded: DatabaseIdentity, current: DatabaseIdentity) -> list[str]:
    return sorted(
        schema for schema, created in current.schemas.items()
        if schema in recorded.schemas and recorded.schemas[schema] != created
    )


def mismatched(
    recorded: DatabaseIdentity | None, current: DatabaseIdentity | None
) -> bool:
    """Another PDB, or a schema both sides know created at another time."""
    if recorded is None or current is None:
        return False
    return recorded.dbid != current.dbid or bool(_moved_schemas(recorded, current))


def advanced_identity(
    recorded: DatabaseIdentity | None, current: DatabaseIdentity | None
) -> DatabaseIdentity | None:
    """What a deploy's advance records.

    A mismatch keeps the recorded identity: the advance moves a few files of a
    baseline that still describes the other database, so the warning repeats on
    every hash deploy until the baseline is recorded again.
    """
    if recorded is None:
        return current
    if current is None or mismatched(recorded, current):
        return recorded
    return DatabaseIdentity(
        recorded.dbid, recorded.name, {**recorded.schemas, **current.schemas}
    )


def rebound_identity(
    recorded: DatabaseIdentity | None, current: DatabaseIdentity | None
) -> DatabaseIdentity | None:
    """What `export_db -baseline` records: the database it just read."""
    if current is None:
        return recorded
    if recorded is None or recorded.dbid != current.dbid:
        return current
    return DatabaseIdentity(
        current.dbid, current.name, {**recorded.schemas, **current.schemas}
    )


def _describe(identity: DatabaseIdentity, schemas: list[str]) -> str:
    text = f"{identity.name} (DBID {identity.dbid})"
    for schema in schemas:
        text += f", {schema} created {identity.schemas[schema]}"
    return text


def warning_rows(
    recorded: DatabaseIdentity, current: DatabaseIdentity, target_env: str
) -> list[str]:
    """The rows under `WARNING - BASELINE RECORDED ON ANOTHER DATABASE:`.

    Jan's pick (2026-12-09): two aligned rows naming both databases, the shape
    of `WARNING - APP <id> CHANGED SINCE YOUR EXPORT:`, then numbered steps
    naming the command that records the baseline again. A schema's time is
    named only when the PDB is the same and that time is what moved.
    """
    moved = [] if recorded.dbid != current.dbid else _moved_schemas(recorded, current)
    return [
        f"  BASELINE  | {_describe(recorded, moved)}",
        f"  TARGET    | {_describe(current, moved)}",
        "",
        "  1) let this deploy finish",
        f"  2) run: adtai export_db -env {target_env.upper()} -baseline",
    ]


__all__ = [
    "IDENTITY_QUERY",
    "DatabaseIdentity",
    "advanced_identity",
    "combine_identities",
    "identity_header_lines",
    "mismatched",
    "read_baseline_identity",
    "read_identity",
    "rebound_identity",
    "warning_rows",
]
