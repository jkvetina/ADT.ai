from __future__ import annotations

import bisect
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path

from adt_ai.export_db.normalizer_clauses import owner_qualifier_stripper

# Moved to their own module when `#679` took this file past the 20 KB context
# cap; re-exported so every object normalizer keeps importing them from here.
from adt_ai.export_db.normalizer_context import NormalizationContext as NormalizationContext
from adt_ai.export_db.normalizer_context import Normalizer as Normalizer
from adt_ai.export_db.normalizer_context import ddl_keyword as _ddl_keyword
from adt_ai.export_db.normalizer_context import qualified as qualified
from adt_ai.export_db.normalizer_identifiers import (
    identifier_key,
    normalize_identifier_part,
    split_qualified_name,
)

# The plugin loader went the same way when `#740` took it past that cap again.
from adt_ai.export_db.normalizer_plugins import NormalizerError as NormalizerError
from adt_ai.export_db.normalizer_plugins import load_plugin as _load_plugin
from adt_ai.export_db.normalizer_wrapped import is_wrapped_unit

BODY_PRESERVING_OBJECT_TYPES = {
    "FUNCTION",
    # An MLE module's body is JavaScript (`#738`), so the quoted-identifier and
    # owner-stripping rewrites below would corrupt it: `"x"` is a string in that
    # language, not an Oracle identifier. Only its definition line is normalized,
    # exactly as a package body's is.
    "MLE MODULE",
    "PACKAGE",
    "PACKAGE BODY",
    "PROCEDURE",
    "SYNONYM",
    "TRIGGER",
    "TYPE",
    "TYPE BODY",
    "VIEW",
}

RAW_NORMALIZER_OBJECT_TYPES = {
    "INDEX",
    # Rendered whole from the dictionary by `program_ddl.py` (`#1100`).
    "PROGRAM",
    "TABLE",
}

class NormalizerRegistry:
    def __init__(self, normalizers: Mapping[str, Normalizer] | None = None) -> None:
        self._normalizers = {
            object_type.upper(): normalizer
            for object_type, normalizer in (normalizers or {}).items()
        }

    @classmethod
    def builtin(cls) -> NormalizerRegistry:
        from adt_ai.export_db.object_normalizers.assertion import normalize_assertion
        from adt_ai.export_db.object_normalizers.index import normalize_index
        from adt_ai.export_db.object_normalizers.job import normalize_job
        from adt_ai.export_db.object_normalizers.materialized_view import (
            normalize_materialized_view,
            normalize_mview_log,
        )
        from adt_ai.export_db.object_normalizers.program import normalize_program
        from adt_ai.export_db.object_normalizers.sequence import normalize_sequence
        from adt_ai.export_db.object_normalizers.synonym import normalize_synonym
        from adt_ai.export_db.object_normalizers.table import normalize_table
        from adt_ai.export_db.object_normalizers.trigger import normalize_trigger
        from adt_ai.export_db.object_normalizers.type import normalize_type, normalize_type_body
        from adt_ai.export_db.object_normalizers.types_26ai import (
            normalize_domain,
            normalize_mle_environment,
            normalize_mle_module,
            normalize_property_graph,
        )
        from adt_ai.export_db.object_normalizers.view import normalize_view

        return cls(
            {
                "ASSERTION": normalize_assertion,
                "DOMAIN": normalize_domain,
                "INDEX": normalize_index,
                "JOB": normalize_job,
                "MATERIALIZED VIEW": normalize_materialized_view,
                "MLE ENVIRONMENT": normalize_mle_environment,
                "MLE MODULE": normalize_mle_module,
                "MVIEW LOG": normalize_mview_log,
                "PROGRAM": normalize_program,
                "PROPERTY GRAPH": normalize_property_graph,
                "SEQUENCE": normalize_sequence,
                "SYNONYM": normalize_synonym,
                "TABLE": normalize_table,
                "TRIGGER": normalize_trigger,
                "TYPE": normalize_type,
                "TYPE BODY": normalize_type_body,
                "VIEW": normalize_view,
            }
        )

    def has(self, object_type: str) -> bool:
        return object_type.upper() in self._normalizers

    def get(self, object_type: str) -> Normalizer | None:
        return self._normalizers.get(object_type.upper())

    def with_plugins(self, plugin_paths: Iterable[Path]) -> NormalizerRegistry:
        normalizers = dict(self._normalizers)
        for plugin_path in plugin_paths:
            normalizers.update(_load_plugin(plugin_path))
        return NormalizerRegistry(normalizers)

