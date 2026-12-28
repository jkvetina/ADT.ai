# Edit the Connection File (adtai connection)

![One file. Your key. Never in git.](images/connection.png)

`connection` manages a project's connection file from the command line instead of by hand-editing YAML. Reach for it to bootstrap a project's first connection, to add an environment or a schema, to set or rotate a password without ever typing one into a shell, and to check that a connection actually opens.

It resolves the same connection file every other command uses, through `-root` and `-config-dir`, and applies one structural change to it, except `-test`, which only reads it. A key written twice keeps its last value, as in every other command, and is written back once. `-create` can create a missing file; the other actions edit an existing one.

<br>

## Examples

Create the first connection, or fill in a missing field on an existing one:

```bash
adtai connection -create -env DEV -schema APP -user APP \
  -host db.example.com -service DEVDB -default -go
```

Add a schema to an environment that already exists, and add an environment cloned from another:

```bash
adtai connection -add-schema -env DEV -schema CORE -user CORE -go
adtai connection -add-env -env QA -like DEV -go
```

Set a schema password, or a wallet password, encrypted:

```bash
adtai connection -set-pwd -env DEV -schema APP -encrypt -key /secure/adt.key -go
adtai connection -set-wallet-pwd -env DEV -encrypt -key /secure/adt.key -go
```

Check that every schema of an environment connects, and see what each one holds:

```bash
adtai connection -test -env TEST
adtai connection -test -env TEST -schema APP
```

Move the whole file to a new encryption key:

```bash
adtai connection -rekey -old-key /secure/adt.key -new-key /secure/adt-2027.key -go
```

Exactly one action is required per run: `-create`, `-add-env`, `-add-schema`, `-set-pwd`, `-set-wallet-pwd`, `-rekey` or `-test`.

<br>

## Output

Without `-go` the command previews. It names the resolved connection file, says what it would do, and prints the block it would insert. Nothing is written:

```text
APEX DEPLOYMENT TOOL - CONNECTION
---------------------------------

  Connection file   /path/to/connections.yaml
  Action            create or update connection DEV.APP
  Mode              preview (re-run with -go to apply)

DEV:
  db:
    hostname: db.example.com
    port: 1521
    service: DEVDB
  defaults:
    schema_db: APP
  schemas:
    APP:
      db:
        user: APP

TIMER: 0s
```

- Re-run with `-go` to apply. The `Mode` row disappears and the run ends on `WROTE:` and the file it wrote.
- A preview never prompts and never renders a secret, so a password action shows the change without the password.
- The edit is rewritten with a round-trip YAML parser, so comments and key order in the file survive, and only the targeted block is added or changed.
- A connection file that is a symbolic link is written at its target, and the link is kept.
- `-rekey` is the one action not aimed at a single block. It rewrites every encrypted secret in the file at once, and its preview names each one and renders none.

<br>

## Testing a connection

`-test` only reads. Without `-schema` it tries every schema the environment defines and prints one table, each row naming its schema before the connect and its status after it. Without `-env` it takes the first environment in the file, the way every other command does:

```text
APEX DEPLOYMENT TOOL - CONNECTION
---------------------------------

TESTING CONNECTIONS, DEV:
-------------------------

  SCHEMA    STATUS
  -------   ------
  SANDBOX   OK
  APP       ERROR
  CORE      OK


ERROR - DATABASE CONNECTION FAILED:
-----------------------------------
  DEV.APP
    ORA-01017: invalid credential or not authorized; logon denied
    Help: https://docs.oracle.com/error-help/db/ora-01017/

  1) check the connection file and wallet under ADT.ai connections/wallets
  2) rerun


TIMER: 1s
```

- A schema that refuses the connection reads `ERROR`, and the next one is still tried. Each refusal is explained below the table, naming `ENV.SCHEMA`, and the command exits non-zero.
- With `-schema`, it tests that one schema and prints its connection section and a count per object type:

