"""What a normalizer is told about the object it is rewriting.

Split out of `normalizers.py` when `#679` pushed that module past the 20 KB
context cap `tests/export_db/test_normalizer_structure.py` pins. It sits beside
`normalizer_clauses.py` and imports nothing from `normalizers`, so the object
normalizers can keep importing both names from there unchanged.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from adt_ai.export_db.normalizer_identifiers import normalize_identifier_part

# The one type whose DDL keyword is not what `user_objects` calls it: the row says
# `MLE ENVIRONMENT` and the statement says `MLE ENV` (`#738`). Both of the regexes
# that find an object's name in its own definition line anchor on the keyword, so
# they are given the spelling that is in the file rather than the one the type is
# filtered by -- otherwise the owner is silently never resolved for this type.
#
# A materialized view log is the second: `MVIEW LOG` is ADT's own name for it and
# the statement says `MATERIALIZED VIEW LOG ON <master>`, so under `keep_owner` its
# file was the one left unqualified (`#1135`).
DDL_KEYWORDS = {
    "MLE ENVIRONMENT": "MLE ENV",
    "MVIEW LOG": "MATERIALIZED VIEW LOG ON",
}


def ddl_keyword(object_type: str) -> str:
    return DDL_KEYWORDS.get(object_type.upper(), object_type)


@dataclass(frozen=True)
class NormalizationContext:
    object_type      : str
    object_name      : str
    object_owner     : str | None = None
    add_if_not_exists: bool = True
    keep_owner       : bool = False
    #: Whether a VIEW or MATERIALIZED VIEW keeps the `(col, col, ...)` list
    #: DBMS_METADATA emits after its name. False drops it and lets the query
    #: below imply the columns, which is old ADT's behaviour and the default.
    keep_view_column_names: bool = False
    #: How the object's own FILE spells its name, when one already exists on
    #: disk. `None` means nobody asked, and every rendering falls back to the
    #: lowercase default, which is what `display_name` below encodes, so a
    #: caller never has to know which of the two it got.
    object_display_name: str | None = None
    #: An immutable or blockchain table's retention clauses, already rendered
    #: (`NO DROP UNTIL 0 DAYS IDLE NO DELETE UNTIL 16 DAYS AFTER INSERT
    #: VERSION "V1"`). A string rather than fields because nothing downstream
    #: reasons about the numbers -- the normalizer only places the clause.
    #: Empty for every other table, which is all of them before 21c (`#736`).
    table_retention: str = ""
    #: A LOCAL index on an interval-partitioned table, which the dictionary
    #: says and the DDL cannot: its partition list folds to bare `LOCAL`
    #: (`#1091`). False for every other object.
    interval_local_index: bool = False
    #: `-backup` (`#1099`): a SEQUENCE keeps DBMS_METADATA's `START WITH`, which
    #: is its `LAST_NUMBER`, so a restore does not restart it at `MINVALUE`.
    keep_start_with: bool = False

    @property
    def display_name(self) -> str:
        """The object's name as it should be RENDERED into its own file.

        Every generated spelling of the object's own name goes through this
        rather than `object_name.lower()`: a user who renamed `app_users.sql`
        to `App_Users.sql` did it on purpose, and a file whose contents
        contradict its own name is the defect (`#679`). Reading is unaffected
        (an unquoted Oracle identifier is case-insensitive), so this is
        spelling, never behaviour.

        The dictionary stores the name unquoted in the case Oracle keeps it, so
        it is quoted back and handed to the one reader every other name goes
        through: `ORDERS` comes back `orders`, while a table created as
        `"Orders"`, a reserved `"USER"` and a spaced `"Order Id"` keep their
        quotes. Lowercased bare, each replayed as a different object or a parse
        error (`#1094`). Only an ordinary name follows the file: the quotes are
        what make the name resolve, and the file of a new object is always
        named lowercase, so the file can never be where that spelling comes from.

        The file's spelling is deliberately NOT applied to the uppercase `DROP`
        preambles: those were never the lowercase default, they are old-ADT
        parity pins, and following the file there would rewrite DDL nobody
        asked about. They read `drop_name` below.
        """
        return self.quoted_name or self.object_display_name or self.object_name.lower()

    @property
    def drop_name(self) -> str:
        """The object's name as its `DROP` guard spells it.

        Uppercase for an ordinary name, the old-ADT parity pin. A name that
        only resolves inside its quotes takes the same quoted spelling the
        `CREATE` under the guard carries: upper-cased bare, the file of
        `"Sales_Mv"` dropped `SALES_MV`, another object, and then could not
        create the one it meant because that one was still there (`#1135`).
        """
        return self.quoted_name or self.object_name.upper()

    @property
    def quoted_name(self) -> str | None:
        """The name inside its quotes, when it does not resolve without them."""
        quoted = normalize_identifier_part(f'"{self.object_name}"')
        return quoted if quoted.startswith('"') else None


Normalizer = Callable[[list[str], NormalizationContext], list[str]]


def qualified(name: str, context: NormalizationContext) -> str:
    """`name` with the object's owner in front, when `keep_owner` is set.

    Every normalizer that builds its own `CREATE` or `DROP` line rather than
    editing the one the dictionary returned goes through this, because those
    lines are assembled from `context.object_name` and would otherwise be the
    only unqualified statements in an otherwise qualified repository.

    The owner follows the case of `name`, so a lower-cased `CREATE` line and an
    upper-cased `DROP` stay internally consistent.
    """
    if not (context.keep_owner and context.object_owner):
        return name
    owner = context.object_owner
    return f"{owner.upper() if name.isupper() else owner.lower()}.{name}"