def normalize_ddl(
    payload: str,
    object_type: str,
    object_name: str,
    registry: NormalizerRegistry | None = None,
    add_if_not_exists: bool = True,
    keep_owner: bool = False,
    keep_view_column_names: bool = False,
    object_display_name: str | None = None,
    table_retention: str = "",
    interval_local_index: bool = False,
    keep_start_with: bool = False,
) -> str:
    registry = registry or NormalizerRegistry.builtin()
    normalized_payload = _expand_tabs_outside_strings(payload).strip()
    lines = _split_lines(normalized_payload)
    context = NormalizationContext(
        object_type         = object_type.upper(),
        object_name         = object_name,
        object_owner        = _extract_definition_owner(normalized_payload, object_type),
        add_if_not_exists   = add_if_not_exists,
        keep_owner          = keep_owner,
        keep_view_column_names = keep_view_column_names,
        object_display_name = object_display_name,
        table_retention     = table_retention,
        interval_local_index = interval_local_index,
        keep_start_with     = keep_start_with,
    )
    normalizer = registry.get(object_type)
    if normalizer is not None and context.object_type in RAW_NORMALIZER_OBJECT_TYPES:
        lines = rstrip_outside_strings(lines)
        lines = normalizer(lines, context)
        return "\n".join(rstrip_outside_strings(lines)) + "\n"

    lines = _normalize_common(lines, context, terminate=False)
    if normalizer is not None:
        lines = normalizer(lines, context)
    else:
        lines = _normalize_common(
            lines,
            context,
            terminate=_uses_slash_terminator(context.object_type),
        )
    return "\n".join(rstrip_outside_strings(lines)) + "\n"

def _normalize_common(
    lines: list[str],
    context: NormalizationContext,
    terminate: bool,
) -> list[str]:
    if context.object_type in BODY_PRESERVING_OBJECT_TYPES:
        lines = _normalize_definition_line_only(lines, context)
        lines = _split_spec_from_body(lines, context)
        lines = _trim_trailing_blank_lines(lines)
        lines = _ensure_statement_semicolon(lines)
        if terminate:
            return _ensure_sql_terminator(lines)
        return lines

    # Deferred: that module reads this one's scanners, as the registry does.
    from adt_ai.export_db.object_normalizers.annotations import lower_simple_quoted_identifiers

    payload = lower_simple_quoted_identifiers("\n".join(lines))
    if not context.keep_owner:
        # The name ends where an identifier character does not follow it: `\b`
        # never matches after a trailing `$` or `#` (ADT #923). A name that kept
        # its quotes is matched inside them, or its owner stays (`#1135`).
        own_name = re.escape(context.quoted_name or context.object_name.lower())
        payload = _replace_outside_sql_strings(
            payload,
            lambda chunk: re.sub(
                rf"\b(?P<owner>[A-Za-z0-9_$#]+)\."
                rf"(?={own_name}(?![A-Za-z0-9_$#]))",
                owner_qualifier_stripper(context.object_owner),
                chunk,
            ),
        )
    # A third spelling of the view column-list strip used to sit here (`#680`).
    # It could never fire: `VIEW` is a body-preserving type, so it returns above
    # without reaching this branch, and no other type carries a `CREATE OR
    # REPLACE FORCE VIEW` header for the pattern to match. Removing it leaves
    # `object_normalizers/view_columns.py` as the one reader, which is what lets
    # `keep_view_column_names` be honoured in one place rather than three.
    lines = rstrip_outside_strings(_split_lines(payload.rstrip()))
    if lines:
        lines[0] = _strip_definition_noise(lines[0])
    lines = _split_spec_from_body(lines, context)
    lines = _trim_trailing_blank_lines(lines)
    lines = _ensure_statement_semicolon(lines)
    if terminate:
        return _ensure_sql_terminator(lines)
    return lines

def _strip_definition_noise(line: str) -> str:
    """`EDITIONABLE` and `DEFAULT COLLATION`, dropped from the definition line only.

    Both are header keywords. Run over the whole payload they rewrote the query
    text too: a materialized view selecting `user_objects.editionable` lost the
    column, and a literal holding `DEFAULT COLLATION` lost its closing quote with
    the words (ADT #923).
    """
    line = re.sub(r"\s+(NON)?EDITIONABLE\b", "", line, flags=re.IGNORECASE)
    return re.sub(r"\s+DEFAULT\s+COLLATION\s+\S+", "", line, flags=re.IGNORECASE)

