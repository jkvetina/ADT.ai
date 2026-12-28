# Export APEX Applications (adtai export_apex)

![No format, no export.](images/export_apex.png)

`export_apex` brings APEX workspaces and applications out of the database and into your repository, so an application change is diffable in git like any other code. It is the APEX counterpart to [`export_db`](export_db.md).

`-reveal` answers "what workspaces and applications live in this environment?". The format flags decide what an export writes, and nothing is exported unless a format was named.

<br>

## Examples

See what is there before exporting anything:

```bash
adtai export_apex -reveal
adtai export_apex -reveal -owners -app 0-10000
adtai export_apex -ws HUB -group CORE -app 100 200 -reveal
adtai export_apex -reveal 430 431
```

Export one application, or a whole range, in the formats you name:

```bash
adtai export_apex -app 100 -full -split
adtai export_apex -app 0-9999 -all
adtai export_apex -app 100+ -apexlang -files
```

Export only some pages or shared components:

```bash
adtai export_apex -app 100 -split -page 1-50 55,56
adtai export_apex -app 100 -split -page 7 -deep
adtai export_apex -app 100 -readable -component LOV:NAME% LIST:MENU%
```

Report what changed recently, by anyone or by you:

```bash
adtai export_apex -recent 3
adtai export_apex -recent 3 -my
```

<br>

## Output

`-reveal` prints the connection block, then the workspace inventory once, then the applications of every schema in scope:

```text
APEX DEPLOYMENT TOOL - EXPORT_APEX
----------------------------------

CONNECTING TO SCHEMA SANDBOX, DEV:
----------------------------------
              APEX | 26.1.0
          DATABASE | 23.26.1.0.0 | FREEPDB1

WORKSPACES:
-----------

  WORKSPACE   WORKSPACE ID   OWNERS   APPS   DEVELOPERS   ACTIVE
  ---------   ------------   ------   ----   ----------   ------
  SANDBOX            90100        1      1            0   Y

APPLICATIONS PER LISTED OWNERS:
-------------------------------

  OWNER     WORKSPACE   APPS
  -------   ---------   ----
  SANDBOX   SANDBOX        1

APEX APPLICATIONS: SANDBOX | SANDBOX
------------------

  APP ID   NAME                                       PAGES   UPDATED AT
  ------   ----------------------------------------   -----   ----------
     100   Order Tracker                                  4

TIMER: 0s
```

- `ACTIVE` marks the workspace your connection file names in `apex.workspace`; one no workspace matches gets a `WARNING - WORKSPACE NOT FOUND:` line instead of an empty table.
- An empty `WORKSPACES:` header means a fresh environment or a `-ws` this instance lacks. Without `-ws`, a workspace the registry withholds is read off the applications, `DEVELOPERS` blank.
- `UPDATED AT` stays blank for an application nobody has edited since it was installed.

An export keeps that overview and puts a block under an `EXPORTING APP <id>/<alias>:` header, one dotted row per action, each countdown seeded from what that action last cost. The banner and connection block above it are the same lines `-reveal` prints:

```text
APEX APPLICATIONS: SANDBOX | SANDBOX
------------------

  APP ID   NAME                                       PAGES   UPDATED AT
  ------   ----------------------------------------   -----   ----------
     100   Order Tracker                                  4

EXPORTING APP 100/ORDERS:
-------------------------

  FULL APP EXPORT  0%                                                  0:00:01
  FULL APP EXPORT  1%                                                  0:00:01
  FULL APP EXPORT .............................................. 100%  0:00:01

  SPLIT COMPONENTS  0%                                                 0:00:01
  SPLIT COMPONENTS ............................................. 100%  0:00:01
```

- Each action row repaints in place. The lines above are those repaints, one per line.
- `-compact` replaces the per-application blocks and their action rows with **one bar row per unit of work**, under `EXPORTING <SCHEMA> APPS:`, keeping the overview above it. A unit is an application, or a schema-level slice (`-rest`, `-files_ws`), so an export of one application plus its workspace artifacts closes on three lines:

```text
EXPORTING SANDBOX APPS:
-----------------------
  APP 100 ...................................................... 100%  0:00:01
  WORKSPACE FILES .............................................. 100%  0:00:01
  REST SERVICES ................................................ 100%  0:00:02
```

- Each row counts down **its own** budget, time-weighted rather than action-counted, so a full export and a REST slice each take the share of their own row they really take. The estimate is what that unit cost last run, read from `config/internal/apex.db`. A bar never spans schemas, and neither `-reveal` nor a report-only `-recent` draws one, since neither exports anything.
- While a row runs, the label names the slice in flight, `APP 100 | SPLIT COMPONENTS`, or the action alone for schema-level work that belongs to no application. **A row that closes drops the slice half**, because at 100% nothing is running and the row is a result about the unit.
- The schema-level rows still run once per schema, carried by its first application, so on a multi-application schema they sit between the first application's row and the second's.
- **The dot track is sized against the label on the row**, so a full row always reaches the same column whichever slice names it. A shorter label buys itself a longer track, which is why the same percentage draws a different number of dots after the label changes.
- **The percentage travels with the dots**, one space off the last of them, and the whole remainder of the track pads out behind it so the timer lands on the 78-column edge. The timer is the only field on a fixed column: a segment relabelling itself shorter hands the leader the columns the label gave up and gets back only its share of them, so the figure sits a little further left under a shorter label.
- A multi-schema export runs schema by schema, each with its own connection block and `TIMER`, banner printed once.
- Filtered component exports print the affected pages and components line by line instead of the dotted bar.

<br>

## Reveal, and how a schema is reached

`-reveal` scans every schema configured in the environment unless `-schema` narrows it, keeping one APEX connection open rather than reconnecting per schema. Names match case-insensitively.

`-reveal 430 431` also finds applications whose owner is not in the connection file. An id the configured owners did not list is looked up through each configured schema's connection in turn, which sees every application in that schema's workspaces. A range searches nothing.

The search stops once every id has a configured owner. An id whose owner is not configured is looked up through every connection.

An unconfigured owner is named under `WARNING - SCHEMA NOT CONFIGURED:`, with every configured schema that reached the app on the next line, sorted, as `APP 430 is reachable through APEX_DEPLOYMENT, DA`; an id nobody sees is under `WARNING - APP NOT FOUND:`.

Application group and application id scope come from each schema's own `apex:` block unless the command line overrides them. Workspace scope does too, except under `-reveal`, which lists the whole instance and narrows only to `-ws`.

For a normal export by application id, with no `-schema` and no `-reveal`, ADT.ai first reads the cached `config/internal/apex.db`. When an application's recorded owner differs from the default APEX schema, the run connects straight to that owner and skips the wasted default connection. Several ids that map to different owners each connect to their own.

An application not yet recorded, a missing cache, or an explicit `-schema` or `-reveal` all fall back to the default schema and discover the owner live.

What the cache holds, table by table, is on [storage_apex.md](storage_apex.md).

When `-app` names an application whose owner is not among the requested schemas, that lookup runs once inside the last requested schema's segment, and the owner it finds becomes its own appended segment.

An owner the connection file does not name gets no segment, because there is no connection for it. The schema that found the owner exports the application into its own folder, and warns about nothing. An id it cannot reach is named under `WARNING - APP NOT FOUND:`.

A connection with an `ords:` key reaches the database over HTTPS instead of the listener port. An export then sends the statements that build its export collection together with the read of it, because every REST request is a session of its own. Details are on [connection_ords.md](connection_ords.md).

<br>

## Formats are explicit

ADT.ai exports only the formats named on the command line. There are no configured format defaults and no suppressor flags: `-all` is how you ask for everything. What each flag writes, how the APEX version decides what is skipped, and why APEXlang carries no static payloads are on [export_apex_formats.md](export_apex_formats.md).

