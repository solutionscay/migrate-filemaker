#!/usr/bin/env python3
"""Snapshot object files from objects/index.tsv and prove that classified CSVs cover them exactly once.

    catalog_contract.py snapshot --objects OBJECTS_DIR --kind scripts [--kind ...] --output CATALOG
    catalog_contract.py verify --catalog CATALOG [--catalog ...] [--csv-root CSV_ROOT] [--assignment AGENT_TSV]
    catalog_contract.py verify --assignment AGENT_TSV
    catalog_contract.py assign --catalog CATALOG [--catalog ...] --agents N --output DIR [--force]

One identity per index row of the chosen kinds. source_id is the row's path (it holds the
file, kind and id, and stays unique where the DDR gives an item no id); source_hash is the
row's sha256. Each entry names the CSV it must be written to (output_file), one CSV per
batch of objects in the same file, kind and folder.

verify checks every catalog it is given or, with --assignment alone, every catalog the TSV
names. Each is checked against the csv folder next to it; --csv-root names another folder and
goes with one catalog only.

assign gives each agent batches of one catalog when there are at least as many agents as
catalogs. One output folder holds one assignment: a different one needs --force.

The catalog stores "objects" relative to the catalog's own folder (format 3), so a catalog
verifies from any working folder and in any clone. Snapshot upgrades a format 2 catalog in
place when only its version or its objects path differs.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Any, Iterable


FORMAT_VERSION = 3
SUPPORTED_VERSIONS = (2, 3)
# Keys that hold where a catalog is and how it was written, not what it lists.
LOCATION_KEYS = ("format_version", "objects")
BATCH_SIZE = 50
BATCH_LINES = 6000
ASSIGNMENT_COLUMNS = ("catalog", "output_file", "source_id", "lines")
ROOT_HINT = "run verify from the root of the migration repository, where assign ran"
INDEX_COLUMNS = ("file", "kind", "id", "name", "folder", "path", "sha256", "lines")


def slug(value: str) -> str:
    # Same rule as explode_ddr.slug: letters and digits of any script are kept.
    cleaned = re.sub(r"[^\w.-]+", "_", unicodedata.normalize("NFC", value.strip())).strip("._")
    return cleaned[:60].strip("._") or "unnamed"


def short_hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:8]


def read_index(objects: Path) -> list[dict[str, str]]:
    path = objects / "index.tsv"
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle, delimiter="\t", quoting=csv.QUOTE_NONE)
        missing = set(INDEX_COLUMNS) - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"{path} lacks columns: {', '.join(sorted(missing))}")
        return list(reader)


def absent_kinds(objects: Path, kinds: list[str]) -> list[str]:
    present = {row["kind"] for row in read_index(objects)}
    if not present & set(kinds):
        raise ValueError(
            f"no kind in index: {', '.join(kinds)}; index has {', '.join(sorted(present))}"
        )
    return [kind for kind in kinds if kind not in present]


def build_entries(
    objects: Path, kinds: list[str], batch_size: int, batch_lines: int = BATCH_LINES
) -> list[dict[str, Any]]:
    rows = read_index(objects)
    entries: list[dict[str, Any]] = []
    # Per group: [batch number, objects in it, lines in it]. A batch closes at
    # batch_size objects or batch_lines lines, so one agent can read it whole.
    batches: dict[str, list[int]] = {}
    for row in rows:
        if row["kind"] not in kinds:
            continue
        # One folder per source file; same-named folders in two files stay apart.
        group = f"{slug(row['folder'])}--{short_hash(row['folder'])}" if row["folder"] else "_root"
        base = f"{row['kind']}/{slug(row['file'])}--{short_hash(row['file'])}/{group}"
        lines = int(row["lines"] or 0)
        state = batches.setdefault(base, [1, 0, 0])
        if state[1] and (state[1] >= batch_size or state[2] + lines > batch_lines):
            state[:] = [state[0] + 1, 0, 0]
        state[1] += 1
        state[2] += lines
        number = state[0]
        entries.append({
            "source_id": row["path"],
            "source_hash": row["sha256"],
            "file": row["file"],
            "kind": row["kind"],
            "id": row["id"],
            "name": row["name"],
            "lines": lines,
            "output_file": f"{base}-{number:03d}.csv",
        })
    duplicates = [sid for sid, count in Counter(e["source_id"] for e in entries).items() if count != 1]
    if duplicates:
        raise ValueError(f"index lists {len(duplicates)} path(s) more than once, e.g. {duplicates[0]}")
    return entries


def objects_reference(objects: Path, catalog: Path) -> str:
    """The objects folder as a POSIX path relative to the catalog's folder."""
    try:
        return Path(os.path.relpath(objects.resolve(), catalog.resolve().parent)).as_posix()
    except ValueError as error:  # another drive on Windows: no relative path exists
        raise ValueError(f"objects and catalog must be on one drive: {error}") from None


