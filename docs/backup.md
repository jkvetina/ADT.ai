# Backup Mode (adtai export_db, export_data, export_apex)

A normal export is shaped for patching, so the shipped `config.yaml` leaves things out of it: rows the `where` filter skips, the audit columns, saved interactive reports, and every sequence's current value. `-backup` turns all of that off for one run of the command it is given to. Your `config.yaml` is not read differently and no patch export changes.

<br>

## Examples

Take a full backup of one schema, its objects, its rows and its applications:

```bash
adtai export_db -schema APP -backup
adtai export_data -schema APP -name % -backup
adtai export_apex -schema APP -all -backup
```

Each command is run on its own. `-backup` on one of them changes nothing about the other two.

<br>

## What each command keeps

| Command | Left out of a normal export | Under `-backup` |
| ------- | --------------------------- | --------------- |
| `export_db` | Each sequence's `START WITH`, so a sequence file never changes as the sequence moves. | `START WITH` is the sequence's `LAST_NUMBER`, so a restored sequence carries on after the restored rows instead of restarting at `MINVALUE`. |
| `export_data` | Rows a `tables_global` or `tables` `where` filter skips (`app_id > 0` ships), and every column in `ignored_columns` (the `CREATED_*` and `UPDATED_*` audit columns ship). | Every row and every column. No `where` filter is applied, so the MERGE carries none either. |
| `export_apex` | Saved public and private interactive reports and their notifications (`apex_with_ir_*` ship `False`). | All three are exported, whatever `config.yaml` says. |

<br>

## Seeing what a normal run left out

A normal `export_data` run closes a table's row on the rows its `where` filter left out, counted against the whole table:

```text
EXPORTING 3 TABLES:
-------------------
  APP_MODULES ............................................................. 40
  APP_SUBSCRIPTIONS_MODULES ................................... 102 | -18 ROWS
  ORDERS ................................................................ 5210
```

A table no filter touched prints as before, and costs no extra query. Under `-backup` no row carries the suffix, since nothing is filtered.

<br>

## What it does not cover

- A table named in a connection's `export.ignore`, or outside its `export.prefix`, is still not exported, and `-name` does not bring it back. Change the connection.
- Rows hidden by a VPD policy are filtered by the database, not by ADT. Export as a user the policy exempts.
- Objects `export_db` does not export at all are not added by `-backup`.