```text
APEX DEPLOYMENT TOOL - CONNECTION
---------------------------------

CONNECTING TO SCHEMA APP, DEV:
------------------------------
              APEX | 26.1.0
          DATABASE | 23.26.3.0.0 | FREEPDB1


OBJECTS OVERVIEW:
-----------------

  OBJECT TYPE    COUNT   INVALID
  ------------   -----   -------
  INDEX              2
  PACKAGE            1
  PACKAGE BODY       1
  TABLE              1
  VIEW               1


TIMER: 0s
```

- **The count is the whole schema**, read from `USER_OBJECTS`. The connection's `prefix` and `ignore` filters decide what an export writes, not what the schema holds, so they do not narrow it.
- Oracle's own objects stay out: system-generated names, the recycle bin, and partition and LOB segments, which are part of their table. An empty schema prints no `OBJECTS OVERVIEW:`.
- `-test` only reads, so it takes neither `-go` nor `-encrypt`; like every command that loads the file, it tidies an older one once (see [the SQLcl connection name](#the-sqlcl-connection-name) below).

<br>

## Database passwords are never on the command line

A password is collected interactively, with hidden input, at apply time only. An argument would land in shell history and in the process list, where any local user can read it.

- `-create -go` prompts once for the schema password, and once more for the wallet password when `-wallet` was given. Leave either blank to skip writing it.
- `-add-schema -go` prompts once. Leave it blank to add the schema with no password.
- `-set-pwd` and `-set-wallet-pwd` prompt twice and require a match.

<br>

### With no terminal attached

A CI job, a deployment script and an agent session all run with no terminal, and there the prompt reads stdin instead. An empty stdin reaches its end straight away, and that counts as a blank answer. The first prompt says so under `WARNING - PASSWORD MAY BE ECHOED:`, once per command, since nothing can hide what arrives that way.

So `-create -go` and `-add-schema -go` write their file with no password, which is what not supplying one asked for. `-set-pwd` and `-set-wallet-pwd` write a password by definition, so they refuse instead and say to run the command from a terminal.

Reading stdin also means the answers can be piped in, one line per prompt:

```bash
printf 'schema-secret\n' | adtai connection -add-schema -env DEV -schema APP -go
```

That one is for a machine, not for you. Run it from your own terminal and the prompt reads the terminal, so whatever is on the pipe is ignored and it waits for you to type.

Passwords are written as cleartext by default, and a cleartext write removes the matching encryption marker so the runtime does not try to decrypt plaintext.

`-set-wallet-pwd` writes `wallet_pwd:` and removes an older `wallet_password:` from the environment's `wallet` and `db` blocks, with its marker and key fingerprint. The runtime reads that older spelling first, so left in place it would keep winning over the password just set.

It also removes `wallet_pwd_cmd` and `wallet_password_cmd` from the environment's `wallet` and `db` blocks and every schema's `db` block, since the runtime merges all three and refuses a command beside a stored value. Both preview and run name those blocks. The command is not kept, so going back to it means adding it again.

`-encrypt` writes an encrypted value. Its key comes from `-key`, `ADT_KEY`, or `ADT_KEY_CMD`; values and key-file paths are accepted. Prefer a file or secret-manager command. Unlike the prompted database password, literal `-key VALUE` is exposed in shell history and the process list. The formats are on [connection_passwords.md](connection_passwords.md).

<br>

### One password pattern for every schema

Where every password is shaped like its schema, write `pwd_pattern: "<Schema>."` on the environment's `db:` block and stop listing schemas. `<schema>`, `<Schema>` and `<SCHEMA>` become each schema's user in lower case, Oracle INITCAP and upper case; every other character stays.

`-schema HR` then connects as `HR` even though the file never names it. A listed schema's own `pwd` or `pwd_cmd` wins, and `-test` tries the listed ones. Details on [connection_passwords.md](connection_passwords.md#one-pattern-for-every-schema).

<br>

## Creating a file or an entry

`-create` is the bootstrap path. It creates the resolved connection YAML when no candidate exists yet, and otherwise fills in the fields the existing file is missing. Existing values are preserved, so it only ever adds.

For the export filters `-prefix` and `-ignore`, a **blank** entry counts as missing rather than as a value. A connection file conventionally seeds those keys empty, so treating a pre-seeded placeholder as already set would make both flags a permanent no-op on exactly the files that need them.

A filter genuinely holding a value is never overwritten; change one by editing the YAML.

Both filters take several patterns, and the two spellings mean the same thing: `ignore: 'TMP_%, BAK_%'` and `ignore: ['TMP_%', 'BAK_%']` read identically, a comma being a separator inside a list item as well as inside a string. A key left blank, or holding only blanks, is no filter at all rather than a filter nothing matches.

Each pattern is SQL LIKE, so a literal `_` or `%` in a name is escaped with `\`. `ignore: 'LEGACY\_%'` skips only names starting `LEGACY_`; unescaped, `LEGACY_%` would skip every name `LEGACY` plus one character plus anything.

There is no shipped connection template, and there never will be: a connection file holds credentials. The scaffolded `.gitignore` covers both places it is read from, `connections.yaml` at the project root and `connections/*`, and `doctor -init` writes only the folder placeholders.

Bootstrap your first file with `-create`, which writes the whole structure for you, to `<project>/connections.yaml` unless the config names another path. A file it brings into being inside a git repository is also added to that repository's private `.git/info/exclude`, so a project scaffolded before the template covered the root file keeps it out of commits too.

For a wallet or APEX project the same action carries the rest:

```bash
adtai connection -create -env DEV -schema APP -user APP \
  -host db.example.com -service DEVDB \
  -wallet Wallet_DEV -workspace DEV_WS -app 100 \
  -prefix APP_% -ignore TMP_% \
  -default -encrypt -key /secure/adt.key -go
```

With `-default`, ADT.ai writes the database default schema, and the APEX default schema too when an APEX workspace is configured. A default the environment already names is never overwritten.

<br>

## Adding a schema or an environment

For `-add-schema` the environment must already exist and the schema must not. The new schema is added as a `db` block naming its user, which defaults to the schema name unless `-user` says otherwise. Host, port and service are inherited from the environment's own `db` block at resolve time, so they are not restated per schema:

```text
  Action            add schema DEV.CORE
  Mode              preview (re-run with -go to apply)

CORE:
  db:
    user: CORE
```

For `-add-env` the environment must not already exist. From scratch it builds a `db` block from `-host`, `-port` (default `1521`) and `-service`, plus empty defaults and schemas blocks ready for `-add-schema`.

With `-like`, the new environment clones the source's `db` and `wallet` blocks minus every password, pattern and vault command, then applies your `-host`, `-port` or `-service`. Any of those three also drops the source's `ords`, `tns` and `sid`, the same address; with none, they copy. A clone starts with no schemas.

It still reaches every schema the file's first environment defines, as the next section shows, so `-add-schema` on `DEV` alone reaches a new schema in every environment that shares its passwords.

<br>

## Other environments fall back to the first one

The first environment in the file, `DEV` on most projects, is the full one. Every environment after it states only what differs, usually where its database is, and takes the rest from the first one: schemas, users, passwords, `defaults:`, `export:` and `apex:`.

```yaml
DEV:
  db: {hostname: dev-db, service: DEVPDB}
  defaults: {schema_db: APP}
  schemas:
    APP: {db: {user: APP, pwd: app-secret}}
    CORE: {db: {user: CORE, pwd: core-secret}}
TEST:
  db: {hostname: test-db, service: TESTPDB}
STAGE:
  db: {hostname: stage-db, service: STGPDB}
  schemas:
    CORE: {db: {pwd: stage-only-secret}}
```

`-env TEST -schema CORE` connects to `test-db` as `CORE` with `core-secret`, and `STAGE` keeps its own `CORE` password. `-test -env TEST` tries every `DEV` schema, after any `TEST` states itself.

- **Whatever an environment states wins**, key by key. A blank key, such as an empty `pwd:`, counts as not stated.
- **The server moves whole.** An environment naming its own `hostname`, `service`, `sid`, `tns`, `ords` or wallet takes none of the first one's, so a `DEV` wallet never sits beside a `TEST` hostname. `port` falls back on its own.
- **So does the password.** Stating `pwd`, `pwd_cmd`, `pwd_pattern` or `auth` takes none of the first environment's `pwd`, `pwd!`, `pwd_key`, `pwd_cmd`, `pwd_pattern` or `auth`, so a plain `TEST` password is never decrypted under a `DEV` marker.
- **A `sqlcl:` name never falls back**, since one written under `DEV` names the `DEV` database. A schema `TEST` takes from `DEV` connects under the name generated for `TEST`.
- The first environment resolves exactly as before.

<br>

## Named SQLcl connections

Every SQLcl script ADT generates, REST export included, connects through a **named SQLcl connection** rather than embedding a username, password and wallet path in the script. The password lives in SQLcl's own store, in the operating system's secure storage, so a per-call script carries `connect -name ADT_…` and nothing else.

- **Naming.** `ADT_` plus the connection file's basename, then the environment where the file defines more than one, then always the schema, so every environment and schema pair maps to its own name and adding a schema renames none: `ADT_<FILE>_<SCHEMA>`, or `ADT_<FILE>_<ENV>_<SCHEMA>`. A project using the generic filename is named after its project folder instead.
- **The name is not stored in the connection file.** It is worked out on every run. Write `sqlcl:` on a schema's `db:` block to pin a different name; a name you wrote always wins over the generated one. A file holding the `sqlcl:` and `sqlcl_sync:` lines earlier versions recorded is rewritten once, by the next command that loads it and only when the file is writable, to delete them, together with every `export:` block whose filters are all empty on every schema but the first, which keeps its block to show where the filters go. A schema left holding nothing stays listed, as `APP: {}`. A file with none of those lines, or one made read-only, is never rewritten; the `connection` editor itself reads without tidying and tidies only what it writes with `-go`.
- **A name an earlier version recorded or derived changes once.** A single-schema environment's name used to end at the file or environment. The first connect under the new name finds nothing in SQLcl's store and re-registers it; the old hashed entry stays in the store unused. A file with no password connects only through the store, so it cannot re-register: save its connection once by hand under the new name.
- **Connect first, re-register only on failure.** Every named SQLcl connect goes by name, with no credential in the script. When that fails, because the store has no such name (a new machine, a cleared store), the database refuses the stored password, or the check below finds the wrong database, ADT re-saves the name from the connection file and retries once by itself. A changed password therefore costs nothing until the stored one stops working.
- **The session is checked before anything runs.** Right after the connect, the same script compares the logged-in user with the connection file, and the service wherever the file names one: `service:` or `sid:` beside a `hostname`, or the `SERVICE_NAME=` / `SID=` of a full descriptor, or the `/service` of an EZConnect string. A bare TNS alias, a wallet's included, names no service, so only the user is compared; the port is never compared. A stored name that reaches a different user or service is re-registered; if the file's own credentials still reach a different one, the command stops and prints both.
- **A failed connect is an error, not an empty result.** Every generated `connect` runs under `WHENEVER SQLERROR EXIT FAILURE`, so a connection that could not be opened fails the command with the SQLcl message rather than running on to its `exit;` and returning `0`.
- **Wallets.** Registration passes an absolute wallet path, so a wallet project needs nothing extra.
- **Opt-out.** Set `sqlcl_named_connections: false` in project `config.yaml` to restore the older inline connect scripts.
- **ORDS.** A connection reached over ORDS (`ords:`) registers no name, because SQLcl cannot save a REST connection. [connection_ords.md](connection_ords.md) covers that connection shape.
- **Driver.** SQLcl is launched on the JDBC thin driver, with `ORACLE_HOME` withheld from its environment, because its launcher otherwise reads that variable as a request for the thick driver and builds a URL the JVM cannot satisfy. The one exception is `auth: external`: its credential lives in a wallet only the OCI client can read, so that connection's SQLcl runs thick (`oci=external`, the `client_lib_dir` folder) and keeps `ORACLE_HOME`, decided per connection rather than for the run. It also gets `-Doracle.sqlcl.skipOracleHome=true` in `JAVA_TOOL_OPTIONS`, added to whatever you set there, because on Windows SQLcl finds an installed Oracle client through the registry too, and a client older than 23 then fails with `no ocijdbc23 in java.library.path`. Nothing else changes: `PATH` still finds the launcher, `TNS_ADMIN` still resolves aliases, wallet connects are unaffected, and ADT's own Python connection keeps thick mode, since only the SQLcl child is started without the variable.

<br>

## Arguments

Exactly one action flag is required, and each names the further arguments it needs.

| Argument | Repeatable | Default | Description |
| -------- | ---------- | ------- | ----------- |
| `-create` | No | off | Action. Create or update a connection entry. Requires `-env` and `-schema`, and can create the resolved file when it is missing. |
| `-add-env` | No | off | Action. Add a new environment. Requires `-env`; use `-like` to clone another. |
| `-add-schema` | No | off | Action. Add a new schema to an environment. Requires `-env` and `-schema`. |
| `-set-pwd` | No | off | Action. Set a schema password. Requires `-env` and `-schema`, and prompts interactively with `-go`. |
| `-set-wallet-pwd` | No | off | Action. Set an environment's wallet password. Requires `-env`, and prompts interactively with `-go`. |
| `-rekey` | No | off | Action. Re-encrypt every encrypted secret in the file under a new key. Requires `-old-key` and `-new-key`, takes no `-env` or `-schema`, and rejects `-encrypt`. |
| `-test` | No | off | Action. Try every schema of `-env` and print `OK` or `ERROR` for each; with `-schema`, test that one and print its versions and object counts. Writes nothing of its own; loading an older file tidies it once, as every command does. |
| `-old-key`, `--old-key` | No | none | With `-rekey`, the key the file's secrets are encrypted with today. A value or a path to a key file. |
| `-new-key`, `--new-key` | No | none | With `-rekey`, the key to re-encrypt them with. A value or a path to a key file. |
| `-user`, `--user` | No | schema name | Database user for `-create` and `-add-schema`. |
| `-like`, `--like` | No | none | With `-add-env`, clone this environment's `db` and `wallet` blocks, secrets stripped; with `-host`, `-port` or `-service`, its `ords`, `tns` and `sid` are dropped. |
| `-host`, `--host` | No | none | With `-create` or `-add-env`, set the hostname. |
| `-port`, `--port` | No | `1521` | With `-create` or `-add-env`, set the port. |
| `-service`, `--service` | No | none | With `-create` or `-add-env`, set the service. |
| `-sid`, `--sid` | No | none | With `-create`, set the SID when no service is used. |
| `-wallet`, `--wallet` | No | none | With `-create`, set the environment's wallet name or path. |
| `-thick`, `--thick` | No | off | With `-create` or `-add-env`, use thick mode. Bare or `Y` writes `thick: Y` and finds the client through `ORACLE_HOME`; a folder also writes `client_lib_dir`. Fills missing keys and never overwrites one. |
| `-workspace`, `--workspace` | No | none | With `-create`, set the schema's APEX workspace. |
| `-app`, `--app` | No | none | With `-create`, set the schema's APEX application scope. |
| `-prefix`, `--prefix` | No | none | With `-create`, set the export prefix filter, which exports only matching names. |
| `-ignore`, `--ignore` | No | none | With `-create`, set the export ignore filter, the SQL LIKE patterns `export_db` and `export_data` skip. Fills a blank or missing entry and never overwrites one already holding a value. |
| `-default`, `--default` | No | off | With `-create`, mark the schema as the default database schema, and as the APEX one too when it has an APEX workspace. |
| `-encrypt`, `--encrypt` | No | off | With a password-writing action, encrypt the stored value using `-key` or `ADT_KEY`. |
| `-go`, `--go` | No | off | Apply the change. Without it the command previews and writes nothing. |

Shared options (-root, -env, -schema, -config-dir, -key, -debug, -beep, -nobeep, -json) are on [console.md](console.md#shared-arguments).
