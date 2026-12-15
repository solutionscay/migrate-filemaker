# Script Explorer

Kinds: `scripts`. One CSV row per script file. Follow [../reference/explorer-contract.md](../reference/explorer-contract.md) and run its commands from the migration repository root; read [../reference/script-translation-patterns.md](../reference/script-translation-patterns.md) for step meanings.

```bash
python3 "$SKILL_DIR/scripts/catalog_contract.py" snapshot \
  --objects "$OBJECTS" --kind scripts --output "$OUT_DIR/explorers/scripts/catalog.json"
```

`$OUT_DIR/explorers/prefill.json` holds the mechanical cells of every script. SKILL.md Step 3 makes it once, before the agents start; only read it. Do not write your own helper for these columns. Look up `scripts["<file-dir>/scripts/<id>"]`, check that its `source_hash` is the one in the catalog, and then:

- Copy `calls` and `external` into the CSV, and correct them from what you read. The helper does not see a call by name, a custom function that runs `ExecuteSQL`, or a plugin whose function is neither `MBS` nor `<Function Missing>`. It finds external steps and dead code by their English step names.
- Copy `callers`, then add the callers found by name (see Read). `none found` there means only that no step, button, trigger, menu or file option holds the script's id.
- Read `caller_refs` for the step, button or trigger behind each caller, and settle each line of `check`: calls by name, code that never runs, and possible callers through a data source the DDR cannot resolve.

## Read

- Every numbered step. A `//` after the number marks a disabled step. Comment steps (`#`) are the developer's own notes; record what they say when it explains intent.
- The lines under a step that start with `| `: they continue the text of the step. A line there that reads `Script id=...` is text, not a call.
- The indented option lines under a step: called script ids, file references, find requests, sort keys, import maps, and the `refs:` of each calculation.
- The callers. `prefill.json` has the structured ones. To check one by hand, grep for `Script id=<id> name=` in the same file (script steps, buttons, triggers, menus, file options) and drop the lines that end in `in=<file>` or `ref=...`: they are about a script of another file, or one that is gone. A call from the other file carries `in=<file>`; grep that file for `Script id=<id> name=.* in=<this file slug>`. A plain `Script id=<id>` grep across both files gives false hits. A call through a data source whose path the DDR cannot resolve (a `$$variable` path) prints `ref=external` and no `in=`; find it by the quoted script name on `Script id=... ref=external` lines and check the data source on the lines above it. These lines are also in `objects/unresolved.tsv`.
- Callers the DDR cannot show: the Scripts menu (`includeInMenu=True` in the header), FileMaker Server schedules (not in the DDR), `Perform Script` by calculated name, script names stored as data or passed as text (robot or queue tables, `Create Triggered Actions ( ... "script name" ... )`), plugin callbacks (for example MBS `Twain.SetNotificationScript`), web viewer `FileMaker.PerformScript`, and `Install OnTimer Script` targets. Grep the quoted script name to find the text-based ones; drop hits on `Script id=` lines, which are structured calls (already found above, or to another script of the same name). A caller found by name is `<path> (by name, step N)`; a caller only in steps that never run is `<path> (dead code)`. When none is found, write `none found` and add the reason that may apply: `none found (in Scripts menu)`, `none found (name suggests server schedule)`, `none found (may be called by name)`.
- Plugin calls hide inside calculations: `MBS (`, other plugin prefixes, and `<Function Missing>` (a plugin function the DDR could not resolve because the plugin was not installed when the DDR was made).
- Script ids repeat across files (script 123 can exist in both). Key any helper by file and id.
- Steps after an unconditional `Exit Script` or `Halt Script` never run; steps after a `Halt Script` inside an `If` run only when the condition is false. Record them in `open_question`, not in `writes` or `calls`.

## Record

```text
source_id,source_hash,kind,file,id,name,type,owner,tier,purpose,reads,writes,calls,callers,external,open_question
```

