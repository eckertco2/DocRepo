"""The wheels' config file (release 5.41; ``docs/ui-design/wheel-design.md``, decision 174).

``Config/wheels.jsonc`` in the data root: JSON with ``//`` comments, since comments are the point of a file you edit by
hand and no YAML package is approved. DocRepo strips them itself, minding strings, and writes the file only when it isn't
there, so your comments stay. (The exceptions are the upgrades ``write_defaults`` runs: release 5.43.1's ``draw_at_once``
changes one old value and its comment, later ones add a slot where the default's place is free, and release 5.258's
``task_search_comment`` brings Task search's comment up to date.)
Beside it, ``wheels.schema.json`` lets VS Code check it as you type.

A slot can name only a command in the registry (``docrepo/ui/wheel_commands.py``), so a config can't start a program, and
captured content can never become a command. Every problem names its field and what's allowed; ``load`` raises
``ConfigError`` with them all, and the caller keeps the last good config.
"""
from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, fields
from difflib import get_close_matches
from pathlib import Path
from typing import Any

from docrepo.safe_fs import SafeFS
from docrepo.wheel import DIAGONALS, DIRECTIONS

CONFIG_FILE = Path("Config") / "wheels.jsonc"
SCHEMA_FILE = Path("Config") / "wheels.schema.json"
_WHEEL_ID = re.compile(r"[a-z0-9][a-z0-9_-]*\Z")
#: Commands renamed since the file was first written, by their old ID: a slot that still names one runs the new one, so
#: the owner's file keeps working as it is (release 5.98: the Task view became Find files).
RENAMED = {"task_view.current": "find_files.current"}


class ConfigError(Exception):
    """The file can't be used. ``problems`` names each bad field and what's allowed."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__(" ".join(problems))
        self.problems = problems


@dataclass(frozen=True)
class Arg:
    """One argument a command takes: its choices, or ``kind`` "bool", or "text" (a name, such as a saved set's, release
    5.149: words only, looked up when the slot runs, never run); and its default. ``renamed`` maps a choice's old name to its
    new one (release 5.98), so a file that says the old one still works."""

    name: str
    default: Any
    choices: tuple[str, ...] = ()
    kind: str = "choice"  # "choice", "bool" or "text"
    renamed: tuple[tuple[str, str], ...] = ()

    def problem(self, value: Any) -> str | None:
        if self.kind == "bool":
            return None if isinstance(value, bool) else "is true or false"
        if self.kind == "text":
            return None if isinstance(value, str) and value.strip() and len(value) <= 200 else "is a name, as text"
        return None if value in self.choices or value in dict(self.renamed) else f"is one of {', '.join(self.choices)}"

    def current(self, value: Any) -> Any:
        """The value as it's called now: an old name becomes its new one."""
        return dict(self.renamed).get(value, value) if isinstance(value, str) else value


@dataclass(frozen=True)
class CommandSpec:
    """What a slot may name: an ID, a title, and its typed arguments. What it runs is the registry's."""

    id: str
    title: str
    args: tuple[Arg, ...] = ()


@dataclass(frozen=True)
class Slot:
    """One place on a wheel. ``held`` keeps a place for something that's coming: greyed, labelled "later", doing nothing."""

    label: str
    icon: str = ""
    command: str = ""
    args: Mapping[str, Any] = field(default_factory=dict)
    confirm: bool = False
    held: bool = False


@dataclass(frozen=True)
class Wheel:
    id: str
    name: str
    slots: Mapping[str, Slot]

    @property
    def eight_way(self) -> bool:
        """Decision 170: a wheel with only cardinal items is a cross, and a two-arrow chord there selects nothing."""
        return any(d in self.slots for d in DIAGONALS)


@dataclass(frozen=True)
class Timing:
    """Every timing constant, in ms. The research's section 5 justifies each default, but ``draw_ms``: the research's 333
    held the ring back, and the owner wants the whole wheel at once (decision 175 as changed, release 5.43.1)."""

    tap_ms: int = 200
    release_grace_ms: int = 80
    draw_ms: int = 0
    idle_ms: int = 10_000
    animation_ms: int = 80


@dataclass(frozen=True)
class PanelSettings:
    """The Today side panel's widths and timings (release 5.43). ``hover_ms`` None means Windows' own hover time."""

    rest_width: int = 180
    hover_width: int = 320
    detail_width: int = 420
    hover: bool = True
    hover_ms: int | None = None
    inner_edge_hover_ms: int = 700
    contract_ms: int = 1500
    hide_on_full_screen: bool = True
    exclude_from_capture: bool = False


@dataclass(frozen=True)
class WheelsConfig:
    wheels: tuple[Wheel, ...]
    timing: Timing = Timing()
    today_panel: PanelSettings = PanelSettings()

    def wheel(self, wheel_id: str) -> Wheel | None:
        return next((w for w in self.wheels if w.id == wheel_id), None)


