---
name: migrate-filemaker
description: Turn a FileMaker Database Design Report (DDR XML) into a complete migration plan - schema, business logic, authorization, API, UI, data migration and cutover. Use when given FileMaker DDR XML, or asked to analyze, document, or plan the rebuild of a FileMaker solution.
---

# FileMaker Migration Planner

Take the DDR apart into every object, read every object, and write the migration plan from what the objects say.

## Rules

1. Record what the FileMaker solution does, as written, with the object file as evidence. Do not judge whether its logic is correct. That is not the job.
2. Label each statement in an artifact as fact (from an object file), inference, product decision, or unavailable. Never invent behavior the DDR does not show.
3. The raw DDR stays out of git; the parsed objects (`migration/objects/`) are committed.
4. Write the artifacts in the user's language. Keep these in English: template headings, CSV column names, and enum and code values (`fact`, `inference`, `drop-candidate`, `unused`, `none found`, `unresolved`, `none` and the like). Scripts and later steps match these strings exactly. Copy FileMaker names and ids as the object file has them. When an artifact names another FileMaker file, write its file name (`Data.fmp12`), not the folder, volume or host path it was opened from.

## Paths

Run every command from the root of the migration repository, with these settings:

```bash
SKILL_DIR="<the folder the skill is installed in>"   # a setting of this machine
RAW_DIR="filemaker-source/ddr"       # the DDR XML files, plus Summary.xml when present; git-ignored
OUT_DIR="migration"                  # everything this skill writes; committed
```

Before Step 1, copy [templates/migration.gitignore](templates/migration.gitignore) to the repository root as `.gitignore`, or add its lines to the one there. It ignores the raw DDR folder and machine files (`.DS_Store`, `Thumbs.db`).

`SKILL_DIR` belongs to the machine that runs the skill. Never write its expanded value, a home folder or any other absolute path into a file: not into an artifact, a CSV, a `--catalog` argument that `assign` stores, or a hand-off note for other agents. In a hand-off, give the settings above as written.

## Step 1: Extract everything

```bash
python3 "$SKILL_DIR/scripts/explode_ddr.py" "$RAW_DIR" "$OUT_DIR/objects"
```

- `objects/<file>/<kind>/<id>-<name>.txt` is one text file per object: scripts as numbered steps, tables with every field option, layouts as their object tree (labels, tooltips, triggers, buttons, hide rules, conditional formats, portal filters), table occurrences with their relationships, value lists, custom functions, custom menus, accounts, privilege sets, data sources, file options.
- Every calculation shows its text and a `refs:` line with the fields (`TO::field#id`) and custom functions it uses.
- `objects/index.tsv` lists every object: file, kind, id, name, folder, path, hash, lines.
- `objects/LEGEND.md` explains the markers and every code that appears in the object files. Read it once before Step 3.
- `objects/unresolved.tsv` lists references that do not resolve (`ref=none`, `ref=missing`, `ref=separator`, `ref=folder`) or that point to a file that was not exported (`ref=external`). It checks these by id: `Field`, `FieldReference`, `TableOccurrenceReference`, `Table`, `BaseTable`, `Script`, `Layout`, `ValueList`, `FileReference`, `CustomMenu`, `CustomMenuSet`, `PrivilegeSet`. It checks these by name: `LeftTable`, `RightTable`, `DataSourceRef`.
- It also lists FileMaker's own text markers for a deleted target that no reference explains (status `marker`). A marker row has no id, because the DDR keeps none, and its object file has no `ref=` marker. The match needs one capitalized word (`<Field Missing>`, `<Table Missing>`, `<File Missing>`, `<Function Missing>`) or exactly `<unknown>`. Forms such as `<Value List Missing>`, and marker text in other languages, give no row.
- Commented-out code is excluded: a marker in it is not a reference and has no row. The run prints how many it skipped, and the object file still shows the calculation as written.
- The file is not proof that nothing else is missing, because marker rows come from text matching. `objects/LEGEND.md` gives the rules and limits.
- In a script, a step's text can run over several lines. Each line after the first starts with `| `, so it cannot be taken for an option line (a called script, a field, a file reference) under the step.
- A migration whose script objects have no `# step text:` header line was exploded by an older version. Explode the DDR again, snapshot the catalogs again, and classify the stale rows again, before you go on: [reference/explorer-contract.md](reference/explorer-contract.md), "Objects from an older explode_ddr.py", gives the steps and the kinds whose hashes change.
- The run stops with an error if any calculation or attribute check fails. Fix the extraction before going on.
- Object files carry every value as the DDR has it, with two exceptions: a home folder name in a path becomes `<user>`, and the `# host:` line of `file/0-options.txt` holds the FileMaker file name, not the folder the file was open from. `objects/LEGEND.md` says so. Account names, servers, e-mail addresses and URLs stay as the DDR has them.

