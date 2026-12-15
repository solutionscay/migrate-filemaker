# Relationship-Graph Explorer

Kinds: `table-occurrences`, `relationships`. One CSV row per object file. Follow [../reference/explorer-contract.md](../reference/explorer-contract.md) and run its commands from the migration repository root; read [../reference/schema-translation-guide.md](../reference/schema-translation-guide.md) for keys and foreign keys.

```bash
python3 "$SKILL_DIR/scripts/catalog_contract.py" snapshot --objects "$OBJECTS" \
  --kind table-occurrences --kind relationships --output "$OUT_DIR/explorers/graph/catalog.json"
python3 "$SKILL_DIR/scripts/prefill.py" "$OBJECTS" --output "$OUT_DIR/explorers/prefill.json"
```

`prefill.json` tells `portal` from `lookup` on layouts. The script explorers use the same file: a second run leaves it as it is, and a run that would change it stops. Each entry of `layouts` (`<file-dir>/layouts/<id>`) has `layout_to` (use `layout-context`), `portal_tos` (the occurrences of its portals and of the fields shown inside them: `portal`) and `lookup_tos` (the other occurrences of fields and merge fields shown outside a portal: `lookup`). Names hold for one file: compare them only with occurrences of the same `<file-dir>`. The other uses, and a `lookup` by an auto-enter lookup, still need the grep below.

## Read

- A table-occurrence file: the `Table` line (`baseTable`, `baseTableId`), a `FileReference` line under it when the base table is in another file, then every relationship that touches it.
- A relationship file: `LeftTable` and `RightTable` with `cascadeCreate`, `cascadeDelete` and `SortList`, then each `JoinPredicate` with its `type` (`Equal`, `NotEqual`, `GreaterThan`, `GreaterThanOrEqualTo`, `LessThan`, `LessThanOrEqualTo`, `CartesianProduct`) and fields.
- For an occurrence on another file, open that file's `data-sources` object to see which file it points to. The base table id belongs to that file.
- Where an occurrence is used: `grep -rlE 'table="?<TO>"?( |$)|(^|[^A-Za-z0-9_])<TO>::' "$OBJECTS/<file-dir>"` (layouts, portals, scripts, calculations, value lists, privilege sets). Quote the name when it has spaces or ends in a space (`table="Supervisors_All "`). `name=<TO>` also matches layouts and scripts of the same name; drop those hits. Occurrences named only inside `ExecuteSQL` text (`FROM`/`JOIN`) need a grep on the quoted name; drop hits in field comments and `/* */` comments. Disabled script steps count as a use; say so in `used_by`.

## Record

Table occurrences:

```text
source_id,source_hash,kind,file,id,name,base_table,data_source,use,used_by,open_question
```

- `base_table`: the base table's object file path, or `unresolved`.
- `data_source`: the data-source name for an occurrence on another file, else empty.
- `use`: `layout-context`, `portal`, `lookup`, `filter`, `script-context`, `value-list`, `calculation`, `security`, `menu`, `chain`, `unused`. One or more, one per line. `lookup`: a related field (or a merge field such as `<<TO::field>>`) shown on a layout outside a portal, or used by a field auto-enter lookup. `filter`: named in a portal `FilterCalc`. `script-context`: named in a script step or in a step's calculation. `calculation`: named in any calculation that is not a portal filter: a field calculation or its `table=` context, a custom function, `ExecuteSQL` text, or a layout hide rule, conditional format, tooltip or button parameter. `security`: named in a privilege set. `unused` only when `used_by` is `none found`.
- `chain`: the occurrence has no other use, but it sits on the relationship path from a used occurrence to a field or occurrence that a layout, script or calculation uses. Example: a layout on `Invoice` shows `Payment::date`, and the path is `Invoice`, `InvoiceLine`, `Payment`. `InvoiceLine` is `chain`. Before you write `unused` for an occurrence with two or more relationships, follow them on each side and look for such a path. Two used neighbors are not enough: one object must reach from one side to the other.
- `used_by`: object file paths, one per line, or `none found`. For `chain`, list the relationships on the path that touch the occurrence and the object that needs the path. For any other value, a hit in `relationships/` or `table-occurrences/` is not a use.

Relationships:

```text
source_id,source_hash,kind,file,id,name,predicates,cascade_create,cascade_delete,sort,meaning,fk_candidate,open_question
```

- `predicates`: one line per `JoinPredicate`, in order: `LeftTO::field#id <type> RightTO::field#id`. Put a TO name that contains a space in double quotes (`"Defense Attorney"::ID#1`).
- `cascade_create`, `cascade_delete`: `left`, `right`, `both`, or `none` (the side where it is `True`).
- `sort`: `left|right (<TO>): <TO>::field#id ascending|descending`, one per line, or `none` A side is sorted only when its `SortList` has `value="True"`; each `Sort` holds `PrimaryField > Field`. A `Sort` inside `SortList value="False"` is not used: skip it.
- `meaning`: one value, the first that fits in this order: `cartesian` (a `CartesianProduct` predicate), `constant` (both sides are fixed values: a calc of `1`, an auto-enter `ConstantData`, or a literal auto-enter calc; it matches every record; with a fixed value on one side only, it is `filter`), `global-match` (a global field on one side), `self-join` (both sides on one base table), `filter` (extra predicates or inequality), `identity` (a parent-child key match).
- `fk_candidate`: `yes`, `no`, or `needs-profile`. `yes` needs one side shown unique: a `Unique` validation, a serial auto-enter, or an auto-enter `Get ( UUID )` that the user cannot edit. Only `identity` and single-predicate `self-join` rows can be `yes`; others are `no`. The DDR does not show whether serial numbering is on, so a serial alone gives `needs-profile`, not `yes`. Equality on a key whose uniqueness the DDR cannot show is `needs-profile`. Editable UUID keys (`allowEditing=True`) are common, so `needs-profile` is the usual result for them. This is expected. Step 4 asks one data-profile question for all of them.

## Feeds

`04_database_schema.sql` (foreign keys and query rules), `00_app_summary.md` (relationship semantics), `06_ui_spec.md` (portal context).