# ---- reading ----
def strip_comments(text: str) -> str:
    """JSON from a file with ``//`` and ``/* */`` comments and trailing commas, minding strings. Newlines stay, so the
    line numbers in a JSON error are the file's."""
    out: list[str] = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c == '"':
            j = i + 1
            while j < n and text[j] != '"':
                j += 2 if text[j] == "\\" else 1
            out.append(text[i:j + 1])
            i = j + 1
        elif text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            chunk = text[i:] if j < 0 else text[i:j + 2]
            out.append("\n" * chunk.count("\n"))
            i = n if j < 0 else j + 2
        elif c in "}]":
            k = len(out) - 1  # a trailing comma before the bracket goes
            while k >= 0 and not out[k].strip():
                k -= 1
            if k >= 0 and out[k] == ",":
                out[k] = ""
            out.append(c)
            i += 1
        else:
            out.append(c)
            i += 1
    return "".join(out)


def _did_you_mean(word: Any, options: Iterable[str]) -> str:
    close = get_close_matches(str(word), list(options), n=1, cutoff=0.6)
    return f" Did you mean {close[0]}?" if close else ""


def _check_slot(where: str, data: Any, registry: Mapping[str, CommandSpec], icons: set[str], problems: list[str]) -> Slot | None:
    if not isinstance(data, dict):
        problems.append(f"{where}: a slot is an object with a label and a command.")
        return None
    allowed = ("label", "icon", "command", "args", "confirm", "held")
    for key in data:
        if key not in allowed:
            problems.append(f"{where}.{key}: a slot has {', '.join(allowed)}.{_did_you_mean(key, allowed)}")
    label = data.get("label")
    if not isinstance(label, str) or not label.strip():
        problems.append(f"{where}.label: every slot needs a label, as text.")
        label = ""
    icon = data.get("icon", "")
    if icon and icon not in icons:
        problems.append(f"{where}.icon: {icon} isn't one of DocRepo's icons.{_did_you_mean(icon, icons)}")
        icon = ""
    for flag in ("held", "confirm"):
        if flag in data and not isinstance(data[flag], bool):
            problems.append(f"{where}.{flag}: is true or false.")
    if data.get("held") is True:
        return Slot(str(label), str(icon), held=True)
    command = data.get("command")
    if not isinstance(command, str) or not command:
        problems.append(f"{where}.command: every slot needs a command, or \"held\": true to keep the place for later.")
        return None
    command = RENAMED.get(command, command)
    spec = registry.get(command)
    if spec is None:
        problems.append(f"{where}.command: {command} isn't a command.{_did_you_mean(command, registry)}")
        return None
    args = data.get("args", {})
    if not isinstance(args, dict):
        problems.append(f"{where}.args: arguments are an object, such as {{ \"view\": \"today\" }}.")
        return None
    known = {a.name: a for a in spec.args}
    for name, value in args.items():
        arg = known.get(name)
        if arg is None:
            takes = f"takes {', '.join(known)}" if known else "takes no arguments"
            problems.append(f"{where}.args.{name}: {command} {takes}.{_did_you_mean(name, known)}")
        elif (why := arg.problem(value)) is not None:
            problems.append(f"{where}.args.{name}: {value} isn't allowed; it {why}.{_did_you_mean(value, arg.choices)}")
    args = {name: known[name].current(value) if name in known else value for name, value in args.items()}
    return Slot(str(label), str(icon), command, {**{a.name: a.default for a in spec.args}, **args}, data.get("confirm") is True)


def _check_numbers(where: str, data: Any, kind: type, problems: list[str], least: int = 0) -> Any:
    """A ``Timing`` or ``PanelSettings`` from its object in the file, with its defaults for what's left out."""
    if data is None:
        return kind()
    if not isinstance(data, dict):
        problems.append(f"{where}: is an object.")
        return kind()
    names = {f.name: f for f in fields(kind)}
    values: dict[str, Any] = {}
    for key, value in data.items():
        if key not in names:
            problems.append(f"{where}.{key}: isn't a setting. It has {', '.join(names)}.{_did_you_mean(key, names)}")
            continue
        default = names[key].default
        if isinstance(default, bool):
            if not isinstance(value, bool):
                problems.append(f"{where}.{key}: is true or false.")
                continue
        elif value is None and default is None:
            pass
        elif isinstance(value, bool) or not isinstance(value, int) or value < least:
            problems.append(f"{where}.{key}: is a whole number, {least} or more.")
            continue
        values[key] = value
    return kind(**values)


