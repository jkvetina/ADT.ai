# Table Rows (adtai search -data)

`adtai search TERM -data` finds a text or a number in the rows of the database's tables, views, materialized views and synonyms. Reach for it when you know a value and not where it is stored. It asks the database rather than the local stores the rest of `search` reads; the command itself is on [search.md](search.md).

<br>

## Examples

```bash
adtai search 4711 -data
adtai search "gift voucher" -data -schema SANDBOX -name "ORD%" -limit 5
```

<br>

## Output

Each schema prints its connection block, then one list per object type, `TABLES`, `VIEWS`, `MVIEWS` and `SYNONYMS`, each object on its own row as it is read, closed by its hit count.

A list of one object names its type in the singular, `SEARCHING 1 TABLE:`. A type with nothing to read prints no list; a schema with nothing at all prints `SEARCHING 0 OBJECTS:`.

The hits follow, grouped by object, one `ROW | COLUMN | VALUE` line each:

```text
SEARCHING 2 TABLES:
-------------------
  CUSTOMERS .................................................................. 0
  ORDERS ..................................................................... 2

SEARCHING 1 SYNONYM:
--------------------
  SHOP_SETTINGS .............................................................. 1

DATA HITS (3):
--------------

  ORDERS
    4711 | NOTE | asked about ORDER 4711 twice
    4712 | NOTE | ORDER_OPEN

  SHOP_SETTINGS -> SHOP.SETTINGS
    7 | NOTE | ORDER_LIMIT_DEFAULT
```

- The value is cut around TERM to fit the line, with `...` where it was cut.
- A synonym's hits print under what it points at, `SYNONYM -> OWNER.OBJECT`.
- A run reading more than one schema names each object `SCHEMA.NAME`.
- No hit at all prints `HITS (0):` and `(none)`. The run exits `0` once it has read every object.
- An object the database refuses to read, a view left invalid say, closes its row `FAILED` and the next object is read. The hits still print, then the refused objects under `WARNING - NOT SEARCHED:`, one line each with the database's message, and the run exits `1`:

```text
WARNING - NOT SEARCHED:
-----------------------
  V_BROKEN: ORA-04063: view "APP.V_BROKEN" has errors
```

- A lost connection still ends the run on its error screen, since every object after it would fail the same way.

<br>

## What counts as a hit

- A text column, `VARCHAR2`, `CHAR`, their `N` forms, `CLOB` or `NCLOB`, is a hit when it holds TERM, case-insensitively. The case fold is the database's own `UPPER`, on both sides.
- A TERM that reads as a number, `4711` or `-3.5`, also matches a `NUMBER`, `FLOAT`, `BINARY_FLOAT` or `BINARY_DOUBLE` column equal to it, so the row keyed 4711 is found beside the note that mentions it.
- No other column type is searched, and an object with no column that could hold TERM is not queried.
- A row is named by its primary key, the key columns in key order, or by its ROWID when there is none. A view has no ROWID, so its row is named by its first text, numeric, `DATE` or `TIMESTAMP` column, time zone variants included, or by its position in the result when it has none.

<br>

## What is searched

- The schema's own tables, views and materialized views, and its synonyms to a table, a view or a materialized view in any schema it can read. A synonym is read as its target, owner-qualified.
- Left out: a materialized view's container table, which the materialized view stands for; a global temporary or external table, whose rows no query can read; and a synonym over a database link.

<br>

## Narrowing the objects

- `-schema` picks the schemas, the configured ones by default.
- `-name` narrows the objects as a SQL LIKE pattern on the name the schema knows them by, a synonym's own name included. The connection file's `export:` `ignore:` patterns leave objects out the same way.
- `-limit` caps the rows each object returns, `20` by default, `0` for all of them. The rows come in key order.

Every other search filter is refused beside `-data` before the run starts, the five layers' own included: `-layer CANNOT BE COMBINED WITH -data`, then `Only -schema, -name and -limit narrow it.`, exit `2`.
