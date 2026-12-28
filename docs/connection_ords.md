# Reaching the database over ORDS

Some sites block the listener port and publish only ORDS. An `ords:` key in a connection's `db:` block points it at a REST-enabled schema instead. From then on ADT.ai talks to that URL over HTTPS and never opens a listener connection.

```yaml
PROD:
  db:
    ords: https://apex.example.com/ords/app
  schemas:
    APP:
      db:
        user: APP
        pwd: ...
```

<br>

## The key

The value is the REST-enabled schema's own URL, the one SQLcl connects to in `connect user/pw@<url>`. It can sit on the environment's `db:` block or on one schema's.

`user` and `pwd` still apply, and so do `pwd_cmd` and an encrypted `pwd`. `hostname`, `port`, `service` and wallets are ignored.

Four values are refused as the file is read, because every request carries the password:

- a value with no host, or a scheme other than `http` or `https`,
- a user name or password written into the URL, a query, or a fragment, none of which belongs to a schema URL,
- plain `http://` anywhere but `localhost`, `127.0.0.1` or `::1`,
- `ords:` beside `auth: external`, which has no password to send.

No redirect is ever followed: an answer that points elsewhere reads `ORDS ANSWERED HTTP 301` (or whichever 3xx it was), since following it would carry the credential to the other host.

<br>

## What the database needs

Queries go to the schema's REST-enabled SQL endpoint, `<url>/_/sql`. So the schema has to be REST-enabled, and the ORDS pool needs `restEnabledSql.active` set to `true`.

A wrong password reads `ORDS REFUSED THE CREDENTIAL (HTTP 401)`. An endpoint that is not there reads `ORDS HAS NO REST-ENABLED SQL HERE (HTTP 404)`, and a URL nothing answers on reads `ORDS DID NOT ANSWER`.

<br>

## What runs over it

Every REST request is a database session of its own. So a flow that needs one session sends it as one request:

- `export_apex` sends the statements that build its export collection with the read of it. `-rest` connects SQLcl over the same URL.
- The component scan after a deploy sends its context, the scan and the cleanup together.
- the automatic revert after a failed scan (`deploy_revert_on_scan_failure`) posts its backup export whole.

`patch -deploy -app` cannot use SQLcl's `apex import` here, which fails over the REST connector with `ORA-17004`. So ADT.ai compiles the tree on your machine with SQLcl's own transpiler and sends the PL/SQL to ORDS as one request, alias included.

That compile starts a small Java source file, so the machine needs a JDK; a JRE alone cannot run it. The whole tree is imported every time, since the changed-files import of APEX 26.2 is not available over ORDS.

<br>

## Credentials and SQLcl

SQLcl cannot save a REST connection in its connection store, so no named connection is registered. The script that connects carries the password, so it is written owner-only outside the project and removed after the run, like every script that holds one.

`sqlcl_only` changes nothing for such a connection, since there is no driver session to avoid. [connection_security.md](connection_security.md) has the rest of the trust model.

<br>

## The other environment a deploy reads

`patch -deploy` also reads its source environment (`patch_source_env` in `config.yaml`, `DEV` as shipped) for the diff-table sweep and the view check. It does that over the source environment's own connection, so an ORDS target does not change how DEV is reached. When the source is the target, the view check is skipped and the sweep runs on the target itself.

Related: [config.md](config.md) for where connection files are found, and [connection_passwords.md](connection_passwords.md) for the password formats.