def objects_folder(catalog: dict[str, Any], catalog_path: Path) -> Path:
    """Where a catalog's objects are. Format 3 is relative to the catalog's folder; format 2
    holds an absolute path or one relative to the working folder, as it was written."""
    version = catalog.get("format_version")
    if version == 3:
        return catalog_path.resolve().parent / catalog["objects"]
    if version == 2:
        return Path(catalog["objects"])
    raise ValueError(
        f"unsupported catalog format {version!r} (this script reads {SUPPORTED_VERSIONS}); "
        "run snapshot with --force"
    )


def content(catalog: dict[str, Any]) -> dict[str, Any]:
    """What a catalog lists and how it batches, without where it is or its version."""
    kept = {k: v for k, v in catalog.items() if k not in LOCATION_KEYS}
    kept.setdefault("batch_lines", BATCH_LINES)  # early format 2 catalogs lack it; verify agrees
    return kept


def snapshot(args: argparse.Namespace) -> int:
    objects = args.objects.resolve()
    kinds = sorted(set(args.kind))
    for kind in absent_kinds(objects, kinds):
        print(f"note: no {kind} objects in this solution")
    batch_lines = getattr(args, "batch_lines", BATCH_LINES)
    entries = build_entries(objects, kinds, args.batch_size, batch_lines)
    payload = {
        "format_version": FORMAT_VERSION,
        "objects": objects_reference(objects, args.output),
        "kinds": kinds,
        "batch_size": args.batch_size,
        "batch_lines": batch_lines,
        "count": len(entries),
        "entries": entries,
    }
    if args.output.exists() and not args.force:
        old = json.loads(args.output.read_text(encoding="utf-8"))
        if old.get("format_version") not in SUPPORTED_VERSIONS:
            raise ValueError(
                f"unsupported catalog format {old.get('format_version')!r} in {args.output}; "
                "run snapshot with --force"
            )
        if content(old) != content(payload):
            raise ValueError(
                "objects changed since this catalog was made; move the old CSVs away, "
                "run snapshot with --force, and classify again"
            )
        if old == payload:
            print("catalog unchanged")
            return 0
        # Same entries and settings: only the version or the objects path differs (an
        # older format, an absolute path, a moved clone). Rewrite it; the CSVs stay valid.
        args.output.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        print(f"catalog entries unchanged; rewrote {args.output} as format {FORMAT_VERSION}")
        return 0
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    batches = len({entry["output_file"] for entry in entries})
    print(f"wrote {args.output} ({len(entries)} objects in {batches} batches)")
    return 0


def csv_paths(root: Path) -> Iterable[Path]:
    return sorted(path for path in root.rglob("*.csv") if path.is_file())


def unique_paths(paths: Iterable[Path]) -> list[Path]:
    """The paths as given, without a second spelling of the same file."""
    unique: dict[Path, Path] = {}
    for path in paths:
        unique.setdefault(path.resolve(), path)
    return list(unique.values())