def _normalize_definition_line_only(
    lines: list[str],
    context: NormalizationContext,
) -> list[str]:
    if not lines:
        return lines

    normalized = rstrip_outside_strings(lines)
    normalized[0] = _normalize_definition_line(normalized[0], context)
    return normalized

def _normalize_definition_line(line: str, context: NormalizationContext) -> str:
    line = _strip_definition_noise(line)

    keyword = _ddl_keyword(context.object_type)
    object_type_pattern = r"\s+".join(re.escape(part) for part in keyword.split())
    match = re.search(
        rf"\b{object_type_pattern}\s+"
        r"(?P<name>(?:\"[^\"]+\"|[A-Za-z0-9_$#]+)\.(?:\"[^\"]+\"|[A-Za-z0-9_$#]+)"
        r"|\"[^\"]+\"|[A-Za-z0-9_$#]+)",
        line,
        flags=re.IGNORECASE,
    )
    if not match:
        return line

    name = _normalize_definition_name(
        match.group("name"),
        keep_owner   = context.keep_owner,
        display_name = context.display_name,
    )
    return f"{line[:match.start('name')]}{name}{line[match.end('name'):]}"

def _extract_definition_owner(payload: str, object_type: str) -> str | None:
    first_line = payload.splitlines()[0] if payload else ""
    keyword = _ddl_keyword(object_type).upper()
    object_type_pattern = r"\s+".join(re.escape(part) for part in keyword.split())
    match = re.search(
        rf"\b{object_type_pattern}\s+"
        r"(?P<name>(?:\"[^\"]+\"|[A-Za-z0-9_$#]+)\.(?:\"[^\"]+\"|[A-Za-z0-9_$#]+))",
        first_line,
        flags=re.IGNORECASE,
    )
    if not match:
        return None
    return identifier_key(split_qualified_name(match.group("name"))[0])

def _normalize_definition_name(
    name: str,
    keep_owner: bool = False,
    display_name: str | None = None,
) -> str:
    # Split at the dot BETWEEN the parts: `"Comm.Base"."X"` is one owner and one
    # object, which a plain `split(".")` read as three parts.
    *owners, object_name = split_qualified_name(name)
    normalized = normalize_identifier_part(object_name)
    # The OBJECT half follows the file; the owner never does. An owner is a
    # schema, not this file's name, and `keep_owner` exports are qualified
    # against the dictionary rather than against the working tree.
    #
    # The equality test is what keeps this a re-SPELLING and never a rename:
    # a quoted mixed-case identifier comes back from the part normalizer with
    # its quotes intact, matches nothing, and is left exactly as it was.
    if display_name and normalized.casefold() == display_name.casefold():
        normalized = display_name
    if keep_owner and owners:
        return f"{normalize_identifier_part(owners[0])}.{normalized}"
    return normalized

