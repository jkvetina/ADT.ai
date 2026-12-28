# Project Configuration (adtai)

![Configure once. Every tool reads it.](images/config.png)

ADT.ai is configured by files in your project rather than by flags you retype. This page covers where those files are looked for, the identity and timeout keys, how line endings are written, the session startup script, and the environment variables ADT.ai fills in for itself when a tool starts it outside your shell.

The shipped `config/config.yaml` comments every key it carries, so that file is the reference. What follows is the part a comment cannot explain.

<br>

## Config, connections and wallets

Config defaults load from the shipped ADT.ai `config/` folder first, then the project's own config overlays them, so a project always wins over a global default. The project's config is `<root>/config/` and then `<root>/`, unless `-config-dir` is given, which replaces both with the folders it names rather than adding to them. `STARTUP.sql` resolves the same way.

A `config.yaml` is a YAML mapping. An empty file loads as an empty one; any other document that is not a mapping, `[]`, `false`, `0` or `''` included, stops the command with `CONFIG FILE IS NOT A YAML MAPPING` and the file's path. `doctor`, and `validate` without `-scan`, run as if there were no config instead.

Connection files resolve by **first match wins**. ADT.ai loads the first candidate that exists and merges no layers. The order, where the folder is the `<root>` directory's own name:

1. Paths configured through `connections.path`, `connections_path` or `connections_dir`, then explicit `-config-dir` folders. Searched first when set.
2. `<root>/connections.yaml`, the generic name, project root only.
3. `<root>/connections/<FOLDER>.yaml`, folder-named, in the project's `connections/` folder.
4. `<ADT.ai checkout>/connections/<FOLDER>.yaml`, folder-named, in the ADT.ai `connections/` folder.

`connections.file` replaces the derived filename everywhere, so a named file is looked for in each of those locations instead of the generic and folder-named ones. Combined with `connections.path`, that keeps sensitive connection files outside the repository while the project keeps its config:

```yaml
connections:
  path: /secure/path/connections
  file: PROJECT.yaml
  wallet_path: /secure/path/connections/wallets
```

Wallets are searched in the ADT.ai `connections/wallets/` folder first, then in configured wallet paths and project-local wallet folders. A relative `wallet_path` such as `config/Wallet_NAME` is then tried against the project root, and last against the folder the command runs from.

Where a `Wallet_NAME.zip` is present but `Wallet_NAME/tnsnames.ora` is missing, or older than the zip, the zip is extracted before connecting. The zip is always named after the full folder name, so a folder `Wallet_NAME.v2` pairs with `Wallet_NAME.v2.zip`.

A command naming an environment or schema that is not configured shows the loaded connection file to edit, then the environments or schemas that do exist, as a sorted indented list.

An environment's `defaults:` block names the schema a command reaches when none was asked for. `schema_db` is the database one, and `schema_apex` the schema an APEX workspace parses through:

```yaml
DEV:
  defaults:
    schema_db: COMM_BASE
  schemas:
    COMM_BASE:
      db:
        user: COMM_BASE
```

**`schema_apex` is optional and falls back to `schema_db`**, because on most projects the APEX applications are owned by the database schema the rest of the export already connects as. Set it only where the two genuinely differ. `schema_db` has no such fallback: nothing else in the file names it.

For how a stored password is protected and what to configure when storing one is unacceptable to a security review, see [connection_security.md](connection_security.md), which is written to be handed to a reviewer rather than to a developer.

<br>

## Developer identity

`config/IDENTITY.yaml` answers "who am I", for the database and for git alike. It is optional, gitignored, and never committed. The first copy found on the search path wins, so a project's own file overrides one sitting in the ADT.ai install root.

`doctor -init` scaffolds it, prefilling `apex_account` and `email` from `git config user.name`/`user.email` in the project folder when that folder has a git identity to read. `db_schema` has no git equivalent and always ships as a commented placeholder. An existing file survives untouched unless `-init -force` is given.

```yaml
db_schema               : YOUR_SCHEMA       # your Oracle working schema
apex_account            : FIRST.LAST        # your APEX workspace developer login
email                   : you@example.com   # your commit email, read by every -my
```