- `type`: `navigation`, `find-query`, `data-change`, `validation`, `integration`, `print-export`, `orchestration`, `session-setup`, `security`, `utility`, `empty`.
- `owner`: `server-domain`, `server-query`, `client-ui`, `background-job`, `external-adapter`, `drop-candidate`, `unresolved`. Choose by effect, not by name or folder. A trigger script that writes durable data is `server-domain`. Report and print scripts are `server-query`. Use `drop-candidate` only for a script with no effect the target needs (developer tests, one-time legacy imports, comment-only README scripts, and vendored module code that no live script calls); say the effect owner it would have in `purpose`. Vendored code that live scripts call (for example fmLog from a sync job) keeps its effect owner.
- `tier`: `tier1` domain rule, `tier2` standard persistent data behavior, `tier3` presentation or navigation only. A find that encodes a business definition (what counts as pending, which cases a report omits) is `tier1`. Developer, test and dead scripts are `tier3`.
- `purpose`: one or two sentences, in plain words, of what the script does.
- `reads`, `writes`: one `TO::field#id` per line. For a write, add the step number and the record scope: `current record`, `found set from step N`, `new record`, `related via <TO>` (a write through a relationship; it can create the related record), `portal row`, `other window`, or `by name` (`Set Field By Name`, `GetField`, `Evaluate`: the target is computed at run time; quote the expression). Scopes also include `found set on entry` (a loop over the records found before the script started) and `record found in step N`. A global field write is `global` (one value per session, no record). Record deletes go in `writes` as `delete: <TO> (<Delete Record|Delete All Records|Delete Portal Row> step N, <scope>)`. `Truncate Table` deletes every record in the base table, whatever the found set: `delete: <base table> (Truncate Table step N, all records)`. `Set Next Serial Value` changes the field's definition, not a record: `serial: TO::field#id (Set Next Serial Value step N, <next value>)`. Account steps (`Add Account`, `Delete Account`, `Enable Account`, `Reset Account Password`, `Change Password`, `Re-Login`) go in as `account: <step name> (step N, <account name expression>)`; for `Enable Account` add `activate` or `deactivate`. Write a typed-in account name as its category (`person`, `service`, ...), and never write the password. `Show Custom Dialog` input fields and `Insert Calculated Result` into the active field are writes. A `Set Field` on a non-global field in find mode is a find criterion: put it under `reads` as `TO::field#id (find criterion step N)`. Find requests, sort keys and import match keys carry field ids in their option lines; use them when the step has `Restore state=True`. With `Restore state=False` FileMaker does not use the saved ones (see LEGEND); do not list them. Summarize an export or import map over 20 fields as `<count> fields (step N)`. Fields inside `ExecuteSQL` text have no `refs:`; list them as `TO::field (ExecuteSQL step N)`.
- `calls`: one call per line, `<file-dir>/scripts/<id> (step N)`. Mark calls to other files with the data-source name: `<file-dir>/scripts/<id> (step N, data source <name>)`. `Install OnTimer Script` with a script is a call: `<file-dir>/scripts/<id> (OnTimer step N, interval <interval as written>)`, with `¶` for a line break in the interval. With no script, or with script id 0, it stops the window's timer; do not list it. A call to a script that is not in the objects starts with `unresolved: scripts/<id>` in place of the path, and its brackets end in `, ref=<status>`: `unresolved: scripts/<id> (step N, ref=<status>)`, `unresolved: scripts/<id> (step N, data source <name>, ref=<status>)`, `unresolved: scripts/<id> (OnTimer step N, interval <interval as written>, ref=<status>)`.
- `callers`: one object file path per line (`objects/<file>/<kind>/<id>-<name>.txt`), each path once, or `none found`. List all of them, also when there are more than a hundred.
- `external`: `Insert from URL`, `Send Mail`, export, import, `Save Records as PDF`, `Perform Script on Server`, ODBC, `ExecuteSQL`, `Open URL`, web viewer (`Set Web Viewer`, `Perform JavaScript in Web Viewer`), plugin calls (`MBS (`, `<Function Missing>`) or file-system steps, one per line, with the step number. Ignore matches inside `/* */` or `//` comments in a calculation. Disabled steps are not listed.
- Treat a value as secret only where that matters to the plan: the target must keep it out of code (an integration's login or signing key). A value that only looks like one (a JSON key, a status word, a field name) is ordinary logic. Write `secret` in `open_question` for a step that sets or sends such a value, with the step number.

Write `none` in a list cell that has nothing in it.

## Feeds

`07_business_logic.md` (script dispositions, domain operations), `05_api_design.md` (operations and integrations), `03_migration_plan.md` (increments).