def sql_spans(payload: str, *, identifiers: bool = False) -> list[tuple[str, int, int]]:
    """Split SQL text into ``code``, ``string``, ``comment`` and ``quoted`` spans.

    Every scan and rewrite of DDL text goes through this, so a comment is never
    read as SQL: the apostrophe in ``don't`` is not a string delimiter and the
    parenthesis in ``-- (see spec)`` is not a parenthesis. Both used to flip the
    scanners' state and corrupt the rest of the object (ADT #299).

    ``identifiers=True`` adds the fourth span kind, a double-quoted identifier,
    and is the half this scanner was missing (ADT #474). Without it an apostrophe
    inside ``"IT'S"`` opens a string here and a ``--`` inside ``"A--B"`` opens a
    comment, which is the `#299` defect one character over, in the scanner the
    rule points at. It is OPT-IN because the callers that predate it rewrite
    identifiers on purpose: the view normalizer lowercases quoted select-list
    items, and reading them as opaque would stop it. A scanner asking where the
    SQL *structure* is, a paren, a top-level comma, a statement terminator, wants
    them opaque and says so.

    The identifier form is a plain toggle rather than an escape-aware read, which
    is what the walks this replaced did: ``"A""B"`` reads as two identifiers with
    an empty code span between them, and that is the same answer.
    """

    spans: list[tuple[str, int, int]] = []
    length = len(payload)
    index = 0
    start = 0
    q_closers = {"(": ")", "[": "]", "{": "}", "<": ">"}

    while index < length:
        if identifiers and payload[index] == '"':
            if start < index:
                spans.append(("code", start, index))
            closing = payload.find('"', index + 1)
            end = length if closing < 0 else closing + 1
            spans.append(("quoted", index, end))
            index = start = end
            continue

        if (
            payload[index] in "qQ"
            and index + 2 < length
            and payload[index + 1] == "'"
        ):
            if start < index:
                spans.append(("code", start, index))
            opener = payload[index + 2]
            closer = q_closers.get(opener, opener)
            closing = payload.find(closer + "'", index + 3)
            end = length if closing < 0 else closing + 2
            spans.append(("string", index, end))
            index = start = end
            continue

        if payload[index] == "'":
            if start < index:
                spans.append(("code", start, index))
            end = index + 1
            while end < length:
                if payload[end] == "'":
                    if end + 1 < length and payload[end + 1] == "'":
                        end += 2
                        continue
                    end += 1
                    break
                end += 1
            spans.append(("string", index, end))
            index = start = end
            continue

        if payload.startswith("--", index) or payload.startswith("/*", index):
            if start < index:
                spans.append(("code", start, index))
            if payload[index + 1] == "-":
                newline = payload.find("\n", index)
                end = length if newline < 0 else newline
            else:
                closing = payload.find("*/", index + 2)
                end = length if closing < 0 else closing + 2
            spans.append(("comment", index, end))
            index = start = end
            continue

        index += 1

    if start < length:
        spans.append(("code", start, length))
    return spans

def _replace_outside_sql_strings(
    payload: str,
    replace_chunk: Callable[[str], str],
) -> str:
    return "".join(
        replace_chunk(payload[start:end]) if kind == "code" else payload[start:end]
        for kind, start, end in sql_spans(payload)
    )

# A literal's bytes are the user's data, and the three readers below are what
# keep them. `normalize_ddl` used to widen every TAB, split on every character
# `str.splitlines` treats as a break and `rstrip` every line, bodies included, so
# a TAB inside a literal became four spaces, a form feed inside one became a line
# break and the trailing blanks of a multi-line literal went: the deployed source
# no longer matched the database's (ADT #1094).

def _expand_tabs_outside_strings(payload: str) -> str:
    """Every TAB in code or a comment widened to four spaces; a literal keeps its own."""
    return "".join(
        payload[start:end] if kind == "string" else payload[start:end].replace("\t", "    ")
        for kind, start, end in sql_spans(payload)
    )

def _split_lines(payload: str) -> list[str]:
    """``payload`` split on `\\n` alone, a trailing `\\r` dropped from each line.

    A final empty line goes, as `str.splitlines` drops it: an empty payload is
    no lines, not one blank one, which is what every normalizer's guard tests.
    """
    lines = [line[:-1] if line.endswith("\r") else line for line in payload.split("\n")]
    if lines[-1] == "":
        lines.pop()
    return lines

def rstrip_outside_strings(lines: Sequence[str]) -> list[str]:
    """Trailing blanks off every line, except one that ends inside a string literal.

    A line that itself holds a break is split first, so the line count and the
    break count agree: a table column whose DEFAULT literal spans two lines is
    one element on the way in and two lines on the way out. No lines stay no
    lines, which is what every normalizer's empty-payload guard tests.

    A line that ends inside a quoted identifier is kept the same way, and reading
    those as opaque is also what stops the apostrophe in `"IT'S"` opening a
    literal that swallows the code after it. `recompile -trailing` strips through
    this function too, so the stored source and the exported file are cut by one
    rule (ADT #1132).
    """
    if not lines:
        return []
    text = "\n".join(lines)
    lines = text.split("\n")
    breaks = [index for index, char in enumerate(text) if char == "\n"]
    inside: set[int] = set()
    for kind, start, end in sql_spans(text, identifiers=True):
        if kind in ("string", "quoted"):
            inside.update(range(bisect.bisect_left(breaks, start), bisect.bisect_left(breaks, end)))
    return [line if index in inside else line.rstrip() for index, line in enumerate(lines)]

