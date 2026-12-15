#!/usr/bin/env python3
"""Work out the mechanical cells of the script and graph explorers from the object files.

    python3 prefill.py OBJECTS_DIR --output PREFILL_JSON [--force]

OBJECTS_DIR is the explode_ddr.py output (index.tsv and the object files). The result is
one JSON file that explorers read. It is not a classification: no explorer CSV is written.

    scripts   "<file folder>/scripts/<id>" ->
        calls        cell text: one line per call, `<file>/scripts/<id> (step N)`
        callers      cell text: one object file path per line, or `none found`
        external     cell text: one line per external effect, `<step or function> (step N)`
        caller_refs  every step, button, trigger and menu item behind `callers`
        check        what an explorer must look at: calls by name, code that never runs,
                     and calls by name through a data source the DDR cannot resolve
    layouts   "<file folder>/layouts/<id>" ->
        layout_to    the table occurrence of the layout
        portal_tos   occurrences of portals and of the fields shown inside them
        lookup_tos   other occurrences of fields and merge fields shown outside a portal

Every entry also has source_id and source_hash, as in the explorer catalogs.

A call is a `Script id=` line, matched by its id and the file it is in (`in=`, or the path
list of a `ref=external` data source). A name alone never makes a caller, so files with the
same script id or name do not mix. The list of external steps and the never-run test read
English step names.

An existing output is kept: the run stops when it would change, unless --force is given.
--force replaces only a file that this script wrote.
"""

import argparse
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from catalog_contract import read_index  # noqa: E402
from explode_ddr import _NOT_CODE, MARKER_NAME, one_line  # noqa: E402
from parse_ddr import _strip_fm_extension, path_target_name  # noqa: E402

MADE_BY = "prefill.py"
# The kinds that can start a script. A privilege set also names scripts, but calls none.
CALLER_KINDS = ("scripts", "layouts", "custom-menus", "file")

# `external` in workflows/fm-script-explorer.md. Keep the two in step.
EXTERNAL_STEPS = {
    "Insert from URL", "Send Mail", "Open URL", "Execute SQL",
    "Export Records", "Export Field Contents", "Import Records",
    "Save Records as PDF", "Save Records as Excel", "Save Records as Snapshot Link",
    "Save Records as JSONL",
    "Perform Script on Server", "Perform Script on Server with Callback",
    "Set Web Viewer", "Perform JavaScript in Web Viewer",
    # file system
    "Insert File", "Insert Picture", "Insert Audio/Video", "Insert PDF",
    "Create Data File", "Open Data File", "Write to Data File", "Read from Data File",
    "Close Data File", "Get Data File Position", "Set Data File Position",
    "Delete File", "Rename File", "Get File Exists", "Get File Size",
    "Save a Copy as", "Convert File",
}
EXTERNAL_CODE = (
    ("ExecuteSQL", re.compile(r"\bExecuteSQLe?\s*\(", re.I)),
    ("MBS", re.compile(r"\bMBS\s*\(", re.I)),
    ("<Function Missing>", re.compile(r"<Function Missing>")),
)

# `<n>    <step>` or `<n> // <step>`, n right-aligned to 4 characters (explode_ddr.script).
STEP = re.compile(r"(?= {0,3}\d)(?=.{4})( *\d+) (   |// )(.*)")
STEP_TOKEN = re.compile(_NOT_CODE.pattern + r"|[\[\]]", re.S)
SCRIPT = re.compile(r'Script id=(\S+)(?: name=("(?:.*)"|\S*))?(?: (ref|in)=(\S+))?$')
FILE_REFERENCE = re.compile(r'FileReference id=\S+ name=("(?:.*)"|\S*)(?: ref=\S+)?$')
ATTR = r'{}=("[^"]*"|\S+)'
MERGE_FIELD = re.compile(r"<<(?![ƒf]:)((?:(?!::|<<|>>).)+)::")  # <<ƒ: is a layout calculation


def unquote(value):
    value = value or ""
    return value[1:-1] if len(value) > 1 and value[0] == value[-1] == '"' else value


