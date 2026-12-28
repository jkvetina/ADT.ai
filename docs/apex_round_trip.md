# The APEX Round Trip (export, edit, validate, import)

![Same tree all the way round.](images/apex_round_trip.png)

An APEX application leaves the database as APEXlang source, is edited and compiled outside the Builder, and goes back in through a patch: first onto a throwaway sandbox id beside the real application, then onto the real id in the next environment, byte for byte the tree the sandbox validated.

This page walks that loop once, one command per step, and links each step to the page that owns its flags. Nothing on the way overwrites what you did not ask for: the export recreates its own folder, the compile never connects, the sandbox lands beside the source application, and the promote refuses when that source changed since the export.

<br>

## The loop at a glance

| Step | Command | Owned by |
| ---- | ------- | -------- |
| 1. Export the application | `export_apex -app 100 -apexlang -files` | [export_apex_formats.md](export_apex_formats.md) |
| 2. Edit the tree | your editor, then a commit | this page |
| 3. Compile it offline | `validate -app 100` | [validate.md](validate.md) |
| 4. Build the patch | `patch -target DEV -name 601 -create` | [patch.md](patch.md) |
| 5. Test-import on a sandbox id | `patch -target DEV -name 601 -deploy -app 100601` | [patch_import.md](patch_import.md) |
| 6. Verify the sandbox | `export_apex -reveal`, then the Builder | [export_apex.md](export_apex.md) |
| 7. Promote the same tree | `patch -target UAT -name 601 -deploy -app 100` | [patch_import.md](patch_import.md) |
| 8. Verify again, clean up | `patch -target DEV -drop 100601`, `-archive 601` | [patch_drop.md](patch_drop.md) |

The examples use application `100`, task `601` and the `DEV` environment. The sandbox id `100601` is the application number carrying the task number, which is what keeps one developer's sandbox from colliding with another's.

<br>

## 1. Export the application

```bash
adtai export_apex -app 100 -apexlang -files
```

`-apexlang` writes the tree under the application's export folder, `application.apx`, `pages/`, `shared-components/` and the deployment metadata, and records the application's checksum in `config/internal/apex.db`. That checksum is what the import is later checked against, so the tree and its signature are taken in one run.

Beside it the export records the commit the tree was taken at, which step 7's refusal prints as `YOUR BASE` ([export_apex.md](export_apex.md#the-merge-base)).

`-files` travels with it. The metadata export carries no static-file payload bytes by design; export, compile and import hardlink the sibling static-files export (`apex_path_files`, `files/` as shipped) into the original tree, so an application with static files needs both formats exported.

The links are excluded through `.git/info/exclude`, outside the compiler tree. Why the payloads are left out, and what each format writes, is on [export_apex_formats.md](export_apex_formats.md).

<br>

## 2. Edit the tree

The `.apx` files are the source. Change a page title, a region or an item, by hand or with an agent, and commit the change like any other file, since the patch in step 4 is built from commits:

```bash
git add sandbox/apex/100_ORDERS/apexlang
git commit -m "@dev #601: retitle the orders page to Open Orders"
```

The example edit is one property on page 1:

```diff
-    title: Orders
+    title: Open Orders
```

<br>

## 3. Compile it offline

```bash
adtai validate -app 100
```

`validate` runs the APEXlang compiler over the exported folder with no database and no credentials, and its exit code is the gate: `0` means the tree compiles, anything else means fix the tree before it goes near an import. A clean run with compiler warnings still passes, and lists them:

```text
VALIDATING APPS:
----------------
  100/ORDERS ................................................ 0:00:05
```

The compile stages the same tree the import will stage, so a tree that validates here is the tree that lands. What the rows mean and how the staging works is on [validate.md](validate.md).

Building the patch and every `-deploy -app` after it run this same compile first and refuse a tree it fails, so skipping this step moves the error rather than letting the tree through.

<br>

## 4. Build the patch

```bash
adtai patch -target DEV -name 601 -create
```

The patch selects the commits whose subject carries the task, and the changed `.apx` file is among the files it carries. It is never copied into the patch folder: an APEXlang file deploys from where it lives, and the install script records that folder in place of a link:

```text
PROMPT -- APEXLANG SOURCE: sandbox/apex/100_ORDERS/apexlang
PROMPT -- imported from that folder by patch -deploy -app, not from this patch
```

A patch that also changed database objects ships them the ordinary way, in the same folder, and they install before the application does. Why the tree is never snapshotted is on [patch_content.md](patch_content.md); the command and its flags are on [patch.md](patch.md).

<br>

## 5. Test-import on a sandbox id

```bash
adtai patch -target DEV -name 601 -deploy -app 100601
```

`-app <id>` lands the tree on that application id instead of the real one. The id is derived, not configured: application `100` under task `601` is `100601`, and the alias travels with it as `ORDERS_601`, so the sandbox sits beside the real application in the same workspace and no two developers collide.

