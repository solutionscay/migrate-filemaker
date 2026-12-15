import argparse
import contextlib
import csv
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def load_script(name):
    path = ROOT / "scripts" / name
    spec = importlib.util.spec_from_file_location(name.removesuffix(".py"), path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


catalog_contract = load_script("catalog_contract.py")


class CatalogContractTests(unittest.TestCase):
    ROWS = [
        ("A.fmp12", "scripts", "1", "Open", "", "A.fmp12/scripts/1-Open.txt"),
        ("A.fmp12", "scripts", "2", "Log", "Utilities", "A.fmp12/scripts/2-Log.txt"),
        ("A.fmp12", "scripts", "3", "Route", "Utilities", "A.fmp12/scripts/3-Route.txt"),
        ("B.fmp12", "scripts", "2", "Log", "Utilities", "B.fmp12/scripts/2-Log.txt"),
        ("A.fmp12", "tables", "1", "People", "", "A.fmp12/tables/1-People.txt"),
        # The DDR gives some items no id; explode_ddr.py can then repeat one.
        ("A.fmp12", "base-directories", "5", "Options", "", "A.fmp12/base-directories/5-Options.txt"),
        ("A.fmp12", "base-directories", "5", "List", "", "A.fmp12/base-directories/5-List.txt"),
    ]

    def write_index(self, objects, rows):
        objects.mkdir(exist_ok=True)
        lines = ["file\tkind\tid\tname\tfolder\tpath\tsha256\tlines"]
        lines += ["\t".join(row + (f"hash-{row[5]}", "3")) for row in rows]
        (objects / "index.tsv").write_text("\n".join(lines) + "\n", encoding="utf-8")

    def snapshot(self, root, kinds, rows=None, force=False, batch_size=50):
        objects = root / "objects"
        if rows is not None or not (objects / "index.tsv").exists():
            self.write_index(objects, self.ROWS if rows is None else rows)
        output = root / "catalog.json"
        with contextlib.redirect_stdout(io.StringIO()):
            catalog_contract.snapshot(argparse.Namespace(
                objects=objects, kind=kinds, output=output, force=force, batch_size=batch_size,
            ))
        return output, json.loads(output.read_text(encoding="utf-8"))

    def write_csvs(self, root, entries, place=lambda entry: entry["output_file"]):
        csv_root = root / "csv"
        grouped = {}
        for entry in entries:
            grouped.setdefault(place(entry), []).append(entry)
        for name, rows in grouped.items():
            path = csv_root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(handle, fieldnames=["source_id", "source_hash", "purpose"])
                writer.writeheader()
                writer.writerows(
                    {"source_id": e["source_id"], "source_hash": e["source_hash"], "purpose": "x"}
                    for e in rows
                )
        return csv_root

    def verify(self, catalog, csv_root):
        with contextlib.redirect_stdout(io.StringIO()):
            return catalog_contract.verify(argparse.Namespace(catalog=[catalog], csv_root=csv_root))

    def test_one_entry_per_index_row_of_the_kind_and_full_coverage_passes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output, catalog = self.snapshot(root, ["scripts"])
            self.assertEqual([e["source_id"] for e in catalog["entries"]],
                             [row[5] for row in self.ROWS if row[1] == "scripts"])
            self.assertEqual(catalog["entries"][0]["source_hash"], "hash-A.fmp12/scripts/1-Open.txt")
            self.assertEqual(self.verify(output, self.write_csvs(root, catalog["entries"])), 0)

    def test_output_files_split_by_file_folder_and_batch(self):
        with tempfile.TemporaryDirectory() as directory:
            _, catalog = self.snapshot(Path(directory), ["scripts"], batch_size=1)
            files = [e["output_file"] for e in catalog["entries"]]
            self.assertEqual(len(set(files)), 4, files)
            self.assertTrue(files[0].startswith("scripts/A.fmp12--"), files[0])
            self.assertTrue(files[0].endswith("/_root-001.csv"), files[0])
            self.assertTrue(files[2].endswith("-002.csv"), files[2])

    def test_kinds_combine_and_rows_without_ids_stay_distinct(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output, catalog = self.snapshot(root, ["tables", "base-directories"])
            self.assertEqual(catalog["count"], 3)
            self.assertEqual(self.verify(output, self.write_csvs(root, catalog["entries"])), 0)

    def test_absent_kind_is_noted_and_no_present_kind_is_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            _, catalog = self.snapshot(Path(directory), ["tables", "auth-files"])
            self.assertEqual(catalog["count"], 1)
            with self.assertRaisesRegex(ValueError, "no kind in index"):
                self.snapshot(Path(directory), ["layouts"])

    def test_coverage_rejects_missing_duplicate_and_changed_rows(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output, catalog = self.snapshot(root, ["scripts"])
            entries = catalog["entries"]
            for rows in (entries[1:], entries + entries[:1],
                         [dict(entries[0], source_hash="other")] + entries[1:]):
                shutil.rmtree(root / "csv", ignore_errors=True)
                with self.assertRaisesRegex(ValueError, "coverage failed"):
                    self.verify(output, self.write_csvs(root, rows))

    def test_coverage_rejects_a_row_outside_its_output_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output, catalog = self.snapshot(root, ["scripts"])
            csv_root = self.write_csvs(root, catalog["entries"], place=lambda e: "all.csv")
            with self.assertRaisesRegex(ValueError, "wrong_file=4"):
                self.verify(output, csv_root)

    def test_verify_fails_when_the_index_changed_after_snapshot(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output, catalog = self.snapshot(root, ["scripts"])
            csv_root = self.write_csvs(root, catalog["entries"])
            rows = [row[:3] + ("Renamed",) + row[4:] if row[2] == "3" else row for row in self.ROWS]
            self.write_index(root / "objects", rows)
            with self.assertRaisesRegex(ValueError, "stale catalog"):
                self.verify(output, csv_root)

    def test_snapshot_refuses_changed_objects_without_force(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.snapshot(root, ["scripts"])
            changed = self.ROWS[:1]
            with self.assertRaisesRegex(ValueError, "objects changed"):
                self.snapshot(root, ["scripts"], rows=changed)
            _, catalog = self.snapshot(root, ["scripts"], rows=changed, force=True)
            self.assertEqual(catalog["count"], 1)



@contextlib.contextmanager
def working_folder(path):
    old = os.getcwd()
    os.chdir(path)
    try:
        yield
    finally:
        os.chdir(old)


class PortableCatalogTests(unittest.TestCase):
    """Format 3: "objects" is relative to the catalog's folder, so a catalog holds no
    machine path and verifies from any working folder and in any clone."""

    ROWS = CatalogContractTests.ROWS

    def make_root(self, directory):
        root = Path(directory) / "repo"
        (root / "migration").mkdir(parents=True)
        CatalogContractTests.write_index(None, root / "migration" / "objects", self.ROWS)
        return root

    def run_cmd(self, fn, **kwargs):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            fn(argparse.Namespace(**kwargs))
        return out.getvalue()

    def snapshot(self, objects, output, force=False):
        return self.run_cmd(catalog_contract.snapshot, objects=objects, kind=["scripts"],
                            output=output, force=force, batch_size=50)

    def verify(self, catalog, csv_root, assignment=None):
        return self.run_cmd(catalog_contract.verify, catalog=[catalog], csv_root=csv_root,
                            assignment=assignment)

    def catalog_and_csvs(self, root):
        catalog = root / "migration" / "explorers" / "scripts" / "catalog.json"
        self.snapshot(root / "migration" / "objects", catalog)
        data = json.loads(catalog.read_text(encoding="utf-8"))
        csv_root = CatalogContractTests.write_csvs(None, catalog.parent, data["entries"])
        return catalog, csv_root, data

    def test_objects_is_relative_to_the_catalog_and_format_3(self):
        with tempfile.TemporaryDirectory() as directory:
            root = self.make_root(directory)
            catalog, csv_root, data = self.catalog_and_csvs(root)
            self.assertEqual(catalog_contract.FORMAT_VERSION, 3)
            self.assertEqual((data["format_version"], data["objects"]), (3, "../../objects"))
            self.assertNotIn(directory, catalog.read_text(encoding="utf-8"))
            self.assertIn("exactly once", self.verify(catalog, csv_root))

    def test_relative_arguments_from_the_root_give_the_same_catalog(self):
        with tempfile.TemporaryDirectory() as directory:
            root = self.make_root(directory)
            catalog, _, _ = self.catalog_and_csvs(root)
            before = catalog.read_bytes()
            with working_folder(root):
                out = self.snapshot(Path("migration/objects"),
                                    Path("migration/explorers/scripts/catalog.json"))
            self.assertIn("catalog unchanged", out)
            self.assertEqual(catalog.read_bytes(), before)

    def test_verify_from_another_working_folder(self):
        with tempfile.TemporaryDirectory() as directory, tempfile.TemporaryDirectory() as elsewhere:
            root = self.make_root(directory)
            catalog, csv_root, _ = self.catalog_and_csvs(root)
            with working_folder(elsewhere):
                self.assertIn("exactly once", self.verify(catalog, csv_root))
            with working_folder(root / "migration"):
                self.assertIn("exactly once", self.verify(
                    Path("explorers/scripts/catalog.json"), Path("explorers/scripts/csv")))

    def test_moved_clone_verifies_and_snapshot_keeps_it(self):
        with tempfile.TemporaryDirectory() as directory:
            root = self.make_root(directory)
            self.catalog_and_csvs(root)
            moved = Path(directory) / "clone" / "repo"
            shutil.copytree(root, moved)
            shutil.rmtree(root)
            catalog = moved / "migration" / "explorers" / "scripts" / "catalog.json"
            self.assertIn("exactly once", self.verify(catalog, catalog.parent / "csv"))
            self.assertIn("catalog unchanged", self.snapshot(moved / "migration" / "objects", catalog))

    def legacy(self, catalog, objects_value):
        data = json.loads(catalog.read_text(encoding="utf-8"))
        data.update(format_version=2, objects=objects_value)
        catalog.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")

    def assert_upgraded(self, catalog, csv_root, csv_before):
        data = json.loads(catalog.read_text(encoding="utf-8"))
        self.assertEqual((data["format_version"], data["objects"]), (3, "../../objects"))
        self.assertEqual(self.csv_bytes(csv_root), csv_before)
        self.assertIn("exactly once", self.verify(catalog, csv_root))

    def csv_bytes(self, csv_root):
        return {p.relative_to(csv_root).as_posix(): p.read_bytes() for p in csv_root.rglob("*.csv")}

    def test_format_2_absolute_catalog_verifies_and_upgrades_without_force(self):
        with tempfile.TemporaryDirectory() as directory:
            root = self.make_root(directory)
            catalog, csv_root, _ = self.catalog_and_csvs(root)
            self.legacy(catalog, str((root / "migration" / "objects").resolve()))
            self.assertIn("exactly once", self.verify(catalog, csv_root))
            csv_before = self.csv_bytes(csv_root)
            out = self.snapshot(root / "migration" / "objects", catalog)
            self.assertIn("rewrote", out)
            self.assert_upgraded(catalog, csv_root, csv_before)

    def test_format_2_root_relative_catalog_verifies_and_upgrades_from_the_root(self):
        with tempfile.TemporaryDirectory() as directory:
            root = self.make_root(directory)
            catalog, csv_root, _ = self.catalog_and_csvs(root)
            self.legacy(catalog, "migration/objects")
            csv_before = self.csv_bytes(csv_root)
            with working_folder(root):
                rel_catalog = Path("migration/explorers/scripts/catalog.json")
                self.assertIn("exactly once", self.verify(rel_catalog, Path("migration/explorers/scripts/csv")))
                self.snapshot(Path("migration/objects"), rel_catalog)
            self.assert_upgraded(catalog, csv_root, csv_before)

    def test_format_2_without_batch_lines_upgrades(self):
        with tempfile.TemporaryDirectory() as directory:
            root = self.make_root(directory)
            catalog, csv_root, _ = self.catalog_and_csvs(root)
            data = json.loads(catalog.read_text(encoding="utf-8"))
            del data["batch_lines"]
            data.update(format_version=2, objects=str(root / "migration" / "objects"))
            catalog.write_text(json.dumps(data), encoding="utf-8")
            csv_before = self.csv_bytes(csv_root)
            self.snapshot(root / "migration" / "objects", catalog)
            self.assert_upgraded(catalog, csv_root, csv_before)

    def test_equivalent_spelling_is_rewritten_and_then_idempotent(self):
        with tempfile.TemporaryDirectory() as directory:
            root = self.make_root(directory)
            catalog, csv_root, _ = self.catalog_and_csvs(root)
            data = json.loads(catalog.read_text(encoding="utf-8"))
            data["objects"] = "./../scripts/../../objects/"
            catalog.write_text(json.dumps(data), encoding="utf-8")
            self.assertIn("exactly once", self.verify(catalog, csv_root))
            self.assertIn("rewrote", self.snapshot(root / "migration" / "objects", catalog))
            canonical = catalog.read_bytes()
            self.assertIn("catalog unchanged", self.snapshot(root / "migration" / "objects", catalog))
            self.assertEqual(catalog.read_bytes(), canonical)
            self.assert_upgraded(catalog, csv_root, self.csv_bytes(csv_root))

    def test_changed_entries_or_settings_still_need_force(self):
        with tempfile.TemporaryDirectory() as directory:
            root = self.make_root(directory)
            catalog, _, _ = self.catalog_and_csvs(root)
            self.legacy(catalog, str(root / "migration" / "objects"))
            objects = root / "migration" / "objects"
            with self.assertRaisesRegex(ValueError, "objects changed"):
                self.run_cmd(catalog_contract.snapshot, objects=objects, kind=["scripts"],
                             output=catalog, force=False, batch_size=2)
            CatalogContractTests.write_index(None, objects, self.ROWS[:2])
            with self.assertRaisesRegex(ValueError, "objects changed"):
                self.snapshot(objects, catalog)
            self.assertEqual(json.loads(catalog.read_text(encoding="utf-8"))["format_version"], 2)

    def test_unsupported_version_is_named(self):
        with tempfile.TemporaryDirectory() as directory:
            root = self.make_root(directory)
            catalog, csv_root, _ = self.catalog_and_csvs(root)
            data = json.loads(catalog.read_text(encoding="utf-8"))
            data["format_version"] = 1
            catalog.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "unsupported catalog format 1"):
                self.verify(catalog, csv_root)
            with self.assertRaisesRegex(ValueError, "unsupported catalog format 1"):
                self.snapshot(root / "migration" / "objects", catalog)

    def test_assign_from_the_root_stores_a_root_relative_catalog(self):
        with tempfile.TemporaryDirectory() as directory:
            root = self.make_root(directory)
            self.catalog_and_csvs(root)
            with working_folder(root):
                rel_catalog = Path("migration/explorers/scripts/catalog.json")
                self.run_cmd(catalog_contract.assign, catalog=[rel_catalog], agents=2,
                             output=Path("migration/explorers/assignments"))
                tsvs = sorted(Path("migration/explorers/assignments").glob("agent-*.tsv"))
                for tsv in tsvs:
                    with tsv.open(newline="", encoding="utf-8") as handle:
                        rows = list(csv.DictReader(handle, delimiter="\t"))
                    self.assertTrue(rows)
                    self.assertEqual({r["catalog"] for r in rows}, {rel_catalog.as_posix()})
                    for name in {r["catalog"] for r in rows}:
                        self.assertIn("exactly once", self.verify(
                            Path(name), Path("migration/explorers/scripts/csv"), assignment=tsv))
            self.assertNotIn(directory, "".join(t.read_text(encoding="utf-8") for t in
                                                (root / "migration/explorers/assignments").glob("*.tsv")))


class SeveralCatalogsTests(unittest.TestCase):
    """verify and assign with more than one explorer, through the command line."""

    KINDS = {"layouts": 2, "scripts": 3, "tables": 1, "value-lists": 1}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "repo"
        (self.root / "migration").mkdir(parents=True)
        rows = [("A.fmp12", kind, str(n), f"Item{n}", f"Folder{n}", f"A.fmp12/{kind}/{n}-Item{n}.txt")
                for kind, count in self.KINDS.items() for n in range(count)]
        CatalogContractTests.write_index(None, self.root / "migration" / "objects", rows)
        for kind in self.KINDS:
            self.ok("snapshot", "--objects", "migration/objects", "--kind", kind,
                    "--output", self.catalog(kind))
            data = json.loads((self.root / self.catalog(kind)).read_text(encoding="utf-8"))
            CatalogContractTests.write_csvs(None, (self.root / self.catalog(kind)).parent, data["entries"])

    def catalog(self, kind):
        return f"migration/explorers/{kind}/catalog.json"

    def csv_files(self, kind):
        return sorted((self.root / f"migration/explorers/{kind}/csv").rglob("*.csv"))

    def catalogs(self, *kinds):
        return [arg for kind in kinds for arg in ("--catalog", self.catalog(kind))]

    def run_cli(self, *args, cwd=None):
        return subprocess.run([sys.executable, str(ROOT / "scripts" / "catalog_contract.py"), *args],
                              cwd=cwd or self.root, capture_output=True, text=True)

    def ok(self, *args, **kwargs):
        run = self.run_cli(*args, **kwargs)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        return run.stdout

    def fails(self, *args):
        run = self.run_cli(*args)
        self.assertNotEqual(run.returncode, 0, run.stdout)
        return run.stderr

    def write_tsv(self, *kinds):
        """One agent's TSV with every batch of these explorers."""
        lines = ["catalog\toutput_file\tsource_id\tlines"]
        for kind in kinds:
            data = json.loads((self.root / self.catalog(kind)).read_text(encoding="utf-8"))
            lines += [f"{self.catalog(kind)}\t{e['output_file']}\t{e['source_id']}\t{e['lines']}"
                      for e in data["entries"]]
        (self.root / "mixed.tsv").write_text("\n".join(lines) + "\n", encoding="utf-8")
        return "mixed.tsv"

    def test_verify_checks_every_repeated_catalog(self):
        both = self.catalogs("layouts", "scripts")
        out = self.ok("verify", *both)
        self.assertIn(f"{self.catalog('layouts')}: catalog coverage verified: 2 objects", out)
        self.assertIn(f"{self.catalog('scripts')}: catalog coverage verified: 3 objects", out)
        self.csv_files("layouts")[0].unlink()  # the first catalog, which argparse used to drop
        run = self.run_cli("verify", *both)
        self.assertEqual(run.returncode, 1)
        self.assertIn(f"ERROR: {self.catalog('layouts')}: classification coverage failed", run.stderr)
        self.assertIn("1 of 2 catalogs failed", run.stderr)
        self.assertIn(f"{self.catalog('scripts')}: catalog coverage verified", run.stdout)

    def test_verify_refuses_one_csv_root_for_several_catalogs(self):
        root = ["--csv-root", "migration/explorers/scripts/csv"]
        self.assertIn("--csv-root holds the CSVs of one catalog",
                      self.fails("verify", *self.catalogs("layouts", "scripts"), *root))
        self.assertIn("--csv-root holds the CSVs of one catalog",
                      self.fails("verify", "--assignment", self.write_tsv("layouts", "scripts"), *root))

    def test_verify_refuses_a_repeated_csv_root_or_assignment(self):
        tsv = self.write_tsv("scripts")
        for option in (["--csv-root", "a"], ["--assignment", tsv]):
            with self.subTest(option=option[0]):
                self.assertIn(f"{option[0]} may be given only once",
                              self.fails("verify", *self.catalogs("scripts"), *option, *option))

    def test_verify_one_catalog_with_or_without_its_csv_root(self):
        expected = "catalog coverage verified: 3 objects exactly once\n"
        one = self.catalogs("scripts")
        self.assertEqual(self.ok("verify", *one), expected)
        self.assertEqual(self.ok("verify", *one, "--csv-root", "migration/explorers/scripts/csv"), expected)
        self.assertEqual(self.ok("verify", *one, *one), expected)
        self.assertIn("verify needs --catalog, --assignment or both", self.fails("verify"))

    def test_verify_a_mixed_assignment_in_one_command(self):
        tsv = self.write_tsv("layouts", "scripts")
        out = self.ok("verify", "--assignment", tsv)
        self.assertEqual(out.count("exactly once"), 2, out)
        self.csv_files("scripts")[0].unlink()
        self.assertIn(f"ERROR: {self.catalog('scripts')}", self.fails("verify", "--assignment", tsv))

    def test_verify_one_catalog_of_a_mixed_assignment_names_the_rest(self):
        tsv = self.write_tsv("layouts", "scripts")
        out = self.ok("verify", *self.catalogs("scripts"), "--assignment", tsv)
        self.assertIn("3 objects exactly once", out)
        self.assertRegex(out, rf"note: 2 batch.*not checked: {self.catalog('layouts')};")

    def test_verify_an_assignment_from_another_folder_names_the_root(self):
        tsv = str(self.root / self.write_tsv("layouts", "scripts"))
        catalog = str(self.root / self.catalog("scripts"))
        self.assertIn("3 objects exactly once", self.ok("verify", "--catalog", catalog, "--assignment", tsv))
        for args in (["--assignment", tsv], ["--catalog", catalog, "--assignment", tsv]):
            with self.subTest(args=args):
                run = self.run_cli("verify", *args, cwd=self.tmp.name)
                self.assertEqual(run.returncode, 1, run.stdout)
                self.assertIn("run verify from the root of the migration repository", run.stderr)

    def test_verify_does_not_credit_a_catalog_with_batches_of_another(self):
        # The same kind and batch names, but other objects.
        CatalogContractTests.write_index(None, self.root / "migration" / "other", [
            ("A.fmp12", "scripts", str(n), "Other", f"Folder{n}", f"A.fmp12/scripts/{n}-Other.txt")
            for n in range(3)])
        self.ok("snapshot", "--objects", "migration/other", "--kind", "scripts",
                "--output", self.catalog("other-scripts"))
        folder = (self.root / self.catalog("other-scripts")).parent
        entries = json.loads((folder / "catalog.json").read_text(encoding="utf-8"))["entries"]
        CatalogContractTests.write_csvs(None, folder, entries)
        tsv = self.write_tsv("scripts")
        self.ok("verify", *self.catalogs("scripts"), "--assignment", tsv)
        self.assertIn("has no batches of", self.fails(
            "verify", *self.catalogs("other-scripts"), "--assignment", tsv))
        out = self.ok("verify", *self.catalogs("other-scripts"),
                      "--assignment", self.write_tsv("scripts", "other-scripts"))
        self.assertIn(f"not checked: {self.catalog('scripts')};", out)

    def test_verify_fails_when_the_assignment_does_not_fit_the_catalog(self):
        tsv = self.write_tsv("scripts")
        self.assertIn("has no batches of", self.fails(
            "verify", *self.catalogs("layouts"), "--assignment", tsv))
        path = self.root / tsv
        path.write_text(path.read_text(encoding="utf-8").replace("-001.csv", "-009.csv"), encoding="utf-8")
        self.assertIn("run assign again", self.fails("verify", "--assignment", tsv))

    def assign(self, agents, *kinds):
        return ["assign", "--agents", str(agents), "--output", "out", *self.catalogs(*kinds)]

    def assigned(self):
        """Per agent TSV: the explorers in it. Every batch must be in one TSV only."""
        result, seen = {}, []
        for tsv in sorted((self.root / "out").iterdir()):
            with tsv.open(newline="", encoding="utf-8") as handle:
                rows = list(csv.DictReader(handle, delimiter="\t"))
            result[tsv.name] = sorted({row["catalog"].split("/")[2] for row in rows})
            seen += sorted({(row["catalog"], row["output_file"]) for row in rows})
        self.assertEqual(len(seen), len(set(seen)))
        return result, len(seen)

    def test_assign_keeps_one_explorer_per_agent(self):
        for agents in (4, 5, 6):
            with self.subTest(agents=agents):
                shutil.rmtree(self.root / "out", ignore_errors=True)
                self.ok(*self.assign(agents, *self.KINDS))
                result, batches = self.assigned()
                self.assertEqual((len(result), batches), (agents, 7))
                for name, explorers in result.items():
                    self.assertEqual(len(explorers), 1, result)
                    self.assertTrue(name.endswith(f"-{explorers[0]}.tsv"), name)
        self.assertEqual(list(result), [
            "agent-01-layouts.tsv", "agent-02-layouts.tsv", "agent-03-scripts.tsv",
            "agent-04-scripts.tsv", "agent-05-tables.tsv", "agent-06-value-lists.tsv"])

    def test_assign_packs_whole_explorers_heaviest_first_when_agents_are_few(self):
        out = self.ok(*self.assign(3, *self.KINDS))
        result, batches = self.assigned()
        self.assertEqual(batches, 7)
        self.assertEqual(result, {"agent-01-scripts.tsv": ["scripts"], "agent-02-layouts.tsv": ["layouts"],
                                  "agent-03-mixed.tsv": ["tables", "value-lists"]})
        self.assertIn("use --agents 4 or more", out)
        self.assertEqual(self.ok("verify", "--assignment", "out/agent-03-mixed.tsv").count("exactly once"), 2)

    def test_assign_calls_two_catalogs_in_folders_of_one_name_mixed(self):
        other = "migration/more/scripts/catalog.json"
        self.ok("snapshot", "--objects", "migration/objects", "--kind", "tables", "--output", other)
        self.ok(*self.assign(1, "scripts"), "--catalog", other)
        self.assertEqual(list(self.assigned()[0]), ["agent-01-mixed.tsv"])

    def test_assign_one_catalog_keeps_its_file_names(self):
        self.ok(*self.assign(2, "scripts"))
        self.assertEqual(list(self.assigned()[0]), ["agent-01.tsv", "agent-02.tsv"])

    def test_assign_writes_no_empty_file_and_counts_a_repeated_catalog_once(self):
        out = self.ok(*self.assign(9, "scripts", "scripts"))
        result, batches = self.assigned()
        self.assertEqual((len(result), batches), (3, 3))
        self.assertIn("3 of 9 agents used", out)
        self.assertIn("--agents must be 1 or more", self.fails(*self.assign(0, "scripts")))

    def test_assign_does_not_replace_another_assignment_unasked(self):
        self.ok(*self.assign(3, "scripts"))
        keep = self.root / "out" / "agent-notes.tsv"
        keep.write_text("mine\n", encoding="utf-8")
        before = {p.name: p.read_bytes() for p in (self.root / "out").iterdir()}
        self.assertIn("assignment unchanged", self.ok(*self.assign(3, "scripts")))
        for other in (self.assign(1, "layouts"), self.assign(4, *self.KINDS)):
            error = self.fails(*other)
            self.assertIn("agent-01.tsv, agent-02.tsv, agent-03.tsv", error)
            self.assertIn("--force", error)
            self.assertEqual({p.name: p.read_bytes() for p in (self.root / "out").iterdir()}, before)
        out = self.ok(*self.assign(1, "layouts"), "--force")
        self.assertEqual(out.count("deleted "), 3)
        self.assertEqual(sorted(p.name for p in (self.root / "out").iterdir()),
                         ["agent-01.tsv", "agent-notes.tsv"])

    def test_assign_force_deletes_only_assignment_files(self):
        self.ok(*self.assign(2, "scripts", "layouts"))
        notes = self.root / "out" / "agent-01-notes.tsv"
        notes.write_text("note\tvalue\nkeep\tme\n", encoding="utf-8")
        out = self.ok(*self.assign(1, "layouts"), "--force")
        self.assertEqual(out.count("deleted "), 2, out)
        self.assertEqual(notes.read_text(encoding="utf-8"), "note\tvalue\nkeep\tme\n")
        self.assertEqual(sorted(p.name for p in (self.root / "out").iterdir()),
                         ["agent-01-notes.tsv", "agent-01.tsv"])

    def test_assign_refuses_a_name_taken_by_another_file(self):
        self.ok(*self.assign(1, "scripts"))
        (self.root / "out" / "agent-02-scripts.tsv").write_text("note\n", encoding="utf-8")
        before = {p.name: p.read_bytes() for p in (self.root / "out").iterdir()}
        for force in ([], ["--force"]):
            with self.subTest(force=force):
                self.assertIn("agent-02-scripts.tsv, which assign did not write",
                              self.fails(*self.assign(2, "layouts", "scripts"), *force))
                self.assertEqual({p.name: p.read_bytes() for p in (self.root / "out").iterdir()}, before)

    def test_assign_refuses_a_symlink_at_a_target_name_before_it_deletes(self):
        self.ok(*self.assign(2, "scripts", "layouts"))
        out, target = self.root / "out", self.root / "elsewhere.tsv"
        before = {p.name: p.read_bytes() for p in out.iterdir()}
        link = out / "agent-01.tsv"
        try:
            link.symlink_to(target)
        except OSError as error:
            self.skipTest(f"no symlinks here: {error}")
        # First dangling, then to a real assignment outside the folder.
        for content in (None, before["agent-01-scripts.tsv"]):
            if content is not None:
                target.write_bytes(content)
            for force in ([], ["--force"]):
                with self.subTest(dangling=content is None, force=force):
                    self.assertIn("agent-01.tsv, which assign did not write",
                                  self.fails(*self.assign(1, "layouts"), *force))
                    self.assertTrue(link.is_symlink())
                    self.assertEqual(target.read_bytes() if target.exists() else None, content)
                    self.assertEqual({p.name: p.read_bytes() for p in out.iterdir() if p != link}, before)


class GuidanceRegressionTests(unittest.TestCase):
    def read_scope(self):
        paths = [ROOT / "SKILL.md"]
        paths.extend(sorted((ROOT / "workflows").glob("*.md")))
        paths.extend(
            path
            for path in sorted((ROOT / "reference").glob("*.md"))
            if path.name != "ddr-xml-reference.md"
        )
        paths.extend(sorted((ROOT / "templates").glob("*")))
        return "\n".join(path.read_text(encoding="utf-8") for path in paths)

    def test_frontmatter_contains_only_supported_keys(self):
        text = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        frontmatter = text.split("---", 2)[1]
        keys = [line.split(":", 1)[0] for line in frontmatter.splitlines() if ":" in line]
        self.assertEqual(keys, ["name", "description"])

    def test_positional_resume_and_imagined_tokens_do_not_return(self):
        text = self.read_scope()
        banned = [
            "next_idx = max(done_indices)",
            "field_type') == 'Container'",
            "format_actions,category",
            "create CRUD endpoints for each real table",
            "Spot-check 10 random records",
            "single-value variable shared across sessions",
            "UPDATE table SET field = value` (no WHERE)",
            "Any script attached to a script trigger",
            "custom functions are almost always",
            "framework 2025",
            "`GreaterThanOrEqual`,",  # the DDR writes GreaterThanOrEqualTo
            "`LessThanOrEqual`,",
            "cut -f1,2 objects/index.tsv",  # counts the header row
            "cut -f2 \"$OBJECTS/index.tsv\"",
            "grep -rl 'cf:<name>' \"$OBJECTS\"`",  # custom functions are file-local
            "grep -rl 'cf:TaxFor' \"$OBJECTS\" ",
            "`StrictValidation` alone",  # validates nothing without a rule
            '"$OBJECTS/<file>"',  # the file column is not the folder name
            "option lines; use them.",  # not with Restore state=False
        ]
        for phrase in banned:
            self.assertNotIn(phrase, text)

    def test_guidance_reads_object_files_not_json_specs(self):
        text = self.read_scope()
        self.assertNotRegex(text, r"\b\d\d_[a-z_]+\.json")
        self.assertNotIn("parse_ddr.py", (ROOT / "SKILL.md").read_text(encoding="utf-8"))
        for phrase in ["alarming", "suspicious", "surprising", "spot-check", "spot check"]:
            self.assertNotIn(phrase, text.lower())

    def test_every_exploded_kind_has_an_explorer(self):
        explode = load_script("explode_ddr.py")
        workflows = "\n".join(p.read_text(encoding="utf-8") for p in (ROOT / "workflows").glob("*.md"))
        skill = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        for kind in set(explode.CATALOG_KIND.values()) | {"relationships", "file"}:
            self.assertIn(f"--kind {kind}", workflows, kind)
        for path in (ROOT / "workflows").glob("*.md"):
            self.assertIn(f"workflows/{path.name}", skill)

    def test_repaired_high_risk_contracts_are_required(self):
        skill = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        business = (ROOT / "templates" / "07_business_logic.md").read_text(encoding="utf-8")
        auth = (ROOT / "templates" / "08_auth_roles.md").read_text(encoding="utf-8")
        ui = (ROOT / "templates" / "06_ui_spec.md").read_text(encoding="utf-8")
        for phrase in ["explode_ddr.py", "catalog_contract.py"]:
            self.assertIn(phrase, skill)
        for phrase in [
            "Calculated fields",
            "Custom functions",
            "Conditional formatting",
            "Hide-object rules",
            "Security predicates",
        ]:
            self.assertIn(phrase, business)
        for phrase in [
            "Entity operation matrix",
            "Record-level policies",
            "Field-level policies",
            "Negative authorization tests",
            "service principals",
        ]:
            self.assertIn(phrase, auth)
        self.assertIn("inventory-only / behavior-ready / implementation-ready", ui)

    def test_all_audit_remediations_remain_explicit(self):
        required = {
            "SKILL.md": [
                "Every graph `fk_candidate` of `needs-profile`", "Every `auto-serial` in a table's `logic`",
            ],
            "workflows/fm-script-explorer.md": [
                "--kind scripts", "Choose by effect, not by name or folder",
                "prints `ref=external` and no `in=`", "drop hits on `Script id=` lines",
                "`Restore state=True`",
            ],
            "workflows/fm-table-explorer.md": ["--kind tables", "logic_count", "Binary"],
            "workflows/fm-layout-explorer.md": [
                "--kind layouts", "HideCondition", "ConditionalFormatting", "ToolTip", "FilterCalc",
                "It does not grant access",
            ],
            "workflows/fm-graph-explorer.md": [
                "--kind relationships", "fk_candidate", "`chain`: the occurrence has no other use",
                "`script-context`: named in a script step",
            ],
            "workflows/fm-security-explorer.md": ["--kind privilege-sets", "--kind extended-privileges"],
            "reference/explorer-contract.md": [
                "Do not judge whether the client's logic is correct", "`<file-dir>` is the file's folder",
            ],
            "reference/business-logic-detection.md": [
                "fn:ExecuteSQL",
                "never exclusion filters",
                "generic utility",
            ],
            "reference/script-translation-patterns.md": [
                "current found set",
                "never emit an unqualified `UPDATE`",
                "Categorize by ownership, not invocation",
                "It is not evidence of an inbound webhook",
            ],
            "reference/filemaker-concepts.md": [
                "independently for each client/session",
                "DDR exposes no password/hash",
                "validation can vary by timing",
            ],
            "reference/tech-stack-decision-matrix.md": [
                "established repository",
                "Authentication is not authorization",
                "current year/date",
            ],
            "templates/01_discovery_answers.md": ["| Default assumed | Who can decide | Increment that waits |"],
            "templates/03_migration_plan.md": [
                "Per-column null/distinct/min/max/length/domain",
                "Stable-value hashes",
                "Rejected/changed rows",
            ],
            "templates/05_api_design.md": [
                "Do not create CRUD endpoints for every",
                "Default deny",
                "DDR contains no password or password hash",
            ],
            "templates/07_business_logic.md": [
                "Every source identity (an object file",
                "A script-only document is incomplete",
            ],
            "templates/08_auth_roles.md": [
                "Default deny",
                "Field-level policies",
                "service principals",
                "Negative authorization tests",
            ],
        }
        for relative, phrases in required.items():
            text = (ROOT / relative).read_text(encoding="utf-8")
            for phrase in phrases:
                self.assertIn(phrase, text, f"missing {phrase!r} from {relative}")

        auth = (ROOT / "templates" / "08_auth_roles.md").read_text(encoding="utf-8")
        self.assertNotIn("record.assigned_to", auth)


POLICY = "The raw DDR stays out of git; the parsed objects (`migration/objects/`) are committed."


class CommitPolicyGuidanceTests(unittest.TestCase):
    """The skill, the READMEs, the contract, the workflows and the templates teach one commit
    policy and root-relative paths, so that agents write no machine path into a file."""

    def read(self, relative):
        return (ROOT / relative).read_text(encoding="utf-8")

    def test_one_policy_in_skill_readme_and_runbook(self):
        for relative in ("SKILL.md", "README.md", "templates/03_migration_plan.md"):
            self.assertIn(POLICY, self.read(relative), relative)
        self.assertIn("DDR の元データは git に入れません。分解したオブジェクト (`migration/objects/`) はコミットします。",
                      self.read("README.ja.md"))
        for relative in ("SKILL.md", "README.md", "README.ja.md", "templates/03_migration_plan.md"):
            text = self.read(relative)
            for stricter in ("Keep both out of version control", "どちらもバージョン管理に入れない",
                             "Never commit raw DDR exports", "private repository", "client data",
                             "クライアントのデータ", "ignored staging", "private staging"):
                self.assertNotIn(stricter, text, relative)

    def test_paths_are_root_relative_and_skill_dir_stays_on_the_machine(self):
        skill = self.read("SKILL.md")
        contract = self.read("reference/explorer-contract.md")
        self.assertIn('RAW_DIR="filemaker-source/ddr"', skill)
        self.assertIn('OUT_DIR="migration"', skill)
        self.assertIn("Run every command from the root of the migration repository", skill)
        self.assertIn("Never write its expanded value", skill)
        self.assertIn("Run every command from the root of the migration repository", contract)
        self.assertIn("from the same repository root that `assign` ran from", contract)
        for path in [ROOT / "SKILL.md", ROOT / "reference" / "explorer-contract.md",
                     *sorted((ROOT / "workflows").glob("*.md"))]:
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("/path/to/", text, path.name)
            if path.parent.name == "workflows":
                self.assertIn("run its commands from the migration repository root", text, path.name)
        self.assertNotIn("Copy FileMaker names, ids and paths", skill)
        self.assertIn("write its file name (`Data.fmp12`)", skill)

    def test_artifacts_cite_relative_paths_and_no_account_details(self):
        self.assertNotIn("(folder, date", self.read("templates/00_app_summary.md"))
        self.assertIn("--   objects: objects/index.tsv", self.read("templates/04_database_schema.sql"))
        self.assertIn("relative link to a reviewed image", self.read("templates/06_ui_spec.md"))
        self.assertIn("do not copy people's names or e-mail addresses", self.read("templates/08_auth_roles.md"))
        self.assertIn("with no home folder, user or host name", self.read("templates/03_migration_plan.md"))
        self.assertIn("not the folder, volume or host path", self.read("workflows/fm-file-explorer.md"))
        self.assertIn("Keep them in the identity columns", self.read("workflows/fm-security-explorer.md"))

    def test_skill_has_the_commit_gate_and_the_publication_review(self):
        skill = self.read("SKILL.md")
        for phrase in ("## Before you commit, and before you publish",
                       'python3 "$SKILL_DIR/scripts/leak_scan.py" --staged',
                       "templates/migration.gitignore", ".git/hooks/pre-commit", ".leak-scan-allow",
                       "objects/*/accounts/", "explorers/security/csv/", "screenshots",
                       "`leak_scan.py --staged` exits 0 for each commit"):
            self.assertIn(phrase, skill)


@unittest.skipUnless(shutil.which("git"), "git is not installed")
class MigrationRootTests(unittest.TestCase):
    """A migration repository set up as SKILL.md says: the ignore template, explode, snapshot,
    assign and the verify loop run from its root, and nothing it writes holds a machine path."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "repo"
        self.root.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        shutil.copy(ROOT / "templates" / "migration.gitignore", self.root / ".gitignore")

    def tearDown(self):
        self.tmp.cleanup()

    def run_py(self, script, *args):
        run = subprocess.run([sys.executable, str(ROOT / "scripts" / script), *args],
                             cwd=self.root, capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        return run.stdout

    def ignored(self, relative):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        if not relative.endswith("/"):
            path.write_text("x\n", encoding="utf-8")
        run = subprocess.run(["git", "check-ignore", "-q", relative], cwd=self.root)
        return run.returncode == 0

    def test_ignore_template_lists_the_raw_ddr_and_machine_files_only(self):
        text = (ROOT / "templates" / "migration.gitignore").read_text(encoding="utf-8")
        rules = [line for line in text.splitlines() if line and not line.startswith("#")]
        self.assertEqual(rules, ["filemaker-source/ddr/", ".DS_Store", "Thumbs.db"])

    def test_ignore_template_keeps_only_the_raw_ddr_and_machine_files_out(self):
        for relative in ("filemaker-source/ddr/Mini.xml", "filemaker-source/ddr/Summary.xml",
                         ".DS_Store", "migration/Thumbs.db"):
            with self.subTest(ignored=relative):
                self.assertTrue(self.ignored(relative))
        for relative in ("migration/objects/Mini.fmp12/scripts/1-Open.txt", "migration/objects/index.tsv",
                         "migration/objects/LEGEND.md", "migration/objects/unresolved.tsv",
                         "migration/explorers/scripts/catalog.json",
                         "migration/explorers/scripts/csv/scripts/Mini.fmp12--0a1b2c3d/_root-001.csv",
                         "migration/explorers/assignments/agent-01.tsv", "migration/plan/00_app_summary.md",
                         "migration/data/export-manifest.csv", "migration/specs/00_topology.json",
                         "filemaker-source/saxml/Mini.xml", "filemaker-source/Mini.fmp12",
                         "filemaker-source/exports/2026-01-02/Stocktakes.csv",
                         "filemaker-source/containers/1/photo.jpg"):
            with self.subTest(tracked=relative):
                self.assertFalse(self.ignored(relative))

    def test_workflow_commands_from_the_root_write_no_machine_path(self):
        raw = self.root / "filemaker-source" / "ddr"
        raw.mkdir(parents=True)
        shutil.copy(ROOT / "tests" / "fixtures" / "mini_ddr.xml", raw / "Mini.xml")
        self.run_py("explode_ddr.py", "filemaker-source/ddr", "migration/objects")
        catalogs = []
        for name, kinds in (("scripts", ["scripts"]), ("security", ["privilege-sets", "accounts"])):
            catalog = f"migration/explorers/{name}/catalog.json"
            args = ["snapshot", "--objects", "migration/objects", "--output", catalog]
            for kind in kinds:
                args += ["--kind", kind]
            self.run_py("catalog_contract.py", *args)
            data = json.loads((self.root / catalog).read_text(encoding="utf-8"))
            self.assertEqual(data["objects"], "../../objects")
            CatalogContractTests.write_csvs(None, (self.root / catalog).parent, data["entries"])
            catalogs.append(catalog)
        args = ["assign", "--agents", "2", "--output", "migration/explorers/assignments"]
        for catalog in catalogs:
            args += ["--catalog", catalog]
        self.run_py("catalog_contract.py", *args)
        for tsv in sorted((self.root / "migration/explorers/assignments").glob("*.tsv")):
            with tsv.open(newline="", encoding="utf-8") as handle:
                names = {row["catalog"] for row in csv.DictReader(handle, delimiter="\t")}
            self.assertTrue(names <= set(catalogs), names)
            # An agent's check, then an explorer's, as in reference/explorer-contract.md.
            out = self.run_py("catalog_contract.py", "verify",
                              "--assignment", str(tsv.relative_to(self.root)))
            self.assertEqual(out.count("exactly once"), len(names), out)
        for catalog in catalogs:
            self.run_py("catalog_contract.py", "verify", "--catalog", catalog)
        self.run_py("parse_ddr.py", "filemaker-source/ddr", "migration/specs")  # as documented
        written = "\n".join(p.read_text(encoding="utf-8") for p in (self.root / "migration").rglob("*")
                            if p.is_file())
        for machine in {str(self.root), str(self.root.resolve()), str(Path.home()), str(ROOT)}:
            self.assertNotIn(machine, written)
        subprocess.run(["git", "add", "-A"], cwd=self.root, check=True)
        out = self.run_py("leak_scan.py", "--staged")
        self.assertIn("0 finding(s)", out)
        staged = subprocess.run(["git", "diff", "--cached", "--name-only"], cwd=self.root,
                                capture_output=True, text=True, check=True).stdout
        self.assertNotIn("filemaker-source/", staged)
        self.assertIn("migration/objects/Mini.fmp12/accounts/2-fixture_account.txt", staged)
        self.assertIn("migration/specs/00_topology.json", staged)

if __name__ == "__main__":
    unittest.main()
