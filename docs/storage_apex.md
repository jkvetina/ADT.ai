# APEX Cache (adtai export_apex)

`export_apex` remembers what it learns about a project's applications in `config/internal/apex.db`: which schema owns each application, its alias and page count, its checksum, the commit and file versions of its exported APEXlang tree, the workspace developers, how long each export action took, and the watermark bare `-recent` measures from. The owner spares a wasted connection on the next run.

<br>

## Diagram

```mermaid
erDiagram
    applications {
        app_id INTEGER PK
        owner TEXT
        workspace TEXT
        app_group TEXT
        app_alias TEXT
        app_name TEXT
        pages INTEGER
        updated_at TEXT
        checksum TEXT
        checksum_at TEXT
        base_commit TEXT
        checksum_env TEXT
    }
    developers {
        workspace TEXT PK
        user_name TEXT PK
        user_mail TEXT
    }
    timers {
        app_id INTEGER PK
        action TEXT PK
        seconds REAL
    }
    watermarks {
        environment TEXT PK
        app_id INTEGER PK
        format TEXT PK
        exported_at TEXT
    }
    tree_files {
        app_id INTEGER PK
        path TEXT PK
        hash TEXT
    }
    deployed_files {
        app_id INTEGER PK
        path TEXT PK
        deployed_at TEXT PK
        deployed_by TEXT
        hash TEXT
    }
    applications ||--o{ timers : times
    applications ||--o{ watermarks : stamps
    applications ||--o{ tree_files : records
    applications ||--o{ deployed_files : received
```

Nothing is declared: the lines say which rows describe the same application, and the store keeps them consistent by writing every table from the same run. A timer or a watermark can outlive its listing row, so a link would refuse rows the export means to keep.

<br>

## Tables

Nullable is No where the column is declared NOT NULL or belongs to the primary key.

<br>

### applications

| Column       | Type    | Nullable | Key | Meaning                                                                                                                                   |
| ------------ | ------- | -------- | --- | ----------------------------------------------------------------------------------------------------------------------------------------- |
| app_id       | INTEGER | No       | PK  | The application id.                                                                                                                       |
| owner        | TEXT    | Yes      |     | The parsing schema that owns the application.                                                                                             |
| workspace    | TEXT    | Yes      |     | The workspace name.                                                                                                                       |
| app_group    | TEXT    | Yes      |     | The application group.                                                                                                                    |
| app_alias    | TEXT    | Yes      |     | The alias.                                                                                                                                |
| app_name     | TEXT    | Yes      |     | The name.                                                                                                                                 |
| pages        | INTEGER | Yes      |     | The page count at the last listing.                                                                                                       |
| updated_at   | TEXT    | Yes      |     | When APEX last changed the application: `YYYY-MM-DD HH:MM`, APEX's own stamp at the precision the export writes into every metadata file. |
| checksum     | TEXT    | Yes      |     | The id-independent SHA-256 APEX computes over the whole application; NULL until an export has run.                                        |
| checksum_at  | TEXT    | Yes      |     | When that checksum was taken, local time to the minute; what a drift refusal prints as YOUR BASE. NULL on a file older than version 5.    |
| base_commit  | TEXT    | Yes      |     | The commit the last `-apexlang` export was taken at, which a refused deploy prints in YOUR BASE. Empty when that export could name none.  |
| checksum_env | TEXT    | Yes      |     | The environment that checksum was read on, where `patch`'s drift check reads the live one. NULL on a file older than version 6.           |

<br>

### developers

| Column    | Type | Nullable | Key | Meaning                                                    |
| --------- | ---- | -------- | --- | ---------------------------------------------------------- |
| workspace | TEXT | No       | PK  | The workspace name.                                        |
| user_name | TEXT | No       | PK  | The developer's login.                                     |
| user_mail | TEXT | Yes      |     | The e-mail address, empty when the workspace records none. |

<br>

### timers

