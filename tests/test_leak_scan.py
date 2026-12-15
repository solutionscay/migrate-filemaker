"""scripts/leak_scan.py finds machine and personal details without printing them.

Every planted value is built at run time, so this source names none of them and the
repository scan stays clean.
"""

import glob
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SCANNER = ROOT / "scripts" / "leak_scan.py"
EXPLODE = ROOT / "scripts" / "explode_ddr.py"
FIXTURES = HERE / "fixtures"
# One input set per run: the two-file fixture is one DDR set.
FIXTURE_SETS = {
    "mini": [FIXTURES / "mini_ddr.xml"],
    "relationship_options": [FIXTURES / "relationship_options.xml"],
    "two_file": sorted((FIXTURES / "two_file").glob("*.xml")),
    "prefill": sorted((FIXTURES / "prefill").glob("*.xml")),
}

# Planted values. Each is joined from parts so that no literal of it is in this file.
PERSON = "".join(["plant", "ed", "person"])
COMPANY = "".join(["acme", "-", "widgets"])
MACHINE = "".join(["build", "box", "7"])
HOME = "/" + "/".join(["Users", PERSON, "Documents", "db.fmp12"])
WIN_HOME = "\\".join(["C:", "Users", PERSON + " " + "jr", "Desktop", "out.csv"])
VOLUME = "filemac:/" + "/".join(["Office Share", "Projects", "db.fmp12"])
EMAIL = PERSON + "@" + COMPANY + ".com"
FM_HOST = "fmnet:/" + "/".join([COMPANY + ".lan", "Data"])
PRIVATE_IP = ".".join(["10", "20", "30", "40"])
AWS_KEY = "AK" + "IA" + "Q" * 16
PLANTED = [HOME, WIN_HOME, VOLUME, EMAIL, FM_HOST, PRIVATE_IP, AWS_KEY, PERSON, COMPANY, MACHINE]


def run_scan(*args, cwd=None):
    run = subprocess.run([sys.executable, "-I", str(SCANNER), *map(str, args)],
                         capture_output=True, text=True, cwd=cwd)
    return run.returncode, run.stdout, run.stderr


def has_git():
    return shutil.which("git") is not None


def git(repo, *args):
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.org",
                    *args], check=True, capture_output=True)


def explode(inputs, out):
    raw = Path(out).parent / (Path(out).name + "-raw")
    raw.mkdir(parents=True)
    for path in inputs:
        shutil.copy(path, raw / Path(path).name)
    run = subprocess.run([sys.executable, str(EXPLODE), str(raw), str(out)], capture_output=True, text=True)
    if run.returncode:
        raise AssertionError(run.stderr)
    shutil.rmtree(raw)


class ScanTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def assert_not_echoed(self, *outputs):
        text = "\n".join(outputs).lower()
        for value in PLANTED:
            self.assertNotIn(value.lower(), text)

    def categories(self, stdout):
        return {line.rsplit(": ", 1)[1] for line in stdout.splitlines()
                if ": " in line and not line.startswith("leak_scan:")}