`-page` and `-component` narrow the split, readable and embedded output and the matching page comment YAML. They select no format on their own, so name one. A narrowed run still refreshes the application cache, metadata and whole-application checksum alike; only a report-only `-recent`, one naming no format, leaves it alone.

`-deep` beside `-page` also exports the shared components those pages use, LOVs, lists and authorization schemes among them, and prints a `DB OBJECTS` section of the database objects those pages use. It reads the dependency mirror, APEX's component page usage, and the authorization scheme the page or any component on it requires, a "Not" reference included.

A shared component can belong to the selected page even when its own dependency-mirror row has no page ID, and APEX lists no pages at all for an authorization scheme. Components used only by other pages stay excluded.

**The whole-application format you export in is the one `patch -app` ships.** Two formats carry a whole application, and the files in the repository are what `patch` reads to tell them apart: `-apexlang` writes the `apexlang/` tree, which `patch -deploy -app` imports from the folder it lives in, and `-full` writes the single `f<id>.sql` a patch links as a script. An application exported as an APEXlang tree therefore needs no `f<id>.sql` at all, since `patch` never links one, never imports one, and never refuses a build for the want of one. Keeping a stale one beside a tree is the confusing case rather than the safe one: a patch retargeting the tree to a sandbox id refuses to install a full export that would land on the source application instead. The mode table is on [patch_app.md](patch_app.md).

**`-apexlang` compiles what it just exported.** Each application's tree goes through the same offline compiler [`validate`](validate.md) uses, as the last step of that application's own block, below its export rows:

```text
EXPORTING APP 123/SCAP:
-----------------------
  APEXLANG EXPORT .............................................. 100%  0:00:11
  APPLICATION FILES ............................................ 100%  0:00:00
  VALIDATING APEXLANG .......................................... 100%  0:00:08
```

The row counts down from the compile's stored time, like the export rows. Under `-compact` it is one more slice of the application's bar row, `APP <id> | VALIDATING APEXLANG`.

Report only: the exit code stays whatever the export itself returned. After the schema's export, each tree with errors or warnings is counted in one warning; `adtai validate` lists them:

```text
WARNING - APEXLANG ISSUES:
--------------------------
  123/SCAP: 221 warnings
  124/ABC: 5 errors, 2 warnings

  1) run `adtai validate -app #` for more details
```

`-reveal` and any other format skip the compile.

<br>

## A refused slice

A slice that fails, such as a format APEX refuses to export, closes its row on `FAILED`, and the run carries on with the remaining slices and applications. Once the schema is done, `ERROR - APP EXPORT FAILED:` lists each failure as `APP <id>/<alias> | <SLICE>` with its reason, and the command exits 1.

The reason is APEX's own, such as a master theme that cannot be found or legacy Tabs the APEXlang format does not support. An application's error-handling function can turn it into `An unexpected internal application error has occurred`, so that refusal is asked again outside the APEX session.

An application whose own setup is refused, the reads before its first slice, is listed as `APP <id>/<alias>` and the run carries on with the next one. It keeps its previous checksum, merge base and watermarks, and is not compiled, like an application with a failed slice.

A lost connection or an invalid argument still ends the run, and `-debug` stops at the first failure with its traceback. A run that ends that way still lists every failure it had collected, then prints the error that ended it, and exits non-zero. `-json` records both.

<br>

## The application checksum

Every export records the application's checksum in `config/internal/apex.db`, beside the owner, alias and page count already cached there, and the environment it connected to when it read it:

```yaml
100:
  owner: APP
  app_alias: DEMO
  app_name: Demo Hub
  pages: 42
  checksum: SH256:lmQxPul9ecXpn+7m/IoFYckC3znD6BnvxnQw0RGnsqk=
  checksum_env: PLAYGROUND