The object files are the reading surface. Find usage with `grep -rl 'Invoices::total#' "$OUT_DIR/objects"`, then read the hits in full.

## Step 2: Inventory

Write `00_app_summary.md` from [templates/00_app_summary.md](templates/00_app_summary.md). Count every kind in `objects/index.tsv`. List the files and how they reference each other (their `data-sources` objects).

## Step 3: Read every object

Every row of `objects/index.tsv` is read in full and gets one CSV row. Each explorer snapshots its kinds with `scripts/catalog_contract.py`, and `verify` proves that every object has exactly one row (see [reference/explorer-contract.md](reference/explorer-contract.md)).

- Scripts: [workflows/fm-script-explorer.md](workflows/fm-script-explorer.md)
- Custom functions: [workflows/fm-func-explorer.md](workflows/fm-func-explorer.md)
- Tables, with calculated fields, auto-enter and validation: [workflows/fm-table-explorer.md](workflows/fm-table-explorer.md)
- Layouts, with hide rules, conditional formats, triggers, buttons, tooltips and portal filters: [workflows/fm-layout-explorer.md](workflows/fm-layout-explorer.md)
- Table occurrences and relationships: [workflows/fm-graph-explorer.md](workflows/fm-graph-explorer.md)
- Privilege sets, accounts and extended privileges: [workflows/fm-security-explorer.md](workflows/fm-security-explorer.md)
- Value lists: [workflows/fm-value-list-explorer.md](workflows/fm-value-list-explorer.md)
- Custom menus and menu sets: [workflows/fm-menu-explorer.md](workflows/fm-menu-explorer.md)
- File options, data sources, and every other kind: [workflows/fm-file-explorer.md](workflows/fm-file-explorer.md)

Large solutions have thousands of objects and hundreds of thousands of lines. The catalog splits each kind into batches of at most 50 objects or 6000 lines (one CSV each). Give each agent whole batches and run them in parallel:

```bash
python3 "$SKILL_DIR/scripts/catalog_contract.py" assign --agents 20 --output "$OUT_DIR/explorers/assignments" \
  --catalog "$OUT_DIR/explorers/layouts/catalog.json" --catalog ...
```

- Run `assign` from the repository root with these relative paths. Each TSV's `catalog` column keeps the path as given, and `verify --assignment` reads it from the same root.
- Give every explorer's catalog to one `assign` command. It writes one TSV per agent, named for its explorer: `agent-01-layouts.tsv`. With one catalog, the name is `agent-01.tsv`.
- With at least as many agents as catalogs, each agent gets one explorer, so it reads one workflow. Each extra agent goes to the explorer with the most lines per agent that still has a batch to spare. When no batch is left to split, `assign` uses fewer agents than you asked for and says so.
- With fewer agents than catalogs, explorers stay whole. `assign` takes the one with the most lines first and gives each to the agent with the fewest lines so far. A TSV with more than one explorer is `agent-NN-mixed.tsv`.
- `assign` has no line limit. It prints the lines of each agent; run it with more or fewer `--agents` when the shares do not suit you.
- One `--output` folder holds one assignment. `assign` stops when the folder holds another one. Use another folder, or `--force` to delete the old agent TSVs, but not while agents work from them. It never deletes or replaces a file that `assign` did not write.
- Each agent proves its own share with `verify --assignment <its tsv>` before it reports. This checks the agent's batches of every catalog in the TSV.
- Before you start the agents, run `python3 "$SKILL_DIR/scripts/prefill.py" "$OUT_DIR/objects" --output "$OUT_DIR/explorers/prefill.json"` once. It works out `calls`, `callers` and `external` for every script, and the portal and lookup occurrences of every layout. The script and graph workflows say how to use it. It writes no CSV, and it never replaces another result without `--force`.
- An agent may use a helper script of its own for other mechanical columns (counts, census lines). Keep its output in a folder of that agent, so that agents do not overwrite each other's files. The agent still reads each object and writes the meaning, purpose and target columns itself.
- Ask each agent to report skill problems it hit. Fix the workflow before the next run, not during one: a changed object file changes its hash and voids its row.

