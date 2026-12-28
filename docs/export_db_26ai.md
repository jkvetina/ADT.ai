# The 26ai Object Types (adtai export_db)

What a SQL domain, a property graph, an MLE module, an MLE environment and the Deep Data Security grants and roles export as, where each one comes from, and what stops dangling in the repository once they do. The command and its flags are on [export_db.md](export_db.md); the folder tree is on [export_db_layout.md](export_db_layout.md).

<br>

## Where they come from

Oracle 26ai adds four object types that carry their own `user_objects` row: a SQL domain, a property graph, an MLE module and an MLE environment. Each has a folder of its own (`domains/`, `property_graphs/`, `mle_modules/`, `mle_envs/`), and a plain `export_db` sweeps them like any other type.

None of the four comes from `DBMS_METADATA`. All four answer `ORA-31600: invalid input value <TYPE> for parameter OBJECT_TYPE`, and `DBMS_DEVELOPER.GET_METADATA` answers `ORA-03407: Unknown object type` for all four as well, so the dictionary views are the source rather than a fallback. That is the same situation an assertion is in.

<br>

## What each one exports as

A module keeps its program exactly as it was written, and ends on `/` because a JavaScript body is full of the semicolons that would otherwise end the statement early:

```text
CREATE OR REPLACE MLE MODULE f26_js_mod LANGUAGE JAVASCRIPT AS
export function shout(s) {
  return s.toUpperCase();
};
/
```

An environment names its imports, and is the one type whose file does not spell its own type name: the DDL keyword is `MLE ENV` while `user_objects` says `MLE ENVIRONMENT`. `-type` takes either.

```text
CREATE OR REPLACE MLE ENV f26_js_env
    IMPORTS ('helper' MODULE f26_js_mod);
```

A graph lists its vertex tables and then its edge tables, each with the key, endpoints and properties it was created with. A composite key keeps the column order of its own table, since the dictionary carries none:

```text
CREATE OR REPLACE PROPERTY GRAPH f26_social
    VERTEX TABLES (
        f26_pg_person KEY (id)
            LABEL person PROPERTIES (id, name)
    )
    EDGE TABLES (
        f26_pg_knows KEY (src, dst)
            SOURCE KEY (src) REFERENCES f26_pg_person (id)
            DESTINATION KEY (dst) REFERENCES f26_pg_person (id)
            LABEL knows PROPERTIES (src, dst)
    );
```

A domain drops before it creates, because there is no `CREATE OR REPLACE DOMAIN` (that spelling answers `ORA-00922: missing or invalid option`). Its constraint, `DISPLAY` and `ORDER` expressions and annotations come with it:

```text
BEGIN
    DBMS_UTILITY.EXEC_DDL_STATEMENT('DROP DOMAIN F26_EMAIL_DOM');
    ...
END;
/
--
CREATE DOMAIN f26_email_dom AS VARCHAR2(200)
    CONSTRAINT f26_email_ck CHECK (REGEXP_LIKE(f26_email_dom, '^\S+@\S+$'))
    DISPLAY LOWER(f26_email_dom)
    ANNOTATIONS (pii);
```

<br>

## What stops dangling

Two references elsewhere in the repository resolve as a result, which is most of why these four are worth carrying:

- **A function with an MLE call specification names its module**, and now the module is in the repository beside it. The patch installs `mle_modules/` and `mle_envs/` before the objects section, so the function compiles.
- **A table column declared as a domain now reads `DOMAIN f26_email_dom`** rather than `DOMAIN "SANDBOX"."F26_EMAIL_DOM"`. That clause was the one string in an otherwise schema-neutral table file naming the schema it was exported from. A domain that genuinely lives in another schema keeps its qualifier, since dropping it would repoint the column at whatever same-named domain the deploying schema has. `domains/` installs before `tables/` for the same reason.

<br>

## Data Grants and Data Roles

Deep Data Security adds a Data Grant, a named row and column policy on a table, and the Data Role it is usually granted to. A plain `export_db` writes both into folders inside `grants/`, `grants/data_grants/` and `grants/data_roles/`, and `-type "DATA GRANT"` or `-type "DATA ROLE"` selects one of them.

Nothing else writes these statements. `DBMS_METADATA` answers `ORA-31600` for both types and SQLcl 26.3's `ddl` answers `Object not found`, so ADT rebuilds each one from `USER_DATA_GRANTS`:

```text
CREATE OR REPLACE DATA GRANT emp_self
    AS SELECT, UPDATE (phone)
    ON employees
    WHERE email = ORA_END_USER_CONTEXT.username
    TO employee_role;
```

A column list keeps the table's own column order, `ALL COLUMNS EXCEPT` is written back as it was declared, and a grant created without a `WHERE` stays without one. The predicate is the author's SQL and is kept as stored.

A Data Role is written for each role this schema's grants name. Its IAM mapping and its default state live only in `DBA_DATA_ROLES`, so how much of it ADT can write depends on what the exporting schema may read:

- **`DBA_DATA_ROLES` readable** (a catalog role or `SELECT ANY DICTIONARY`): a role with its mapping, `CREATE OR REPLACE DATA ROLE employee_role MAPPED TO 'AZURE_ROLE=employee';`, or a local role with `DISABLED` when it is off by default. A mapped role that is off by default is written without `DISABLED`.
- **Not readable**: a stub that creates the role by name and changes nothing about one that exists, under a comment saying what is missing, `CREATE DATA ROLE IF NOT EXISTS employee_role;`.

Neither type has a `USER_OBJECTS` row or a date, so they travel with the grant files: every run reads them again, rewrites what changed on disk, and counts them in the overview's `GRANT` row. A full run deletes the file of a grant that was dropped. A `-recent` window does not narrow them.

**A cross-table Data Grant is not exported.** One created with `WHEN SELECT GRANTED ON dept` in place of a grantee keeps its join predicate in the dictionary and nothing of that clause, so no tool can rebuild it. The run lists each one under `WARNING - CROSS-TABLE DATA GRANTS NOT EXPORTED:` and carries on.

**A database before 23ai has no Data Grants.** `export_db` asks the dictionary whether `USER_DATA_GRANTS` exists before it reads it, and on Oracle 19c, which does not have it, skips both types without a line on the screen and carries on.
