# Compare REST Services (adtai diff -rest)

`diff -rest` compares the REST modules, privileges and roles the two schemas publish instead of their objects, and skips the object export entirely. Each side runs the `rest export` that `export_apex -rest` runs, so a module compares equal exactly when that command would commit the same file for it.

How the two sides connect and the shared flags are on [diff.md](diff.md).

<br>

## Examples

Compare what the two schemas publish, then list what differs:

```bash
adtai diff -source DEV -target UAT -rest
adtai diff -source DEV -target UAT -rest -verbose
```

Only the modules, privileges and roles whose name starts with `adt_demo`:

```bash
adtai diff -source DEV -target UAT -rest -name adt_demo% -verbose
```

<br>

## Output

The connection blocks and the `COMPARING SCHEMAS:` row are the ones [diff.md](diff.md#output) prints. The listing has the shape the [object comparison](diff_db.md#output) prints, with three object types: `REST MODULE`, `REST PRIVILEGE` and `REST ROLE`.

```text
  OBJECT TYPE      OBJECT NAME          STATUS
  --------------   ------------------   -------
  REST MODULE      adt_demo_handler     CHANGED
  REST MODULE      adt_demo_orders      MISSING
  REST PRIVILEGE   adt_demo.privilege   CHANGED
  REST ROLE        adt_demo_reader      MISSING
```

`MISSING` is one only the source publishes, `EXTRA` one only the target publishes, and `CHANGED` one both publish with different content.

| Object type | `CHANGED` when |
| --- | --- |
| `REST MODULE` | its base path, templates, handlers or parameters differ |
| `REST PRIVILEGE` | its label, description, roles, modules or patterns differ |
| `REST ROLE` | never: a role is only its name, so it is `MISSING` or `EXTRA` |

- Matching modules print `NO DIFFERENCES:`. The countdown keeps a history apart from the object comparison of the same pair.

<br>

## What is compared

- `ORDS.ENABLE_SCHEMA` is not compared: it names the schema, and the two sides are usually one schema under two names. The built-in and AutoREST privileges ORDS keeps per schema are not exported, so they are not compared either.
- A privilege's roles, modules and patterns are compared as sets, so a different listing order is not a change.
- `apex_rest_prefixes` in `config.yaml` narrows the modules on both sides, as it narrows the export. It does not narrow privileges or roles.

<br>

## Scope

- `-name` narrows the listing by name, whatever the type.
- `-limit N` lists at most `N` rows and says how many it left off. The counts stay whole.
- `-type` and `-out` are refused, because they belong to the object comparison and there is no artifact.
- [`-restore`](diff.md#restoring-the-targets-versions) writes what the target's export already answered, so it costs no second export: a differing module's file, and the schema's REST definition when a privilege or role differs. A module the target lacks loses its file.