def check(data: Any, registry: Mapping[str, CommandSpec], icons: Iterable[str]) -> WheelsConfig:
    """A config from the parsed file. Raises ConfigError naming every bad field."""
    problems: list[str] = []
    icon_names = set(icons)
    if not isinstance(data, dict):
        raise ConfigError(["The file holds one JSON object, with \"wheels\" in it."])
    allowed = ("$schema", "wheels", "timing", "today_panel")
    for key in data:
        if key not in allowed:
            problems.append(f"{key}: the file has {', '.join(allowed[1:])}.{_did_you_mean(key, allowed)}")
    raw = data.get("wheels")
    if not isinstance(raw, list) or not raw:
        raise ConfigError([*problems, "wheels: is a list of wheels, with at least one."])
    wheels: list[Wheel] = []
    seen: set[str] = set()
    for i, w in enumerate(raw):
        where = f"wheels[{i}]"
        if not isinstance(w, dict):
            problems.append(f"{where}: a wheel is an object with an id, a name and slots.")
            continue
        for key in w:
            if key not in ("id", "name", "slots"):
                problems.append(f"{where}.{key}: a wheel has id, name and slots.{_did_you_mean(key, ('id', 'name', 'slots'))}")
        wheel_id = w.get("id")
        if not isinstance(wheel_id, str) or not _WHEEL_ID.match(wheel_id):
            problems.append(f"{where}.id: is lower case letters, digits, - and _, such as \"capture\". It's the key in Settings' hotkeys.")
            wheel_id = f"wheel{i}"
        elif wheel_id in seen:
            problems.append(f"{where}.id: {wheel_id} is already another wheel's. Give each wheel its own.")
        seen.add(wheel_id)
        name = w.get("name")
        if not isinstance(name, str) or not name.strip():
            problems.append(f"{where}.name: every wheel needs a name, as text.")
            name = wheel_id
        slots_in = w.get("slots")
        if not isinstance(slots_in, dict) or not slots_in:
            problems.append(f"{where}.slots: is an object keyed by direction: {', '.join(DIRECTIONS)}.")
            continue
        slots: dict[str, Slot] = {}
        for d, s in slots_in.items():
            if d not in DIRECTIONS:
                problems.append(f"{where}.slots.{d}: isn't a direction. Use {', '.join(DIRECTIONS)}.")
                continue
            slot = _check_slot(f"{where}.slots.{d}", s, registry, icon_names, problems)
            if slot is not None:
                slots[d] = slot
        wheels.append(Wheel(wheel_id, name.strip(), slots))
    timing = _check_numbers("timing", data.get("timing"), Timing, problems)
    panel = _check_numbers("today_panel", data.get("today_panel"), PanelSettings, problems, least=1)
    if problems:
        raise ConfigError(problems)
    return WheelsConfig(tuple(wheels), timing, panel)


def parse(text: str, registry: Mapping[str, CommandSpec], icons: Iterable[str]) -> WheelsConfig:
    """A config from the file's text. Raises ConfigError."""
    try:
        data = json.loads(strip_comments(text))
    except ValueError as e:
        line = f"line {e.lineno}, column {e.colno}" if isinstance(e, json.JSONDecodeError) else "somewhere"
        reason = e.msg if isinstance(e, json.JSONDecodeError) else str(e)
        raise ConfigError([f"{CONFIG_FILE.name}, {line}: this isn't JSON: {reason}. Check for a missing comma or quote."]) from e
    return check(data, registry, icons)


def load(data_root: Path, registry: Mapping[str, CommandSpec], icons: Iterable[str]) -> WheelsConfig:
    """The config file's contents. Raises ConfigError, including when it can't be read."""
    try:
        text = (data_root / CONFIG_FILE).read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as e:
        raise ConfigError([f"{CONFIG_FILE.name} can't be read: {type(e).__name__}."]) from e
    return parse(text, registry, icons)


def schema(registry: Mapping[str, CommandSpec], icons: Iterable[str]) -> dict[str, Any]:
    """The JSON schema VS Code checks the file against, from the same table DocRepo checks it with."""
    def slot_for(spec: CommandSpec) -> dict[str, Any]:
        def arg_for(a: Arg) -> dict[str, Any]:
            if a.kind == "bool":
                return {"type": "boolean"}
            if a.kind == "text":  # release 5.149: a saved set's name
                return {"type": "string", "minLength": 1, "maxLength": 200}
            return {"enum": [*a.choices, *(old for old, _ in a.renamed)]}

        args = {a.name: arg_for(a) for a in spec.args}
        return {"if": {"properties": {"command": {"const": spec.id}}, "required": ["command"]},
                "then": {"properties": {"args": {"type": "object", "properties": args, "additionalProperties": False}}}}

    slot = {
        "type": "object", "required": ["label"], "additionalProperties": False,
        "properties": {
            "label": {"type": "string", "minLength": 1, "description": "What the wheel shows."},
            "icon": {"enum": sorted(icons), "description": "One of DocRepo's own icons."},
            # An old name still works (``RENAMED``), so the schema doesn't flag the owner's file for it.
            "command": {"enum": [*sorted(registry), *RENAMED], "markdownEnumDescriptions": [
                *(registry[k].title for k in sorted(registry)), *(f"Its old name: {new}" for new in RENAMED.values())]},
            "args": {"type": "object"},
            "confirm": {"type": "boolean", "description": "Only lights up, and asks for Enter before it runs."},
            "held": {"type": "boolean", "description": "Keeps the place for later: greyed, and doing nothing."},
        },
        "anyOf": [{"required": ["command"]}, {"required": ["held"]}],
        "allOf": [slot_for(spec) for spec in registry.values()],
    }

    def numbers(kind: type) -> dict[str, Any]:
        props: dict[str, Any] = {}
        for f in fields(kind):
            props[f.name] = {"type": "boolean"} if isinstance(f.default, bool) else {"type": ["integer", "null"] if f.default is None else "integer", "minimum": 0}
        return {"type": "object", "properties": props, "additionalProperties": False}

    return {
        "$schema": "http://json-schema.org/draft-07/schema#", "title": "DocRepo's wheels", "type": "object",
        "required": ["wheels"], "additionalProperties": False,
        "properties": {
            "$schema": {"type": "string"},
            "wheels": {"type": "array", "minItems": 1, "items": {
                "type": "object", "required": ["id", "name", "slots"], "additionalProperties": False,
                "properties": {"id": {"type": "string", "pattern": "^[a-z0-9][a-z0-9_-]*$"}, "name": {"type": "string", "minLength": 1},
                               "slots": {"type": "object", "minProperties": 1, "additionalProperties": False,
                                         "properties": {d: slot for d in DIRECTIONS}}},
            }},
            "timing": numbers(Timing),
            "today_panel": numbers(PanelSettings),
        },
    }


