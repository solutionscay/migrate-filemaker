import contextlib
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import prefill  # noqa: E402
from explode_ddr import STEP_TEXT_NOTE, Exploder  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "prefill"
FRONT = "objects/Front.fmp12"


class PrefillTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.folder.cleanup)
        cls.objects = Path(cls.folder.name) / "objects"
        with contextlib.redirect_stdout(io.StringIO()):
            exploder = Exploder(str(cls.objects))
            list(exploder.explode([str(p) for p in sorted(FIXTURE.glob("*.xml"))]))
            exploder.write_index()
        cls.data = prefill.build(cls.objects)

    def script(self, key):
        return self.data["scripts"][key]

    def test_calls_have_the_step_the_data_source_and_the_timer_interval(self):
        self.assertEqual(self.script("Front.fmp12/scripts/1")["calls"].split("\n"), [
            "Front.fmp12/scripts/2 (step 1)",
            "Back.fmp12/scripts/2 (step 2, data source Backend Link)",
            "Front.fmp12/scripts/3 (OnTimer step 3, interval .5)",
            "Front.fmp12/scripts/3 (step 16)",
        ])
        self.assertEqual(self.script("Front.fmp12/scripts/5")["calls"], "none")

    def test_a_call_that_does_not_resolve_is_marked(self):
        self.assertEqual(self.script("Front.fmp12/scripts/2")["calls"].split("\n"), [
            # The path list is `file:Back $$BackPath`.
            "Back.fmp12/scripts/3 (step 1, data source Back By Variable)",
            "unresolved: scripts/5 (step 2, data source Only Variable, ref=external)",
            "unresolved: scripts/99 (step 3, ref=missing)",
        ])

    def test_callers_do_not_mix_files_that_share_ids_and_names(self):
        callers = {key: entry["callers"].split("\n") for key, entry in self.data["scripts"].items()}
        self.assertEqual(callers, {
            "Front.fmp12/scripts/1": [f"{FRONT}/custom-menus/20-File_Menu.txt",
                                      f"{FRONT}/file/0-options.txt"],
            "Front.fmp12/scripts/2": [f"{FRONT}/scripts/1-Start.txt"],
            "Front.fmp12/scripts/3": [f"{FRONT}/layouts/5-Invoice.txt", f"{FRONT}/scripts/1-Start.txt"],
            "Front.fmp12/scripts/4": [f"{FRONT}/layouts/5-Invoice.txt (dead code)",
                                      f"{FRONT}/scripts/1-Start.txt (dead code)"],
            "Front.fmp12/scripts/5": ["none found"],
            "Back.fmp12/scripts/1": ["none found (in Scripts menu)"],
            "Back.fmp12/scripts/2": [f"{FRONT}/layouts/5-Invoice.txt", f"{FRONT}/scripts/1-Start.txt"],
            "Back.fmp12/scripts/3": [f"{FRONT}/scripts/2-Shared_Name.txt"],
            "Back.fmp12/scripts/4": ["none found"],
            "Back.fmp12/scripts/5": ["none found"],
        })

    def test_caller_refs_name_the_step_button_and_trigger(self):
        self.assertEqual(self.script("Front.fmp12/scripts/3")["caller_refs"], [
            f"{FRONT}/layouts/5-Invoice.txt (trigger OnRecordLoad)",
            f"{FRONT}/layouts/5-Invoice.txt (Field key 2, trigger OnObjectModify)",
            f"{FRONT}/scripts/1-Start.txt (OnTimer step 3, interval .5)",
            f"{FRONT}/scripts/1-Start.txt (step 11, disabled)",
            f"{FRONT}/scripts/1-Start.txt (step 16)",
        ])
        self.assertIn(f"{FRONT}/layouts/5-Invoice.txt (Button key 6)",
                      self.script("Back.fmp12/scripts/2")["caller_refs"])
        self.assertEqual(self.script("Front.fmp12/scripts/1")["caller_refs"], [
            f"{FRONT}/custom-menus/20-File_Menu.txt (menu item)",
            f"{FRONT}/file/0-options.txt (trigger OnFirstWindowOpen)",
        ])

    def test_external_skips_comments_strings_and_steps_that_never_run(self):
        self.assertEqual(self.script("Front.fmp12/scripts/1")["external"].split("\n"), [
            "ExecuteSQL (step 6)", "MBS (step 8)", "<Function Missing> (step 8)",
            "Insert from URL (step 9)", "Perform Script on Server (step 16)",
        ])
        self.assertEqual(self.script("Back.fmp12/scripts/5")["external"], "Export Records (step 1)")

    def test_check_lists_what_an_explorer_must_settle(self):
        self.assertEqual(self.script("Front.fmp12/scripts/1")["check"], [
            "never runs (disabled), not in calls: Front.fmp12/scripts/3 (step 11)",
            "never runs (after Exit Script step 13), not in calls: Front.fmp12/scripts/4 (step 14)",
            "never runs (after Exit Script step 17), not in calls: Front.fmp12/scripts/4 (step 18)",
            "never runs (after Exit Script step 17), not in external: Open URL (step 19)",
        ])
        self.assertEqual(self.script("Front.fmp12/scripts/2")["check"], ["Perform Script by name (step 4)"])
        self.assertEqual(self.script("Back.fmp12/scripts/5")["check"], [
            f"possible caller: {FRONT}/scripts/2-Shared_Name.txt (step 2, data source Only Variable) "
            "names this script through an unresolved data source"])

    def test_layout_tells_portal_from_lookup_occurrences(self):
        entry = self.data["layouts"]["Front.fmp12/layouts/5"]
        self.assertEqual(entry["layout_to"], "Invoices")
        self.assertEqual(entry["portal_tos"], ["Lines", "Line Products"])
        self.assertEqual(entry["lookup_tos"], ["Customers", "Payments"])

    def test_entries_carry_the_identity_of_the_index(self):
        rows = {row["path"]: row["sha256"] for row in prefill.read_index(self.objects)
                if row["kind"] in ("scripts", "layouts")}
        entries = [*self.data["scripts"].values(), *self.data["layouts"].values()]
        self.assertEqual({e["source_id"]: e["source_hash"] for e in entries}, rows)

    def dead(self, *steps):
        parsed = prefill.script_steps(
            f"{n:>4} {'// ' if step.startswith('//') else '   '}{step.lstrip('/')}"
            for n, step in enumerate(steps, 1))
        prefill.mark_dead(parsed)
        return [step["n"] for step in parsed if step["dead"]]

    def test_never_run_follows_the_blocks(self):
        self.assertEqual(self.dead("If [ 1 ]", "Exit Script [  ]", "Beep", "Else", "Beep", "End If", "Beep"), [3])
        self.assertEqual(self.dead("Loop", "Halt Script", "If [ 1 ]", "Beep", "End If", "End Loop", "Beep"),
                         [3, 4, 5])
        self.assertEqual(self.dead("//Exit Script [  ]", "Beep"), [1])
        # A disabled End If: the blocks are not known, so only disabled steps are dead.
        self.assertEqual(self.dead("If [ 1 ]", "Exit Script [  ]", "//End If", "Beep"), [3])

    def test_names_with_quotes_and_both_scripts_of_a_callback_step(self):
        lines = ['   1    Perform Script on Server with Callback [ “Say "hi" in=x now”; Callback: <unknown> ]',
                 '        Script id=7 name="Say "hi" in=x now" in=Back.fmp12',
                 "        Script id=8 ref=external"]
        calls = prefill.script_steps(lines)[0]["calls"]
        self.assertEqual([(c["id"], c["name"], c["in"], c["ref"]) for c in calls],
                         [("7", 'Say "hi" in=x now', "Back.fmp12", ""), ("8", "", "", "external")])


