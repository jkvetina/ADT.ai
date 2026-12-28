# VPD Policies and Application Contexts (adtai export_db)

What a row-level security policy and an application context export as, and how the files replay. The command and its flags are on [export_db.md](export_db.md); the folder tree is on [export_db_layout.md](export_db_layout.md).

<br>

## What is written

A row-level security policy is written to `vpd_policies/<table>.sql`, every policy on that table in one file, and an application context the schema's package owns to `contexts/<context>.sql`. Both are read on every run beside the grants, since neither has a date of its own, and `-type "VPD POLICY"` or `-type CONTEXT` selects one of them.

```text
BEGIN
    BEGIN
        DBMS_RLS.DROP_GROUPED_POLICY(USER, 'ADT_RLS_NOTES', 'SYS_DEFAULT', 'ADT_RLS_CLOSED');
    EXCEPTION
    WHEN OTHERS THEN
        IF SQLCODE != -28102 THEN  -- policy does not exist
            RAISE;
        END IF;
    END;
    DBMS_RLS.ADD_GROUPED_POLICY(USER,'"ADT_RLS_NOTES"','"SYS_DEFAULT"','"ADT_RLS_CLOSED"',USER,...);
END;
/
```

The `ADD_GROUPED_POLICY` call is `DBMS_METADATA`'s own, disabled policies included. The drop ahead of it is what lets the file replay onto a database that already has the policy, and the owner becomes `USER` unless `keep_owner` is on. A context file is one `CREATE OR REPLACE CONTEXT` statement; creating it needs `CREATE ANY CONTEXT`.

<br>

## Reading a policy table's rows

`export_data` reads a table through its policy, so a fail-closed policy writes a CSV with no rows. How the run warns about it, and how a `STARTUP.sql` lets the export past the application's own policy, is on [export_data.md](export_data.md#tables-under-a-vpd-policy).
