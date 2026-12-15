# Explorer Contract

Every explorer works the same way. The unit of review is one object file. Every row of `objects/index.tsv` of the explorer's kinds is read in full and gets exactly one CSV row.

## Paths

Run every command from the root of the migration repository, with the settings in SKILL.md (`RAW_DIR=filemaker-source/ddr`, `OUT_DIR=migration`). Every path below is then relative to that root:

```bash
OBJECTS="$OUT_DIR/objects"
EXPLORER_DIR="$OUT_DIR/explorers/<name>"    # for example migration/explorers/scripts
CATALOG="$EXPLORER_DIR/catalog.json"
CSV_ROOT="$EXPLORER_DIR/csv"
```

`SKILL_DIR` is where the skill is installed on this machine. Never write its expanded value, or any absolute path, into a CSV, a catalog argument or a hand-off note.

Keep only classification CSVs under `CSV_ROOT`. Put notes and drafts elsewhere.

## Snapshot

```bash
python3 "$SKILL_DIR/scripts/catalog_contract.py" snapshot \
  --objects "$OBJECTS" --kind scripts --output "$CATALOG"
```

Repeat `--kind` for an explorer that covers several kinds. A kind the solution does not have is noted and skipped. The catalog is a JSON object: `format_version` (3), `objects` (the objects folder, relative to the catalog's own folder, for example `../../objects`), `kinds`, `batch_size`, `batch_lines`, `count`, and `entries`, one entry per index row:

- `source_id`: the object file path relative to `objects/` (`<file>/<kind>/<id>-<name>.txt`).
- `source_hash`: the row's `sha256`.
- `file`, `kind`, `id`, `name`, `lines`: copied from the index.
- `output_file`: the CSV for this row, relative to `CSV_ROOT`. It is one batch of up to 50 objects (`--batch-size`) or 6000 object lines (`--batch-lines`) from one file, kind and folder. It starts with the kind, so CSVs land at `CSV_ROOT/<kind>/...`; that is intended.

A batch is the unit of parallel work. Give each agent whole batches. Two agents never write the same CSV. `assign` (see SKILL.md, Step 3) does this and writes one TSV per agent. Each agent gets one explorer when there are at least as many agents as catalogs; with fewer, some agents get several whole explorers.

If `snapshot` says the objects changed, move the old CSVs away, run it again with `--force`, and classify again. Do not carry rows forward.

### Objects from an older explode_ddr.py

A script object file now marks the further lines of a step text with `| `, and its header says so (`# step text: ...`). A script object without that header line comes from an older `explode_ddr.py`: a text line there can look the same as a record, so a call can be read wrongly. `prefill.py` warns about such objects, and gives no call where it cannot tell the two apart. To move an existing migration to the new format:

1. Move the old `objects/` folder away and explode the same DDR again into `$OUT_DIR/objects`. `explode_ddr.py` does not write into a folder that holds files.
2. Run the `snapshot` command of every explorer again, without `--force`. Where the objects are the same it reports `unchanged`, and the CSVs stay valid. Where it says the objects changed, move the old CSVs away, run it again with `--force`, and classify again, as above.
3. Run `assign` and `prefill.py` again (SKILL.md, Step 3). Both need `--force`, or a new output name.

These hashes change:

- `scripts`: every object, because every header has the new line. The script explorer is always classified again.
- Every other kind: only an object with a reference through a data source whose path list holds a path and then a variable (`file:Back $$BackPath`), when that file is in the DDR set. It had `ref=external` and now names the target. These are usually `table-occurrences` and `relationships`; a `layouts`, `tables`, `value-lists` or `custom-menus` object can also hold such a reference. Without such a data source, no other kind changes.

A format 2 catalog holds an absolute `objects` path, or one relative to the folder it was made in. `verify` still reads it that way. Run `snapshot` again without `--force`: when the entries and settings are the same, it rewrites the catalog as format 3 and the CSVs stay valid. It does the same for a catalog whose `objects` path is spelled another way or points to where a clone used to be.

## CSV rows

Every CSV starts with these columns, copied from the catalog entry:

```text
source_id,source_hash,kind,file,id,name,...explorer columns...
```

Write CSVs with Python's `csv` module so quotes and newlines stay valid. A list cell (one line per field, rule or button) holds one item per line inside the quoted cell; write `none` when it has no items. Inside a line, `|` separates parts; put a name or label that contains `|` in double quotes. Use the explorer's enums exactly. Write free-text cells in the user's language. Keep column names, enum values, `none` and `unresolved` in English, and copy `source_id`, `source_hash`, names and ids verbatim. In a free-text cell, name another FileMaker file by its file name (`Data.fmp12`), not by its folder, volume or host path, and cite objects by their `objects/` path. When the object file does not show something, write `unresolved` and put the question in `open_question`. Never fill a cell with a guess.

## How to read an object

1. Open the object file and read every line. The header gives its kind, id, name, file, folder and source XML path.
2. Calculations show their full text after `|` and a `refs:` line with the fields (`TO::field#id`), custom functions (`cf:`) and FileMaker functions (`fn:`) they use.
3. Follow references with grep, then read the hits in full. `<file-dir>` is the file's folder under `objects/`: the first part of `source_id` (`Picker_Module.fmp12`), not the `file` column (`Picker Module.fmp12`), which can hold spaces and names no folder.

   ```bash
   grep -rl 'Invoices::total#' "$OBJECTS"                         # who uses a field
   grep -rl 'cf:TaxFor' "$OBJECTS/<file-dir>"                     # who calls a custom function in one file
   grep -rlE '^ *Script id=42 name=' "$OBJECTS/<file-dir>"        # who calls script 42 in one file
   ```

4. Cite evidence as an object file path, `objects/<file>/<kind>/<id>-<name>.txt`, plus a step number, field id or layout object key when that helps.

Record what the object does, as written. Do not judge whether the client's logic is correct.

## Completion gate

```bash
python3 "$SKILL_DIR/scripts/catalog_contract.py" verify --catalog "$CATALOG"
```

`verify` reads the CSVs from the `csv` folder next to the catalog, which is `CSV_ROOT` above. Give `--csv-root` only when one catalog's CSVs are in another folder. Repeat `--catalog` to check several explorers; each is checked against its own `csv` folder, and the command fails if one of them fails.

It fails on a missing object, an unknown object, a duplicate row, a changed hash, a row outside its `output_file`, a CSV without `source_id`/`source_hash`, and a catalog that no longer matches the current `index.tsv`. An artifact may say an explorer is complete only after this passes.

An agent checks its own share with its TSV, from the same repository root that `assign` ran from:

```bash
python3 "$SKILL_DIR/scripts/catalog_contract.py" verify --assignment "$TSV"
```

It checks only the batches in the TSV, for every catalog in its `catalog` column, each against its own `csv` folder. With `--catalog` as well, it checks only that catalog's batches and prints a note that names the catalogs it left out.