| Column  | Type    | Nullable | Key | Meaning                                                                                                  |
| ------- | ------- | -------- | --- | -------------------------------------------------------------------------------------------------------- |
| app_id  | INTEGER | No       | PK  | The application id.                                                                                      |
| action  | TEXT    | No       | PK  | The export action: `full`, `split`, `readable`, `embedded`, `apexlang`, `rest`, `files` or `files_ws`.   |
| seconds | REAL    | Yes      |     | A rolling average: the last elapsed time averaged with the figure before it, for the progress countdown. |

<br>

### watermarks

| Column      | Type    | Nullable | Key | Meaning                                                                             |
| ----------- | ------- | -------- | --- | ----------------------------------------------------------------------------------- |
| environment | TEXT    | No       | PK  | The `-env` name.                                                                    |
| app_id      | INTEGER | No       | PK  | The application id.                                                                 |
| format      | TEXT    | No       | PK  | The covering format: `full`, `split`, `readable` or `embedded`.                     |
| exported_at | TEXT    | No       |     | The database clock at the start of the last covering export, `YYYY-MM-DD HH:MM:SS`. |

<br>

### tree_files

| Column | Type    | Nullable | Key | Meaning                                                                                                                        |
| ------ | ------- | -------- | --- | ------------------------------------------------------------------------------------------------------------------------------ |
| app_id | INTEGER | No       | PK  | The application id.                                                                                                            |
| path   | TEXT    | No       | PK  | The file's path under the APEXlang tree, `pages/p00004-monthly-report.apx`; `deployments/` and the static payloads are absent. |
| hash   | TEXT    | No       |     | The file's payload hash when the last `-apexlang` export wrote it, or a deploy's readback confirmed it.                        |

An `-apexlang` export replaces an application's rows; a readback that matched updates the rows of the files it imported. `patch -deploy -app` reads them when `deploy_drift_scope` is `files` and the application moved since the export: a file it imports counts as changed only when its live copy matches neither this version nor the file being deployed.

<br>

### deployed_files

| Column      | Type    | Nullable | Key | Meaning                                                 |
| ----------- | ------- | -------- | --- | ------------------------------------------------------- |
| app_id      | INTEGER | No       | PK  | The application id.                                     |
| path        | TEXT    | No       | PK  | The imported file's path under the APEXlang tree.       |
| deployed_at | TEXT    | No       | PK  | When APEX stamped the import, local time to the minute. |
| deployed_by | TEXT    | No       |     | The developer identity the deploy ran under.            |
| hash        | TEXT    | No       |     | The payload hash of the file as it was deployed.        |

What this checkout deployed onto an application's own id. A drift refusal reads it to tell your own earlier deploy from a colleague's change, because APEX records who deployed and never which files. A deploy drops the rows older than the last export.

<br>

## Indexes

None. Every read is by primary key, and the tables are small: one row per application, developer, action, watermark, tree file or deployed file.

<br>

## Version and lifetime

The file is at version 9. A version 1 file, which keyed its watermarks by a TEXT application id and allowed an empty version value, is lifted in place on open with every watermark kept; a watermark row that never named an application is dropped.

A version 2 file gains `base_commit` as an added column, so every checksum it already recorded is left exactly where it was. A version 3 file loses `workspace_id`, which every export stored and nothing read, and keeps every other value.

A version 4 file gains `checksum_at` as an added column, empty until the next export stamps it. A version 5 file gains `checksum_env` the same way. A file several versions behind takes each step in one open.

A version 6 file loses every `applications` column the table above does not list, which is the ref a since-removed export flag recorded, and keeps every other value.

Both stamps are the database's. `updated_at` is APEX's own last-updated time at minute precision, read off the application listing. `exported_at` is read from the database clock before the export lists anything, so an object changed during the run is still selected next time, and it advances only for a run that covered the whole application.

Every write is an upsert, so a half-finished run can be repeated and the checksum can land on a later pass without erasing the listing row. Delete the file to start over: the next run refills applications and developers, the timers restart from nothing, and bare `-recent` exports everything once.

A version 7 file gains `tree_files` as a new table, empty until the next `-apexlang` export fills it, and a version 8 file gains `deployed_files`, empty until the next deploy.