#: The file DocRepo writes the first time, with a comment on every command.
DEFAULT_TEXT = """\
// DocRepo's navigation wheels. Edit this file and save it: DocRepo checks it and reloads it at once. If something's wrong, a
// notification names the field, and the last good wheels stay in use. DocRepo never writes this file again, so your comments stay.
//
// Each wheel gets a hotkey in Settings, under its id. A slot goes under a direction: N, NE, E, SE, S, SW, W or NW. Using only
// N, E, S and W keeps the wheel a cross, and a two-arrow chord there selects nothing. Adding a diagonal makes it 8-way, and
// nothing that was there moves. A slot has a label, and:
//   "icon"     one of DocRepo's icons (wheels.schema.json lists them; VS Code offers them as you type)
//   "command"  one of the commands below, with its "args"
//   "confirm"  true: the slot only lights up, and asks for Enter before it runs
//   "held"     true: keeps the place for later, greyed and doing nothing
{
  "$schema": "./wheels.schema.json",
  "wheels": [
    {
      "id": "capture",
      "name": "Capture",
      "slots": {
        // capture.new: the capture window, empty; a capture open with something in it goes to Drafts first.
        //   args: "mode" is note, new_task or update; "blank": false keeps the open capture instead.
        "N": { "label": "Blank capture", "icon": "add", "command": "capture.new" },
        // capture.selection: the pinned window, with the email or file selected in the window you were in.
        "E": { "label": "Email or file", "icon": "mail", "command": "capture.selection" },
        // today.new_item: a quick task on Today, as Ctrl+Shift+D makes one.
        "S": { "label": "Today item", "icon": "sun", "command": "today.new_item" },
        // capture.meeting: notes of a discussion or meeting, with its summary and transcript.
        "W": { "label": "Discussion or meeting", "icon": "people", "command": "capture.meeting" },
        // capture.recent: the last captures saved; Enter opens one at its block on its notes page, to work on its words there.
        "NE": { "label": "Recent captures", "icon": "activity", "command": "capture.recent" }
        // capture.pin: the plain pinned window, on no wheel by default. To use it, add a comma after the line above, and:
        // "NW": { "label": "Pinned", "icon": "pin", "command": "capture.pin" }
      }
    },
    {
      "id": "browse",
      "name": "Browse",
      "slots": {
        // browse.view: the browse tool on a view. "view" is any of its views: today, tasks, agenda, activity, priorities and so on.
        "N": { "label": "Task tree", "icon": "tasks", "command": "browse.view", "args": { "view": "tasks" } },
        // search.tasks: task search. "then" is what Enter opens: task (as Settings' Open a task in says, its work window to start), or find_files; Ctrl+Enter opens the other.
        "E": { "label": "Task search", "icon": "task", "command": "search.tasks" },
        // search.files: file search, across every task's files and saved emails.
        "S": { "label": "File search", "icon": "file", "command": "search.files" },
        // search.everything: the browse tool, with the cursor in Search everything.
        "W": { "label": "Search everything", "icon": "search", "command": "search.everything" },
        // glossary.lookup: a glossary's rows, narrowed as you type; Enter copies a row's tag, to paste where you were.
        "NE": { "label": "Glossary lookup", "icon": "tagged", "command": "glossary.lookup" }
      }
    },
    {
      "id": "execution",
      "name": "Execution",
      "slots": {
        "N": { "label": "Today", "icon": "sun", "command": "browse.view", "args": { "view": "today" } },
        // today.panel: the Today side panel. "do" is toggle, open or close.
        "E": { "label": "Today panel", "icon": "sidebar", "command": "today.panel" },
        // summary.open: the quick summary, a person's, an agenda's or a label's, from one box.
        "S": { "label": "Quick summary", "icon": "agenda", "command": "summary.open" },
        //   args: "set" opens a saved set by its name, for one used every day: in a free place on another wheel, such as the Browse wheel's
        //   "SE": { "label": "Morning meeting", "icon": "people", "command": "summary.open", "args": { "set": "Morning meeting" } }
        // current.open: back to the task you're working on, its workspace in front (release 5.177); on no wheel by default,
        //   for a free place on another wheel, such as the Browse wheel's "NW": { "label": "Back to it", "icon": "workspace", "command": "current.open" },
        // find_files.current: Find files for the task selected in the browse tool, or the last one opened.
        "W": { "label": "Find files", "icon": "open", "command": "find_files.current" },
        // progress.log: Log progress on a task: a call, a talk, or anything done. For an email, its hotkey over Outlook.
        "NE": { "label": "Log progress", "icon": "mail", "command": "progress.log" },
        // mail.new: a new email in Outlook for a task you pick, Now's first (Enter takes the current task): a T-mail. No task: a plain one.
        "SW": { "label": "New email", "icon": "type-mail", "command": "mail.new" },
        // meeting.invite: a new Outlook meeting request for a task you pick, Now's first, its subject the task's title. No task: a plain one.
        "NW": { "label": "Meeting invite", "icon": "calendar", "command": "meeting.invite" },
        // sort.review: the sort's review, the latest sort's emails, decisions and tasks waiting for your yes; once none waits, what it did.
        "SE": { "label": "Review the sort", "icon": "review", "command": "sort.review" }
      }
    }
  ],
  // Times are in ms. tap_ms: a hotkey up by then leaves the wheel open. release_grace_ms: a diagonal's second key has this long.
  // draw_ms: 0 shows the whole wheel at once. Above that, only its centre shows until then, so a pick made by then never shows the rest.
  // idle_ms: an untouched wheel closes then. animation_ms: that later ring's fade in, and the panel's widening (0 for none; none when Windows' animation effects are off).
  "timing": { "tap_ms": 200, "release_grace_ms": 80, "draw_ms": 0, "idle_ms": 10000, "animation_ms": 80 },
  // The Today side panel. hover_ms: null uses Windows' own hover time (0.4 s). inner_edge_hover_ms: on an edge between monitors.
  // exclude_from_capture: keeps it out of screen shares, and so out of screenshots and compliance recordings too. Ask IT first.
  "today_panel": { "rest_width": 180, "hover_width": 320, "detail_width": 420, "hover": true, "hover_ms": null,
                   "inner_edge_hover_ms": 700, "contract_ms": 1500, "hide_on_full_screen": true, "exclude_from_capture": false }
}
"""


