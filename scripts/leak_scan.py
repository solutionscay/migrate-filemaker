#!/usr/bin/env python3
"""List lines and file names that carry a machine or personal detail, without printing it.

    leak_scan.py                      tracked files of the Git repository here, as on disk
    leak_scan.py --repo DIR           the same for another repository
    leak_scan.py --staged             tracked files as staged: the commit gate (pre-commit hook)
    leak_scan.py --tree DIR           every file under DIR, Git or not (an explode_ddr.py output)

Options: --identity NAME (repeatable) adds a user or host name to look for; this machine's
user and host names are always added unless --no-local. --allow FILE lists reviewed
findings to accept (default: .leak-scan-allow at the repository root, if present).

Categories:
    home-path     a home folder with a name: /Users/<name>, /home/<name>, C:\\Users\\<name>
    volume-path   a path on a named macOS volume (/Volumes/<vol>/..., filemac:/<vol>/...)
                  that does not continue into a redacted home folder
    fm-host       a FileMaker server in an fmnet:/ path that is not an example host
    ip-address    an IPv4 address that is not a documentation or loopback address
    email         an e-mail address outside the example domains
    email-slug    a file name made from an e-mail address (an account object)
    local-name    this machine's user or host name, or a name given with --identity
    aws-key       an AWS access key id
    private-key   the PEM header of a private key (PKCS#8, encrypted, RSA, EC, DSA, OpenSSH)
                  or of a PGP private key block. Public keys and certificates are not
                  findings. A key in binary form (DER, PKCS#12) is not detected.

Allowed as examples: <user> and other <placeholders> in a path, shell variables ($HOME),
the example.com/.org/.net domains and the .example, .test, .invalid and .localhost names,
the fmnet:/*/ wildcard host, and the documentation addresses 192.0.2.0/24,
198.51.100.0/24 and 203.0.113.0/24.

Each finding prints as `path:line: category` (`path: category (file name)` for a name),
with any detail in the path shown as <redacted>. The value itself is never printed.

Exit status: 0 nothing found, 1 findings, 2 a file could not be read or a line of the
allow file is not valid (scan incomplete).

An allow file holds one reviewed finding per line: a path glob, white space, and a
category or *. The category accepts the finding in the content and in the file name; write
it without "(file name)". Lines starting with # are comments. Any other line is reported
by number and the exit status is 2. A glob holds no white space: write ? for a space, as
in my?notes.md (? stands for any one character). When the allow file in use is scanned
itself, the globs of its valid lines are not; its comments, other lines and name are.

A text scan cannot know a client's business words, people's plain names or secrets of
an unknown format. Review account objects, security CSVs, data sources, file options,
scripts, exports, screenshots and hand-off notes before you publish.
"""

from __future__ import annotations

import argparse
import fnmatch
import getpass
import ipaddress
import os
import re
import socket
import subprocess
import sys
from pathlib import Path

EXAMPLE_DOMAIN = r"(?:(?:[\w-]+\.)*example\.(?:com|org|net)|(?:[\w-]+\.)*[\w-]+\.(?:example|test|invalid|localhost)|example|localhost)"
PLACEHOLDER = r"(?:<[^<>\n]{1,40}>|\$\{?\w+\}?)"
KEEP_FOLDERS = r"(?:Shared|Public|Default|All Users)(?![\w-])"
NAME = r"[\w.][^/\\\s\"'<>%`)\]|,;]*"
END = r"(?![\w-]|\.[\w-])"  # end of a domain name; a full stop after it ends a sentence