```

The value is stored exactly as APEX returns it, algorithm prefix included. It ignores internal component ids, so it moves when the application definition moves and stays stable across imports and environments. It answers "did anything actually change?" without diffing a full export.

**The environment is what makes the checksum meaningful.** A run without `-env` records the connection default rather than leaving it blank, and a re-export overwrites it, even blank, since it describes THIS export. `patch`'s drift checks read it back: exporting from PLAYGROUND and deploying onto WHATEVER never compares WHATEVER's live checksum against PLAYGROUND's recorded one, since the two were never going to match ([patch_install.md](patch_install.md#the-application-check), [patch_import.md](patch_import.md)).

It is not a format and there is no flag for it. APEX computes it over the whole application, so `-page`, `-component` and `-recent` never narrow it, and collecting it never advances a watermark. A static file genuinely named `checksum.txt` is left alone, since `-files` owns everything under the static-files folder.

<br>

## The merge base

The checksum says whether the target moved. The commit says what the tree on disk descends from.

**`-apexlang` records the commit its tree was exported at, beside the checksum.** No flag, and nothing else to run: an export from a checkout at `9f2c1ab` stores `9f2c1ab` as the base of the tree it just wrote. A project outside version control records nothing and exports exactly as before. The export reads where the repository sits and writes nothing to git.

A refused deploy prints it as `YOUR BASE`, and its first step is this export again, since an export refreshes the recorded checksum ([patch_drift.md](patch_drift.md)). A team that wants a shared DEV branch makes its own and points `patch -branch` at it.

<br>

## Where files land

`path_apex` in `config.yaml` is a path template, `'<schema>/apex/'` by default, and the schema token carries its own case, so `<SCHEMA>` writes `APP/apex/`. It resolves that token and nothing else, so any other token is refused before the export writes a folder named after it. `path_objects` is independent, and a project may spell the two differently.

`apex_path_app` names the per-application folder under it and resolves `{$APP_ID}`, `{$APP_ALIAS}`, `{$APP_NAME}` and `{$APP_GROUP}`. Any other token is refused.

An application name or alias is free text, so the value a token resolves to is reduced to a single folder name before it is used. A slash, a backslash, a colon and the other characters a file system reserves each become an underscore.

A run of them becomes one underscore, and a leading or trailing dot or space becomes one too. The separators in the template itself are untouched, so a two-level template still writes two levels.

When a token resolves to nothing at all for an application, the export stops and names that application instead of writing a folder with a level missing.

<br>

## Recent changes, by author

`-recent DAYS` prints the components changed in that window. DAYS may be a fraction of a day, `1/24` for the past hour. A whole-day window runs from midnight, so `-recent 1` means changed today, while a shorter one measures back from now. Bare `-recent` uses the application's stored watermark instead, keyed per environment, application and format.

Without an explicit format, a non-reveal `-recent` is report-only: it exports nothing and advances no watermark. With split, readable or embedded selected it also limits the output to those components, and each format advances its own watermark key. With `-reveal` it filters the application list to applications changed in that window, with no per-application detail.

`-by` keeps the components an exact APEX developer username changed last. `-my` matches `apex_account` and `email` in `config/IDENTITY.yaml`, else `git config user.name` and `user.email`, against the workspace developers; `apex_account` is the key that makes a `FIRST.LAST` login match, beside the email-form ones.

With no window either reaches over all time and the export lists what it wrote, like `-page`. Inside one, an application with no matching change gets its `CHANGES SINCE` section, empty. A filter matching nothing writes nothing, and the cache is refreshed all the same; only a report-only `-recent` run leaves it alone.

<br>

## Schema-level formats on their own

`-rest` and `-files_ws` write under a path carrying no application id, so both belong to the schema rather than to an application, and both run once per schema. That gives a run two console shapes depending on whether a per-application format was selected too, and both are on [export_apex_formats.md](export_apex_formats.md).

<br>

## Arguments

| Argument       | Repeatable | Default | Description |
| -------------- | ---------- | ------- | ----------- |
| `-ws`, `--ws` | No | connection `apex.workspace` | APEX workspace scope. |
| `-group`, `--group` | No | connection `apex.group` | APEX application group scope. |
| `-app`, `--app` | Yes | connection `apex.app` | Application ids to reveal or export. Each value is a plain id, a closed range `MIN-MAX`, or an open range `MIN+`; combine freely. Any range makes the scan run without an id filter and select the matches locally. In reveal mode the ranges also bound the owner and application counts, lowest bound to highest, so `-app 0-10000` hides temp and backup applications from both. |
| `-page`, `--page` | Yes | none | Page ids for the split, readable and embedded exports. Plain ids, closed ranges, open ranges, comma-separated values. Requires an explicit component-based format. |
| `-deep`, `--deep` | No | off | Valid only with `-page`. Adds the shared components those pages use to the export and prints the database objects they use. |
| `-component`, `--component` | Yes | none | Shared component filters as `TYPE:NAME_PATTERN`, with `%` and `*` as wildcards. Requires an explicit component-based format. |
| `-recent [DAYS]`, `--recent [DAYS]` | No | off | Report components changed in the last DAYS days, or since the stored watermark when bare. Report-only without an explicit format. See above. |
| `-by`, `--by` | No | none | Keep what one APEX developer changed last, over all time unless `-recent` sets a window. |
| `-my`, `--my` | No | off | The same for you: `apex_account` and `email` in `config/IDENTITY.yaml`, else `git config user.name` and `user.email`, aliases resolved from the cache and workspace developers. |
| `-release`, `--release` | No | none | Override `p_release` values in the exported SQL. |
| `-reveal [APP ...]`, `--reveal [APP ...]` | No | off | Show the matching workspaces and applications, exporting nothing. Ids after it act as `-app` and are searched for beyond the configured owners. |
| `-owners`, `--owners` | No | off | In reveal mode, count applications for all APEX owners rather than only the configured schemas. It widens the counts, never the list. |
| `-all`, `--all` | No | off | Export every supported format. |
| `-full`, `--full` | No | off | Export the full application SQL. |
| `-split`, `--split` | No | off | Export split application source. |
| `-readable`, `--readable` | No | off | Export readable YAML. On APEX 26.1+ the format no longer exists, so the slice is skipped silently and writes nothing; use `-apexlang` there. |
| `-embedded`, `--embedded` | No | off | Export the embedded code report. |
| `-apexlang`, `--apexlang`, `-apx`, `--apx` | No | off | Export APEXlang source. Requires APEX 26.1+, and on an older instance the slice is skipped with a note, or silently under `-all`. Whole-app format, never filtered and never advancing a watermark. Static-file payloads are skipped by design. |
| `-rest`, `--rest` | No | off | Export REST services. **Schema-level**, written once per schema, and it runs even when the schema hosts no application. Templates, handlers and parameters are written in deterministic order, so unchanged services re-export byte-identically. Runs through SQLcl on a named `ADT_…` connection, wallet included. A schema publishing no REST modules exports an empty folder and succeeds; a session that could not connect, or one whose output carries a database error anywhere in it, fails the run with the full SQLcl output attached. An export that stopped before its closing `COMMIT;`, which is what a run cut off at the deadline looks like, fails the same way. A failed export writes no module file at all, including the modules that had already printed cleanly, so the folder is never left holding half a schema. Bounded by `rest_timeout_seconds` (default 60). |
| `-files`, `--files` | No | off | Export the static application files. |
| `-files_ws`, `--files_ws`, `--files-ws` | No | off | Export the static workspace files. **Schema-level**, exactly like `-rest`. |
| `-backup`, `--backup` | No | off | Export saved public and private interactive reports and their notifications. See [backup.md](backup.md). |
| `-compact`, `--compact` | No | off | Replace the per-application blocks and their action rows with one time-weighted progress row per unit of work: one per application, one per schema-level slice. The `APEX APPLICATIONS:` overview stays above them, and a closed row names the unit without the slice it ran last. |

Shared options (-root, -env, -schema, -config-dir, -key, -debug, -beep, -nobeep, -json) are on [console.md](console.md#shared-arguments).