#: What releases 5.41 to 5.43 wrote about ``draw_ms``.
_OLD_DRAW_COMMENT = "// draw_ms: the full wheel draws then, so a pick made by then never shows it (0 draws it at once)."
_OLD_DRAW_VALUE = '"draw_ms": 333'
_DRAW_COMMENT = "// draw_ms: 0 shows the whole wheel at once. Above that, only its centre shows until then, so a pick made by then never shows the rest."


def draw_at_once(text: str) -> str:
    """Release 5.43.1: a file that still has the old value beside the old comment shows the whole wheel at once. The old
    comment goes with it, so a 333 you set yourself afterwards stays, and every other line is left as it was."""
    if _OLD_DRAW_COMMENT in text and _OLD_DRAW_VALUE in text:
        return text.replace(_OLD_DRAW_COMMENT, _DRAW_COMMENT).replace(_OLD_DRAW_VALUE, '"draw_ms": 0')
    return text


#: What releases 5.41 to 5.130 wrote on the Execution wheel's S: the agent window's place, held (decisions 178 and 212).
_OLD_S_COMMENT = "// The agent window's place, for when it comes."
_OLD_S_SLOT = '"S": { "label": "Agent window", "held": true }'
_S_COMMENT = "// summary.open: the quick summary, a person's, an agenda's or a label's, from one box."
_S_SLOT = '"S": { "label": "Quick summary", "icon": "agenda", "command": "summary.open" }'


def summary_slot(text: str) -> str:
    """Release 5.131 (the quick summary plan's decision 517): a file whose Execution wheel still holds S for the agent window,
    as the default wrote it, gets the quick summary there. A slot you've changed stays yours, and so does every other line."""
    if _OLD_S_SLOT not in text or text.count(_OLD_S_SLOT) != 1:
        return text
    return text.replace(_OLD_S_COMMENT, _S_COMMENT).replace(_OLD_S_SLOT, _S_SLOT)


#: What releases 5.131 to 5.138 wrote last on the Execution wheel (release 5.139 adds NE after it).
_OLD_W_SLOT = '"W": { "label": "Find files", "icon": "open", "command": "find_files.current" }\n      }'
_NE_SLOTS = ('"W": { "label": "Find files", "icon": "open", "command": "find_files.current" },\n'
             '        // progress.log: Log progress on a task: a call, a talk, or anything done. For an email, its hotkey over Outlook.\n'
             '        "NE": { "label": "Log progress", "icon": "mail", "command": "progress.log" }\n      }')