## Step 4: Discovery questions

Write `01_discovery_answers.md` from [templates/01_discovery_answers.md](templates/01_discovery_answers.md). Ask only what the objects cannot tell: goals, scope, users, identity provider, data volume, integrations, and which behaviors to keep, change, or drop. With no one to answer, list the questions and continue.

Start with the questions the catalogs raise. Collect exactly these signals:

- Every `open_question` with a question or note in it.
- Every `drop-candidate` and every `unresolved`, in any column (`target`, `owner`, `target_role`, `base_table` and others).
- Every `callers`, `used_by` or `installed_by` that starts with `none found`.
- Every graph `use` of `unused`. `chain` is a use: do not ask whether to drop it.
- Every graph `fk_candidate` of `needs-profile`. Ask one data-profile question for all of them.
- Every `auto-serial` in a table's `logic`. Ask once for the solution whether serial numbering is on.
- Every row of `objects/unresolved.tsv`.

A large solution raises thousands of these signals. Group them into questions that one answer settles ("are the layouts with no caller still used?"), and keep the full list as `01_discovery_signals.tsv`. Rank the questions by what the answer changes in the plan. Do not cap the list; the owner answers from the top and can stop at any point.

Give every answer an ID (`D-01`, `D-02`, ...). When an answer is "I don't know", record the default you assume, who can decide, and which increment waits on it.

## Step 5: Write the migration plan

Write each artifact from its template, citing object files as evidence. Cite an object file as `objects/<path>`, where `<path>` is its `path` in `objects/index.tsv`.

| Artifact | Template | Reference |
|---|---|---|
| `04_database_schema.sql` | [templates/04_database_schema.sql](templates/04_database_schema.sql) | [reference/schema-translation-guide.md](reference/schema-translation-guide.md) |
| `07_business_logic.md` | [templates/07_business_logic.md](templates/07_business_logic.md) | [reference/script-translation-patterns.md](reference/script-translation-patterns.md), [reference/business-logic-detection.md](reference/business-logic-detection.md) |
| `08_auth_roles.md` | [templates/08_auth_roles.md](templates/08_auth_roles.md) | |
| `05_api_design.md` | [templates/05_api_design.md](templates/05_api_design.md) | |
| `06_ui_spec.md` | [templates/06_ui_spec.md](templates/06_ui_spec.md) | |
| `02_recommendations.md` | [templates/02_recommendations.md](templates/02_recommendations.md) | [reference/tech-stack-decision-matrix.md](reference/tech-stack-decision-matrix.md) |
| `03_migration_plan.md` | [templates/03_migration_plan.md](templates/03_migration_plan.md) | |

Write them in this order. Each one builds on the ones above it. `07` owns the business rules and `08` owns the authorization policies; the other artifacts cite their rule and policy ids and do not restate them. Where a decision rests on a discovery answer, cite its `D-` id.

Carry the cascade deletes into the rules: a rule in `07` for any delete of a parent whose relationship has `cascade_delete` names the child records it deletes. The template says how to find them.

Some links point forward: `07` names the policy that guards each operation, and `04` and `05` make stack choices that `02` confirms. Write each artifact with the ids it can know, then make one reconcile pass after `03`: fill forward ids, and make every cited id, table and column exist in the artifact that owns it.

Shared conventions, so artifacts written by different agents line up:

- Target tables and columns: snake_case of the FileMaker name. Split at each lower-to-upper change and at each letter-digit change, and keep a run of capitals together (`FileMaker_AccountName` -> `file_maker_account_name`, `Invoice_Lines` -> `invoice_lines`, `SKU_Code` -> `sku_code`).
- Ids: rules `BR-<DOMAIN>-<nn>` and operations `OP-<DOMAIN>-<nn>` (07), roles `ROLE-<NAME>` and policies `AP-<nn>` (08), screens `UI-<nn>` (06), background jobs `JOB-<nn>` and integrations `EXT-<nn>` (05), increments `I<n>` (03), open decisions `OD-<artifact>-<nn>`, tests `T-<artifact>-<nn>`. Pick the domain list once and give it to every writer.
- A large inventory (every field, layout, script or table-by-role cell) goes in `<artifact>_appendix.md` (or `.csv`), generated from the catalogs. The template's tables then hold the important rows and point to the appendix.

Without discovery answers or a chosen stack, write the artifacts anyway and mark each product decision open.

For FileMaker behavior, see [reference/filemaker-concepts.md](reference/filemaker-concepts.md). For the DDR format, see [reference/ddr-xml-reference.md](reference/ddr-xml-reference.md).

## Step 6: Audit the plan against the objects

Before you call the plan done, check that it rests on what the objects say, not on what the catalogs guessed.

- Re-read the object file behind each tier1 rule in `07_business_logic.md`. Fix the plan where the rule is wrong, keep the rule's id, and mark the fix. Use a reader who did not write `07`: an author who has read every tier1 object still gets rules wrong, and a second reader catches them.
- In that re-read, find where each variable the rule cites is set, and read the scripts a wrapper calls with the parameters it passes. In an earlier run, unset variables and wrapper scripts were the most common causes of wrong rules.
- List what the plan still does not understand: unanswered questions, `unresolved` targets, and rows of `objects/unresolved.tsv`. Name the part of the plan each gap affects.

Write the result to `09_audit.md`. The operator decides which gaps matter. A gap the operator accepts stays listed and does not block the plan.

## Before you commit, and before you publish

Commit `migration/`: the objects, catalogs, CSVs, assignment TSVs and plan artifacts. Keep the raw DDR out of git.

Before each commit, run the scan from the repository root:

```bash
python3 "$SKILL_DIR/scripts/leak_scan.py" --staged
```

It reads the staged files and lists each line or file name that holds a home folder, a path on a named macOS volume, a FileMaker server, an IP address, an e-mail address, this machine's user or host name, an AWS key id, or the header of a private key in text form. It does not detect a key in binary form (DER, PKCS#12). It never prints the value itself.

- Exit 0: commit.
- Exit 1: fix each line, for example with a relative path, a file name or `<user>`. When you reviewed a finding and keep it (a server the plan needs), add a line `<path glob> <category>` to `.leak-scan-allow` at the repository root. The category (`email`, `fm-host`, ...) accepts the finding in the content and in the file name; `*` accepts every category. Write `?` for a space in a path. Lines starting with `#` are comments.
- Exit 2: a file could not be read, or a line of `.leak-scan-allow` is not valid. The message names the file and, for an allow line, its number. Fix that first.

To run the scan on every commit, put `python3 <skill folder>/scripts/leak_scan.py --staged || exit 1` in `.git/hooks/pre-commit`. Git does not track that file, so the path stays on this machine.

Before the repository is made public, review what a text scan cannot judge:

- People's names and e-mail addresses in `objects/*/accounts/` (the file names too), `objects/index.tsv`, `objects/unresolved.tsv`, the catalogs and `explorers/security/csv/`.
- Servers, paths and auto-login accounts in `data-sources/`, `base-directories/` and `file/0-options.txt`.
- Keys, URLs, mail servers and addresses in script, calculation and layout text.
- Data exports, screenshots and container files: people's names, window titles, paths and image metadata.
- Hand-off and session notes (`CONVENTIONS.md`, `AGENTS.md`, `CLAUDE.md`).

## Done when

- Every kind in `objects/index.tsv` is in one explorer's catalog, and `catalog_contract.py verify` passes for every explorer.
- Every artifact in Step 5 exists, cites object files, and lists its open decisions.
- `09_audit.md` lists every gap and the part of the plan it affects.
- `leak_scan.py --staged` exits 0 for each commit.