def verify(args: argparse.Namespace) -> int:
    """Check each catalog against its own CSV root. One failure does not hide the others."""
    assignment = getattr(args, "assignment", None)
    batches = assigned_batches(assignment) if assignment else None
    catalogs = unique_paths(args.catalog or [Path(name) for name, _ in batches or []])
    if not catalogs:
        raise ValueError(f"{assignment} lists no batches" if assignment
                         else "verify needs --catalog, --assignment or both")
    if args.csv_root and len(catalogs) > 1:
        raise ValueError(
            f"--csv-root holds the CSVs of one catalog, but there are {len(catalogs)} to check; "
            "leave it out to check each catalog against the csv folder next to it"
        )
    checked: set[tuple[str, str]] = set()
    failed = 0
    for path in catalogs:
        label = f"{path.as_posix()}: " if len(catalogs) > 1 else ""
        try:
            count, share = verify_catalog(path, args.csv_root or path.parent / "csv", batches)
        except (OSError, ValueError, KeyError) as error:
            if len(catalogs) == 1:
                raise
            print(f"ERROR: {label}{error}", file=sys.stderr)
            failed += 1
            continue
        checked |= share
        print(f"{label}catalog coverage verified: {count} objects exactly once")
    if failed:
        raise ValueError(f"{failed} of {len(catalogs)} catalogs failed")
    left = [batch for batch in batches or [] if batch not in checked]
    if left:
        print(f"note: {len(left)} batch(es) in {assignment} belong to other catalogs and were not "
              f"checked: {', '.join(sorted({name for name, _ in left}))}; "
              "leave out --catalog to check them all")
    return 0


def verify_catalog(
    path: Path, csv_root: Path, batches: list[tuple[str, str]] | None
) -> tuple[int, set[tuple[str, str]]]:
    """Check one catalog, or only its share of an assignment's batches. Returns the number of
    objects and the batches checked."""
    if batches is not None and not path.is_file():
        raise ValueError(f"no catalog at {path}; {ROOT_HINT}")
    catalog = json.loads(path.read_text(encoding="utf-8"))
    objects = objects_folder(catalog, path)
    entries = catalog.get("entries", [])
    current = build_entries(objects, catalog["kinds"], catalog["batch_size"],
                            catalog.get("batch_lines", BATCH_LINES))
    if current != entries:
        raise ValueError(
            f"stale catalog: {catalog['objects']}/index.tsv no longer matches it; "
            "run snapshot with --force and classify the changed objects again"
        )
    expected = {entry["source_id"]: entry for entry in entries}
    files = list(csv_paths(csv_root))
    share: set[tuple[str, str]] = set()
    if batches is not None:
        # One agent's share: only its batches must be complete; other CSVs are not read.
        # The TSV names its catalogs relative to the folder assign ran in, the repository root.
        share = {batch for batch in batches if Path(batch[0]).resolve() == path.resolve()}
        mine = {output_file for _, output_file in share}
        if not mine:
            raise ValueError(f"the assignment has no batches of {path}; {ROOT_HINT}")
        unknown = sorted(mine - {e["output_file"] for e in entries})
        if unknown:
            raise ValueError(
                f"the assignment lists {len(unknown)} batch(es) that {path} does not have "
                f"(first: {unknown[0]}); run assign again"
            )
        expected = {k: e for k, e in expected.items() if e["output_file"] in mine}
        files = [f for f in files if f.relative_to(csv_root).as_posix() in mine]
    observed: list[str] = []
    wrong_hash, wrong_file = [], []
    if expected and not files:
        raise ValueError(f"no classification CSVs found under {csv_root}")
    for file in files:
        relative = file.relative_to(csv_root).as_posix()
        with file.open(newline="", encoding="utf-8") as handle:
            reader = csv.DictReader(handle)
            if not reader.fieldnames or not {"source_id", "source_hash"} <= set(reader.fieldnames):
                raise ValueError(f"{file} lacks required columns: source_id, source_hash")
            for row in reader:
                identity = row["source_id"]
                observed.append(identity)
                entry = expected.get(identity)
                if entry is None:
                    continue
                if row["source_hash"] != entry["source_hash"]:
                    wrong_hash.append(identity)
                if relative != entry["output_file"]:
                    wrong_file.append(identity)
    counts = Counter(observed)
    missing = sorted(set(expected) - set(observed))
    extra = sorted(set(observed) - set(expected))
    duplicates = sorted(identity for identity, count in counts.items() if count != 1)
    if missing or extra or duplicates or wrong_hash or wrong_file:
        sample = (missing or extra or duplicates or wrong_hash or wrong_file)[0]
        raise ValueError(
            "classification coverage failed: "
            f"missing={len(missing)}, extra={len(extra)}, duplicates={len(duplicates)}, "
            f"wrong_hash={len(wrong_hash)}, wrong_file={len(wrong_file)} (first: {sample})"
        )
    return len(expected), share


