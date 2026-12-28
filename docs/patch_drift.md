# Drift Before an APEXlang Import (adtai patch -deploy -app)

What a `-deploy -app` run compares before it writes an application: the signatures it reads, the refusal when somebody moved the application since the export, which drifts are judged on the imported files alone, and the readback that records a new base. Where the tree lands and what else is refused is on [patch_import.md](patch_import.md).

<br>

## Three signatures, read before anything is written

`LATEST ON TARGET` is the live checksum of the application about to be written, `CHANGE BASED ON` the one `export_apex` recorded when it wrote the tree, and `DEPLOYING` a content hash of the tree on disk.

The first two are APEX's own `CHECKSUM-SH256`, independent of ids and comparable across instances; the third opens `TREE:` because it answers a different question, what is on disk right now rather than what a live application looks like.

```log
-- APEX APPLICATION 100 IMPORTED AS 100601
--   LATEST ON TARGET | (no application)
--   CHANGE BASED ON  | SH256:795mkyqBRAN1UkZCYSV6l3ntA3JyqzBP8fmKN6LOT7k=
--   MERGE BASE       | 9f2c1ab7d0e34c5f8b6a2d1e7c0f4a93b5d8e621
--   DEPLOYING        | TREE:785c6726ff679a37894c1eb3157b4f9862e797b5
--   DEPLOYED FROM    | sandbox/apex/100_ORDERS/apexlang
```

`DEPLOYED FROM` names the folder the application was read out of. The patch carries no copy of an APEXlang tree ([patch_content.md](patch_content.md)), so the log is the one place a reader finds where the bytes came from.