- **`db_schema` is the database identity.** Every new connection runs `DBMS_SESSION.SET_IDENTIFIER` with it **before** `STARTUP.sql`, so sessions are attributable through `V$SESSION.CLIENT_IDENTIFIER` and audit trails with no hand-written startup block. `export_db -my` narrows the export to the objects it has changed, which works because a project DDL trigger reading that identifier is what writes the `changed_by` the filter matches on.
- **`email` and `apex_account` are the commit identity.** Every `-my` and `-by` filtering git history reads `email`: [`patch`](patch.md), [`search`](search.md), [`rebuild`](rebuild.md) and [`calendar`](calendar.md). [`export_apex -my`](export_apex.md) reads both, matching APEX workspace developers on the login as well as on the address.

**Git is the fallback, never a second source of truth.** State `email` here and every command uses it. State nothing and each half falls back independently to `git config user.email` and `user.name`, so a checkout with no identity file behaves as it always has, and a file naming only an account keeps the git address rather than losing it.

That fallback is the reason to set `email` at all. It is worth stating whenever your git author differs from the identity your work should be attributed to, which is the ordinary case on a machine account, a shared runner, or a laptop carrying a corporate address.

<br>

## Connect and query timeouts

Two independent knobs live in project `config.yaml`, both plain numbers of seconds:

```yaml
connect_timeout_seconds : 15
query_timeout_seconds   : 1200
rest_timeout_seconds    : 60
```

`connect_timeout_seconds` bounds only the connection attempt, reconnecting to a different schema included. `query_timeout_seconds` bounds each query round trip once connected, so a slow query keeps its own budget and is never aborted early because the connect timeout is short.

Those two bound the Python driver. SQLcl is a separate child process and is deliberately left unbounded, so `patch -deploy` and `diff` run for as long as the work takes.

The one exception is `rest_timeout_seconds`, which bounds `export_apex -rest`, whose SQLcl call could otherwise sit for many minutes showing nothing but a crawling bar. Past the budget SQLcl is killed and the run reports the timeout with whatever it printed first.

**`0` means no timeout** for `connect_timeout_seconds` and `query_timeout_seconds`. A query then runs as long as it takes, and a connection attempt waits until the operating system's own TCP timeout gives up. A missing or non-numeric value falls back to the default, and a value below `0` is refused as a configuration error naming the file and the key.

`rest_timeout_seconds` keeps the opposite rule, because it exists to end an unbounded run: a missing, non-numeric or non-positive value falls back to its default of 60.

<br>

## Naming the owning schema

Generated SQL is **schema-neutral by default**: a package body exports as `CREATE OR REPLACE PACKAGE BODY a_blacklist_j`, never `comm_base.a_blacklist_j`. The file lands in whichever schema the deploying session connects as, which is what lets one repository install into DEV, TEST and PROD without the files knowing which is which.

Set `keep_owner` to write the owner in front of every generated object name instead:

```yaml
keep_owner              : False
```

Under `true` the prefix appears in three places, so a repository is consistent rather than half-qualified: the `CREATE` line of every exported object, the `MERGE`/`DELETE` and per-row LOB `UPDATE` statements `export_data` writes, and the object a `GRANT` names. Directories never carry it: a directory belongs to no schema, and Oracle refuses `hr.data_dir`.

Pick it by how the deployment targets a schema. Leave it `false` where the connection or an `ALTER SESSION SET CURRENT_SCHEMA` already selects the target. That is the common case, and the only one that survives being deployed into a differently-named schema.

Turn it `true` where the deploying user is not the owner and installs into several schemas in one session, so each statement carries its own target and nothing depends on session state.

Flipping the key rewrites the definition line of every object on the next export, so it is a one-time whole-repository diff rather than a per-object choice. Directories stay out of that diff, since they carry no owner under either setting.

<br>

## Declared column lists on views

Oracle lets a view or materialized view name its columns in the declaration, and `DBMS_METADATA` always emits that list whether or not it says anything the query below does not:

```sql
CREATE OR REPLACE FORCE VIEW workflow_events ("EVENT_CODE", "VERSION") AS
  select "EVENT_CODE","VERSION" from xworkflow_events
```

The export **drops the list by default**, so the query is the one place each column is named:

```yaml
keep_view_column_names  : False
```