def assigned_batches(path: Path) -> list[tuple[str, str]]:
    """The (catalog, output_file) pairs of an agent TSV, each once, in its order."""
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        if not {"catalog", "output_file"} <= set(reader.fieldnames or []):
            raise ValueError(f"{path} lacks required columns: catalog, output_file")
        return list(dict.fromkeys((row["catalog"], row["output_file"]) for row in reader))


def pack(weights: dict[Any, int], bins: int) -> list[list[Any]]:
    """Spread the keys over bins of near-equal weight, the heaviest key first."""
    loads = [0] * bins
    packed: list[list[Any]] = [[] for _ in range(bins)]
    for key in sorted(weights, key=lambda k: -weights[k]):
        i = loads.index(min(loads))
        packed[i].append(key)
        loads[i] += weights[key]
    return packed


def share_batches(catalogs: dict[str, dict[str, int]], agents: int) -> list[list[tuple[str, str]]]:
    """Each agent's batches, from the lines of every batch of every catalog. One catalog per
    agent when there are enough agents; if not, whole catalogs are packed, the heaviest first."""
    totals = {name: sum(batches.values()) for name, batches in catalogs.items()}
    if agents < len(catalogs):
        return [[(name, batch) for name in group for batch in catalogs[name]]
                for group in pack(totals, agents)]
    counts = dict.fromkeys(catalogs, 1)
    for _ in range(agents - len(catalogs)):
        # The next agent goes to the catalog with the most lines per agent and a batch to spare.
        open_to_more = [name for name in catalogs if counts[name] < len(catalogs[name])]
        if not open_to_more:
            break
        counts[max(open_to_more, key=lambda name: totals[name] / counts[name])] += 1
    return [[(name, batch) for batch in share]
            for name, batches in catalogs.items() for share in pack(batches, counts[name]) if share]


def assign(args: argparse.Namespace) -> int:
    """Pack whole batches into at most N agents, one TSV per agent."""
    if args.agents < 1:
        raise ValueError("--agents must be 1 or more")
    entries: dict[tuple[str, str], list[dict[str, Any]]] = {}
    catalogs: dict[str, dict[str, int]] = {}
    explorers: dict[str, str] = {}
    for path in unique_paths(args.catalog):
        # The path as the caller gave it: run assign from the migration root with
        # root-relative --catalog paths, so the TSV holds no machine path.
        name = path.as_posix()
        explorers[name] = slug(path.resolve().parent.name)
        for entry in json.loads(path.read_text(encoding="utf-8"))["entries"]:
            entries.setdefault((name, entry["output_file"]), []).append(entry)
            lines = catalogs.setdefault(name, {})
            lines[entry["output_file"]] = lines.get(entry["output_file"], 0) + entry["lines"]
    if not catalogs:
        raise ValueError("the catalogs list no objects")
    shares = share_batches(catalogs, args.agents)
    files: dict[str, str] = {}
    report = []
    for n, share in enumerate(shares, 1):
        names = [explorers[catalog] for catalog in dict.fromkeys(catalog for catalog, _ in share)]
        # A run for one catalog needs no explorer in the file name.
        suffix = "" if len(catalogs) == 1 else f"-{names[0]}" if len(names) == 1 else "-mixed"
        text = io.StringIO(newline="")
        writer = csv.writer(text, delimiter="\t")
        writer.writerow(ASSIGNMENT_COLUMNS)
        for catalog, output_file in share:
            for entry in entries[(catalog, output_file)]:
                writer.writerow([catalog, output_file, entry["source_id"], entry["lines"]])
        file_name = f"agent-{n:02d}{suffix}.tsv"
        files[file_name] = text.getvalue()
        load = sum(catalogs[catalog][output_file] for catalog, output_file in share)
        mixed = f" ({', '.join(names)})" if len(names) > 1 else ""
        report.append(f"{args.output / file_name}: {len(share)} batches, {load} lines{mixed}")
    write_assignment(args.output, files, getattr(args, "force", False))
    print("\n".join(report))
    if args.agents < len(catalogs):
        print(f"note: {len(catalogs)} explorers for {args.agents} agent(s), so some agents get more "
              f"than one; use --agents {len(catalogs)} or more to keep them apart")
    elif len(shares) < args.agents:
        print(f"note: {len(shares)} of {args.agents} agents used; there are no more batches to split")
    return 0


