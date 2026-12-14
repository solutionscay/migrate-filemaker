import argparse
import contextlib
import csv
import importlib.util
import io
import json
import os
import shutil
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
            return catalog_contract.verify(argparse.Namespace(catalog=catalog, csv_root=csv_root))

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
        return self.run_cmd(catalog_contract.verify, catalog=catalog, csv_root=csv_root,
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
                    for name in {r["catalog"] for r in rows}:  # the verify loop of the contract
                        self.assertIn("exactly once", self.verify(
                            Path(name), Path("migration/explorers/scripts/csv"), assignment=tsv))
            self.assertNotIn(directory, "".join(t.read_text(encoding="utf-8") for t in
                                                (root / "migration/explorers/assignments").glob("*.tsv")))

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
            "workflows/fm-graph-explorer.md": ["--kind relationships", "fk_candidate"],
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


if __name__ == "__main__":
    unittest.main()