def progress_slot(text: str) -> str:
    """Release 5.139 (the email progress plan's decision 583): a file whose Execution wheel still ends with Find files as
    the default wrote it, and has no Log progress anywhere, gets Log progress on the wheel's NE. A wheel you've changed
    stays yours, and so does every other line."""
    if "progress.log" in text or text.count(_OLD_W_SLOT) != 1:
        return text
    return text.replace(_OLD_W_SLOT, _NE_SLOTS)


#: What releases 5.41 to 5.157 wrote last on the Capture wheel (release 5.158 adds NE after it, and moves the pin's
#: suggestion to NW), with "{nl}" for the file's own line ending.
_OLD_CAPTURE_END = ('"W": { "label": "Meeting", "icon": "people", "command": "capture.meeting" }{nl}'
                    '        // capture.pin: the plain pinned window, on no wheel by default. To use it, add a comma after the line above, and:{nl}'
                    '        // "NE": { "label": "Pinned", "icon": "pin", "command": "capture.pin" }{nl}'
                    '      }')
_RECENT_END = ('"W": { "label": "Meeting", "icon": "people", "command": "capture.meeting" },{nl}'
               '        // capture.recent: the last captures saved; Enter opens one at its block on its notes page, to work on its words there.{nl}'
               '        "NE": { "label": "Recent captures", "icon": "activity", "command": "capture.recent" }{nl}'
               '        // capture.pin: the plain pinned window, on no wheel by default. To use it, add a comma after the line above, and:{nl}'
               '        // "NW": { "label": "Pinned", "icon": "pin", "command": "capture.pin" }{nl}'
               '      }')


def _capture_ne_free(text: str) -> bool:
    """Whether the file's Capture wheel has no NE slot, read as DocRepo reads the file; False when it can't be read."""
    try:
        data = json.loads(strip_comments(text))
    except ValueError:
        return False
    wheels = data.get("wheels") if isinstance(data, dict) else None
    capture = next((w for w in wheels if isinstance(w, dict) and w.get("id") == "capture"), None) if isinstance(wheels, list) else None
    return isinstance(capture, dict) and isinstance(capture.get("slots"), dict) and "NE" not in capture["slots"]


def recent_slot(text: str) -> str:
    """Release 5.158 (the recent captures plan's decision 723): a file whose Capture wheel still ends with Meeting as the
    default wrote it, whose NE is free, and that names Recent captures nowhere, gets Recent captures on the wheel's NE, with
    the pinned window's suggestion moved to NW. A wheel you've changed stays yours, and so does every other line; the command
    is still on Ctrl+K."""
    if "capture.recent" in text:
        return text
    nl = "\r\n" if "\r\n" in text else "\n"
    old = _OLD_CAPTURE_END.replace("{nl}", nl)
    if text.count(old) != 1 or not _capture_ne_free(text):
        return text
    return text.replace(old, _RECENT_END.replace("{nl}", nl))


#: The Capture wheel's W as releases 5.41 to 5.169 wrote it, its comment above it (release 5.170 renames the mode,
#: decision 794), and what it says now. The slot's own words, without the comma after it or the line's end.
_OLD_MEETING_COMMENT = "// capture.meeting: meeting notes."
_MEETING_COMMENT = "// capture.meeting: notes of a discussion or meeting, with its summary and transcript."
_OLD_MEETING_SLOT = '"W": { "label": "Meeting", "icon": "people", "command": "capture.meeting" }'
_MEETING_SLOT = '"W": { "label": "Discussion or meeting", "icon": "people", "command": "capture.meeting" }'


def discussion_slot(text: str) -> str:
    """Release 5.170 (the discussions plan's decision 794): the Capture wheel's W, still labelled Meeting as the default
    wrote it, reads Discussion or meeting, once. A slot you've relabelled, moved or given another command stays yours, and
    so does every other line."""
    if text.count(_OLD_MEETING_SLOT) != 1:
        return text
    return text.replace(_OLD_MEETING_COMMENT, _MEETING_COMMENT).replace(_OLD_MEETING_SLOT, _MEETING_SLOT)


#: The Browse wheel's last slot as releases 5.41 to 5.171 wrote it, with "{nl}" for the file's own line ending, and what
#: release 5.172 writes in its place: the glossary lookup on its NE after it (the glossaries plan's decision 808).
_OLD_BROWSE_END = ('"W": { "label": "Search everything", "icon": "search", "command": "search.everything" }{nl}'
                   '      }')
_LOOKUP_END = ('"W": { "label": "Search everything", "icon": "search", "command": "search.everything" },{nl}'
               "        // glossary.lookup: a glossary's rows, narrowed as you type; Enter copies a row's tag, to paste where you were.{nl}"
               '        "NE": { "label": "Glossary lookup", "icon": "tagged", "command": "glossary.lookup" }{nl}'
               '      }')


