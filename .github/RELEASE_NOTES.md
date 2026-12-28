- **`patch -deploy -app` on APEX 26.2 no longer refuses over a change on another page.** A deploy that imports just the patched files into the application they were exported from is refused only when one of those files changed there. Set `deploy_drift_scope: app` to refuse any change, as before.
- **Export once after upgrading.** `export_apex` with `-apexlang` now records the version of each file, and until the next export of an application a change anywhere in it can still refuse the deploy.
- **A refused deploy lists the changed files and names who changed them last**, a colleague before you, instead of whoever touched the application last.
- **New config key `deploy_verify_readback`, off by default.** With it on, `patch -deploy -app` onto the application the tree came from exports it again and compares it with the tree. A match becomes the base of the next deploy; a difference fails the run and names the files.
- **`patch` in hash mode records which database a baseline describes** and warns when the deploy lands on another one, such as a TEST refreshed from PROD.
- **`validate -codescan` and `patch_codescan` no longer fail on three findings SQLcl 26.3 reports wrongly for APEX 26.2.** `APEX-002`, `APEX-009` and `APEX-031` are marked `KNOWN FALSE POSITIVE` where the settings of the application prove them wrong.
- **`doctor` asks for the SQLcl your APEXlang exports need**: 26.3 once an application was exported on APEX 26.2, else 26.2.2. A failed `sql -V` no longer fails the check as an old version.
- **`doctor -update` keeps staged changes staged** when it puts your local edits back, unless the update changed a line beside them. Edits that conflict with the update stay in the stash the screen names.
- **`recompile`: `-trailing` puts the INSTEAD OF triggers of a view back and leaves blanks inside string literals alone.** Earlier sweeps dropped the triggers and shortened the literals: redeploy the affected views and units from source.
- **`recompile -trailing` respects quoted names**: a disabled mixed-case trigger stays disabled, and a view whose name or column needs quotes is reported as failed instead of rebuilt under another name.
- **`export_data` never writes two rows into one LOB file.** Rows whose keys joined to the same file name overwrote each other; the second now gets a name of its own.
- **`diff`: `-data` reports the extra copy when one side holds a key twice**, as an `EXTRA` or `MISSING` row, instead of calling the tables equal.
- **`export_db` drops a quoted name under its quotes**, so the file of a materialized view such as `"Sales_Mv"` replays, as do those of its log, an assertion, a domain and a type. The next export rewrites the affected files once.
- **A `config.yaml` that holds no mapping, such as `[]` or `false`, is refused by name** instead of running on defaults; `doctor` and `validate` without `-scan` still run without it.

## Verification

| Suite          | Passed | Failed | Unverified | Coverage | Cores |  Time |
| -------------- | -----: | -----: | ---------: | -------: | ----: | ----: |
| Unit tests     |  12298 |        |            |     100% |    14 |  4:00 |
| User stories   |    300 |        |            |          |     3 | 23:53 |
| Security audit |     22 |        |            |          |     1 |  5:27 |

The maintained private test suite is available with the existing [Company Sponsor membership on Buy Me a Coffee](https://buymeacoffee.com/apexdeploymenttool).
