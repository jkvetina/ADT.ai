# JSON Output (adtai)

Every command takes `-json`. The run is the same run, but instead of the screen it prints one JSON object on stdout, on one line: no banner, no progress rows, no `TIMER`, nothing on stderr. It is built for an agent or a script, which reads data instead of parsing text written for a person.

Two runs end without the object: a `-debug` run whose traceback is re-raised, and a startup failure, which prints its own screen before any command starts. The line is UTF-8; a value no UTF-8 can carry, such as a path git read with surrogate escapes, is written with JSON `\u` escapes instead.

```console
adtai validate -app 100 -json
```

```json
{"format":1,"adt":"1.6.2","command":"validate","status":"FAILED","exit_code":1,"elapsed":11.25,"errors":[],"diagnostics":[{"severity":"error","type":"INVALID_PROPERTY","message":"Invalid property: notAProperty","file":"/work/apex/100_ORDERS/apexlang/pages/p09940-story.apx","line":6,"column":8,"app":100},{"severity":"error","type":"MISSING_REQUIRED_PROPERTY","message":"Missing required parameter (11): appearance - pageTemplate (string)","file":"/work/apex/100_ORDERS/apexlang/pages/p09940-story.apx","line":1,"column":0,"app":100}],"artifacts":{"total":0,"files":[]},"result":{"folders":1,"failed":1,"errors":2,"warnings":0}}
```

The exit code is unchanged, so a script that only reads it keeps working. Help and `--version` stay the reference screens they are, with or without the flag.

<br>

## The object

Every command prints the same keys in the same order, so a reader learns the shape once.

| Key | Type | Holds |
| --- | ---- | ----- |
| `format` | number | The version of this shape, `1`. It moves only when a key changes meaning or leaves; a new key is not a new version. |
| `adt` | string | The ADT.ai version that ran. |
| `command` | string or null | The module, by its own name. Null when the first word named no command. |
| `status` | string | `SUCCESS` when the exit code is `0`, `FAILED` otherwise. |
| `exit_code` | number | The process exit code: `0` success, `1` a failure during the work, `2` what was typed, `130` interrupted. |
| `elapsed` | number | Seconds the run took. |
| `errors` | list | Each refusal the run printed, in order. Empty when nothing was refused. |
| `diagnostics` | list | What the command found, in the order it found it. |
| `artifacts` | object | The files the run wrote. |
| `result` | object | The command's own answer and counts, per command below. |
| `screen` | list | Present only when the run recorded nothing else, see below. |

<br>

## Errors

A refusal printed through the shared `ERROR - <CODE>:` screen writes its own entry here, so no command has to enrol its refusals. The failure sections a run prints after its work, `DEPLOYMENT FAILED`, `VERIFICATION FAILED`, `VALIDATION FAILED`, `RECOMPILATION FAILED` and `NOT REVERTED`, arrive as `diagnostics` instead.

| Key | Holds |
| --- | ----- |
| `code` | The refusal's code from [the failure screens](console.md#failure-screens), such as `ARGUMENT INVALID` or `CONFIGURATION NOT FOUND`. |
| `message` | Its short uppercase headline. |
| `details` | The lines under it, blank lines dropped: the paths searched, the remedies, the transcript. |

<br>

## Diagnostics

A diagnostic is one finding: a compile error, a failed test, an object the database refused, a difference between two schemas. Three keys are always there; the rest appear only when the finding has them, never as `null`.

| Key | Holds |
| --- | ----- |
| `severity` | `error` fails the run or is the failure, `warning` is a problem that does not fail it, `info` is a neutral finding such as a difference. |
| `type` | The tool's own name for it: the compiler's type (`SYNTAX`), the Oracle code (`PLS-00201`), the codescan rule, a status word (`FAILED`). |
| `message` | The finding in words, as the source said it. |
| `file`, `line`, `column` | Where it is. A path is absolute, and a line or column of `0` is kept. |
| `schema`, `object_type`, `object_name` | The database object it is about. |
| `app`, `page` | The APEX application and page it is about. |
| `hint` | What to read next, such as the full log of a failed script. |
| `known_false_positive` | On a codescan finding SQLcl reports wrongly, the release pair it is known false on, `SQLcl 26.3 on APEX 26.2`; always a `warning`. |

<br>

## Artifacts

`total` counts the files the run wrote through ADT.ai's own text writer, and `files` lists them as `{"path", "action"}`, the action `created` or `updated`. A file rewritten with the bytes it already held is not counted, except a streamed log, which is counted whenever the run opens it.

Files that arrive another way are not listed: a file moved, copied or hard-linked, such as `export_apex`'s static payloads, `diff`'s zip, `patch`'s archives, the logs SQLcl spools, downloads, and deletions.

The list stops at 100 entries, where `truncated` is `true`: a whole-schema export writes thousands, and git is the cheaper place to read them. Local stores under `config/internal/` are not artifacts.

<br>

## Lists in a result

The lists a command answers with, such as hits, commits, scripts or applications, are capped at 100 entries the same way, and a `<name>_total` beside each counts all of them, so a short answer and a cut one read differently.

A few short lists come whole, such as the schemas searched or the actions `doctor` performed. `discovery`'s rows sit inside each query and keep its own `-limit` and `row_count`.

<br>

## What each command records

