"""The database a hash baseline is bound to (ADT #1142).

One read per schema a connected write opens, inside its `CONNECTING TO` block:
the PDB's DBID and name from `USERENV`, and the schema's creation time. Every
column answered on SANDBOX with no grant (2026-12-09). `all_users` rather than
`user_users`: a session may log in as one user with `CURRENT_SCHEMA` set to
another, and the schema being deployed is the one named.
"""

from __future__ import annotations

IDENTITY_QUERY = (
    "SELECT SYS_CONTEXT('USERENV', 'CON_DBID') AS CON_DBID, "
    "SYS_CONTEXT('USERENV', 'CON_NAME') AS CON_NAME, "
    "TO_CHAR(created, 'YYYY-MM-DD HH24:MI:SS') AS CREATED "
    "FROM all_users WHERE username = :schema"
)

__all__ = ["IDENTITY_QUERY"]