def _slot_free(text: str, wheel_id: str, direction: str) -> bool:
    """Whether the file's wheel ``wheel_id`` has no slot at ``direction``, read as DocRepo reads the file; False when it
    can't be read or has no such wheel."""
    try:
        data = json.loads(strip_comments(text))
    except ValueError:
        return False
    wheels = data.get("wheels") if isinstance(data, dict) else None
    wheel = next((w for w in wheels if isinstance(w, dict) and w.get("id") == wheel_id), None) if isinstance(wheels, list) else None
    return isinstance(wheel, dict) and isinstance(wheel.get("slots"), dict) and direction not in wheel["slots"]


def lookup_slot(text: str) -> str:
    """Release 5.172 (the glossaries plan's decision 808): a file whose Browse wheel, the one with the searches, still ends
    with Search everything as the default wrote it, whose NE (its first diagonal) is free, and that names the lookup nowhere,
    gets the glossary lookup on the wheel's NE, once. A wheel you've changed stays yours, and so does every other line; the
    command is still on Ctrl+K and its own hotkey."""
    if "glossary.lookup" in text:
        return text
    nl = "\r\n" if "\r\n" in text else "\n"
    old = _OLD_BROWSE_END.replace("{nl}", nl)
    if text.count(old) != 1 or not _slot_free(text, "browse", "NE"):
        return text
    return text.replace(old, _LOOKUP_END.replace("{nl}", nl))


#: The Execution wheel's last slot as releases 5.139 to 5.251 wrote it, Log progress on NE; and what release 5.252 (the group
#: C plan's decisions 1146 and 1153) adds after it, A new email on SW and A meeting invite on NW, each with its comment above
#: it, with "{nl}" for the file's own line ending. ``_OLD_EXECUTION_END`` and ``_MAIL_INVITE_END`` are the wheel's end before
#: and after, in the default.
_LOG_PROGRESS_SLOT = '"NE": { "label": "Log progress", "icon": "mail", "command": "progress.log" }'
_MAIL_SLOT = ("        // mail.new: a new email in Outlook for a task you pick, Now's first (Enter takes the current task): a T-mail. "
              "No task: a plain one.{nl}"
              '        "SW": { "label": "New email", "icon": "type-mail", "command": "mail.new" }')
_INVITE_SLOT = ("        // meeting.invite: a new Outlook meeting request for a task you pick, Now's first, its subject the task's title. "
                "No task: a plain one.{nl}"
                '        "NW": { "label": "Meeting invite", "icon": "calendar", "command": "meeting.invite" }')
_WHEEL_CLOSE = "{nl}      }"
_OLD_EXECUTION_END = _LOG_PROGRESS_SLOT + _WHEEL_CLOSE
_MAIL_INVITE_END = _LOG_PROGRESS_SLOT + ",{nl}" + _MAIL_SLOT + ",{nl}" + _INVITE_SLOT + _WHEEL_CLOSE
#: The lines the Execution wheel may end with as a default wrote it, for ``mail_invite_slots`` to add after (decision 1153):
#: Log progress's NE. A release that adds a slot after it before this upgrade meets a file adds its line here.
_EXECUTION_ENDS = (_LOG_PROGRESS_SLOT,)
#: ``current.open``'s suggestion as releases 5.177 to 5.251 wrote it, on the Execution wheel's NW, and where it points now.
_OLD_CURRENT_COMMENT = '//   for a place of its own, such as "NW": { "label": "Back to it", "icon": "workspace", "command": "current.open" },'
_CURRENT_COMMENT = ("//   for a free place on another wheel, such as the Browse wheel's \"NW\": "
                    '{ "label": "Back to it", "icon": "workspace", "command": "current.open" },')


def mail_invite_slots(text: str, ends: Sequence[str] = _EXECUTION_ENDS) -> str:
    """Release 5.252 (decisions 1146 and 1153): a file whose Execution wheel still ends as the default wrote it (one of
    ``ends``, then the wheel's close, in the file's own line ending) gets A new email on SW and A meeting invite on NW, each
    only when its place is free and its command is named nowhere in the file, once. With NW added, ``current.open``'s
    suggestion, which named NW, points to another wheel. A wheel you've changed stays yours, and so does every other line;
    both commands are still on Ctrl+K and their own hotkeys."""
    adds = [slot for direction, command, slot in (("SW", "mail.new", _MAIL_SLOT), ("NW", "meeting.invite", _INVITE_SLOT))
            if command not in text and _slot_free(text, "execution", direction)]
    if not adds:
        return text
    nl = "\r\n" if "\r\n" in text else "\n"
    close = _WHEEL_CLOSE.replace("{nl}", nl)
    end = next((e for e in ends if text.count(e + close) == 1), None)
    if end is None:
        return text
    slots = ("," + nl).join(s.replace("{nl}", nl) for s in adds)
    upgraded = text.replace(end + close, end + "," + nl + slots + close)
    if _INVITE_SLOT in adds and upgraded.count(_OLD_CURRENT_COMMENT) == 1:
        upgraded = upgraded.replace(_OLD_CURRENT_COMMENT, _CURRENT_COMMENT)
    return upgraded


