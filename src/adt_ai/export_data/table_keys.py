"""Which columns a table exports and which of them a row is known by.

Lifted out of `export_data/runner.py` by `#1134`, which took that file past the
repository's context-size cap; `runner.py` re-exports every name under its old
private spelling, so no call site moved. The same key names a row's LOB files,
so the check that every one of those names is free lives here too.
"""

from __future__ import annotations

from typing import Any

from adt_ai.export_data.inventory import DataColumn, DataDiscovery, DataTable
from adt_ai.export_data.sidecars import (
    _is_sidecar_column,
    sidecar_column_parts,
    sidecar_row_keys,
)
from adt_ai.export_data.where_filter import _where_filter


def _ignored_columns(config: dict[str, Any]) -> set[str]:
    """The configured names in upper case, to be compared with an upper-cased column name.

    Oracle folds an unquoted name to upper case, so `created_by` and `CREATED_BY`
    are one column, as they already are for `export_db`'s comment rendering
    (ADT #1095).
    """
    return {
        str(column).upper()
        for column in config.get("ignored_columns", [])
    }


def _exported_columns(table: DataTable, config: dict[str, Any]) -> list[DataColumn]:
    """`table.columns` less `ignored_columns`, with the replay key always kept (`#1094`).

    `_key_columns` only picks from the columns handed to it, so an ignored
    primary-key or UNIQUE column silently fell out of the key and the MERGE
    joined on what was left, matching the wrong rows. The key is decided on the
    whole table first, and a listed column that belongs to it stays exported.
    """
    ignored = _ignored_columns(config)
    key = set(_key_columns(table, [column.name for column in table.columns]))
    return [
        column
        for column in table.columns
        if column.name.upper() not in ignored or column.name in key
    ]


def _key_columns(table: DataTable, columns: list[str]) -> list[str]:
    """The columns a row is known by: its sidecar names, LOB UPDATE and MERGE join.

    A primary key comes first, unless one of its columns is an identity column.
    An identity value is numbered by the environment the row was inserted in, so
    the same row is `7` on DEV and `12` on PROD, and a key built on it names its
    files differently per environment and matches the wrong row on replay. A
    UNIQUE key is the business key in that case and wins; an identity primary
    key is still used when the table has nothing else (`#811`).

    A UNIQUE key with a nullable column is no key at all: Oracle lets several
    rows share NULL there, and the NULL-safe join then matched one source row
    against every one of them (`#982`).
    """
    primary = [
        name
        for _, name, _ in sorted(
            (column.pk, column.name, column.identity)
            for column in table.columns
            if column.pk is not None and column.name in columns
        )
    ]
    primary_is_identity = any(
        column.identity.strip()
        for column in table.columns
        if column.name in primary
    )
    if primary and not primary_is_identity:
        return primary
    unique_columns = [
        column
        for column in table.columns
        if column.uq is not None and column.name in columns
    ]
    if any(column.nullable for column in unique_columns):
        return primary
    unique = sorted((column.uq, column.name) for column in unique_columns)
    return [name for _, name in unique] or primary


def _has_primary_key(table: DataTable, columns: list[str]) -> bool:
    """Whether `_key_columns` answered with a primary key rather than a UNIQUE key.

    A UNIQUE constraint permits NULLs and a primary key does not, which is what
    decides whether the MERGE join has to be NULL-safe (`#670`).
    """
    key = _key_columns(table, columns)
    return bool(key) and all(
        column.pk is not None
        for column in table.columns
        if column.name in key
    )


def _primary_key_columns(columns: list[DataColumn]) -> set[str]:
    """The exact primary key columns, which a MERGE never updates (`#811`)."""
    return {
        column.name
        for column in columns
        if column.pk is not None
    }


def plan_sidecar_names(
    discovery: DataDiscovery,
    table: DataTable,
    columns: list[DataColumn],
    config: dict[str, Any],
    backup: bool,
) -> None:
    """Raise when this table's LOB files cannot each have a name of their own (`#1134`).

    Called for every table before the run writes its first file. Only a table
    with a LOB column and a key is read, and only its key columns.
    """
    sidecar_columns = [column for column in columns if _is_sidecar_column(column)]
    if not sidecar_columns:
        return
    sidecar_column_parts(table.name, sidecar_columns)
    key_columns = _key_columns(table, [column.name for column in columns])
    if not key_columns:
        return
    csv_columns = [column.name for column in columns if not _is_sidecar_column(column)]
    where_filter = "" if backup else _where_filter(config, table.name, csv_columns)
    key_types = {
        column.name: column.data_type for column in columns if column.name in key_columns
    }
    rows = discovery.rows(table.name, key_columns, where_filter, ", ".join(key_columns), key_types)
    sidecar_row_keys(table.name, rows, key_columns)
