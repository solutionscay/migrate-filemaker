# Tests

```
python3 -m unittest discover -s tests -v
```

Stdlib only. The scripts have no dependencies and must keep none.

## What the suites cover

- `test_parse_ddr.py` runs `parse_ddr.py` over the fixtures and asserts its output value by value: calculations with their field operands, root and grouped scripts, step text, buttons, conditional formatting, privilege sets, relationships, value lists, cross-file references and data sources. It also checks that the emitted specs hold no home folder name. A count check cannot see a formula that lost its operands, so these tests compare values.
- `test_explode_ddr.py` runs `explode_ddr.py` and checks that every object, calculation and attribute lands in an object file, that `index.tsv` lists every file, that references to missing targets reach `unresolved.tsv`, and that home folder names in paths become `<user>` and the `# host:` line names the file.
- `test_skill_contract.py` checks the explorer catalogs built from `objects/index.tsv` (one identity per row, batches, exact-set coverage, stale catalogs), the portable format 3 catalog, `verify` and `assign` with several explorers, the skill metadata, and the guidance in workflows and templates, including the commit policy and a full run from a temporary migration repository.
- `test_prefill.py` runs `prefill.py` on the exploded `prefill` fixture and checks every cell: calls, callers and external steps of scripts, portal and lookup occurrences of layouts, no match by name or id across files, and that an existing output is never replaced unasked.
- `test_leak_scan.py` checks `leak_scan.py`: planted values in content, file names, UTF-16 and binary files are found and never printed; staged, ignored, unreadable and allowed cases; and a clean scan of the tracked repository and of the exploded output of every fixture.

## Fixtures

- `fixtures/mini_ddr.xml`: a small FMPReport (UTF-16 LE) with one element for each shape the parser once got wrong. Its comments name the defect each element guards.
- `fixtures/two_file/`: two small DDRs. `UI.xml` calls scripts in `Backend.xml` from a script step and from buttons, and has value lists on an external table occurrence.
- `fixtures/prefill/`: two small DDRs that share script ids and names. `Front.xml` calls `Back.xml` through a plain data source, one with a `$$variable` path after the file, and one with only a variable; it also has dead code, external steps, a portal and merge fields.
- `fixtures/relationship_options.xml`: three relationships with options on `LeftTable`/`RightTable` and the older `LeftOptions`/`RightOptions` form.

## Rule for fixtures

Copy the structure of a new fixture element from real DDR XML, not from the reference doc. Then replace every name and value that came from the source solution: file, table, field, script, layout, account and value-list names, ids, paths, hosts, timestamps and counts. A test may plant a leak value to prove a check finds it, but it builds that value at runtime, so that the test source stays clean.
