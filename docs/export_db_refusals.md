# What export_db Refuses (adtai export_db)

What `export_db` does when the database will not describe an object, and what it does when `-type` names something it does not export. The command and its flags are on [export_db.md](export_db.md); the folder tree is on [export_db_layout.md](export_db_layout.md).

<br>

## When the database refuses an object

One object Oracle will not describe does not end the export. It is recorded, every other object is still written, the bar keeps its countdown, and the refused objects are listed under a warning straight after the export:

```text
WARNING - OBJECT EXPORT FAILED:
-------------------------------

                 JOB | ADT917_LIGHT_JOB                                      
                     |


UPDATING DEPENDENCIES:
----------------------
```

`ADT917_LIGHT_JOB` is a lightweight scheduler job: `USER_SCHEDULER_JOBS` lists it, and `DBMS_METADATA` has no DDL for it.

- **The rows are the exported listing's rows**, grouped and sorted by type, so a run that loses a view and a job names both.
- `-debug` adds each object's error under its row, indented past the `|`. Without it the warning names the objects and nothing else.
- A failure after the DDL came back, such as a normalizer tripping, is listed the same way, and that object is still the only one lost.
- **An object dropped while the export runs is listed the same way**, since there is no DDL left to read between the listing and its turn. Nothing is written for it.
- The run exits `1`, and a multi-schema run still exports the schemas after it.
- **A lost connection still stops the run where it stands**, since every remaining object would fail the same way.
- **A refused object does not cost you the run.** The `-recent` watermark and a `-baseline` still record everything that was written, so the next `-recent` run starts from here. Only a schema where every object was refused is left unstamped.
- **A refused job is offered again.** Its stored signature stays at what the last export that wrote it recorded, so every `-recent` run retries it until its file matches the job.
- **So is every other refused object.** Its `LAST_DDL_TIME` sits behind the watermark the run still moved, so the window alone would never list it again. It is remembered per schema in `config/internal/refused_objects.yaml`, and each `-recent` run looks it up by name and exports it with the rest, however narrow the window, until one run writes it. An object dropped since is forgotten, and a run narrowed by `-type` or `-name` to something else leaves it waiting.

<br>

## Asking for a type ADT.ai does not export

`object_types` in `config.yaml` is the list of types `export_db` writes files for, and `-type` selects from it. A pattern that names something outside that list is refused rather than exported, exit `2`:

```text
ERROR - ARGUMENT INVALID:
-------------------------
  -type SELECTS TYPES export_db DOES NOT EXPORT

  NOPE: its exported types are the 'object_types' keys in config.yaml.
```

The screen goes to stderr and names every type it found no home for, comma-separated. The refusal comes before the connection when the config alone settles it, so a type outside the map costs no round trip.

A wildcard is different. `-type %` covers every configured type, so it is a request `export_db` can only judge once the schema has answered, and there the same refusal lands under the overview table, naming every type it found no home for.

A typo takes the same path, on purpose. `-type NOSUCHTYPE` used to export nothing and exit `0`, which reads as *this schema has none of those* rather than *that is not a type I export*.