PATTERNS = {
    "home-path": [
        re.compile(r"(?i)(?:/|%2F)(?:Users|home)(?:/|%2F)(?!" + PLACEHOLDER + "|" + KEEP_FOLDERS + ")" + NAME),
        re.compile(r"(?i)\b[A-Z]:[\\/]Users[\\/](?!" + PLACEHOLDER + "|" + KEEP_FOLDERS + ")" + NAME),
    ],
    "volume-path": [
        re.compile(r"(?i)(?:/Volumes/|filemac:/)(?!" + PLACEHOLDER + r")\w[^/\n\"<>]*"
                   r"(?!/Users/(?:" + PLACEHOLDER + "|" + KEEP_FOLDERS + r"))/[^\s\"'<>]"),
    ],
    "fm-host": [
        re.compile(r"(?i)fmnet:/(?!\*/|" + PLACEHOLDER + "|" + EXAMPLE_DOMAIN + END +
                   r"|(?:192\.0\.2|198\.51\.100|203\.0\.113)\.\d{1,3}(?![\w.]))[\w\[][^/\s\"<>]*"),
    ],
    "email": [
        re.compile(r"(?i)[\w.+-]+@(?!" + EXAMPLE_DOMAIN + END + r")[\w-]+(?:\.[\w-]+)*\.[a-z]{2,}(?![\w-])"),
    ],
    "aws-key": [re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")],
    "private-key": [
        re.compile(r"-----BEGIN (?:(?:(?:RSA|EC|DSA|OPENSSH|ENCRYPTED) )?PRIVATE KEY|PGP PRIVATE KEY BLOCK)-----"),
    ],
}
IPV4 = re.compile(r"(?<![\w.])(\d{1,3}(?:\.\d{1,3}){3})(?!\.?\d)(?!\w)")
DOC_NETS = [ipaddress.ip_network(n) for n in ("192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24",
                                               "127.0.0.0/8", "0.0.0.0/32", "255.255.255.255/32")]
CATEGORIES = {*PATTERNS, "ip-address", "local-name", "email-slug"}
EMAIL_SLUG = re.compile(
    r"(?i)[\w.+-]+_(?!" + EXAMPLE_DOMAIN + END + r")[\w-]+(?:\.[\w-]+)*"
    r"\.(?:com|org|net|edu|gov|mil|int|io|co|us|uk|ca|de|fr|es|it|nl|jp|au|nz|info|biz|me|app|dev)(?![\w-])")
GENERIC_NAMES = {"user", "users", "admin", "root", "runner", "ubuntu", "debian", "localhost", "home",
                 "guest", "test", "host", "server", "build", "docker", "vagrant", "pi", "mac", "pc"}


class Scanner:
    def __init__(self, identities: list[str]):
        names = sorted({n.split(".")[0].strip() for n in identities if n} - {""}, key=str.lower)
        names = [n for n in names if len(n) >= 3 and n.lower() not in GENERIC_NAMES]
        self.local = [re.compile(r"(?i)(?<![^\W_])" + re.escape(n) + r"(?![^\W_])") for n in names]

    def categories(self, text: str) -> list[str]:
        found = [cat for cat, pats in PATTERNS.items() if any(p.search(text) for p in pats)]
        for match in IPV4.finditer(text):
            try:
                ip = ipaddress.ip_address(match.group(1))
            except ValueError:
                continue
            if not any(ip in net for net in DOC_NETS):
                found.append("ip-address")
                break
        if any(p.search(text) for p in self.local):
            found.append("local-name")
        return found

    def name_categories(self, path: str) -> list[str]:
        found = self.categories(path)
        if any(EMAIL_SLUG.search(part) for part in path.split("/")):
            found.append("email-slug")
        return found

    def shown(self, path: str) -> str:
        """The path with every part that carries a finding replaced by <redacted>, and then
        every finding that spans parts, such as a home folder in a copied folder tree."""
        shown = "/".join("<redacted>" if self.name_categories(part) else part
                         for part in path.split("/"))
        for patterns in PATTERNS.values():
            for pattern in patterns:
                shown = pattern.sub("<redacted>", shown)
        return shown


def decode(data: bytes) -> tuple[str, bool]:
    """Text of a file and whether it is text. UTF-16 needs a BOM; other bytes with NUL are binary."""
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace"), True
    if data.startswith(b"\xef\xbb\xbf"):
        return data[3:].decode("utf-8", errors="replace"), True
    if b"\0" in data:
        return data.decode("latin-1"), False  # metadata strings in images and archives
    try:
        return data.decode("utf-8"), True
    except UnicodeDecodeError:
        return data.decode("latin-1"), False


def git(repo: Path, *args: str) -> bytes:
    run = subprocess.run(["git", "-C", str(repo), *args], capture_output=True)
    if run.returncode:
        raise OSError(run.stderr.decode("utf-8", "replace").strip() or f"git {args[0]} failed")
    return run.stdout


def tracked(repo: Path, staged: bool):
    """(path, bytes or None, error) for each tracked or staged path. staged reads the index."""
    entries = git(repo, "ls-files", "-z", "--stage").split(b"\0")
    blobs = {}
    for entry in filter(None, entries):
        meta, path = entry.split(b"\t", 1)
        mode, sha, _stage = meta.split()
        if mode == b"160000":  # a submodule has no content here
            continue
        blobs[path.decode("utf-8", "surrogateescape")] = sha.decode()
    if staged and blobs:
        stdin = "".join(f"{sha}\n" for sha in blobs.values()).encode()
        run = subprocess.run(["git", "-C", str(repo), "cat-file", "--batch"], input=stdin, capture_output=True)
        if run.returncode:
            raise OSError("git cat-file failed")
        out, pos = run.stdout, 0
        for path in blobs:
            header_end = out.index(b"\n", pos)
            size = int(out[pos:header_end].split()[2])
            yield path, out[header_end + 1:header_end + 1 + size], None
            pos = header_end + 1 + size + 1
        return
    for path in blobs:
        try:
            yield path, (repo / path).read_bytes(), None
        except OSError as error:
            yield path, None, error.strerror or str(error)


def tree(root: Path):
    if not root.is_dir():
        raise OSError(f"not a folder: {root}")
    for folder, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d != ".git")
        for name in sorted(files):
            full = Path(folder) / name
            rel = full.relative_to(root).as_posix()
            try:
                yield rel, full.read_bytes(), None
            except OSError as error:
                yield rel, None, error.strerror or str(error)