def _drop_create_wrap(lines: list[str], drop_statement: str, slash: bool = True) -> list[str]:
    """Prefix a CREATE block with the old-ADT EXEC_DDL drop-before-create guard.

    Objects that cannot be replaced in place (types, materialized views and
    their logs) are dropped first inside an autonomous block that swallows
    errors, then recreated.

    The statement sits inside a PL/SQL string literal, so an apostrophe in a
    quoted name is doubled there (`#1135`).
    """
    literal = drop_statement.replace("'", "''")
    return [
        "BEGIN",
        f"    DBMS_UTILITY.EXEC_DDL_STATEMENT('{literal}');",
        "    DBMS_OUTPUT.PUT_LINE('--');",
        f"    DBMS_OUTPUT.PUT_LINE('-- {literal}, DONE');",
        "    DBMS_OUTPUT.PUT_LINE('--');",
        "EXCEPTION",
        "WHEN OTHERS THEN",
        "    NULL;",
        "END;",
        "/",
        "--",
        *(_ensure_sql_terminator(lines) if slash else _ensure_statement_semicolon(lines) + [""]),
    ]

def _ensure_sql_terminator(lines: list[str]) -> list[str]:
    if not lines:
        return lines
    if lines[-1].strip() == "/":
        return lines if len(lines) > 1 and lines[-2].strip() == "" else lines + [""]
    lines = _ensure_statement_semicolon(lines)
    return lines + ["/", ""]

def _ensure_statement_semicolon(lines: list[str]) -> list[str]:
    # A wrapped unit's last line is encoded text, so a `;` there is a byte of the
    # payload, never a terminator (ADT #1121, old ADT PR 4).
    if not lines or lines[-1].strip() == "/" or is_wrapped_unit(lines):
        return lines
    if not lines[-1].rstrip().endswith(";"):
        lines[-1] = lines[-1].rstrip() + ";"
    return lines

def _uses_slash_terminator(object_type: str) -> bool:
    return object_type not in {"TABLE", "INDEX"}

def _trim_trailing_blank_lines(lines: list[str]) -> list[str]:
    while lines and not lines[-1].strip():
        lines.pop()
    return lines

def _split_spec_from_body(
    lines: list[str],
    context: NormalizationContext,
) -> list[str]:
    if context.object_type not in {"PACKAGE", "TYPE"}:
        return lines
    for index, line in enumerate(lines[1:], start=1):
        if line.startswith("CREATE OR REPLACE") and " BODY" in line:
            return lines[:index]
    return lines

def _code_positions(
    payload: str,
    from_index: int = 0,
    *,
    identifiers: bool = False,
) -> Iterable[int]:
    """Every index of `payload` from `from_index` on that is SQL code.

    The one home of this question (ADT #474, #923). `identifiers=True` makes a
    quoted identifier opaque as well, for a scan asking where the SQL STRUCTURE
    is: `"A(B"`, `"X,Y"` and `"FROM"` are names that merely look like it.
    """
    for kind, start, end in sql_spans(payload, identifiers=identifiers):
        if kind != "code" or end <= from_index:
            continue
        yield from range(max(start, from_index), end)

def _matching_parenthesis_index(payload: str, open_index: int) -> int | None:
    depth = 0
    for index in _code_positions(payload, open_index):
        char = payload[index]
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                return index
    return None

def _split_top_level_commas(body: str) -> list[str]:
    items: list[str] = []
    start = 0
    depth = 0
    for index in _code_positions(body):
        char = body[index]
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        elif char == "," and depth == 0:
            items.append(body[start:index].strip())
            start = index + 1
    items.append(body[start:].strip())
    return [item for item in items if item]

def _normalize_sql_identifier(
    name: str,
    context: NormalizationContext | None = None,
) -> str:
    owner, *parts = split_qualified_name(name)
    if not parts:
        return normalize_identifier_part(owner)
    normalized_name = ".".join(normalize_identifier_part(part) for part in parts)
    if context is None or not context.object_owner or identifier_key(owner) == context.object_owner:
        return normalized_name
    return f"{normalize_identifier_part(owner)}.{normalized_name}"

def _constraint_column_names(columns: str) -> list[str]:
    return [_normalize_sql_identifier(column) for column in _split_top_level_commas(columns)]


def build_table_fix_sql(
    payload: str,
    object_name: str,
    object_display_name: str | None = None,
) -> str | None:
    from adt_ai.export_db.object_normalizers import table

    return table.build_table_fix_sql(payload, object_name, object_display_name)