Under `true` the list is kept instead, laid out the same way the select list below it is, so one column per line, lowercased and unquoted where Oracle resolves the name identically either way:

```sql
CREATE OR REPLACE FORCE VIEW workflow_events (
    event_code,
    version
) AS
select
    event_code,
    version
from xworkflow_events;
```

Leave it `false` where the declaration only repeats the query, which is the common case. Two places naming the same column is two places to keep in step, and Oracle takes the declaration's name when they disagree.

Turn it `true` where the declaration is part of what the repository is expected to carry: a file reviewed against a hand-maintained original, or a view whose declared names deliberately differ from the expressions behind them.

**An annotated list is kept whatever the key says.** A 23ai column annotation can only be written inside the declaration, so dropping the list would delete documentation held nowhere else:

```sql
CREATE OR REPLACE FORCE VIEW adt_anno_ticket_v (
    ticket_id ANNOTATIONS("DISPLAY" 'Ticket ID', "IDENTITY")
) ANNOTATIONS("TITLE" 'Open high-severity tickets') AS
```

The object's own clause, after the bracket, never depended on this key, and annotation names keep Oracle's quoting.

The key covers `VIEW` and `MATERIALIZED VIEW` together. It changes only the header, and the select list is reflowed the same way under either setting.

<br>

## Line endings

Every generated text file, exported DDL, CSVs, merge scripts, patch files, logs and caches, is written with **LF line endings on every platform** by default, so one export produces identical bytes on macOS, Linux and Windows and never shows a whole-file line-ending diff. Set `file_crlf` to write CRLF everywhere instead, typically to match a CRLF working tree:

```yaml
file_crlf               : False
```

The setting is a **normalization rather than an addition**. Whatever the database returns is collapsed to plain line breaks first, then written with the configured ending, so the configured ending is the only one in the file.

That matters because Oracle returns stored source verbatim. An object ever compiled from a Windows client carries CRLF inside the dictionary, and such objects would otherwise keep it under `false` and grow a second carriage return under `true`.

Two deliberate details. Raw LOB sidecar files are never translated, mirroring the stored value byte for byte whatever the key says. And flipping the key rewrites nothing that has not changed, because the exporter compares content ignoring line endings, so existing files adopt the new ending on their next real change.

**Git can still undo it on the way out**, since a checkout running `core.autocrlf=true` converts what the exporter wrote, and that setting is per machine rather than per repository.

<br>

## Syncing git metadata before export