def allow_rule(line: str) -> tuple[str, str] | None:
    """(path glob, category) of a valid allow line, or None."""
    parts = line.split()
    if len(parts) == 2 and not parts[0].startswith("#") and parts[1] in CATEGORIES | {"*"}:
        return parts[0], parts[1]
    return None


def read_allow(path: Path) -> tuple[list[tuple[str, str]], list[tuple[int, str]]]:
    """The rules of an allow file, and (line number, problem) for each line that is not valid."""
    if not path.is_file():
        return [], []
    text, is_text = decode(path.read_bytes())
    if not is_text:
        return [], [(1, "the allow file is not UTF-8 or UTF-16 text")]
    rules, problems = [], []
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        rule = allow_rule(line)
        if rule:
            rules.append(rule)
        elif len(line.split()) != 2:
            problems.append((number, "an allow line needs two words: a path glob (? for a space) and a category"))
        else:
            problems.append((number, "unknown category in an allow line"))
    return rules, problems


def path_under(path: Path, root: Path) -> str | None:
    """path as scanned under root, or None when it is outside. Links to it do not count."""
    try:
        return (path.parent.resolve() / path.name).relative_to(root.resolve()).as_posix()
    except ValueError:
        return None


def scan(files, scanner: Scanner, allow: list[tuple[str, str]], allow_path: str | None = None,
         out=sys.stdout) -> int:
    """allow_path is the scanned path of the allow file in use: its valid lines are skipped."""
    findings = errors = binary = 0

    def report(path, where, category, suffix=""):
        nonlocal findings
        if any(fnmatch.fnmatchcase(path, g) and c in ("*", category) for g, c in allow):
            return
        findings += 1
        print(f"{scanner.shown(path)}{where}: {category}{suffix}", file=out)

    for path, data, error in files:
        for category in dict.fromkeys(scanner.name_categories(path)):
            report(path, "", category, " (file name)")
        if data is None:
            errors += 1
            print(f"{scanner.shown(path)}: cannot read: {error}", file=sys.stderr)
            continue
        text, is_text = decode(data)
        if not is_text:
            binary += 1
            for category in dict.fromkeys(scanner.categories(text)):
                report(path, " (binary)", category)
            continue
        for number, line in enumerate(text.splitlines(), 1):
            if path == allow_path and allow_rule(line):
                continue
            for category in dict.fromkeys(scanner.categories(line)):
                report(path, f":{number}", category)
    print(f"leak_scan: {findings} finding(s), {errors} unreadable file(s), "
          f"{binary} binary file(s) checked as bytes", file=out)
    if errors:
        return 2
    return 1 if findings else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    where = parser.add_mutually_exclusive_group()
    where.add_argument("--repo", type=Path, help="a Git repository (default: the one here)")
    where.add_argument("--tree", type=Path, help="scan every file under this folder")
    parser.add_argument("--staged", action="store_true", help="read tracked files from the index")
    parser.add_argument("--identity", action="append", default=[], help="a user or host name to find")
    parser.add_argument("--no-local", action="store_true", help="do not add this machine's names")
    parser.add_argument("--allow", type=Path, help="reviewed findings to accept")
    args = parser.parse_args(argv)
    identities = list(args.identity)
    if not args.no_local:
        try:
            identities += [getpass.getuser(), socket.gethostname()]
        except (OSError, KeyError):
            pass
    scanner = Scanner(identities)
    try:
        if args.tree is not None:
            if args.staged:
                parser.error("--staged needs a repository, not --tree")
            root, files = args.tree, tree(args.tree)
        else:
            root = Path(git(args.repo or Path.cwd(), "rev-parse", "--show-toplevel").decode().strip())
            files = tracked(root, args.staged)
        allow_file = args.allow or root / ".leak-scan-allow"
        allow_path = path_under(allow_file, root)
        allow, problems = read_allow(allow_file)
        for number, problem in problems:
            print(f"{scanner.shown(allow_path or allow_file.name)}:{number}: {problem}", file=sys.stderr)
        status = scan(files, scanner, allow, allow_path)
        return 2 if problems else status
    except OSError as error:
        print(f"leak_scan: cannot scan: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