class ContentTest(ScanTestCase):
    def test_clean_tree_passes(self):
        (self.dir / "notes.md").write_text("Run from /Users/<user>/repo; mail ann@example.org.\n",
                                           encoding="utf-8")
        code, out, err = run_scan("--tree", self.dir, "--no-local")
        self.assertEqual(code, 0, out + err)
        self.assertIn("0 finding(s)", out)

    def test_planted_values_are_found_and_never_printed(self):
        lines = [HOME, WIN_HOME, VOLUME, EMAIL, FM_HOST, PRIVATE_IP, AWS_KEY, "built on " + MACHINE]
        (self.dir / "plan.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
        code, out, err = run_scan("--tree", self.dir, "--no-local", "--identity", MACHINE)
        self.assertEqual(code, 1, out + err)
        self.assertEqual(self.categories(out), {"home-path", "volume-path", "email", "fm-host",
                                                "ip-address", "aws-key", "local-name"})
        self.assertIn("plan.md:8: local-name", out)
        self.assert_not_echoed(out, err)

    def test_utf16_file_is_decoded(self):
        (self.dir / "Data.xml").write_text(f'<File name="Data.fmp12" path="{HOME}"/>', encoding="utf-16")
        code, out, _ = run_scan("--tree", self.dir, "--no-local")
        self.assertEqual(code, 1)
        self.assertIn("Data.xml:1: home-path", out)

    def test_file_name_leak_is_reported_with_the_name_redacted(self):
        slug = EMAIL.replace("@", "_")  # how explode_ddr.py names an account object
        folder = self.dir / "Data.fmp12" / "accounts"
        folder.mkdir(parents=True)
        (folder / f"2-{slug}.txt").write_text("# account 2\n", encoding="utf-8")
        (self.dir / f"notes-{MACHINE}.md").write_text("clean\n", encoding="utf-8")
        code, out, err = run_scan("--tree", self.dir, "--no-local", "--identity", MACHINE)
        self.assertEqual(code, 1, out + err)
        self.assertIn("Data.fmp12/accounts/<redacted>: email-slug (file name)", out)
        self.assertIn("<redacted>: local-name (file name)", out)
        self.assert_not_echoed(out, err)

    def test_private_key_headers_are_found_and_public_ones_are_not(self):
        def header(label, word="BEGIN"):
            dashes = "-" * 5
            return f"{dashes}{word} {label}{dashes}"
        private = "PRIVATE" + " KEY"
        keys = [private, *(f"{kind} {private}" for kind in ("RSA", "EC", "DSA", "OPENSSH", "ENCRYPTED")),
                f"PGP {private} BLOCK"]
        for label in keys:
            for text in (header(label) + "\nAAAA\n", f'{{"key": "{header(label)}\\nAAAA"}}\n'):
                with self.subTest(text=label):
                    (self.dir / "key.txt").write_text(text, encoding="utf-8")
                    code, out, _ = run_scan("--tree", self.dir, "--no-local")
                    self.assertEqual(code, 1)
                    self.assertIn("key.txt:1: private-key", out)
                    self.assertNotIn(label, out)
        near = [header(label) for label in ("PUBLIC KEY", "RSA PUBLIC KEY", "CERTIFICATE", "CERTIFICATE REQUEST",
                                            "EC PARAMETERS", "PGP PUBLIC KEY BLOCK", "PGP MESSAGE",
                                            "PGP SIGNATURE")]
        near += [header(private, "END"), f"BEGIN {private}", f"Keep each {private} out of git.",
                 header(private).lower()]
        (self.dir / "key.txt").write_text("\n".join(near) + "\n", encoding="utf-8")
        code, out, _ = run_scan("--tree", self.dir, "--no-local")
        self.assertEqual(code, 0, out)
        (self.dir / "key.txt").unlink()
        (self.dir / "archive.bin").write_bytes(b"\0\1" + header(private).encode() + b"\0")
        self.assertIn("archive.bin (binary): private-key", run_scan("--tree", self.dir, "--no-local")[1])

    def test_home_folder_that_spans_path_parts_is_redacted(self):
        folder = self.dir / "backup" / "Users" / PERSON
        folder.mkdir(parents=True)
        (folder / "a.txt").write_text(EMAIL + "\n", encoding="utf-8")
        code, out, err = run_scan("--tree", self.dir, "--no-local")
        self.assertEqual(code, 1, out + err)
        self.assertIn("backup<redacted>/a.txt: home-path (file name)", out)
        self.assertIn("backup<redacted>/a.txt:1: email", out)
        self.assert_not_echoed(out, err)

    def test_binary_file_is_checked_as_bytes(self):
        (self.dir / "shot.png").write_bytes(b"\x89PNG\0\0tEXt\0" + HOME.encode() + b"\0")
        (self.dir / "clean.png").write_bytes(b"\x89PNG\0\0IDAT\0\1\2")
        code, out, _ = run_scan("--tree", self.dir, "--no-local")
        self.assertEqual(code, 1)
        self.assertIn("shot.png (binary): home-path", out)
        self.assertNotIn("clean.png", out)
        self.assertIn("2 binary file(s)", out)

    def test_examples_are_allowed_narrowly(self):
        allowed = ["/Users/<user>/x", "/home/$USER/x", "C:\\Users\\<user>\\x", "/Users/Shared/x",
                   "filemac:/Macintosh HD/Users/<user>/x.fmp12", "filemac:/<volume>/x.fmp12",
                   "fmnet:/*/Data", "fmnet:/fm.example.test/Data", "fmnet:/192.0.2.4/Data",
                   "ann@example.org", "ann@mail.example.com", "198.51.100.9", "127.0.0.1",
                   "FileMaker 22.0.6", "fixture_account", "fixture-password-placeholder"]
        # Near misses, joined at run time so that this source stays clean.
        off_net = ".".join(["192", "0", "3", "4"])
        near = {"fmnet:" + "/fm.example.testing/Data": "fm-host", "fmnet:" + "/" + off_net + "/Data": "fm-host",
                "ann" + "@example.org.co": "email", "ann" + "@notexample.org": "email",
                off_net: "ip-address", "filemac:" + "/Macintosh HD/Apps/x.fmp12": "volume-path",
                "/Users/" + "Shared" + "x/y": "home-path"}
        (self.dir / "ok.md").write_text("\n".join(allowed) + "\n", encoding="utf-8")
        code, out, _ = run_scan("--tree", self.dir, "--no-local")
        self.assertEqual(code, 0, out)
        for value, category in near.items():
            with self.subTest(value=value):
                (self.dir / "ok.md").write_text(value + "\n", encoding="utf-8")
                code, out, _ = run_scan("--tree", self.dir, "--no-local")
                self.assertEqual(code, 1, out)
                self.assertIn(category, self.categories(out))

    def test_missing_folder_is_a_scan_error(self):
        code, out, err = run_scan("--tree", self.dir / "gone", "--no-local")
        self.assertEqual(code, 2)
        self.assertIn("cannot scan", err)

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root reads any file")
    def test_unreadable_file_is_a_scan_error_not_a_pass(self):
        path = self.dir / "locked.txt"
        path.write_text("x\n", encoding="utf-8")
        path.chmod(0)
        try:
            code, out, err = run_scan("--tree", self.dir, "--no-local")
        finally:
            path.chmod(0o600)
        self.assertEqual(code, 2, out + err)
        self.assertIn("locked.txt: cannot read", err)
        self.assertIn("1 unreadable file(s)", out)


@unittest.skipUnless(has_git(), "git is not installed")
class GitModeTest(ScanTestCase):
    def setUp(self):
        super().setUp()
        self.repo = self.dir / "repo"
        self.repo.mkdir()
        git(self.repo, "init", "-q")
        (self.repo / "plan.md").write_text("clean\n", encoding="utf-8")
        (self.repo / ".gitignore").write_text("private.log\n", encoding="utf-8")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "init")

    def scan(self, *args):
        return run_scan("--repo", self.repo, "--no-local", *args)

    def test_clean_repository_and_ignored_file(self):
        (self.repo / "private.log").write_text(EMAIL + "\n", encoding="utf-8")
        (self.repo / "untracked.md").write_text(EMAIL + "\n", encoding="utf-8")
        code, out, err = self.scan()
        self.assertEqual(code, 0, out + err)

    def test_default_scans_from_inside_the_repository(self):
        (self.repo / "plan.md").write_text(EMAIL + "\n", encoding="utf-8")
        code, out, _ = run_scan("--no-local", cwd=self.repo)
        self.assertEqual(code, 1)
        self.assertIn("plan.md:1: email", out)

    def test_staged_addition_is_scanned(self):
        (self.repo / "new.md").write_text(FM_HOST + "\n", encoding="utf-8")
        git(self.repo, "add", "new.md")
        self.assertEqual(self.scan()[0], 1)
        self.assertEqual(self.scan("--staged")[0], 1)

    def test_staged_content_is_what_the_commit_gate_reads(self):
        (self.repo / "plan.md").write_text(HOME + "\n", encoding="utf-8")
        git(self.repo, "add", "plan.md")
        (self.repo / "plan.md").write_text("clean again\n", encoding="utf-8")
        self.assertEqual(self.scan()[0], 0)
        code, out, err = self.scan("--staged")
        self.assertEqual(code, 1, out + err)
        self.assertIn("plan.md:1: home-path", out)
        self.assert_not_echoed(out, err)

    def test_tracked_file_missing_on_disk_is_a_scan_error(self):
        (self.repo / "plan.md").unlink()
        code, _, err = self.scan()
        self.assertEqual(code, 2)
        self.assertIn("plan.md: cannot read", err)

    def test_allow_file_accepts_only_the_reviewed_category(self):
        (self.repo / "plan.md").write_text(FM_HOST + "\n" + EMAIL + "\n", encoding="utf-8")
        (self.repo / ".leak-scan-allow").write_text("# reviewed\nplan.md fm-host\n", encoding="utf-8")
        code, out, _ = self.scan()
        self.assertEqual(code, 1)
        self.assertEqual(self.categories(out), {"email"})

    def allow(self, *lines, name=".leak-scan-allow"):
        (self.repo / name).write_text("\n".join(lines) + "\n", encoding="utf-8")

    def test_plain_category_accepts_a_finding_on_the_file_name_and_in_the_content(self):
        (self.repo / f"{EMAIL}.md").write_text(EMAIL + "\n" + FM_HOST + "\n", encoding="utf-8")
        git(self.repo, "add", "-A")
        out = self.scan()[1]
        self.assertIn("<redacted>: email (file name)", out)
        self.assertIn("<redacted>:1: email", out)
        self.allow("*.md email")
        code, out, err = self.scan()
        self.assertEqual((code, self.categories(out)), (1, {"fm-host"}), out + err)
        self.allow("*.md fm-host")  # near miss: another category accepts neither email finding
        self.assertEqual(self.categories(self.scan()[1]), {"email", "email (file name)"})
        self.allow("*.txt email", "*.md fm-host")  # near miss: another path
        self.assertEqual(self.categories(self.scan()[1]), {"email", "email (file name)"})
        self.allow("*.md *")
        self.assertEqual(self.scan()[0], 0)

    def test_globs_of_the_allow_file_in_use_are_not_scanned(self):
        (self.repo / f"{EMAIL}.md").write_text("clean\n", encoding="utf-8")
        self.allow(f"{EMAIL}.md email")
        git(self.repo, "add", "-A")
        for args in ((), ("--staged",)):
            with self.subTest(args=args):
                code, out, err = self.scan(*args)
                self.assertEqual(code, 0, out + err)

    def test_allow_option_exempts_that_file_only(self):
        (self.repo / f"{EMAIL}.md").write_text("clean\n", encoding="utf-8")
        for folder in ("lists", "copy"):
            (self.repo / folder).mkdir()
            self.allow(f"{EMAIL}.md email", name=f"{folder}/reviewed.txt")
        self.allow(f"{EMAIL}.md email")  # the default file is not in use with --allow
        git(self.repo, "add", "-A")
        for args in ((), ("--staged",)):
            with self.subTest(args=args):
                code, out, err = self.scan("--allow", self.repo / "lists" / "reviewed.txt", *args)
                self.assertEqual(code, 1, out + err)
                self.assertIn("copy/reviewed.txt:1: email", out)
                self.assertIn(".leak-scan-allow:1: email", out)
                self.assertNotIn("lists/reviewed.txt", out)
                self.assert_not_echoed(out, err)
        code, out, err = run_scan("--tree", self.repo, "--no-local", "--allow", "lists/reviewed.txt",
                                  cwd=self.repo)  # a relative path and tree mode
        self.assertNotIn("lists/reviewed.txt", out)
        self.assertIn("copy/reviewed.txt:1: email", out)

    def test_comments_bad_lines_and_the_name_of_the_allow_file_are_scanned(self):
        name = f"{EMAIL}.txt"
        self.allow(f"# asked {EMAIL}", "", f"{EMAIL}.md email", f"{EMAIL} by mail", f"{EMAIL} emails", name=name)
        git(self.repo, "add", "-A")
        code, out, err = self.scan("--allow", self.repo / name)
        self.assertEqual(code, 2, out + err)
        self.assertEqual([line for line in out.splitlines() if not line.startswith("leak_scan:")],
                         ["<redacted>: email (file name)", "<redacted>:1: email", "<redacted>:4: email",
                          "<redacted>:5: email"])
        self.assertEqual(len(err.splitlines()), 2, err)
        self.assert_not_echoed(out, err)

    def test_invalid_allow_line_is_reported_by_number_and_exits_2(self):
        for bad in ("plan.md", "plan.md email extra", "my notes.md email", "plan.md e-mail",
                    "plan.md Email", "plan.md email (file name)", "plan.md email # why"):
            with self.subTest(bad=bad):
                self.allow("# reviewed", "plan.md email", bad)
                code, out, err = self.scan()
                self.assertEqual(code, 2, out + err)
                self.assertIn(".leak-scan-allow:3: ", err)
                self.assertEqual(len(err.splitlines()), 1, err)
                for word in ("plan.md", "notes.md", "extra", "e-mail"):
                    self.assertNotIn(word, err)

    def test_valid_allow_file_forms_exit_0(self):
        (self.repo / "plan.md").write_text(EMAIL + "\n", encoding="utf-8")
        text = "# one\n\n  # indented comment\n\tplan.md \t email  \nother.md email-slug\n"
        for encoding in ("utf-8", "utf-8-sig", "utf-16"):
            with self.subTest(encoding=encoding):
                (self.repo / ".leak-scan-allow").write_text(text, encoding=encoding)
                code, out, err = self.scan()
                self.assertEqual((code, err), (0, ""), out)

    def test_allow_file_that_is_not_text_exits_2(self):
        (self.repo / ".leak-scan-allow").write_bytes(b"plan.md email\n\xff\xfa\n")
        code, _, err = self.scan()
        self.assertEqual(code, 2)
        self.assertIn(".leak-scan-allow:1: ", err)
        self.assertNotIn("Traceback", err)

    def test_question_mark_names_a_path_with_a_space(self):
        (self.repo / "my notes.md").write_text(EMAIL + "\n", encoding="utf-8")
        (self.repo / "mynotes.md").write_text(EMAIL + "\n", encoding="utf-8")
        git(self.repo, "add", "-A")
        self.allow("my?notes.md email")
        code, out, err = self.scan()
        self.assertEqual((code, err), (1, ""))
        self.assertNotIn("my notes.md", out)
        self.assertIn("mynotes.md:1: email", out)  # near miss: ? is exactly one character

    def test_not_a_repository_is_a_scan_error(self):
        code, _, err = run_scan("--repo", self.dir, "--no-local")
        self.assertEqual(code, 2)
        self.assertIn("cannot scan", err)