The import is a row in the deploy table, `> BUILDING APP`, between the application's `init` and `end` scripts and after any schema script:

```text
DEPLOYING PATCH: 260902-1-601
----------------

  FILE                   SCHEMA    BLOCKS   TIMER   STATUS
  --------------------   -------   ------   -----   -----------
  SANDBOX.100.init.sql   SANDBOX               2s   SUCCESS
  > BUILDING APP         SANDBOX               5s   SUCCESS
  SANDBOX.100.end.sql    SANDBOX               1s   SUCCESS
```

Its log opens with the signatures the run compared before writing anything, and the folder the tree was read from:

```log
-- APEX APPLICATION 100 IMPORTED AS 100601
--   LATEST ON TARGET | (no application)
--   CHANGE BASED ON  | SH256:795mkyqBRAN1UkZCYSV6l3ntA3JyqzBP8fmKN6LOT7k=
--   DEPLOYING        | TREE:785c6726ff679a37894c1eb3157b4f9862e797b5
--   DEPLOYED FROM    | sandbox/apex/100_ORDERS/apexlang
```

A first sandbox import finds no application on its id, which is not drift. Staging, the three signatures and every refusal are on [patch_import.md](patch_import.md).

<br>

## 6. Verify the sandbox

```bash
adtai export_apex -reveal
```

The sandbox is listed beside its source, same name, same page count, its own id:

```text
APEX APPLICATIONS: SANDBOX | SANDBOX
------------------

  APP ID   NAME                                       PAGES   UPDATED AT
  ------   ----------------------------------------   -----   ----------
     100   Order Tracker                                  4
  100601   Order Tracker                                  4
```

The sandbox carries an `UPDATED AT` its source does not: the import stamps it with your name and the moment, so your own sandbox is recognisable in the Builder's application list. What that stamp is and why it exists is on [patch_import.md](patch_import.md).

Then open `100601` in the Builder or run it, and check the change you made: the edited page carries the new title and the real application still carries the old one. That is what the sandbox id is for, the change is testable before anything real moves.

<br>

## 7. Promote the same tree

```bash
adtai patch -target UAT -name 601 -deploy -app 100
```

`-app 100` lands the tree on application `100` in the target environment and stamps its `LAST_UPDATED_BY` and `LAST_UPDATED_ON` after the import. It is the byte-identical tree the sandbox import validated, because retargeting is a flag on the import and never an edit to the tree.

Bare `-app` remains available when the application should land under its exported id without replacing the Builder audit author.

Before anything is written the run reads the live checksum of the application you exported, in the environment you exported it from, and compares it with the recorded one. When they differ, somebody changed that application after your export, and the deploy refuses before its first install script, naming who changed it, when, your base, and the way out:

```text
  1) adtai export_apex -app 100 -apexlang -files
  2) reconcile your change with it
  3) deploy again
  4) or -force to overwrite
```

Step 1 is step 1 of this page again: an export refreshes the checksum the deploy compares against. Step 2 is yours, or your AI's; ADT names no git command for it ([patch_drift.md](patch_drift.md)).

**A change made directly on UAT does not stop the deploy.** A promotion overwrites the target by design, so a fix applied there has to reach the source application before the next promotion. The import log still records what UAT held, as `LATEST ON TARGET` ([patch_drift.md](patch_drift.md#three-signatures-read-before-anything-is-written)).

Every `-deploy` runs the whole plan, on a target that already holds the patch too ([patch_deploy.md](patch_deploy.md#where-the-logs-go)). The log below is from a deploy with `-force` back onto the environment of the export, whose check passed on its own:

```log
-- APEX APPLICATION 100
--   LATEST ON TARGET | SH256:795mkyqBRAN1UkZCYSV6l3ntA3JyqzBP8fmKN6LOT7k=
--   CHANGE BASED ON  | SH256:795mkyqBRAN1UkZCYSV6l3ntA3JyqzBP8fmKN6LOT7k=
--   DEPLOYING        | TREE:785c6726ff679a37894c1eb3157b4f9862e797b5
--   OVERRIDDEN       | -force was set; the signature check passed on its own
--   DEPLOYED FROM    | sandbox/apex/100_ORDERS/apexlang
```

<br>

## 8. Verify again, then clean up

Verify the promoted application the way you verified the sandbox, then remove the sandbox and file the patch:

```bash
adtai patch -target DEV -drop 100601
adtai patch -target DEV -archive 601
```

`-drop` takes only a derived sandbox id, so the real application cannot be named by mistake. A tree imported from the command line records no creator, and no APEX import writes that column at all.

So the ownership check lets an unrecorded creator through and a sandbox minted this way drops with no flag; one recording somebody else's login still needs `-force`.

The rail, the ownership check and the receipt are on [patch_drop.md](patch_drop.md); archiving is on [patch_archive.md](patch_archive.md).

```text
  APPLICATION   ALIAS        SOURCE   STATUS
  -----------   ----------   ------   -----------
       100601   ORDERS_601      100   DELETED
```