class PrefillVariantTests(unittest.TestCase):
    """The fixture with one change each."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.front = ET.parse(FIXTURE / "Front.xml")
        self.layout = self.front.find(".//LayoutCatalog/Layout")

    def steps(self, script_id, name=""):
        query = f".//ScriptCatalog/Script[@id='{script_id}']/StepList/Step" + (f"[@name='{name}']" if name else "")
        return self.front.findall(query)

    def build(self):
        ddr = self.root / "ddr"
        ddr.mkdir()
        shutil.copy(FIXTURE / "Back.xml", ddr)
        self.front.write(ddr / "Front.xml", encoding="utf-16", xml_declaration=True)
        self.objects = self.root / "objects"
        with contextlib.redirect_stdout(io.StringIO()):
            exploder = Exploder(str(self.objects))
            list(exploder.explode([str(ddr / "Back.xml"), str(ddr / "Front.xml")]))
            exploder.write_index()
        return prefill.build(self.objects)

    def object_text(self, path):
        return (self.objects / path).read_text(encoding="utf-8")

    def build_old(self):
        """build(), with the script objects as an explode_ddr.py without the text marker wrote them."""
        self.build()
        for path in self.objects.glob("*/scripts/*.txt"):
            text = path.read_text(encoding="utf-8").replace(f"# {STEP_TEXT_NOTE}\n", "")
            path.write_text(text.replace("\n        | ", "\n        "), encoding="utf-8")
        with contextlib.redirect_stderr(io.StringIO()) as self.stderr:
            return prefill.build(self.objects)

    def test_no_line_of_a_step_text_is_a_record(self):
        fake = "Script id=5 name=Orphan"
        for rest in (f'"first\n{fake}\nlast" ]\n[ Select ]',
                     f'"one ]\n{fake}\n]" ]',
                     f"$x[1] // see [ this ]\n{fake} ]",
                     f"1 // note ]\n[ 1 ]\n{fake}",
                     f'1 ]\n  [ "first\n  {fake}\nlast" ]',
                     f"$a ]\n{fake}",
                     '$a ]\nScript id=5 name="Shared Name"',
                     "$a & “Orphan” ]\n" + fake,
                     f'"cut short\n| {fake}\n          | {fake}',
                     f"$a ]\n\n\t{fake}\n   6    Perform Script [ “Orphan” ]\n        {fake}"):
            with self.subTest(rest=rest):
                self.setUp()
                self.steps(1)[0].find("StepText").text = f"Perform Script [ “Shared Name”; Parameter: {rest}"
                variable = self.steps(1, "Set Variable")[0]
                variable.find("StepText").text = f"Set Variable [ $a; Value:{rest}"
                scripts = self.build()["scripts"]
                entry = scripts["Front.fmp12/scripts/1"]
                self.assertEqual(entry["calls"].split("\n")[0], "Front.fmp12/scripts/2 (step 1)")
                self.assertEqual([line for line in entry["calls"].split("\n") if "(step 6" in line], [])
                self.assertNotIn("scripts/5", entry["calls"])
                self.assertNotIn("not clear", "\n".join(entry["check"]))
                self.assertEqual(scripts["Front.fmp12/scripts/5"]["callers"], "none found")

    def callback_pair(self):
        """Two DDR steps: the first calls scripts 5 and 2. The second calls 2, and the last line of
        its text reads as the record of script 5. An older explode_ddr.py wrote the same bytes."""
        text = "Perform Script on Server with Callback [ “Orphan”; Callback: “Shared Name” ]"
        for fake in (False, True):
            self.setUp()
            step = self.steps(1)[0]
            step.set("name", "Perform Script on Server with Callback")
            step.find("StepText").text = text + ("\nScript id=5 name=Orphan" if fake else "")
            if not fake:
                step.insert(1, ET.Element("Script", {"id": "5", "name": "Orphan"}))
            yield fake

    def test_a_record_and_a_text_line_that_reads_the_same_differ(self):
        texts = []
        for fake in self.callback_pair():
            scripts = self.build()["scripts"]
            texts.append(self.object_text("Front.fmp12/scripts/1-Start.txt"))
            entry = scripts["Front.fmp12/scripts/1"]
            self.assertIn("Front.fmp12/scripts/2 (step 1)", entry["calls"])
            self.assertEqual("Front.fmp12/scripts/5 (step 1)" in entry["calls"], not fake)
            self.assertEqual(scripts["Front.fmp12/scripts/5"]["callers"] == "none found", fake)
        self.assertIn("\n        Script id=5 name=Orphan\n", texts[0])
        self.assertIn("\n        | Script id=5 name=Orphan\n", texts[1])

    def test_old_objects_give_no_call_when_the_text_can_go_on(self):
        unclear = "step 1: the end of the step text is not clear; read the step for calls"
        texts = []
        for fake in self.callback_pair():
            scripts = self.build_old()["scripts"]
            texts.append(self.object_text("Front.fmp12/scripts/1-Start.txt"))
            self.assertNotIn("(step 1)", scripts["Front.fmp12/scripts/1"]["calls"])
            self.assertIn(unclear, scripts["Front.fmp12/scripts/1"]["check"])
            self.assertEqual(scripts["Front.fmp12/scripts/5"]["callers"], "none found")
        self.assertEqual(texts[0], texts[1])
        for text in ('Perform Script [ “Shared Name”; Parameter: "a\nScript id=5 name=Orphan\nb" ]',
                     "Perform Script [ “Shared Name”; Parameter: $a ]\nScript id=5 name=Orphan",
                     'Perform Script [ “Shared Name”; Parameter: "a\nb" ]'):
            with self.subTest(text=text):
                self.setUp()
                self.steps(1)[0].find("StepText").text = text
                entry = self.build_old()["scripts"]["Front.fmp12/scripts/1"]
                self.assertNotIn("(step 1)", entry["calls"])
                self.assertIn(unclear, entry["check"])
        self.assertIn("older explode_ddr.py", self.stderr.getvalue())

    def test_old_objects_keep_the_calls_of_one_line_steps(self):
        new = self.build()["scripts"]["Front.fmp12/scripts/1"]
        self.setUp()
        old = self.build_old()["scripts"]["Front.fmp12/scripts/1"]
        for column in ("calls", "external", "check"):
            self.assertEqual(old[column], new[column])

    def test_a_record_is_no_code(self):
        step = self.steps(1)[1]
        step.find("FileReference").set("name", "MBS(1)")
        for build in (self.build, self.build_old):
            step.find("StepText").text = 'Perform Script [ "Save" ]'
            self.assertNotIn("MBS (step 2)", build()["scripts"]["Front.fmp12/scripts/1"]["external"])
            shutil.rmtree(self.root / "ddr")
            shutil.rmtree(self.objects)

    def test_escaped_quotes_and_block_comments_in_a_step_text(self):
        self.steps(1)[0].find("StepText").text = (
            'Perform Script [ “Shared Name”; Parameter: "first \\" ] // still a string\n'
            'Script id=5 name=Orphan\nlast" /* ] // MBS ( 1 ) */ ]')
        scripts = self.build()["scripts"]
        self.assertIn("Front.fmp12/scripts/2 (step 1)", scripts["Front.fmp12/scripts/1"]["calls"])
        self.assertNotIn("(step 1)", scripts["Front.fmp12/scripts/1"]["external"])
        self.assertEqual(scripts["Front.fmp12/scripts/5"]["callers"], "none found")

    def test_the_timer_interval_is_as_written(self):
        for written, shown in (('Length ( "a  b" )', 'Length ( "a  b" )'),
                               ('Let ( a = 1 ; // one\n  a  +  Length ( "x\ny" ) )',
                                'Let ( a = 1 ; // one¶  a  +  Length ( "x¶y" ) )')):
            with self.subTest(written=written):
                self.setUp()
                timer = self.steps(1, "Install OnTimer Script")[0]
                timer.find("StepText").text = f"Install OnTimer Script [ “Tick”; Interval: {written} ]"
                calls = self.build()["scripts"]["Front.fmp12/scripts/1"]["calls"].split("\n")
                self.assertIn(f"Front.fmp12/scripts/3 (OnTimer step 3, interval {shown})", calls)

    def test_a_script_name_is_not_an_external_function(self):
        self.front.find(".//ScriptCatalog/Script[@id='2']").set("name", "MBS(1)")
        step = self.steps(1)[0]
        step.find("Script").set("name", "MBS(1)")
        step.find("StepText").text = "Perform Script [ “MBS(1)” ]"
        entry = self.build()["scripts"]["Front.fmp12/scripts/1"]
        self.assertIn("Front.fmp12/scripts/2 (step 1)", entry["calls"])
        self.assertNotIn("(step 1)", entry["external"])
        self.assertIn("MBS (step 8)", entry["external"])

    def test_script_id_0_stops_the_timer(self):
        stop = self.steps(1, "Install OnTimer Script")[1]
        ET.SubElement(stop, "Script", {"id": "0", "name": ""})
        entry = self.build()["scripts"]["Front.fmp12/scripts/1"]
        self.assertIn('Script id=0 name="" ref=none', self.object_text("Front.fmp12/scripts/1-Start.txt"))
        self.assertNotIn("scripts/0", entry["calls"])
        self.assertNotIn("step 4", "\n".join(entry["check"]))

    def test_a_timer_on_a_deleted_script_is_in_check(self):
        timer = self.steps(1, "Install OnTimer Script")[0]
        timer.find("StepText").text = "Install OnTimer Script [ “<unknown>”; Interval: .5 ]"
        timer.find("Script").attrib.update({"id": "0", "name": "<unknown>"})
        entry = self.build()["scripts"]["Front.fmp12/scripts/1"]
        self.assertNotIn("scripts/0", entry["calls"])
        self.assertIn("Install OnTimer Script names a deleted script (step 3)", entry["check"])

    def test_unresolved_calls_have_the_documented_forms(self):
        back = ET.SubElement(self.steps(2)[2], "FileReference", {"id": "1", "name": "Backend Link"})
        self.steps(2)[2].remove(back)
        self.steps(2)[2].insert(1, back)
        self.steps(1, "Install OnTimer Script")[0].find("Script").set("id", "98")
        self.steps(1)[0].find("Script").set("id", "97")
        scripts = self.build()["scripts"]
        calls = (scripts["Front.fmp12/scripts/1"]["calls"] + "\n" + scripts["Front.fmp12/scripts/2"]["calls"]).split("\n")
        workflow = (ROOT / "workflows" / "fm-script-explorer.md").read_text(encoding="utf-8")
        for form, values in (
            ("unresolved: scripts/<id> (step N, ref=<status>)", ("97", "1", "", "", "missing")),
            ("unresolved: scripts/<id> (step N, data source <name>, ref=<status>)",
             ("99", "3", "Backend Link", "", "missing")),
            ("unresolved: scripts/<id> (step N, data source <name>, ref=<status>)",
             ("5", "2", "Only Variable", "", "external")),
            ("unresolved: scripts/<id> (OnTimer step N, interval <interval as written>, ref=<status>)",
             ("98", "3", "", ".5", "missing")),
        ):
            self.assertIn(f"`{form}`", workflow)
            for hole, value in zip(("<id>", "N,", "<name>", "<interval as written>", "<status>"),
                                   (values[0], values[1] + ",", *values[2:])):
                form = form.replace(hole, value)
            self.assertIn(form, calls)

    def test_external_reference_with_path_children(self):
        reference = self.steps(2)[0].find("FileReference")
        reference.remove(reference.find("UniversalPathList"))
        paths = ET.SubElement(reference, "PathList")
        ET.SubElement(paths, "Path").text = "file:Back"
        ET.SubElement(paths, "Path").text = "$$BackPath"
        scripts = self.build()["scripts"]
        self.assertIn("Path: file:Back", self.object_text("Front.fmp12/scripts/2-Shared_Name.txt"))
        self.assertIn("Back.fmp12/scripts/3 (step 1, data source Back By Variable)",
                      scripts["Front.fmp12/scripts/2"]["calls"])
        self.assertEqual(scripts["Back.fmp12/scripts/3"]["callers"], f"{FRONT}/scripts/2-Shared_Name.txt")

    def test_fields_with_only_a_name(self):
        long_name = "Portal Detail::" + "q" * 170  # printed on a `|` line
        for key, name in (("1", "Invoices::number"), ("2", "Customers::name"), ("4", long_name)):
            field = self.layout.find(f".//Object[@key='{key}']/FieldObj")
            field.find("Name").text = name
            field.remove(field.find("DDRInfo"))
        entry = self.build()["layouts"]["Front.fmp12/layouts/5"]
        self.assertIn("Name: Customers::name", self.object_text("Front.fmp12/layouts/5-Invoice.txt"))
        self.assertEqual(entry["lookup_tos"], ["Customers", "Payments"])
        self.assertEqual(entry["portal_tos"], ["Lines", "Portal Detail", "Line Products"])

    def test_a_name_on_a_deleted_occurrence_is_in_neither_list(self):
        for key, marker in (("2", "<Table Missing>"), ("4", "<unknown>")):
            field = self.layout.find(f".//Object[@key='{key}']/FieldObj")
            field.remove(field.find("DDRInfo"))
            field.find("Name").text = f"{marker}::field"
        entry = self.build()["layouts"]["Front.fmp12/layouts/5"]
        self.assertEqual(entry["lookup_tos"], ["Payments"])
        self.assertEqual(entry["portal_tos"], ["Lines", "Line Products"])

    def test_nested_containers_keep_the_portal_scope(self):
        portal, outside = (self.layout.find(f"Object[@key='{key}']") for key in "37")
        self.layout.remove(portal)
        self.layout.remove(outside)

        def put(parent, kind, key):
            return ET.SubElement(ET.SubElement(parent, "Object", type=kind, key=key), f"{kind}Obj")
        panel = ET.SubElement(put(self.layout, "TabControl", "20"), "TabPanelObj")
        ET.SubElement(put(panel, "PopoverButton", "21"), "PopoverObj").append(portal)
        ET.SubElement(put(portal.find("PortalObj"), "Portal", "22"), "TableAliasKey").text = "Nested"
        ET.SubElement(put(self.layout, "SlideControl", "23"), "SlidePanelObj").append(outside)
        entry = self.build()["layouts"]["Front.fmp12/layouts/5"]
        self.assertEqual(entry["portal_tos"], ["Lines", "Line Products", "Nested"])
        self.assertEqual(entry["lookup_tos"], ["Customers", "Payments"])


class PrefillOutputTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        subprocess.run([sys.executable, str(ROOT / "scripts" / "explode_ddr.py"), str(FIXTURE),
                        str(self.root / "objects")], check=True, capture_output=True)
        self.output = self.root / "explorers" / "prefill.json"

    def run_script(self, *extra):
        return subprocess.run([sys.executable, str(ROOT / "scripts" / "prefill.py"),
                               str(self.root / "objects"), "--output", str(self.output), *extra],
                              capture_output=True, text=True)

    def test_writes_one_file_and_a_second_run_leaves_it(self):
        first = self.run_script()
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertIn("10 scripts, 1 layouts", first.stdout)
        self.assertEqual([p.name for p in self.output.parent.iterdir()], ["prefill.json"])
        before = self.output.stat()
        again = self.run_script()
        self.assertEqual(again.returncode, 0)
        self.assertIn("unchanged", again.stdout)
        after = self.output.stat()
        self.assertEqual((after.st_ino, after.st_mtime_ns), (before.st_ino, before.st_mtime_ns))

    def test_another_result_needs_force(self):
        self.output.parent.mkdir()
        old = json.dumps({"made_by": "prefill.py", "scripts": {}, "layouts": {}})
        self.output.write_text(old, encoding="utf-8")
        refused = self.run_script()
        self.assertEqual(refused.returncode, 1)
        self.assertIn("--force", refused.stderr)
        self.assertEqual(self.output.read_text(encoding="utf-8"), old)
        self.assertEqual(self.run_script("--force").returncode, 0)
        self.assertTrue(json.loads(self.output.read_text(encoding="utf-8"))["scripts"])

    def test_a_file_it_did_not_write_is_never_replaced(self):
        self.output.parent.mkdir()
        ours = {"made_by": "prefill.py", "scripts": {}, "layouts": {}}
        for content in ("source_id,source_hash\n", "[]", '{"entries": []}',
                        '{"made_by": "prefill.py", "notes": "keep this"}',
                        json.dumps({**ours, "notes": "keep this"}),
                        json.dumps({**ours, "scripts": ["keep this"]}),
                        json.dumps({**ours, "layouts": {"a": {"notes": "keep this"}}})):
            self.output.write_text(content, encoding="utf-8")
            for extra in ((), ("--force",)):
                result = self.run_script(*extra)
                self.assertEqual(result.returncode, 1)
                self.assertIn("did not write it", result.stderr)
                self.assertEqual(self.output.read_text(encoding="utf-8"), content)
        self.output.unlink()
        self.output.symlink_to(self.root / "elsewhere.json")  # dangling
        self.assertEqual(self.run_script("--force").returncode, 1)
        self.assertFalse((self.root / "elsewhere.json").exists())

    def test_a_link_to_an_earlier_result_is_refused(self):
        self.assertEqual(self.run_script().returncode, 0)
        target = self.root / "elsewhere.json"
        self.output.rename(target)
        before = target.read_bytes()
        self.output.symlink_to(target)
        for extra in ((), ("--force",)):
            result = self.run_script(*extra)
            self.assertEqual(result.returncode, 1)
            self.assertIn("did not write it", result.stderr)
            self.assertTrue(self.output.is_symlink())
            self.assertEqual(target.read_bytes(), before)


class PrefillGuidanceTests(unittest.TestCase):
    def test_the_run_command_is_in_one_place_and_the_workflows_read_the_result(self):
        command = '"$SKILL_DIR/scripts/prefill.py"'
        files = [ROOT / "SKILL.md", *(ROOT / "workflows").glob("*.md"), *(ROOT / "reference").glob("*.md")]
        self.assertEqual([p.name for p in files if command in p.read_text(encoding="utf-8")], ["SKILL.md"])
        for name in ("fm-script-explorer.md", "fm-graph-explorer.md"):
            self.assertIn("`$OUT_DIR/explorers/prefill.json`",
                          (ROOT / "workflows" / name).read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
