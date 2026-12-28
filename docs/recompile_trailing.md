# Stripping Trailing Whitespace (adtai recompile -trailing)

What `-trailing` rewrites and why, which object types it covers, the separate path a view takes, and what the sweep guarantees while it runs. The command and its flags are on [recompile.md](recompile.md).

<br>

## What it fixes

`-trailing` fixes the diff noise the export creates. `export_db` strips trailing whitespace from every line it writes, so an untouched 10k-line package still differs from the database's stored source on every export. `-trailing` repairs the *source* side once per schema.

There is no preview mode and no second flag to confirm with: asking for `-trailing` is asking for the fix. It prints `UPDATED OBJECTS:` before it reads the source, then lists each rewritten object as it goes, in the shared object listing ([console](console.md)). A clean schema prints the bare header, the proof the pass ran.

```text
UPDATED OBJECTS:
----------------

           PROCEDURE | APP_UTIL
                     | APP_NOTIFY
                     |
```

The safety is structural rather than a prompt: an object with nothing to strip is never touched, and a line that ends inside a string literal is never stripped, so the values the code returns stay as they were.

<br>

## Which objects, and the view exception

Scope is `PACKAGE`, `PACKAGE BODY`, `PROCEDURE`, `FUNCTION`, `TRIGGER` and `VIEW`. Types and type bodies are deliberately out.

The first five come from `user_source`, which round-trips faithfully. **Views take a separate path**, having no `user_source` rows: their only faithful source is `user_views.text`, a LONG holding the `SELECT` alone.

So a view is rebuilt as `CREATE OR REPLACE FORCE VIEW <name> (<columns>) AS <text>`, with the column list re-read in `column_id` order. That list is not optional: a view whose select list has no aliases would otherwise fail or silently rename its columns.

Two classes of view are skipped rather than rebuilt, since neither property survives a rebuild:

- **Views carrying a constraint.** `WITH READ ONLY` and `WITH CHECK OPTION` each record one, and a rebuild would silently drop the clause.
- **Editioning views**, which are not maintained through a plain `CREATE OR REPLACE VIEW`.

A view whose name or a column's is not a plain unquoted identifier, `"App_V"` or `"Id"` included, is reported as a failed object rather than guessed at.

**A view keeps its INSTEAD OF triggers.** Replacing a view drops every INSTEAD OF trigger on it, so the sweep reads each trigger's stored source and state first, replaces the view, and re-creates the triggers straight after, byte for byte, a disabled one disabled again. For the moment between those statements the view has no trigger.

A view the sweep could not put back together is left as it is and reported as a failed object: one carrying a trigger another schema owns, one with no stored source, or a disabled one whose name holds a space or other punctuation.

A trigger Oracle refuses to re-create fails the view by name, as `INSTEAD OF trigger <NAME> was not restored: <error>`, after every other trigger on the view has had its attempt.

<br>

## What the sweep guarantees

- **Nothing else changes.** Each line is stripped exactly the way the export strips it; blank lines stay blank and indentation is untouched.
- **A string literal keeps every byte.** A line that ends inside a multi-line literal, `'...'` or `q'[...]'`, or inside a quoted identifier keeps its trailing blanks, because they are part of the value. The line that closes the literal is stripped after the closing quote as usual.
- **An object with nothing to strip is never touched**, so no `LAST_DDL_TIME` churn and no needless dependent invalidation. That includes an object whose only trailing blanks sit inside a literal.
- **One object at a time**, fetched, rewritten and finished before the next is read, so a colleague's change made in that window is not clobbered.
- **Disabled triggers stay disabled.** `CREATE OR REPLACE TRIGGER` re-enables one, so the status is captured first and restored after. One whose name holds a space or other punctuation is left as it is and reported as a failed object.
- **Wrapped objects are skipped**, since their stored source is an obfuscated blob.
- **APEX scan helpers are removed, never rewritten.** Stray `DEPSCAN$<n>#<n>` procedures are dropped before the sweep reads anything.
- **A view's grants survive**, which is why the view is replaced rather than dropped and recreated.
- **A view's INSTEAD OF triggers survive**, re-created from their stored source after the replace, each enabled or disabled as it was.

`CREATE OR REPLACE` invalidates dependents, so follow a sweep with a plain recompile pass. Any failed rewrite is listed below the table as `  <NAME>) <error>` and makes the run exit non-zero.