def attr(line, name):
    found = re.search(r"(?:^| )" + ATTR.format(name), line)
    return unquote(found.group(1)) if found else ""


def cell(lines, empty="none"):
    """A list cell: one item per line, each once."""
    return "\n".join(dict.fromkeys(lines)) or empty


def text_lines(lines):
    """How many of a step's lines are its step text, or None when no bracket shows the end. The
    rest of a text that runs over several lines has the indent of the records under the step,
    so only the brackets tell: the text is `<name> [ ... ]`, and some steps add `[ ... ]` lines.

    The end is the `]` that balances the text, with no `[` on the next line. One in a string or
    comment does not count. A `]` that closes nothing, anywhere in the step, makes every other
    one doubtful, so there is no end."""
    text, depth = "\n".join(lines), 0
    end = None if re.match(r"[^\n]*(\n\s*)?\[", text) else 1  # a step with only a name
    for m in STEP_TOKEN.finditer(text):
        if m.group() == "[":
            depth += 1
        elif m.group() == "]":
            if not depth:
                return None
            depth -= 1
            if not depth and not end and re.compile(r"\n(?!\s*\[)|\Z").match(text, m.end()):
                end = text.count("\n", 0, m.end()) + 1
    return end


def names_calls(text, calls):
    """Whether a step text names the script of each call, once for each call: “name”, or
    <unknown> when the reference has no name. A line of the text that itself looks like a
    record does not count."""
    text = "\n".join(line for line in text if not SCRIPT.fullmatch(line.strip()))
    names = [f"“{call['name']}”" if call["name"] else "<unknown>" for call in calls]
    return all(text.count(name) >= names.count(name) for name in names)


def script_steps(lines):
    """[{n, on, name, text, options, clear}] for the body of a script object file. `text` is the
    whole step text and `options` are the lines under it. When `clear` is False the two cannot
    be told apart: every line is in `text`, so none is read as a record. FileMaker's step text
    names each script the step calls, so a record the text does not name is not clear either."""
    steps = []
    for line in lines:
        m = STEP.fullmatch(line)
        if m:
            steps.append({"n": int(m.group(1)), "on": m.group(2) == "   ", "lines": [m.group(3)]})
        elif steps:
            steps[-1]["lines"].append(line[8:])
    for step in steps:
        held = step.pop("lines")
        step["name"] = re.split(r" ?\[", held[0], maxsplit=1)[0].strip()
        # A comment step has no records, and its text has no brackets to count.
        count = None if held[0].startswith("#") else text_lines(held)
        if count and not names_calls(held[:count], step_calls(step, held[count:])):
            count = None
        step["clear"] = count is not None
        step["text"] = "\n".join(held[:count])
        step["options"] = held[count:] if count else []
    return steps


def mark_dead(steps):
    """Set step["dead"] to the reason a step never runs, or "". After an unconditional Exit
    Script or Halt Script, the rest of its If branch or Loop, or of the script, never runs."""
    blocks, balanced = [""], True
    for step in steps:
        name = step["name"] if step["on"] else ""
        if name in ("Else", "Else If") and len(blocks) > 1:
            blocks[-1] = blocks[-2]
        elif name in ("End If", "End Loop"):
            if len(blocks) > 1:
                blocks.pop()
            else:
                balanced = False
        step["dead"] = blocks[-1] if step["on"] else "disabled"
        if name in ("If", "Loop"):
            blocks.append(blocks[-1])
        elif name in ("Exit Script", "Halt Script") and not blocks[-1]:
            blocks[-1] = f"after {name} step {step['n']}"
    if not balanced or len(blocks) > 1:  # a disabled If or End If: the blocks are not known
        for step in steps:
            step["dead"] = "" if step["on"] else "disabled"