The table names the `result` keys and the diagnostic types each command adds. Counts add up across schemas on a multi-schema run. A diagnostic names its `schema` where it has one; some, such as `APP_NOT_FOUND` and `COLLISION`, have none.

| Command | `result` | Diagnostics |
| ------- | -------- | ----------- |
| `calendar` | `month`, `authors` (author, commits, tickets, prs, days) | None |
| `connection -test` | `environment`, `schemas` (schema, status); with `-schema`, `objects` (object_type, count, invalid) | `error` per refused schema, typed by its ORA, DPY, TNS or DPI code |
| `connection` edits | `action`, `file`, `mode` (`preview` or `applied`), `summary`, `notes`. No password, key or secret is ever written. | None |
| `diff` | `compared`, `in_sync`, `objects`, `grants`, `missing`, `changed`, `extra`; `-apex` adds `applications` and `workspace_files`, `-data` gives `tables`, `-restore` adds `branch` and `restored` | `info` per difference, typed by its status; `error` for a failed restore |
| `discovery` | `ok`, `failed`, `queries` (index, label, row_count, columns, rows, or error) | `error` per failed query, typed by its ORA code or `QUERY_FAILED` |
| `doctor` | `checks`, `failed`, `warnings`, `performed_actions` | `error` per `FAIL` check, `warning` per `WARN` |
| `export_apex` | `applications` (schema, workspace, app_id, alias, name, pages, updated_at); `-reveal` adds `workspaces` and `owners`; `failed` when a part could not be written | `error` per part that could not be written, typed by its ORA code where it has one; `warning` per APEXlang compile message, `APP_NOT_FOUND`, `SCHEMA_NOT_CONFIGURED`, `WORKSPACE_NOT_FOUND` |
| `export_data` | `tables`, `rows`, `files`; `-groups` gives `mode` (`preview` or `apply`), `planned`, `moved`, `collisions`, `moves` | `COLLISION` under `-groups` |
| `export_db` | `files`, `created`, `updated`, `unchanged`, `hashed`, `failed`; `-baseline` adds `baseline`; `-groups` gives `mode` (`preview` or `apply`), `planned`, `moved`, `collisions`, `moves`, `unmatched` | `error` per object the database refused, typed by its ORA code; `COLLISION` under `-groups` |
| `patch` | `mode` (`preview`, `create`, `deploy`, `archive`, `install`, `upload`, `drop`, `hash`, `baseline`) and that verb's keys: `commits`, `patch_folders`, `folder`, `scripts`, `patch_files`, `still_invalid`, `apex_scans`, `uploaded`, `applications`, `changed_files` | `error` per failed script with the log as `hint`, the APEXlang compiler's and the scan's findings, codescan gate findings; `warning` such as `APP_CHANGED`, `OUTDATED_FILE`, `VIEW_MISMATCH` |
| `rebuild` | `branches` (branch, commits), `refreshed_schemas`, `refreshed_apps`; `-verify` gives `stores`, `-reveal` `matched` and `branches`, `-switch` `branch` and `commits` | `error` for `COMPONENT SCAN FAILED` and each `BROKEN` store |
| `recompile` | `objects`, `compiled`, `validated`, `invalid`, `overview`, `root_causes`; each report flag gives its own list, `mviews`, `synonyms`, `disabled`, `jobs`, `policies` or `trailing`, some with counts such as `failed` | `error` per compile error with line and column, typed by its ORA or PLS code, and per failed `-mviews` or `-trailing` action; `warning` per failed job or table without a policy |
| `search` | History: `commits`, `restored`. TERM: `searched`, `hits`, `relations`, `links`; with `-data`, `schemas` and `hits`. Graph: the keys `-format yaml` writes, such as `uses`, `used_by`, `impact`, `apps` | `warning` per layer `NOT SEARCHED` (`error` when no layer could be read) and `COULD NOT RESTORE`; `error` for `APP NOT LOADED` and, with `-data`, per object the database refused |
| `ut` | `tests_run`, `passed`, `failed`, `errored`, `skipped`, `coverage` per schema; with `-gate`, `gate` and `gate_passed` | `error` per failed or errored test, and per package under the gate |
| `validate` | `folders`, `failed`, `errors`, `warnings`; `-scan` gives `mode`, `scans`, `static_id_tabs`; `-codescan` gives `mode`, `trees`, `known`, `new`, `fixed` | The compiler's records with file, line and column; scan findings with app and page; codescan findings by rule, new ones `error` and baseline ones `warning` |

<br>

## When there is no data

A mode that records nothing at all, no refusal, no finding and no result, carries its screen instead, as `screen`: the console lines with colour codes and blank lines removed, a rewritten progress row keeping its last frame.

A run that records a refusal, a finding or a result carries no `screen`, so a line no command copied into its result is not in the object. Every mode on this page records a `result`, so `screen` marks a mode still to be given data, not something to parse.

<br>

## What it does not change

The screen a person runs is unchanged, line for line. A run that prompts, such as a password `connection` asks for, still asks on the terminal.

`patch -upload` without `-once` watches until Control+C, so it suits a person rather than an agent, `-json` or not. `-debug` is for a person too: a traceback it re-raises ends the run without an object. `search` refuses `-json` beside `-format yaml` or `-format md`, since both choose the output; pass one or the other.
