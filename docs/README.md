# ADT.ai Documentation

This is the public documentation index for ADT.ai `1.6.5`.

<br>

## Commands

| Command | Purpose |
| ------- | ------- |
| [export_db](export_db.md) | Export database objects to files. |
| [export_db / where files land](export_db_layout.md) | The path template, object groups, duplicate files, and measuring what an environment holds. |
| [export_db / the 26ai object types](export_db_26ai.md) | What a domain, a property graph, an MLE module, an MLE environment and a Data Grant or Data Role export as, and what stops dangling once they do. |
| [export_db / what it refuses](export_db_refusals.md) | The warning for an object the database will not describe, and the refusal for a `-type` export_db does not carry. |
| [export_db / VPD policies and contexts](export_db_security.md) | What a row-level security policy and an application context export as, and how the files replay. |
| [doctor](doctor.md) | Check local setup and bootstrap project config. |
| [calendar](calendar.md) | Show Git activity across all branches as a calendar. |
| [connection](connection.md) | Create or edit a project's connection YAML file. |
| [connection / where the password lives](connection_passwords.md) | The stored format, the vault and no-password modes, masking, and changing the key. |
| [connection / security](connection_security.md) | How a stored password is protected, written to hand to a security reviewer. |
| [connection / over ORDS](connection_ords.md) | Reach a database whose listener is blocked through a REST-enabled schema over HTTPS. |
| [diff](diff.md) | Compare two Oracle environments or schemas. |
| [diff / schema objects](diff_db.md) | Compare database objects between two environments or schemas. |
| [diff / APEX applications](diff_apex.md) | Compare APEX applications and their files between two environments. |
| [diff / table data](diff_data.md) | Compare the rows two schemas hold, matched on their keys, with audit and identity columns left out. |
| [diff / REST services](diff_rest.md) | Compare the REST modules, privileges and roles two schemas publish. |
| [discovery](discovery.md) | Run read-only SELECT discovery queries. |
| [export_apex](export_apex.md) | Reveal and export APEX workspaces and applications. |
| [export_apex / the formats](export_apex_formats.md) | What each format flag writes, the APEX version gates, and the schema-level shapes. |
| [export_data](export_data.md) | Export table data as CSV plus generated MERGE SQL. |
| [patch](patch.md) | Build and deploy release patches from committed repo changes, or upload static files as you save them. |
| [patch / what goes in](patch_install.md) | Which files a patch picks up, their order, the two gates, and the project SQL around them. |
| [patch / which version ships](patch_content.md) | Committed, newest, local and live source choices for the selected files. |
| [patch / templates and scripts](patch_templates.md) | The session defaults, the template slots, the per-patch scripts, and the generated helpers. |
| [patch / deploying](patch_deploy.md) | The build and deploy reports, the grant and view checks, and where the logs land. |
| [patch / verification](patch_verify.md) | Checking the deployed application's SQL and reading the verification result. |
| [patch / application targets](patch_app.md) | Selecting applications and resolving their sandbox targets. |
| [patch / application imports](patch_import.md) | Importing APEXlang applications from their source folders. |
| [patch / drift before an import](patch_drift.md) | The signatures a `-deploy -app` reads, judging a drift per imported file, and the readback. |
| [patch / dropping sandbox applications](patch_drop.md) | Ownership checks, explicit targets and receipts for sandbox removal. |
| [patch / archiving](patch_archive.md) | What `-archive` takes, how a pattern selects folders, and where the zips are filed. |
| [patch / hash mode](patch_hash.md) | Building from what the repository no longer agrees with the target about. |
| [patch / signatures and locks](patch_signatures.md) | What a patch asks the target about before it overwrites anything, and how to turn each half off. |
| [patch / static files as you save them](patch_upload.md) | Uploading static files into the application or the workspace, every save while `-upload` watches. |
| [rebuild](rebuild.md) | Refresh the local stores: the Git commit cache, the object dependencies and, on request, an APEX application's dependencies and page links; inspect and switch branches. |
| [recompile](recompile.md) | Recompile invalid database objects. |
| [recompile / trailing whitespace](recompile_trailing.md) | What `-trailing` rewrites, the separate path a view takes, and what the sweep guarantees. |
| [search](search.md) | Search the rebuild commit cache and restore historical file versions, or ask the object dependency graph and APEX page links. |
| [search / table rows](search_data.md) | Finding a text or a number in the rows of the tables, views, materialized views and synonyms. |
| [ut](ut.md) | Run the schema's utPLSQL test suites; non-zero on failures, and on a zero-test run. |
| [ut / coverage](ut_coverage.md) | The coverage column, the module figure, the gate, and what moved since the last run. |
| [ut / choosing what runs](ut_discovery.md) | The naming convention, the `-name` patterns, and utPLSQL's annotation cache. |
| [validate](validate.md) | Run the APEXlang compiler over exported `apexlang/` folders with no database, or scan a live application for components that no longer compile. |
| [validate / the code scan](validate_codescan.md) | The baseline each tree is held to, what fails, suppressing a finding with a reason, and the one-line CI chain. |

<br>

## Topics

| Topic | What it answers |
| ----- | --------------- |
| [Why ADT.ai](why.md) | What you answer by hand today, what each command group does instead, and a fifteen-minute trial against a development schema. |
| [Project configuration](config.md) | Where config and connection files are looked for, the identity and timeout keys, line endings, `STARTUP.sql`, environment variables. |
| [Local stores](storage.md) | Which SQLite and YAML files ADT.ai keeps under `config/`, who writes and reads each, when deleting one is safe, and the conventions they follow. |
| [JSON output](json.md) | What `-json` prints for an agent or a script: the one object every command shares, its errors, findings and written files, and each command's own result. |
| [Backup mode](backup.md) | `-backup` on the three exports: every row, column, saved report and sequence position a normal export leaves out. |
| [The APEX round trip](apex_round_trip.md) | Export an application to APEXlang, edit it, compile it offline, test-import it on a sandbox id, promote the same tree, and clean up. |
| [Console output](console.md) | How to read `--help`, the banner and section shape, the failure screens, completion beeps, and the flags every command shares. |
| [Install and machine setup](../SETUP.md) | Getting `adtai` onto this machine, Instant Client, SQLcl, and what `doctor` checks. |

<br>

## Help

```bash
adtai --help
adtai <command> --help
```

<br>

## Config, Connections, and Wallets

See [SETUP.md](../SETUP.md) for local setup, and [config.md](config.md#config-connections-and-wallets) for where config, connection files and wallets are looked for. Keep connection YAML files and Oracle wallets outside Git-tracked content.