def is_assignment(path: Path) -> bool:
    """Whether assign wrote this file: its name and its header line must both say so. assign
    writes no symlinks, so a symlink is never one, whatever it points to."""
    if not re.fullmatch(r"agent-\d+(-.+)?\.tsv", path.name):
        return False
    if path.is_symlink() or not path.is_file():
        return False
    with path.open("rb") as handle:
        return handle.readline().rstrip(b"\r\n") == "\t".join(ASSIGNMENT_COLUMNS).encode("utf-8")


def write_assignment(output: Path, files: dict[str, str], force: bool) -> None:
    """Write the agent TSVs. Those of another assignment are never mixed in or replaced
    unasked: agents may be working from them. Any other file is never touched."""
    old = sorted(path for path in output.glob("agent-*.tsv") if is_assignment(path))
    # lexists, not exists: a dangling symlink takes the name too, and a write would follow it.
    taken = [name for name in files
             if os.path.lexists(output / name) and not is_assignment(output / name)]
    if taken:
        raise ValueError(
            f"{output} has {', '.join(taken)}, which assign did not write; nothing was written. "
            "Move it away or use another --output"
        )
    if {path.name: path.read_bytes() for path in old} == {
        name: text.encode("utf-8") for name, text in files.items()
    }:
        print("assignment unchanged")
        return
    if old and not force:
        raise ValueError(
            f"{output} already holds another assignment ({len(old)} file(s): "
            f"{', '.join(path.name for path in old)}); nothing was written. Use another --output, "
            "or --force to delete those files and write the new ones"
        )
    for path in old:
        path.unlink()
        print(f"deleted {path}")
    output.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        (output / name).write_bytes(text.encode("utf-8"))


class Once(argparse.Action):
    """argparse keeps the last of a repeated option without a word; refuse the repeat."""

    def __call__(self, parser, namespace, values, option_string=None):
        if getattr(namespace, self.dest) is not None:
            parser.error(f"{option_string} may be given only once")
        setattr(namespace, self.dest, values)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    subs = parser.add_subparsers(dest="command", required=True)
    create = subs.add_parser("snapshot")
    create.add_argument("--objects", required=True, type=Path, help="the explode_ddr.py output folder")
    create.add_argument("--kind", required=True, action="append", help="an index kind; repeat for more")
    create.add_argument("--output", required=True, type=Path)
    create.add_argument("--batch-size", type=int, default=BATCH_SIZE)
    create.add_argument("--batch-lines", type=int, default=BATCH_LINES,
                        help="close a batch before it passes this many object lines")
    create.add_argument("--force", action="store_true")
    check = subs.add_parser("verify")
    check.add_argument("--catalog", type=Path, action="append",
                       help="repeat to check several; default: the catalogs in --assignment")
    check.add_argument("--csv-root", type=Path, action=Once,
                       help="for one catalog only; default: the csv folder next to the catalog")
    check.add_argument("--assignment", type=Path, action=Once,
                       help="an agent TSV from assign: check only its batches")
    share = subs.add_parser("assign")
    share.add_argument("--catalog", required=True, type=Path, action="append")
    share.add_argument("--agents", required=True, type=int)
    share.add_argument("--output", required=True, type=Path)
    share.add_argument("--force", action="store_true",
                       help="delete the agent TSVs of another assignment in --output first")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    try:
        return {"snapshot": snapshot, "verify": verify, "assign": assign}[args.command](args)
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