def external_effects(step):
    """The external step or functions of one step, from the step name and its code: the step
    text, the calculations under it and their refs. Other records hold names, not code."""
    found = [step["name"]] if step["name"] in EXTERNAL_STEPS else []
    # The step text can be cut short, so each calculation is read on its own.
    text = [line for line in step["text"].split("\n") if not SCRIPT.fullmatch(line.strip())]
    parts, refs = [text], []
    for line, above in tree(step["options"]):
        if line.startswith("refs: "):
            refs += line[len("refs: "):].split(", ")
        elif re.match(r"Calculation\b.*:$", line):
            parts.append([])
        elif line.startswith("|") and above and re.match(r"Calculation\b.*:$", above[-1]):
            parts[-1].append(line[2:])
    code = "\n".join(_NOT_CODE.sub(" ", "\n".join(part)) for part in parts)
    found += [label for label, pattern in EXTERNAL_CODE
              if pattern.search(code) or f"fn:{label}" in refs]
    return found


class CallReader:
    """Reads the lines of one step, button or trigger; gives the call with its data source,
    whose name and paths are on the lines above the `Script id=` line."""

    def __init__(self):
        self.source, self.paths = "", []

    def read(self, line, above):
        """{id, name, ref, in, source, paths} when the line is a call, else None."""
        m = FILE_REFERENCE.fullmatch(line)
        if m:
            self.source, self.paths = unquote(m.group(1)), []
        # The paths are in <UniversalPathList>, or in older DDRs in <PathList><Path>.
        m = re.fullmatch(r"(?:UniversalPathList: |Path: |\| )(\w+:.*)", line)
        if m and any(held.startswith("FileReference ") for held in above):
            self.paths.append(m.group(1))
        m = SCRIPT.fullmatch(line)
        if not m:
            return None
        return {"id": m.group(1), "name": unquote(m.group(2)),
                "ref": m.group(4) if m.group(3) == "ref" else "",
                "in": m.group(4) if m.group(3) == "in" else "",
                "source": self.source, "paths": self.paths}


def step_calls(step, lines):
    """The calls of one step in `lines`. Perform Script on Server with Callback has two. Install
    OnTimer Script with script id 0 stops the timer: it calls nothing."""
    reader = CallReader()
    calls = [reader.read(line, above) for line, above in tree(lines)]
    return [call for call in calls if call
            and not (step["name"] == "Install OnTimer Script" and call["id"] == "0")]


def call_place(step, call):
    """The words in brackets after a called script: step, OnTimer interval, data source."""
    place = f"step {step['n']}"
    if step["name"] == "Install OnTimer Script":
        interval = re.fullmatch(r".*; Interval: (.*) \]", step["text"], re.S)
        interval = one_line(interval.group(1)) if interval else "unresolved"
        place = f"OnTimer {place}, interval {interval}"
    if call["in"] or call["ref"] == "external" or (call["ref"] and call["source"]):
        place += f", data source {call['source'] or 'unresolved'}"
    return place


def tree(lines):
    """(line, enclosing lines) for each element line of a layout, menu or options file. The
    `|` lines of a text or calculation come with the element that holds them."""
    stack = []
    for line in lines:
        bare = line.strip()
        depth = len(line) - len(line.lstrip(" "))
        if not bare:
            continue
        while stack and stack[-1][0] >= depth:
            stack.pop()
        yield bare, [held for _, held in stack]
        if not bare.startswith("|"):
            stack.append((depth, bare))


def tree_calls(lines):
    """(call, place, live) for each script that a button, trigger or menu item starts."""
    reader = CallReader()
    for line, above in tree(lines):
        if line.startswith(("Step ", "Trigger ")):
            reader = CallReader()
        call = reader.read(line, above)
        if not call:
            continue
        place, live = "", True
        for held in above:  # the nearest object, item and trigger win
            if held.startswith("Object "):
                place = f"{attr(held, 'type')} key {attr(held, 'key')}"
            elif held.startswith("MenuItem "):
                place = "menu item"
            elif held.startswith("Trigger "):
                place = f"{place + ', ' if place else ''}trigger {attr(held, 'event')}"
            elif re.match(r"On\w+Window\w*$", held.split(" ")[0].rstrip(":")):
                place = f"trigger {held.split(' ')[0].rstrip(':')}"
            elif held.startswith("Step ") and attr(held, "enable") == "False":
                live = False
        yield call, place or "button or trigger", live