`MERGE BASE` is the commit `export_apex -apexlang` recorded when it wrote the tree ([export_apex.md](export_apex.md#the-merge-base)). It is not a signature and moves no verdict.

The row is absent for a tree exported without a recorded commit, which is every tree exported before this existed.

**A promotion crossing environments compares the source, not the target.** `export_apex` records the environment it connected to beside `CHANGE BASED ON` ([export_apex.md](export_apex.md#the-application-checksum)). Exporting from PLAYGROUND and deploying onto WHATEVER would compare WHATEVER's live checksum against PLAYGROUND's recorded one, which can never match, so when the recorded environment differs from `-target`, `LATEST ON TARGET` is read and logged as always but the comparison instead reads the SOURCE application's live checksum on the environment it was actually exported from. A same-environment deploy, and an export recorded before this existed, compare `LATEST ON TARGET` exactly as shown above.

**The target moving is a showstopper.** When the first two disagree, somebody changed the application after the tree was exported and an import would overwrite work this patch never saw, so the deploy refuses before its first install script. An application with no recorded signature refuses the same way: the run cannot say what the change was based on. An id nothing is installed on yet, the ordinary first sandbox import, is not drift and passes.

The refusal says who changed it, when, how old your base is, and which of the files this deploy imports changed:

```text
  APP 100 CHANGED SINCE YOUR EXPORT

  Deploying now would overwrite that work.

  CHANGED BY  | DEVELOPER
  CHANGED ON  | 2026-09-23 17:02
  YOUR BASE   | 2026-09-23 16:58 (a5e59eb0)

  pages/p00004-monthly-report.apx

  1) adtai export_apex -app 100 -apexlang -files
  2) reconcile your change with it
  3) deploy again
  4) or -force to overwrite
```

`CHANGED BY` and `CHANGED ON` name whoever changed one of those files last, a colleague before you, since theirs is the work that would be lost. A deploy judged on [the whole application](#judged-per-imported-file-deploy_drift_scope) lists no file and names whoever changed the application last.

They come from what APEX recorded since your export, a save in the App Builder with its page and a deploy with the developer identity it ran under ([`IDENTITY.yaml`](config.md), and [the stamp](patch_import.md#every-import-is-stamped-with-the-developer-who-deployed-it)), and from what this checkout deployed itself.

APEX records who deployed, never which files, so the only colleague who deployed since your export is named for any of them. When two have and neither can be tied to the file, both rows read `(not recorded)` rather than naming one of them.

When `CHANGED BY` is you, on a deploy onto the application the tree came from with the readback off, the screen ends on the setting that keeps your own deploys from counting as a change ([below](#reading-the-import-back-deploy_verify_readback)):

```text
  4) or -force to overwrite

  deploy_verify_readback: True keeps your own deploys from counting as a change
```

The application's own author is read before the deploy locks it, because the lock's build-status write stamps the application with this deploy's own user. An application imported outside ADT and untouched since carries no author, and both rows then read `(not recorded)`.

`YOUR BASE` is when `export_apex` took the checksum the change was made against, so the gap to `CHANGED ON` is how far behind you are, with the commit the tree was exported at. A tree exported before ADT recorded that time reads `(export time not recorded)`.

The checksums stay in the import log, which also records the author as a `LAST CHANGED` row, left out when APEX has none.

**The first step is always the fetch.** The checksum the deploy compares against lives in `config/internal/apex.db`, and an export refreshes it, so step 1 exports the live application and records its new checksum. How your change is then reconciled with it is yours, or your AI's: ADT names the step and no git command, because it cannot rebase or merge somebody's change reliably. The `-create` warning names the same two steps ([patch_install.md](patch_install.md#the-application-check)).

<br>

## Judged per imported file (deploy_drift_scope)

```yaml
deploy_drift_scope      : files
```

On APEX 26.2, an import into the application's own id writes only the `.apx` files the patch lists ([patch_import.md](patch_import.md#into-the-same-application-only-what-the-patch-changed)).

Under `files`, the shipped value, such a deploy is not refused just because the application moved since the export. It exports the application under a row of its own and compares only the files it is about to import with the version the last `export_apex -apexlang` recorded:

```text
CHECKING YOUR FILES ON THE TARGET:
----------------------------------
  115/ORDERS115 ...................................................... 0:00:04
```

**A change in a file the patch carries is refused** with the screen in the section above. **A change anywhere else deploys**, under a warning before the deploy table, and the import log adds `DRIFT JUDGED | per file: the 1 imported file is unchanged on the target` under `DEPLOYING`:

```text
WARNING - APP 115 CHANGED OUTSIDE YOUR FILES:
---------------------------------------------
  none of the files this patch imports changed, so it deploys

  CHANGED BY  | ADT1138B
  CHANGED ON  | 2026-12-10 11:02
  YOUR BASE   | 2026-12-10 10:41 (a5e59eb0)
```

`patch -create` judges the same files, so its early warning names only a change this deploy will refuse ([patch_install.md](patch_install.md#the-application-check)).

A file is unchanged when its live copy matches the version the export recorded, or matches the file being deployed, which an earlier deploy of this patch landed. A page neither the target nor the record holds is new.

Any other file with no recorded version cannot be judged and refuses, so a tree exported before this existed refuses as before until the next export.

**The whole application is judged**, under either value, for a whole-tree import (a deleted page, a payload or deployment file in the patch), a retarget, `-app 0`, a promotion across environments, a target below 26.2, and an export the deploy cannot read. `app` refuses any change to the application, as every release before it did, and `-force` over a refusal imports the whole tree.

SQLcl exports part of an application only by component, never by file, so the check exports the whole application and reads only the imported files out of it. A readback after a drift that passed records those files' versions but not the checksum, which carries the other developer's change your tree does not hold.

<br>

## Reading the import back (deploy_verify_readback)

```yaml
deploy_verify_readback  : False
```

Off, a deploy records no checksum, while its import moves the live one. What the next deploy from the same tree meets depends on [how it is judged](#judged-per-imported-file-deploy_drift_scope):

- **Per file, the same patch deployed again passes**: the target already holds the files it imports. One that APEX rewrote on import no longer matches and is refused.
- **Per file, a second edit of a file you deployed is refused**, with `CHANGED BY` naming you, until `export_apex` runs again.
- **On the whole application, any second deploy is refused** until then, the same patch included. A promotion is not: it compares the source, which a deploy leaves alone.

On, once an import has landed and its lock is released, the deploy exports the application as APEXlang and compares the imported files with the tree. It prints nothing new: it runs inside the application's `VERIFYING APPLICATIONS:` row, opened for it when `deploy_verify_scan` is off.

A match records the checksum, so the next deploy from the same tree passes; after a drift that passed per file it records only those files' versions ([above](#judged-per-imported-file-deploy_drift_scope)).

A difference fails the deploy, exit 1. The application stays as imported, nothing is reverted, and no checksum is recorded:

```text
ERROR - READBACK DIFFERS:
-------------------------
  APP 115 READS BACK DIFFERENT FROM YOUR TREE

  The application stays as imported, its base is not recorded.

  pages/p00004-monthly-report.apx

  1) adtai export_apex -app 115 -apexlang -files
  2) commit what APEX wrote
```

That is APEX rewriting what it was given. Measured on 26.2, a page carrying attributes at their default values reads back without them.

**Only into the application's own id, in the environment the tree was exported from.** A retarget, `-app 0`, a promotion across environments and an export that recorded no environment are not read back: the recorded checksum is the source's, which the cross-environment comparison above reads. Nor is a failed or reverted import. One whose scan failed but which stays, under `-continue` or `deploy_revert_on_scan_failure: False`, is.

**What is compared.** An import of named files is compared on those files, a whole-tree import on every file of the tree and of the export. `deployments/` is never compared, since every import stamps its own time into `default.json`, and nor are the static-file payloads the export leaves out. An export the deploy cannot read records nothing and fails nothing.