`auto_sync_git: True` (default) runs the same block-and-EOL sync as `doctor -init -sync`, on disk, before every export; `patch` skips it. `False` disables it. Contract: [doctor.md](doctor.md#syncing-the-managed-block).

The sync runs only when the export read a project `config.yaml`. A `-config-dir` folder without one leaves the run on ADT.ai's shipped defaults, which say nothing about the project's line endings, so the export leaves `.gitattributes`, `.gitignore` and every tracked file as they are.

So [`doctor -init`](doctor.md#scaffolding-a-project) scaffolds a `.gitattributes` pinning `*.sql`, `*.apx`, `*.json`, `*.yaml`, `*.csv` and `*.md` to `text eol=lf`, leaving the `files/` payloads untranslated. The managed block follows this key: `True` renders those pins `eol=crlf` on the next sync.

**The APEXlang tree is the one exception.** `export_apex -apexlang` writes it with LF whatever this key says, because SQLcl's APEXlang compiler reads nothing else, and the block pins its `.apx` and `.json` files to `eol=lf` either way.

<br>

## How a file ends

`file_empty_lines` decides how many blank lines close every file `export_db` writes, counted after the last line of content, which is the `/` terminator where the object type uses one:

```yaml
file_empty_lines        : 1
```

The default `1` is the shape a slash-terminated object has always been written with, so an export that has not otherwise changed does not move on the run that first reads the key. Set it to `0` to close files flush on their last line, or to a larger number to pad by that many.

It applies to every object type alike. That is a change as well as a setting: before the key existed a table ended flush on its `);` while a package ended on a blank line after its `/`, and the two now agree.

The count is part of the content the exporter compares, so a run that changes nothing else still reports `unchanged`, and changing the key rewrites every object file once.

<br>

## How a list of files reads

Every section that lists files, on `patch`, `export_db` and `search` alike, opens on the folder its rows share and gives every directory below it a row of its own, each two spaces further in:

```text
PROCESSED FILES: SANDBOX
----------------
  - sandbox/database/tables/
    - BILLING/
      - monthly_total.sql
    - order_line.sql
  - sandbox/database/synonyms/
    - BILLING/
      - monthly_total.sql
```

The first row is the anchor, the folder `path_objects` names, so one object type reads as one folder however many segments its own name carries. Everything under it splits a row per directory, which is where a sub-folder made by `export_db -groups` lands.

A path outside that layout, an install script or a per-patch script, anchors on the directory above the one it sits in, so `patch_scripts/MY_TASK/tables_after/t_orders.sql` reads as the patch code, then the slot, then the file. The trailing slash tells a folder line from a file row.

`PATCH FILES:` is the one section that does not group: it prints one whole path per schema, that path being the entire answer it gives.

Anything hanging off a row sits two spaces further again, which is how the commits under `WARNING - OUTDATED FILES:` line up with the file they are about. Those commit rows carry the indent and no dash, because they say why a file is listed rather than being another entry in the list.

Set the key to `False` for the flat one-path-per-row list:

```yaml
nested_files            : True
```

<br>

## Session startup script

An optional `config/STARTUP.sql` runs once on every new database connection, on the Python driver and in SQLcl alike. The repository ships only the committed `config/STARTUP.sample.sql`; copy it to `config/STARTUP.sql`, which is gitignored, so personal session setup never dirties the repository.

The order is `DDL_LOCK_TIMEOUT`, then the automatic session identifier from `config/IDENTITY.yaml`, then your script, so anything you set here wins. Put another `ALTER SESSION SET DDL_LOCK_TIMEOUT` in it when a project needs a different object-lock wait.

It is authored as an ordinary SQLcl script and may mix three statement kinds:

- **SQL\*Plus and SQLcl directives** (`SET SERVEROUTPUT ON`, `SET DEFINE OFF`, `SET SQLFORMAT ANSICONSOLE`, `VAR`, `PRINT`, `PROMPT`) are client-side and the database never sees them. On the Python path they are filtered out, with `SET SERVEROUTPUT` emulated server-side and `EXEC call` run as `BEGIN call; END;`, the block SQL\*Plus wraps it in. SQLcl deploys read the file natively.
- **`ALTER SESSION` and plain SQL** end with `;`, and a `-- comment` after the terminator is fine. `SET TRANSACTION`, `SET ROLE` and `SET CONSTRAINTS` are real SQL rather than directives, and are sent to the database.
- **PL/SQL blocks** end with a lone `/` on its own line.

Running another script with `@file`, `@@file` or `START file` works only in SQLcl. On the Python path the database refuses that line and the connection fails naming it, so put those statements in `STARTUP.sql` itself.

```sql
ALTER SESSION SET NLS_NUMERIC_CHARACTERS = '. ';
ALTER SESSION SET NLS_DATE_FORMAT        = 'YYYY-MM-DD HH24:MI';

BEGIN
    DBMS_APPLICATION_INFO.SET_CLIENT_INFO('ADT');
END;
/
```

Statements run fail-fast: any error aborts the connection and reports the offending line. Resolution is nearest-wins, so a project copy overrides the repository-level one, the file may be absent entirely, and a comment-only file counts as empty.

<br>

## Naming the parts of a patch

A group of keys decides what a patch is called and how it is laid out. None of them changes what a patch contains. The full list is commented in the shipped config; two of them deserve a warning rather than a row.

**`patch_session_directives` carries a real risk if you narrow it.** `SET DEFINE OFF` is the load-bearing entry, because SQLcl reads `&` as a substitution prompt, so a package body holding a literal `&APP_ID.` stops a terminal-less deploy dead. An empty list is a legitimate answer only for a project whose own template sets the session up instead.

**`patch_folder` is read in both directions.** ADT writes a folder name from it and parses folder names back with it, so a project that changes it stops recognising the folders it already has.

Nothing is renamed or migrated: the old folders are no longer listed or selectable, so change it before a project's first patch.

**`patch_source_env`**, `DEV` as shipped, is what `patch -deploy` compares tables and checks views against; set it when yours differs.

One rule covers the rest of the file: **every default ships the value ADT.ai used before the key existed**, so a project that sets nothing gets exactly what it got before.

So a default matching the old hardcode hides a key nothing reads: prove one by setting it to something else and watching the output move.

<br>

## Environment variables

`ADT_KEY` decrypts passwords; `ADT_KEY_CMD` prints that key. Set one, preferably an owner-only file path or safe provider command.

ADT.ai also picks up `ADT_ENV`, `ADT_REPO`, `ADT_CLIENT`, `ADT_PROJECT`, `ADT_BRANCH` and `ADT_SCHEMA`, though no command reads them for its work: `ADT_ENV` is shown in the `ENVIRONMENT:` section of [`adtai doctor`](doctor.md#output), while the other five are carried along unread.

It also reads the Oracle variables an Instant Client setup exports: `ORACLE_HOME`, `TNS_ADMIN`, `NLS_LANG`, `DBVERSION`, `DYLD_LIBRARY_PATH`, `LD_LIBRARY_PATH`, `OCI_LIB_DIR`, `OCI_INC_DIR` and `JAVA_TOOL_OPTIONS`.

In a terminal those come from your shell startup file and everything works. They do not survive the trip through an AI tool, which spawns a non-login, non-interactive shell that never sources it.

ADT.ai would then start with none of them, so encrypted connections fail to open, thick mode is unavailable and SQLcl is not on `PATH`, all of which read like a config bug rather than a missing environment.

So ADT.ai fills them in itself. On every run, when neither `ADT_KEY` nor `ADT_KEY_CMD` is set, or `ORACLE_HOME` is unset, it reads your shell startup file and hydrates the variables above, then appends the client folder and its `sqlcl/bin` to `PATH`:

- **An explicit value always wins.** A variable already in the environment is never overwritten, so a value you set on the command line or in CI behaves as you expect. When a key source and `ORACLE_HOME` are both already set, nothing is read at all.
- **Your startup file is parsed, not executed.** `export VAR=value` lines are read as text, with `~` and `$VAR` expansion. Only when neither key variable is resolved afterwards does ADT.ai fall back to running your shell, which also sees variables set inside a function, a conditional or an `eval`. A thin-mode setup with no `ORACLE_HOME` therefore never starts a shell once its key is found, and a `TNS_ADMIN`, `NLS_LANG` or `JAVA_TOOL_OPTIONS` set only inside a function arrives only when the key is missing too.
- **Which file follows `$SHELL`.** zsh reads `~/.zshrc`, `~/.zprofile` and `~/.zshenv`; bash reads `~/.bash_profile`, `~/.bashrc` and `~/.profile`. An unknown shell falls back to all three of the common ones.
- **Nothing here can fail your command.** A missing file, an unreadable one, or a shell that will not run leaves the environment untouched and the command proceeds.
- **Encryption keys are not printed or inherited.** [`doctor`](doctor.md) shows only whether a source exists; ordinary child processes receive neither key variable.
- **macOS and Linux only.** On Windows hydration is a no-op, so set the variables yourself.

Hydration announces nothing of its own. What it did is visible where it matters: [`adtai doctor`](doctor.md#output) prints the values the process actually holds, so an `ENVIRONMENT:` section carrying your `ADT_KEY` source and real `ORACLE_HOME` under an AI tool is hydration having worked.

Which variable does the real work, in case you are debugging a connection rather than reading for pleasure:

- **Thick-mode connections need `ORACLE_HOME`**, and nothing else. The Python driver reads it when initializing the Oracle Client and finds the client library under that folder.
- **SQLcl needs `PATH`**, and no client library: it runs on thin JDBC. Only `auth: external` runs it thick, keeping `ORACLE_HOME`.

`DYLD_LIBRARY_PATH` and `LD_LIBRARY_PATH` are carried across because they are right on Linux and harmless on macOS. On macOS they achieve nothing: the loader fixes its search path when a process starts and never rereads the variable, and System Integrity Protection strips `DYLD_*` when launching a protected binary.

Nothing depends on them, so nothing breaks, but do not expect them to fix a `DPI-1047`. That one is `ORACLE_HOME`.