#: Task search's comment on the Browse wheel as releases 5.41, 5.43.1 and 5.98 to 5.257 wrote it, each saying Enter opens
#: what ``then`` names, with no word of the task as Settings opens it; and what release 5.258 (decision 1163) says instead.
_OLD_TASK_SEARCH_COMMENTS = (
    "// search.tasks: task search. \"then\" is what Enter opens: page (the task's page) or task_view; Ctrl+Enter opens the other.",
    "// search.tasks: task search. \"then\" is what Enter opens: task_view, or page (the task's page in the browse tool); Ctrl+Enter "
    "opens the other.",
    "// search.tasks: task search. \"then\" is what Enter opens: find_files, or page (the task's page in the browse tool); Ctrl+Enter "
    "opens the other.",
)
_TASK_SEARCH_COMMENT = ("// search.tasks: task search. \"then\" is what Enter opens: task (as Settings' Open a task in says, its work window "
                        "to start), or find_files; Ctrl+Enter opens the other.")


def task_search_comment(text: str) -> str:
    """Release 5.258 (the design workspace's docs/mods/task-search-open-plan.md, decision 1163): Task search's Enter opens the
    task, as Settings' Open a task in says, unless its slot's ``then`` is ``find_files``. A file with one of the comments an
    earlier default wrote above the slot, once, gets the new one in its place; the slot and every other line stay as they
    were, and a "then" you set still decides."""
    for old in _OLD_TASK_SEARCH_COMMENTS:
        if text.count(old) == 1:
            return text.replace(old, _TASK_SEARCH_COMMENT)
    return text


#: The Execution wheel's last slot as releases 5.252 to 5.263 wrote it, A meeting invite on NW; and what release 5.264 (the
#: email intake's decision 1222) adds after it, Review the sort on SE, its comment above it, with "{nl}" for the file's own
#: line ending. The saved set's suggestion, which named SE, points to another wheel.
_INVITE_LINE = '"NW": { "label": "Meeting invite", "icon": "calendar", "command": "meeting.invite" }'
_SORT_SLOT = ("        // sort.review: the sort's review, the latest sort's emails, decisions and tasks waiting for your yes; once none "
              "waits, what it did.{nl}"
              '        "SE": { "label": "Review the sort", "icon": "review", "command": "sort.review" }')
_OLD_SET_COMMENT = '//   args: "set" opens a saved set by its name, for one used every day: in a place of its own, such as'
_SET_COMMENT = ('//   args: "set" opens a saved set by its name, for one used every day: in a free place on another wheel, such as the '
                "Browse wheel's")


def sort_slot(text: str) -> str:
    """Release 5.264 (decision 1222): a file whose Execution wheel still ends with A meeting invite as the default wrote it,
    whose SE is free, and that names ``sort.review`` nowhere, gets Review the sort on the wheel's SE, once, as Log progress
    came (``progress_slot``); the saved set's suggestion, which named SE, then points to another wheel. A wheel you've
    changed stays yours, and so does every other line; the command is still on Ctrl+K."""
    if "sort.review" in text or not _slot_free(text, "execution", "SE"):
        return text
    nl = "\r\n" if "\r\n" in text else "\n"
    close = _WHEEL_CLOSE.replace("{nl}", nl)
    if text.count(_INVITE_LINE + close) != 1:
        return text
    upgraded = text.replace(_INVITE_LINE + close, _INVITE_LINE + "," + nl + _SORT_SLOT.replace("{nl}", nl) + close)
    if upgraded.count(_OLD_SET_COMMENT) == 1:
        upgraded = upgraded.replace(_OLD_SET_COMMENT, _SET_COMMENT)
    return upgraded


def write_defaults(fs: SafeFS, data_root: Path, registry: Mapping[str, CommandSpec], icons: Iterable[str]) -> None:
    """The config file, if there isn't one, and always the schema beside it, which is DocRepo's own."""
    path = data_root / CONFIG_FILE
    if not path.exists():
        fs.write_text(path, DEFAULT_TEXT)
    else:
        try:
            text = path.read_bytes().decode("utf-8-sig")  # as bytes, so its line endings stay
        except (OSError, UnicodeDecodeError):
            text = ""  # loading it says what's wrong
        upgraded = sort_slot(task_search_comment(mail_invite_slots(lookup_slot(discussion_slot(recent_slot(progress_slot(summary_slot(
            draw_at_once(text)))))))))
        if upgraded != text:
            fs.write_text(path, upgraded)
    fs.write_text(data_root / SCHEMA_FILE, json.dumps(schema(registry, icons), indent=1) + "\n")


def hotkey_rows(data_root: Path, registry: Mapping[str, CommandSpec], icons: Iterable[str]) -> list[tuple[str, str]]:
    """Each wheel's (id, name) for Settings' hotkey boxes: the file's, or the default's when it can't be used."""
    try:
        config = load(data_root, registry, icons)
    except ConfigError:
        config = parse(DEFAULT_TEXT, registry, icons)
    return [(w.id, w.name) for w in config.wheels]