def layout_occurrences(lines):
    """(layout occurrence, those in a portal, the others shown outside one)."""
    own, portal, outside = "", [], []
    for line, above in tree(lines):
        in_portal = any(re.match(r"Object type=Portal\b", held) for held in above)
        found = []
        if line.startswith("Table ") and len(above) == 1:
            own = attr(line, "name")
        elif line.startswith("TableAliasKey: ") and in_portal:
            found = [unquote(line[len("TableAliasKey: "):])]
        elif line.startswith("Field: ") and "::" in line:
            found = [line[len("Field: "):].split("::", 1)[0]]
        elif "::" in line and ((line.startswith("Name: ") and above[-1].startswith("FieldObj"))
                               or (line.startswith("| ") and above[-1] == "Name"
                                   and above[-2].startswith("FieldObj"))):
            # The object file has the name only when the DDR gives the field no DDRInfo. A long
            # one is on a `|` line.
            found = [re.sub(r"^(Name:|\|) ", "", line).split("::", 1)[0]]
        elif re.match(r"Text\b", line) or (line.startswith("|") and re.match(r"Text\b", above[-1])):
            found = MERGE_FIELD.findall(line)
        (portal if in_portal else outside).extend(
            to for to in found if to and not MARKER_NAME.fullmatch(to))
    return own, list(dict.fromkeys(portal)), [to for to in dict.fromkeys(outside) if to != own]


def build(objects):
    rows = [row for row in read_index(objects) if row["kind"] in CALLER_KINDS]
    scripts, layouts, by_name, folders = {}, {}, {}, {}
    for row in rows:
        row["folder_name"] = row["path"].split("/", 1)[0]
        folders[_strip_fm_extension(row["file"]).lower()] = row["folder_name"]
        if row["kind"] == "scripts":
            key = f"{row['folder_name']}/scripts/{row['id']}"
            scripts[key] = {"source_id": row["path"], "source_hash": row["sha256"], "calls": [],
                            "callers": {}, "external": [], "caller_refs": [], "check": []}
            scripts[key]["name"] = row["name"]
            by_name.setdefault(row["name"], []).append(key)

    def resolve(call):
        """Find the file of a `ref=external` call whose path list names a file of the set, as
        when a `$$variable` path follows it. The script there must have the same id and name."""
        for path in call["paths"] if call["ref"] == "external" else ():
            folder = folders.get(_strip_fm_extension(path_target_name(path)).lower())
            target = scripts.get(f"{folder}/scripts/{call['id']}")
            if target and target["name"] == call["name"]:
                call.update({"ref": "", "in": folder})
                return

    def record(row, call, place, live):
        """Put one call on the script it starts."""
        path = f"objects/{row['path']}"
        if call["ref"] == "external":  # the workflow finds these by name; an explorer decides
            for key in by_name.get(call["name"], ()) if call["name"] else ():
                if not key.startswith(f"{row['folder_name']}/"):
                    scripts[key]["check"].append(
                        f"possible caller: {path} ({place}) names this script through an "
                        "unresolved data source")
        target = scripts.get(f"{call['in'] or row['folder_name']}/scripts/{call['id']}")
        if target is not None and not call["ref"]:
            target["callers"][path] = target["callers"].get(path, False) or live
            target["caller_refs"].append(f"{path} ({place})")

    for row in rows:
        lines = (objects / row["path"]).read_text(encoding="utf-8").split("\n")
        start = lines.index("")  # the header ends at the first empty line
        header, body = lines[:start], lines[start + 1:]
        if row["kind"] != "scripts":
            for call, place, live in tree_calls(body):
                resolve(call)
                record(row, call, place if live else f"{place}, disabled", live)
            if row["kind"] == "layouts":
                own, portal, lookup = layout_occurrences(body)
                layouts[f"{row['folder_name']}/layouts/{row['id']}"] = {
                    "source_id": row["path"], "source_hash": row["sha256"],
                    "layout_to": own, "portal_tos": portal, "lookup_tos": lookup}
            continue
        entry = scripts[f"{row['folder_name']}/scripts/{row['id']}"]
        entry["in_menu"] = any(line.startswith("# options: ") and "includeInMenu=True" in line
                               for line in header)
        steps = script_steps(body)
        mark_dead(steps)
        for step in steps:
            if step["text"].startswith("#"):
                continue  # a comment step
            calls, dead = step_calls(step, step["options"]), step["dead"]
            if not step["clear"] and dead != "disabled" and step_calls(step, step["text"].split("\n")):
                entry["check"].append(f"step {step['n']}: the end of the step text is not clear; "
                                      "read the step for calls")
            for call in calls:
                resolve(call)
                place = call_place(step, call)
                if call["ref"]:
                    text = f"unresolved: scripts/{call['id']} ({place}, ref={call['ref']})"
                else:
                    text = f"{call['in'] or row['folder_name']}/scripts/{call['id']} ({place})"
                if dead:
                    entry["check"].append(f"never runs ({dead}), not in calls: {text}")
                else:
                    entry["calls"].append(text)
                record(row, call, f"{place}, {dead}" if dead else place, not dead)
            if not calls and not dead and re.match(r"[^\[]*\[ By name;", step["text"]):
                entry["check"].append(f"{step['name']} by name (step {step['n']})")
            if not calls and not dead and step["name"] == "Install OnTimer Script" \
                    and "<unknown>" in step["text"]:
                entry["check"].append(f"{step['name']} names a deleted script (step {step['n']})")
            for effect in external_effects(step):
                text = f"{effect} (step {step['n']})"
                if not dead:
                    entry["external"].append(text)
                elif dead != "disabled":
                    entry["check"].append(f"never runs ({dead}), not in external: {text}")

    for entry in scripts.values():
        del entry["name"]
        none_found = "none found (in Scripts menu)" if entry.pop("in_menu") else "none found"
        entry["callers"] = cell((path if live else f"{path} (dead code)"
                                 for path, live in entry["callers"].items()), none_found)
        entry["calls"], entry["external"] = cell(entry["calls"]), cell(entry["external"])
    return {"made_by": MADE_BY, "scripts": scripts, "layouts": layouts}