class RepositoryGateTest(ScanTestCase):
    """The skill's own tracked files are clean, and a planted leak fails the same scan."""

    def tracked_files(self):
        if not has_git() or not (ROOT / ".git").exists():
            self.skipTest("not a Git checkout: there is no list of tracked files to scan")
        run = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z"], capture_output=True, check=True)
        return [p for p in run.stdout.decode().split("\0") if p]

    def test_tracked_files_are_clean(self):
        self.tracked_files()
        code, out, err = run_scan("--repo", ROOT)
        self.assertEqual(code, 0, out + err)

    def test_a_planted_leak_in_a_copy_fails(self):
        copy = self.dir / "copy"
        for rel in self.tracked_files():
            target = copy / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / rel, target)
        git(copy, "init", "-q")
        git(copy, "add", "-A")
        self.assertEqual(run_scan("--repo", copy)[0], 0)
        with open(copy / "SKILL.md", "a", encoding="utf-8") as fh:
            fh.write("\nOUT_DIR=" + "/".join(["", "home", PERSON, "work"]) + "\n")
        code, out, err = run_scan("--repo", copy)
        self.assertEqual(code, 1, out + err)
        self.assertIn("SKILL.md:", out)
        self.assert_not_echoed(out, err)


class ExplodedOutputTest(ScanTestCase):
    """explode_ddr.py output of every fixture is clean, including file names, index.tsv,
    unresolved.tsv and LEGEND.md; planted details in a DDR are found."""

    def test_every_fixture_explodes_clean(self):
        for name, inputs in FIXTURE_SETS.items():
            with self.subTest(fixture=name):
                out = self.dir / name
                explode(inputs, out)
                for generated in ("index.tsv", "unresolved.tsv", "LEGEND.md"):
                    self.assertTrue((out / generated).is_file(), generated)
                code, stdout, stderr = run_scan("--tree", out)
                self.assertEqual(code, 0, stdout + stderr)
        self.assertTrue((self.dir / "mini" / "Mini.fmp12" / "accounts" / "2-fixture_account.txt").is_file())

    def test_planted_details_in_a_ddr_are_found(self):
        with open(FIXTURE_SETS["mini"][0], encoding="utf-16") as fh:
            text = fh.read()
        for old in ('name="fixture_account"', 'pathList="file:Inventory_Data"'):
            self.assertIn(old, text, "fixture changed; injection point is gone")
        text = text.replace('name="fixture_account"', f'name="{EMAIL}"')
        text = text.replace('pathList="file:Inventory_Data"', f'pathList="file:Inventory_Data {FM_HOST} {VOLUME}"')
        planted = self.dir / "planted.xml"
        planted.write_text(text, encoding="utf-16")
        out = self.dir / "out"
        explode([planted], out)
        code, stdout, stderr = run_scan("--tree", out, "--no-local")
        self.assertEqual(code, 1, stdout + stderr)
        self.assertTrue({"email-slug (file name)", "email", "fm-host", "volume-path"} <= self.categories(stdout))
        self.assertIn("index.tsv:", stdout)
        self.assert_not_echoed(stdout, stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