def is_prefill(path):
    """Whether this script wrote the file: it has the marker, both maps and nothing else, and
    each entry has its identity. It writes no symlinks, so a symlink is never one."""
    if path.is_symlink() or not path.is_file():
        return False
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return False
    if not isinstance(data, dict) or set(data) != {"made_by", "scripts", "layouts"} \
            or data["made_by"] != MADE_BY:
        return False
    return all(isinstance(entries, dict)
               and all(isinstance(entry, dict) and {"source_id", "source_hash"} <= set(entry)
                       for entry in entries.values())
               for entries in (data["scripts"], data["layouts"]))


def write(output, text, force):
    """Write the result, but never replace another one unasked: explorers may be reading it."""
    if os.path.lexists(output):  # lexists: a dangling symlink takes the name too
        if not is_prefill(output):
            raise ValueError(f"{output} exists and prefill.py did not write it; nothing was "
                             "written. Use another --output")
        if output.read_bytes() == text.encode("utf-8"):
            return "unchanged"
        if not force:
            raise ValueError(f"{output} holds another result; nothing was written. Use another "
                             "--output, or --force to replace it")
        output.unlink()
    output.parent.mkdir(parents=True, exist_ok=True)
    with open(output, "xb") as handle:  # x: two agents that start together cannot mix
        handle.write(text.encode("utf-8"))
    return "written"


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("objects", type=Path, help="the explode_ddr.py output folder")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--force", action="store_true",
                        help="replace another result of this script in --output")
    args = parser.parse_args()
    try:
        data = build(args.objects)
        state = write(args.output, json.dumps(data, ensure_ascii=False, indent=1) + "\n", args.force)
    except (OSError, ValueError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    print(f"{args.output} {state}: {len(data['scripts'])} scripts, {len(data['layouts'])} layouts")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
