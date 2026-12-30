"""The browse tool's Settings view: the paths and other settings in settings.json, and where the data root is.

Nothing here is a path in the code: the owner enters the data root and the
backup folder here, and they're kept in location.json and settings.json.
"""
from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QTime
from PySide6.QtGui import QFont, QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTimeEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from docrepo import __version__, backup, capacity, db, diagnose, hotkey, layer0, meeting_agents, outlook, prompts, search, startup, stock_headings, tagged
from docrepo import wheels_config
from docrepo import tagged_masks as masks
from docrepo.config import (INTAKE_MAX_DAYS, INTAKE_PULLS, OPEN_TASKS_IN, REVIEW_DAYS, THEMES, Settings, data_root_problem, init_data_root, intake_paths,
                            make_safe_fs, resolve_data_root, save_location)
from docrepo.dates import WEEKDAYS, long_date, stamp
from docrepo.links import check_link_template
from docrepo.markup import esc
from docrepo.model import Model
from docrepo.pages import write_pages
from docrepo.safe_fs import WriteRefused
from docrepo.ui import filed_itself, tokens
from docrepo.ui.tokens import C
from docrepo.ui.context import AppContext
from docrepo.ui.icons import icon, set_fold
from docrepo.ui.look import LOOK, Help, _gated, set_hints
from docrepo.ui.wheel_commands import SPECS, icon_names
from docrepo.ui.widgets import Toggle

log = logging.getLogger(__name__)

#: Settings whose change means the capacity calendar is built again.
CALENDAR_KEYS = ("workdays", "capacity_horizon_years")


class SettingsProblem(ValueError):
    """A setting that can't be saved as entered."""


def _inside(path: Path, folder: Path) -> bool:
    try:
        path.resolve().relative_to(folder.resolve())
        return True
    except ValueError:
        return False


def check_values(ctx: AppContext, values: dict[str, Any]) -> dict[str, Any]:
    """The values, checked and tidied. Raises SettingsProblem naming the first one that's wrong."""
    out = dict(values)
    keys = out.get("hotkey", "").strip()
    try:
        taken = {hotkey.parse_hotkey(keys): "the capture window"}
    except ValueError as e:
        raise SettingsProblem(f"The hotkey {keys or '(empty)'} can't be used: {e}") from e
    out["hotkey"] = keys
    for setting, label in hotkey.HOTKEYS[1:]:  # the others are off when empty (mods log round 1)
        if setting not in out:
            continue
        keys = (out[setting] or "").strip()
        out[setting] = keys
        if setting == "progress_hotkey" and hotkey.is_off(keys):  # release 5.332: it has a default, so none is kept as off
            out[setting] = hotkey.OFF
            continue
        if not keys:
            continue
        try:
            combo = hotkey.parse_hotkey(keys)
        except ValueError as e:
            raise SettingsProblem(f"The hotkey for {label.lower()}, {keys}, can't be used: {e}") from e
        if combo in taken:
            raise SettingsProblem(f"{keys} is already the hotkey for {taken[combo]}. Give each hotkey its own keys.")
        taken[combo] = label.lower()
    if "wheel_hotkeys" in out:  # the wheels' hotkeys (release 5.41): off when empty too
        wheels = {}
        for wheel_id, keys in out["wheel_hotkeys"].items():
            keys = (keys or "").strip()
            if not keys:
                continue
            try:
                combo = hotkey.parse_hotkey(keys)
            except ValueError as e:
                raise SettingsProblem(f"The hotkey for the {wheel_id} wheel, {keys}, can't be used: {e}") from e
            if combo in taken:
                raise SettingsProblem(f"{keys} is already the hotkey for {taken[combo]}. Give each hotkey its own keys.")
            taken[combo] = f"the {wheel_id} wheel"
            wheels[wheel_id] = keys
        out["wheel_hotkeys"] = wheels
    backup = (out.get("backup_dir") or "").strip()
    if backup:
        path = Path(backup)
        if not path.is_absolute():
            raise SettingsProblem("The backup folder needs a full path, starting with a drive letter or \\\\server\\share.")
        if _inside(path, ctx.data_root):
            raise SettingsProblem("The backup folder can't be inside the data root. Pick a folder outside it, such as on another drive.")
    out["backup_dir"] = backup or None
    copilot = (out.get("copilot_folder") or "").strip()
    if copilot:
        path = Path(copilot)
        if not path.is_absolute():
            raise SettingsProblem("Copilot's folder needs a full path, starting with a drive letter or \\\\server\\share.")
        if _inside(path, ctx.data_root):
            raise SettingsProblem("Copilot's folder can't be inside the data root. DocRepo only reads it, and Copilot writes nothing there.")
    out["copilot_folder"] = copilot or None
    if "meeting_agents_models" in out:  # release 5.280, decision 1370: only plain model IDs reach the agents' files
        models = out["meeting_agents_models"]
        models = [m.strip() for m in (models.split(",") if isinstance(models, str) else models or [])]
        if not all(meeting_agents.plain_model(m) for m in models if m):
            raise SettingsProblem("A model for the meeting agents can have letters, digits, spaces and . _ + - ( ) / : @ only, "
                                  "as VS Code's completions insert its ID; put commas between models.")
        out["meeting_agents_models"] = meeting_agents.model_ids(models)
    if not out.get("workdays"):
        raise SettingsProblem("Pick at least one workday, or the capacity calendar has no days to spread hours over.")
    out["event_words"] = [w.strip().lower() for w in out.get("event_words", []) if w.strip()]
    names = [w.strip() for w in out.get("reference_fields", []) if w.strip()]
    if len({n.lower() for n in names}) < len(names):
        raise SettingsProblem("Give each reference field its own name.")
    out["reference_fields"] = names
    links = {k.strip(): v.strip() for k, v in (out.get("reference_links") or {}).items() if k.strip() in names and v.strip()}
    for name, template in links.items():  # release 5.67, decision 320
        why = check_link_template(template)
        if why:
            raise SettingsProblem(f"{name}'s link address needs to be one that {why}, such as https://example.com/record/{{}}.")
    out["reference_links"] = links
    if "review_day" in out and out["review_day"] not in REVIEW_DAYS:  # release 5.128
        raise SettingsProblem("The review day is a day of the week.")
    if "review_weeks" in out and out["review_weeks"] not in (1, 2, 4):
        raise SettingsProblem("Projects come up every 1, 2 or 4 weeks.")
    if "quiet_days" in out and not (isinstance(out["quiet_days"], int) and 1 <= out["quiet_days"] <= 365):
        raise SettingsProblem("Gone quiet is after 1 to 365 days.")
    if "intake_folders" in out:  # release 5.265: each folder's path, tidied, blank lines and repeats left out
        out["intake_folders"] = intake_paths(str(x) for x in out["intake_folders"])
    if "intake_days" in out and not (isinstance(out["intake_days"], int) and 1 <= out["intake_days"] <= INTAKE_MAX_DAYS):
        raise SettingsProblem(f"The email intake looks back 1 to {INTAKE_MAX_DAYS} days.")
    if "intake_pulls" in out and out["intake_pulls"] not in INTAKE_PULLS:  # release 5.331
        raise SettingsProblem("The email intake pulls every email, or only conversations already on a task.")
    if out.get("open_tasks_in", "workspace") not in OPEN_TASKS_IN:  # release 5.174
        raise SettingsProblem("A task opens in its work window or its page.")
    if out.get("theme", "light") not in THEMES:  # release 5.194
        raise SettingsProblem("The theme is Light, Dark or As Windows is set.")
    if out.get("me") and out["me"] not in Model(ctx.conn).people:
        raise SettingsProblem(f"There's no person {out['me']}.")
    if "tagged_patterns" in out or "tagged_never" in out:  # release 5.80
        out.update(check_tagged(out.get("tagged_patterns", ctx.settings.tagged_patterns), out.get("tagged_never", ctx.settings.tagged_never)))
    out.update(check_link_lists(out))
    if "stock_headings" in out:  # release 5.169 (decision 791)
        try:
            out["stock_headings"] = stock_headings.check(out["stock_headings"])
        except ValueError as e:
            raise SettingsProblem(str(e)) from e
    return out


def check_link_lists(values: dict[str, Any]) -> dict[str, Any]:
    """Always keep, Never keep and Other links (release 5.146, decisions 635 and 637), checked and tidied: each list's lines
    as the box has them, a line that isn't a site refused with its line number. Only the keys ``values`` holds."""
    out: dict[str, Any] = {}
    for key, name in (("links_keep", "Always keep"), ("links_drop", "Never keep")):
        if key not in values:
            continue
        lines = [str(x) for x in values[key]]
        bad = layer0.list_problem(lines)
        if bad:
            n, line, why = bad
            raise SettingsProblem(f"{name}, line {n}: “{line}” can't be used: {why}. Each line is a domain, such as zoom.us, or a "
                                  "domain and the start of a path, such as teams.microsoft.com/l/meetup-join.")
        out[key] = layer0.tidy_list(lines)
    if "other_links" in values:
        if values["other_links"] not in layer0.OTHER_LINKS:
            raise SettingsProblem("Other links are kept, shown unticked or left out.")
        out["other_links"] = values["other_links"]
    return out


def check_tagged(patterns: list[dict], never: list[str]) -> dict[str, Any]:
    """The tag patterns and Never a tag (release 5.80, decisions 372 and 375), checked and tidied: each pattern with a mask
    DocRepo can use and a name of its own (its mask when none is typed), and each Never a tag entry a tag or a start with
    *. Raises SettingsProblem naming the first that's wrong."""
    kept = []
    for n, p in enumerate(patterns, 1):
        name, mask = str(p.get("name") or "").strip(), str(p.get("mask") or "").strip()
        if not name and not mask:
            continue
        try:
            masks.parse(mask)
        except masks.MaskError as e:
            raise SettingsProblem(f"{name or f'Tag pattern {n}'}'s mask can't be used: {e}") from e
        kept.append({"name": name or mask, "mask": mask, "space": bool(p.get("space"))})
    names = [p["name"].lower() for p in kept]
    if len(set(names)) < len(names):
        raise SettingsProblem("Give each tag pattern its own name: it's what a new tagged label says it was found by.")
    for entry in never:
        why = masks.never_problem(entry)
        if why:
            raise SettingsProblem(f"Never a tag: {why}")
    return {"tagged_patterns": kept, "tagged_never": masks.never_of(never)}


def apply_tagged(ctx: AppContext) -> None:
    """The tag patterns or Never a tag changed in settings.json: docs.db's copy is made the same, everything is matched
    again from the kept words (decision 377), and Task.md's Tagged labels rows are written again."""
    tagged.use_settings(ctx.conn, ctx.settings)
    now = ctx.now()
    write_pages(Model(ctx.conn), ctx.data_root, ctx.fs, now.date(), now)


def save_never(ctx: AppContext, entries: list[str]) -> None:
    """Never a tag as given (Not a tag on a suggested label, and its Undo, release 5.80), saved to settings.json and used."""
    ctx.settings.tagged_never = masks.never_of(entries)
    ctx.settings.save(ctx.fs, ctx.data_root)
    apply_tagged(ctx)
    log.info("settings changed: tagged_never")
    ctx.settings_changed(["tagged_never"])


def update_settings(ctx: AppContext, values: dict[str, Any]) -> list[str]:
    """Save changed settings to settings.json, then do what each change needs. Returns the changed keys."""
    values = check_values(ctx, values)
    current = asdict(ctx.settings)
    changed = [k for k, v in values.items() if k in current and current[k] != v]
    if not changed:
        return []
    for k in changed:
        setattr(ctx.settings, k, values[k])
    ctx.settings.save(ctx.fs, ctx.data_root)
    if "backup_dir" in changed:
        ctx.fs = make_safe_fs(ctx.data_root, ctx.settings)
    if any(k in changed for k in CALENDAR_KEYS):
        now = ctx.now()
        capacity.rebuild_all(ctx.conn, now.date(), ctx.settings)
        write_pages(Model(ctx.conn), ctx.data_root, ctx.fs, now.date(), now)
    if "tagged_patterns" in changed or "tagged_never" in changed:  # release 5.80
        apply_tagged(ctx)
    if "stock_headings" in changed:  # release 5.169 (decision 792): the agents' page, and Contents.md's line to it
        now = ctx.now()
        write_pages(Model(ctx.conn), ctx.data_root, ctx.fs, now.date(), now, task_ids=[])
    log.info("settings changed: %s", ", ".join(changed))
    ctx.settings_changed(changed)
    return changed


def set_up_data_root(path: Path) -> str:
    """Record a new data root in location.json, setting it up first if it's new. DocRepo uses it from its next start."""
    problem = data_root_problem(path)
    if problem:
        raise SettingsProblem(f"Can't use {path} as the data root: {problem}.")
    init_data_root(path)
    settings = Settings.load(path)
    fs = make_safe_fs(path, settings)
    prompts.write_defaults(fs, path)
    db.connect(fs, path).close()
    save_location(path)
    log.info("data root recorded for the next start")
    return f"DocRepo will use {path} from its next start. Quit it from the tray icon and start it again. Your data here isn't moved."


def rebuild_everything(ctx: AppContext) -> str:
    """Rebuild the capacity calendar, every generated page and the search index, and say how many of each."""
    now = ctx.now()
    rows = capacity.rebuild_all(ctx.conn, now.date(), ctx.settings)
    pages = write_pages(Model(ctx.conn), ctx.data_root, ctx.fs, now.date(), now, all_cards=True)  # every file's card (release 5.254)
    items = search.rebuild(ctx.conn, ctx.data_root)
    return f"Rebuilt the capacity calendar ({rows} rows), {pages} changed pages and the search index ({items} items)."


class ReportDialog(QDialog):
    """The troubleshooting report, or the data root's check (release 5.89), to read through and copy."""

    def __init__(self, parent: QWidget, text: str, path: Path | None, reveal: Callable[[Path], bool], title: str = "Troubleshooting report",
                 intro_text: str | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(820, 620)
        lay = QVBoxLayout(self)
        intro = QLabel(intro_text if intro_text is not None else
                       "Read it through before you send it on: it should hold no email text, names or company details. "
                       + (f"It's saved as {path.name} in System\\diagnostics." if path else "It couldn't be saved, so copy it from here."))
        intro.setWordWrap(True)
        lay.addWidget(intro)
        self.text = QPlainTextEdit(text)
        self.text.setReadOnly(True)
        mono = QFont("Consolas")
        mono.setPointSizeF(tokens.CAPTION)
        self.text.setFont(mono)
        lay.addWidget(self.text, 1)
        # the form's footer order (release 5.193, decision 868): Show in File Explorer quiet at the left, then Copy report, and
        # Close last, the default
        buttons = QHBoxLayout()
        if path:
            show = QPushButton("Show in File Explorer", objectName="subtle")
            show.clicked.connect(lambda: reveal(path))
            buttons.addWidget(show)
        buttons.addStretch()
        self.copy = QPushButton("Copy report")
        self.copy.clicked.connect(lambda: (QGuiApplication.clipboard().setText(text), self.copy.setText("Copied")))
        buttons.addWidget(self.copy)
        close = QPushButton("Close")
        close.setDefault(True)
        close.clicked.connect(self.accept)
        buttons.addWidget(close)
        lay.addLayout(buttons)


def _row(*widgets: QWidget) -> QWidget:
    """Controls side by side, 8 px apart, as one cell of a settings card."""
    box = QWidget()
    lay = QHBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(8)
    for w in widgets:
        lay.addWidget(w)
    return box


class ReferenceFields(QWidget):
    """Settings' reference fields (release 5.9) with their link addresses (release 5.67, round 6's decision 320): a row for
    each, its name and link address side by side, then what a value of 1234 would link to, worked out as it's typed."""

    SAMPLE = "1234"

    def __init__(self) -> None:
        super().__init__()
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 12)
        self.grid.setHorizontalSpacing(8)
        self.grid.setVerticalSpacing(4)
        for col, words in enumerate(("Field", "Link address", f"A value of {self.SAMPLE} links to")):
            self.grid.addWidget(QLabel(words, objectName="hint"), 0, col)
        self.grid.setColumnStretch(1, 2)
        self.grid.setColumnStretch(2, 2)
        self.rows: list[tuple[QLineEdit, QLineEdit, QLabel, QToolButton]] = []
        self.add_button = QPushButton("Add a field")
        self.add_button.clicked.connect(lambda: self.add_row("", "", focus=True))
        self.grid.addWidget(self.add_button, 999, 0, Qt.AlignmentFlag.AlignLeft)

    def set(self, names: list[str], links: dict[str, str]) -> None:
        """Show these reference fields and their link addresses, a row each, in place of the rows there."""
        for row in self.rows:
            for w in row:
                w.deleteLater()
        self.rows = []
        for name in names:
            self.add_row(name, links.get(name, ""))

    def add_row(self, name: str, link: str, focus: bool = False) -> None:
        """Add a row for a reference field: its name, its link address and the link it makes."""
        n = len(self.rows) + 1
        name_box, link_box = QLineEdit(name), QLineEdit(link)
        name_box.setPlaceholderText("Such as Change #")
        name_box.setAccessibleName(f"Reference field {n}'s name")
        link_box.setPlaceholderText("None: its value is only copied")
        link_box.setAccessibleName(f"Reference field {n}'s link address, with {{}} where its value goes")
        link_box.setToolTip("Where the field's value goes, such as https://example.com/record/{}. With no {}, the value goes at the end.\n"
                            "With no http:// or https://, http:// goes in front, as your browser does: intranet/record? works.")
        made = QLabel(objectName="hint")
        made.setWordWrap(True)
        remove = QToolButton(text="×")
        remove.setAccessibleName(f"Remove reference field {n}")
        remove.setToolTip("Remove this field. A task's value stays, and still shows.")
        row = (name_box, link_box, made, remove)
        remove.clicked.connect(lambda: self.remove_row(row))
        link_box.textChanged.connect(lambda: self.show_made(row))
        self.rows.append(row)
        for col, w in enumerate(row):
            self.grid.addWidget(w, len(self.rows), col)
        self.show_made(row)
        if focus:
            name_box.setFocus()

    def remove_row(self, row) -> None:
        """Take a reference field's row away."""
        self.rows.remove(row)
        for w in row:
            w.deleteLater()

    def show_made(self, row) -> None:
        """Under a row, the link its address makes from an example value, or what's wrong with the address."""
        from docrepo.links import check_link_template, reference_link

        template, made = row[1].text().strip(), row[2]
        why = check_link_template(template)
        made.setText("No link: Copy only" if not template else f"Needs an address that {why}" if why else reference_link(template, self.SAMPLE))

    def names(self) -> list[str]:
        """The reference fields' names, as typed, in order."""
        return [r[0].text() for r in self.rows]

    def links(self) -> dict[str, str]:
        """Each named reference field's link address, for those that have one."""
        return {r[0].text().strip(): r[1].text().strip() for r in self.rows if r[0].text().strip() and r[1].text().strip()}


class SiteList(QWidget):
    """One of the email link filter's lists (release 5.146, decision 635): a box with one site a line, and Restore defaults
    under it, which puts the list's start back in the box (decision 639); Save settings keeps it."""

    def __init__(self, name: str, start: tuple[str, ...], placeholder: str) -> None:
        super().__init__()
        self.start = start
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 8, 0, 8)
        lay.setSpacing(4)
        self.box = QPlainTextEdit()
        self.box.setAccessibleName(name)
        self.box.setPlaceholderText(placeholder)
        self.box.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.box.setTabChangesFocus(True)
        self.box.setFixedSize(380, 132)
        lay.addWidget(self.box)
        self.restore = QPushButton("Restore defaults")
        self.restore.setToolTip(f"Puts {name}'s start back: " + (", ".join(start) if start else "empty"))
        self.restore.setAccessibleName(f"Restore {name}'s defaults")
        self.restore.clicked.connect(lambda: self.set(list(self.start)))
        lay.addWidget(self.restore, 0, Qt.AlignmentFlag.AlignRight)

    def set(self, entries: list[str]) -> None:
        self.box.setPlainText("\n".join(entries))

    def lines(self) -> list[str]:
        """Each line as typed, blank ones too, so a refused one is named by its number."""
        text = self.box.toPlainText()
        return text.split("\n") if text.strip() else []


def first_sentence(text: str) -> str:
    """A settings row's line (release 5.193, decision 868): up to its first full stop followed by a space, or all of it."""
    at = text.find(". ")
    return text if at < 0 else text[:at + 1]


class Explain(QLabel):
    """A settings row's line: its first sentence, or all of it with Show hints on, changing at once when Show hints does,
    as a ``Help`` line shows and hides (release 5.193, decision 868). All of it is in the row's tooltips."""

    def __init__(self, what: str) -> None:
        super().__init__(objectName="hint")
        self.what = what
        self.setWordWrap(True)
        self.setToolTip(what)
        _gated.add(self)
        self.apply_gate()

    def apply_gate(self) -> None:
        self.setText(self.what if LOOK.show_help else first_sentence(self.what))


class SettingsView(QWidget):
    """The form. ``message`` shows a line in the browse tool's status line."""

    def __init__(self, ctx: AppContext, message: Callable[[str], None], confirm: Callable[[str, str], bool],
                 reveal: Callable[[Path], bool] = lambda path: False, open_import: Callable[[], None] = lambda: None) -> None:
        super().__init__()
        self.ctx = ctx
        self.message = message
        self.confirm = confirm
        self.reveal = reveal
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        scroll = self.scroll = QScrollArea(objectName="settingsScroll")  # on the content card's white (release 5.193)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget()
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)
        # The visual overhaul's O6: Windows' settings cards, at most 1000 px wide. Each row has its name and a line on what it
        # does on the left, and its control on the right, as wide as what goes in it.
        page = QWidget()
        page.setMaximumWidth(1000)
        lay = QVBoxLayout(page)
        lay.setContentsMargins(24, 16, 24, 24)
        lay.setSpacing(8)
        holder = QHBoxLayout(body)
        holder.setContentsMargins(0, 0, 0, 0)
        holder.addWidget(page, 1)
        holder.addStretch(0)
        lay.addWidget(QLabel("Settings", objectName="paneTitle"))
        lay.addWidget(Help("Kept in Config\\settings.json in the data root. The data root's own location is kept in "
                           "%LOCALAPPDATA%\\DocRepo\\location.json."))

        # ---- the data root and start-up ----
        self._build_data_root(lay, open_import)
        # ---- the look (decision 7): Open a task in, Show hints and the version ----
        self._build_look(lay)
        # ---- hotkeys ----
        self._build_hotkeys(lay)
        # ---- backups ----
        self._build_backups(lay)
        # ---- calendar and reminders ----
        self._build_calendar(lay)
        # ---- Today: its meetings from the Outlook calendar (release 5.127) ----
        self._build_today(lay)
        # ---- the weekly review (release 5.128) ----
        self._build_review(lay)
        # ---- Parse and populate ----
        self._build_parse(lay)
        # ---- tagged labels' patterns, Never a tag and the tester (release 5.80) ----
        self._build_tagged(lay)
        # ---- stock headings, for every task's notes (release 5.169) ----
        self._build_stock(lay)
        # ---- files and prompts ----
        self._build_files(lay)
        # ---- Outlook (release 5.33) ----
        self._build_outlook(lay)
        # ---- the troubleshooting report, to bring to the personal computer ----
        self._build_usage(lay)
        self._build_troubleshooting(lay)
        lay.addStretch()
        # ---- the foot, outside the scroll so it's always in view (release 5.193) ----
        self._build_foot(outer)

    def _build_data_root(self, lay, open_import) -> None:
        """The data root and start-up (part of ``__init__``, release 5.95)."""
        self.where = QLabel()
        self.where.setWordWrap(True)
        self.where.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        change = QPushButton("Change data root…")
        change.clicked.connect(self.change_data_root)
        rebuild = QPushButton("Rebuild pages, calendar and search")
        rebuild.setToolTip("Rebuilds the capacity calendar, every generated page (each Task.md, Contents.md, the project and meeting "
                           "pages, and every file's card) and the search index from docs.db and the files")
        rebuild.clicked.connect(lambda: self.message(rebuild_everything(self.ctx)))
        self.startup_status = QLabel()
        self.startup_status.setWordWrap(True)
        make = QPushButton("Make the Startup shortcut")
        make.setToolTip("Makes DocRepo.lnk and opens your Startup folder next to it, for you to drag it in")
        make.clicked.connect(self.make_shortcut)
        imp = QPushButton("Import projects from Excel…")
        imp.setToolTip("A one-time import of your project list: each row becomes a top-level task")
        imp.clicked.connect(lambda: open_import())
        self._card(lay, "Data root and start-up", [
            (self.where, "", _row(change, rebuild)),
            (self.startup_status, "", _row(make)),
            ("Import your project list", "A one-time import: each row of the Excel workbook becomes a top-level task.", _row(imp)),
        ])

    def _build_look(self, lay) -> None:
        """The look (decision 7) (part of ``__init__``, release 5.95). Its Look row went with the Classic look (release 5.179)."""
        self.hints = Toggle()  # a switch: it applies the moment it's flipped (release 5.193, decision 868)
        self.hints.setAccessibleName("Show hints")
        self.hints.setToolTip("Help text, the ⓘ buttons and key badges, in every window, at once")
        self.hints.toggled.connect(self._hints_toggled)
        # Open a task in (release 5.174, the design workspace's docs/mods/today-workspace-carry-plan.md, decision 815).
        self.open_tasks_in = QComboBox()
        for key, words in OPEN_TASKS_IN.items():
            self.open_tasks_in.addItem(words, key)
        self.open_tasks_in.setFixedWidth(240)
        # Theme (release 5.194, the redesign's decision 869): light, dark or as Windows is set, from the next start.
        self.theme = QComboBox()
        for key, words in THEMES.items():
            self.theme.addItem(words, key)
        self.theme.setFixedWidth(240)
        self._card(lay, "Look", [
            ("Theme", "Light, dark, or as Windows is set when DocRepo starts. It changes at DocRepo's next start.", self.theme),
            ("Open a task in", "What a double-click or Enter on a task does, in a list, on a tile, in Task search, the quick summary and "
                               "File search. Shift does the other, and so does the second line of a task's right-click menu. A link "
                               "inside a page always goes to the task's page, and a collection opens at its page.", self.open_tasks_in),
            ("Hints", "Help text under fields, the ⓘ buttons and the keys beside controls. Hold Alt to see the letter keys, or Ctrl "
                      "for the Ctrl shortcuts, at any time.", self.hints),
            ("Version", "The release of DocRepo running now. CHANGELOG.md, beside the code, says what each brought.",
             QLabel(f"DocRepo {__version__}", objectName="version")),  # release 5.87, the review's F9
        ])

    def _build_hotkeys(self, lay) -> None:
        """Hotkeys (part of ``__init__``, release 5.95)."""
        self.me = QComboBox()
        self.me.setFixedWidth(240)
        self.hotkey = QLineEdit()
        self.hotkey.setPlaceholderText("Such as Ctrl+Shift+Space")
        self.hotkey.setFixedWidth(240)
        # Each further hotkey a row of the card's own kind (release 5.193, decision 868): its name at the left, its box at the
        # right, a hairline between rows. The wheels' rows (release 5.41, decision 216) are filled by load(), so a new wheel
        # gets its row; Use the suggested keys is the last row's control.
        more = QWidget(objectName="hotkeyRows")
        self.more_grid = QGridLayout(more)
        self.more_grid.setContentsMargins(0, 0, 0, 0)
        self.more_grid.setHorizontalSpacing(24)
        self.more_grid.setVerticalSpacing(0)
        self.more_grid.setColumnStretch(0, 1)
        self.more_hotkeys: dict[str, QLineEdit] = {}
        for setting, _label in hotkey.HOTKEYS[1:]:
            box = QLineEdit()
            box.setPlaceholderText("Off, such as Ctrl+Shift+4" if setting == "today_panel_hotkey" else "Off")
            box.setFixedWidth(200)
            self.more_hotkeys[setting] = box
        self.hotkey_labels = dict(hotkey.HOTKEYS[1:])
        self.wheel_hotkeys: dict[str, QLineEdit] = {}
        self.wheel_names: dict[str, str] = {}
        self.suggest = suggest = QPushButton("Use the suggested keys")
        suggest.setToolTip("Fills each empty box with Ctrl+Shift and its letter: " + ", ".join(hotkey.SUGGESTED.values()))
        suggest.clicked.connect(self.suggest_hotkeys)
        self._fill_hotkey_rows()
        more.hide()
        more_fold = QPushButton("Show", objectName="moreLink")  # release 5.61: each hotkey a row of its own, under a fold
        more_fold.setIcon(icon("chevron-right"))
        more_fold.clicked.connect(lambda: (more.setVisible(more.isHidden()), set_fold(more_fold, "Hide" if not more.isHidden() else "Show", not more.isHidden())))
        self._card(lay, "You and your hotkeys", [
            ("Me", "Who “I” and “me” are in captures.", self.me),
            ("Hotkey", "Opens the capture window. It needs Ctrl, Alt or Win.", self.hotkey),
            ("More hotkeys", "Each is off until you set it, but for Log progress's, which DocRepo has only while Outlook is in "
                             "front. Use the suggested keys fills the empty ones with Ctrl+Shift and the topic's letter. While "
                             "DocRepo runs, a hotkey is taken from other programs, such as Outlook's Ctrl+Shift+N. Pause hotkeys in the tray menu pauses them all.", more_fold),
            (None, None, more),
        ])

    def _build_backups(self, lay) -> None:
        """Backups (part of ``__init__``, release 5.95)."""
        self.backup = QLineEdit()
        self.backup.setPlaceholderText("Not set: no backups are made")
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._pick_backup)
        self.backup_days = QSpinBox()
        self.backup_days.setRange(1, 90)
        self.backup_days.setPrefix("every ")
        self.backup_days.setSuffix(" days")
        self.backup_keep = QSpinBox()
        self.backup_keep.setRange(1, 60)
        self.backup_keep.setSuffix(" database copies")
        self.backup_status = QLabel()
        self.backup_status.setWordWrap(True)
        now = QPushButton("Back up now")
        now.clicked.connect(self.backup_now)
        folder = QWidget()
        fl = QHBoxLayout(folder)
        fl.setContentsMargins(0, 0, 0, 0)
        fl.setSpacing(8)
        fl.addWidget(self.backup, 1)
        fl.addWidget(browse)
        folder.setMinimumWidth(380)
        self._card(lay, "Backups", [
            ("Backup folder", "Where backups go: a copy of docs.db and a mirror of the data root's files. Outside the data root.", folder),
            ("How often", "At DocRepo's first start of the day, and how many copies of docs.db it keeps.",
             _row(self.backup_days, QLabel("keeping"), self.backup_keep)),
            (self.backup_status, "", _row(now)),
        ])

    def _build_calendar(self, lay) -> None:
        """Calendar and reminders (part of ``__init__``, release 5.95)."""
        self.reminder = QTimeEdit()
        self.reminder.setDisplayFormat("HH:mm")
        self.reminder.setFixedWidth(96)
        self.workdays = {d: QCheckBox(d) for d in WEEKDAYS}
        self.horizon = QSpinBox()
        self.horizon.setRange(1, 10)
        self.horizon.setSuffix(" years")
        self.horizon.setFixedWidth(120)
        self._card(lay, "Calendar and reminders", [
            ("Reminders at", "Each day's reminders show as notifications from this time.", self.reminder),
            ("Workdays", "The capacity calendar spreads hours over these days.", _row(*self.workdays.values())),
            ("Capacity horizon", "How far ahead routine tasks fill the capacity calendar.", self.horizon),
        ])

    def _build_today(self, lay) -> None:
        """Today (release 5.127, the cold-eyes plan's decisions 491 and 494): the switch for today's meetings from Outlook, on
        by default, and the meeting links, each with Remove. Since release 5.218 (the design workspace's
        docs/mods/card-and-now-plan.md, decision 945) the switch for a task's card too, which began in the Today side panel,
        and since release 5.275 (decision 1326) for a file's card in a work window too."""
        from docrepo.ui.today_meetings import MeetingLinks

        self.meetings_on = QCheckBox("Show today's meetings from Outlook")
        self.meetings_on.setToolTip("Today's first group, and the Today side panel's first line. Off, DocRepo doesn't read the calendar")
        self.cards_on = QCheckBox("Show a card when the pointer rests on a task or a file")
        self.cards_on.setToolTip("In the lists, on the Priorities board, in a work window's chain, Files and At hand, and in the Today "
                                 "side panel. Off, each shows its tooltip instead")
        self.meeting_links = MeetingLinks(self.ctx, self.message)
        self._card(lay, "Today", [
            ("Today's meetings", "Today's first group lists today's appointments in your Outlook calendar: each one's time, subject and "
                                 "place, and, once it's linked, how many are on its agenda, with Agenda and Meeting notes. DocRepo only "
                                 "reads the calendar, never its attendees or words, and never starts Outlook to do it.", self.meetings_on),
            ("Cards", "Rest the pointer on a task, in a list, on the Priorities board, in a work window's chain or in the Today "
                      "side panel widened, and a card beside it says its project, what it's under, its state, its latest updates "
                      "and its next dates. Rest it on a file in a work window's Files or At hand, and its card says what it is, "
                      "where it came from, when you last opened it and its older versions. Off, each shows its tooltip, as before "
                      "the card.", self.cards_on),
            ("Meeting links", "Each appointment's subject you've linked, and the meeting task or person it's linked to: it's linked "
                              "each time it's on your calendar. Remove forgets a link at once.", QWidget()),
            (None, "", self.meeting_links),
        ])

    def _build_review(self, lay) -> None:
        """The weekly review (release 5.128, the cold-eyes plan's decisions 499, 500 and 502): its day, how often a project
        comes up, and when a task has gone quiet, which the quick summary's grey "quiet" uses too."""
        self.review_day = QComboBox()
        self.review_day.setAccessibleName("Review day")
        for day, name in zip(WEEKDAYS, ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"), strict=True):
            self.review_day.addItem(name, day)
        self.review_day.setFixedWidth(160)
        self.review_weeks = QComboBox()
        self.review_weeks.setAccessibleName("Projects come up for review")
        for weeks, words in ((1, "Every week"), (2, "Every 2 weeks"), (4, "Every 4 weeks")):
            self.review_weeks.addItem(words, weeks)
        self.review_weeks.setFixedWidth(160)
        self.quiet_days = QSpinBox()
        self.quiet_days.setRange(1, 365)
        self.quiet_days.setSuffix(" days")
        self.quiet_days.setAccessibleName("Gone quiet after")
        self.quiet_days.setFixedWidth(120)
        self._card(lay, "Weekly review", [
            ("Review day", "That day, Today's first line is Weekly review, until you finish one.", self.review_day),
            ("Projects come up", "How often an open project comes up in Review's Projects step. A task can have its own "
                                 "interval, or never, in Edit task's More options.", self.review_weeks),
            ("Gone quiet after", "A task nothing has touched for this long (a capture, a change, an edit of its notes, on it or "
                                 "under it) is in Review's Gone quiet step, and grey in the quick summary.", self.quiet_days),
        ])

    def _build_parse(self, lay) -> None:
        """Parse and populate (part of ``__init__``, release 5.95)."""
        self.events = QLineEdit()
        self.events.setPlaceholderText("Comma-separated")
        self.events.setMinimumWidth(380)
        self.references = ReferenceFields()  # release 5.9, mods log round 2, M0034; link addresses since release 5.67
        self._card(lay, "Parse and populate", [
            ("Event words", "Words Parse and populate reads as events, for deadlines.", self.events),
            ("Reference fields", "Fields every task gets, such as a change record's number. Each shows on the task's page with Copy, is "
                                 "found by search, and Parse and populate reads its name followed by a number. With a link address, "
                                 "its value is also a link to its page: the value goes where {} is, or at the end. The address stays on "
                                 "this computer.", self.references.add_button),
            (None, "", self.references),
        ])

    def _build_tagged(self, lay) -> None:
        """Tagged labels: the tag patterns, Never a tag, the tester and Try on everything (release 5.80, the tagged labels
        plan's items 106 and 107), a form of its own (``ui/tagged_settings.py``)."""
        from docrepo.ui.tagged_settings import TaggedSettings

        self.tagged = TaggedSettings(lambda: tagged.read_labels(self.ctx.conn),
                                     lambda patterns, never: tagged.try_everything(self.ctx.conn, Model(self.ctx.conn), patterns, never))
        self.tagged_card = self._card(lay, "Tagged labels", [(None, None, self.tagged)])

    def _build_stock(self, lay) -> None:
        """Stock headings (release 5.169, the stock headings plan's decision 791), a form of its own
        (``ui/stock_headings_settings.py``)."""
        from docrepo.ui.stock_headings_settings import StockHeadingsSettings

        self.stock = StockHeadingsSettings()
        self.stock_card = self._card(lay, "Stock headings", [(None, None, self.stock)])

    def show_tagged(self) -> None:
        """Scroll to the Tagged labels section (the Tagged labels view's Patterns…)."""
        self.scroll.ensureWidgetVisible(self.tagged_card, 0, 0)
        self.scroll.verticalScrollBar().setValue(self.tagged_card.y())

    def show_intake(self) -> None:
        """Scroll to the email intake, with the keyboard on its switch (the Unfiled view's line, release 5.331)."""
        self.scroll.ensureWidgetVisible(self.outlook_card, 0, 0)
        self.scroll.verticalScrollBar().setValue(self.outlook_card.y())
        self.intake_on.setFocus()

    def show_files(self) -> None:
        """Scroll to Files and prompts, with the keyboard in Copilot's folder (Process with Copilot's Settings…, release
        5.297, MG19)."""
        self.scroll.ensureWidgetVisible(self.files_card, 0, 0)
        self.scroll.verticalScrollBar().setValue(self.files_card.y())
        self.copilot.setFocus()

    def _build_files(self, lay) -> None:
        """Files and prompts (part of ``__init__``, release 5.95)."""
        self.cap = QSpinBox()
        self.cap.setRange(1_000, 5_000_000)
        self.cap.setSingleStep(10_000)
        self.cap.setSuffix(" characters")
        self.warn = QSpinBox()
        self.warn.setRange(1_000, 5_000_000)
        self.warn.setSingleStep(5_000)
        self.warn.setSuffix(" characters")
        self.check = QSpinBox()
        self.check.setRange(5, 24 * 60)
        self.check.setSuffix(" minutes")
        for w in (self.cap, self.warn, self.check):
            w.setFixedWidth(180)
        self.copilot = QLineEdit()
        self.copilot.setPlaceholderText("Not set")
        self.copilot.setAccessibleName("Copilot's folder")
        pick_copilot = QPushButton("Browse…")
        pick_copilot.clicked.connect(self._pick_copilot)
        copilot_row = QWidget()
        cl = QHBoxLayout(copilot_row)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(8)
        cl.addWidget(self.copilot, 1)
        cl.addWidget(pick_copilot)
        copilot_row.setMinimumWidth(380)
        # Release 5.280 (decision 1370): the meeting agents' model, as VS Code's model picker names it.
        self.agents_models = QLineEdit()
        self.agents_models.setPlaceholderText("Copilot's choice")
        self.agents_models.setAccessibleName("Models for the meeting agents")
        self.agents_models.setMinimumWidth(380)
        self.files_card = self._card(lay, "Files and prompts", [
            ("Extracted text", "The most text kept from each file.", self.cap),
            ("Copy prompt warns", "Copy prompt warns when a prompt is longer than this.", self.warn),
            ("Document checks", "How often tracked documents are checked for changes (a later version).", self.check),
            ("Copilot's folder", "Where Copilot leaves tree files and edit files for the Import window to offer. DocRepo only reads it. Outside the data root.", copilot_row),
            ("Models for the meeting agents", "The models VS Code runs the meeting agents on, by the IDs its completions insert in an agent's file, in order, "
             "commas between: the first available one is used, and you can still switch in the model picker. Written into their files at the next "
             "kb meeting. /sort-email uses the first of them too, from DocRepo's next start or daily work. Blank leaves it to Copilot's choice.",
             self.agents_models),
        ])

    def _build_outlook(self, lay) -> None:
        """Outlook (release 5.33) (part of ``__init__``, release 5.95)."""
        self.categories = QCheckBox("Mark filed emails in Outlook with their task's name")
        self.categories.setToolTip("Each email a capture files on a task gets the task's name as a category in Outlook")
        self.colour = QComboBox()
        for name in outlook.COLOURS:
            self.colour.addItem("None: leave Outlook's list alone" if name == "None" else name, name)
        self.colour.setFixedWidth(240)
        self.progress_sends = QCheckBox("Log progress sends the email")
        self.progress_sends.setToolTip("Enter in Log progress sends the email in front in Outlook, in its own window or the reading "
                                       "pane, yours or one DocRepo opened, to the people the window shows")
        # Release 5.237 (the design workspace's docs/mods/group-b-2026-12-03-plan.md, decision 1046): its own switch.
        self.progress_category = QCheckBox("Log progress marks the email it sends with the task's name")
        self.progress_category.setToolTip("Its copy in Sent Items gets the task's name as a category, once DocRepo has captured it")
        # Release 5.251 (the design workspace's docs/mods/group-c-2026-12-03-plan.md, decision 1143): replies as they arrive.
        self.reply_category = QCheckBox("Replies to an email Log progress sent get its task's name too, as they arrive in the Inbox")
        self.reply_category.setToolTip("While DocRepo and Outlook are both open, DocRepo looks at each new email in the Inbox (only its "
                                       "conversation and when it came) and gives a reply to a conversation Log progress sent on its "
                                       "task's name as a category. Emails that came while DocRepo was closed are marked when it next "
                                       "starts, up to a week back.")
        # The email intake (release 5.265, the design workspace's docs/mods/email-intake-plan.md, decision 1197): its switch,
        # the folders it pulls besides the Inbox and Sent Items, how far back it looks, and a line saying how it's going.
        self.intake_on = QCheckBox("Pull my email into DocRepo")
        self.intake_on.setToolTip("While DocRepo and Outlook are both open, DocRepo saves each new email in the Inbox, Sent Items and "
                                  "the folders below as a capture, filing on its task one whose conversation is on one open task")
        self.intake_pulls = QComboBox()  # release 5.331 (docs/mods/email-notes-2026-12-29-plan.md, decision 1624)
        self.intake_pulls.setAccessibleName("What to pull")
        for value, words in INTAKE_PULLS.items():
            self.intake_pulls.addItem(words, value)
        self.intake_pulls.setFixedWidth(320)
        self.intake_folders = SiteList("Folders to pull", (), "Such as Inbox\\Vendors\nor Projects\\Alpha")
        self.intake_folders.restore.setText("Clear")
        self.intake_folders.restore.setToolTip("Empties the list: the Inbox and Sent Items only")
        self.intake_folders.restore.setAccessibleName("Clear the folders to pull")
        self.intake_days = QSpinBox()
        self.intake_days.setRange(1, INTAKE_MAX_DAYS)
        self.intake_days.setSuffix(" days")
        self.intake_days.setAccessibleName("Look back")
        self.intake_days.setFixedWidth(120)
        self.show_filed: Callable[[], None] = lambda: None  # opens the list of what was filed by itself: the browse window's
        self.intake_status = filed_itself.label("")
        self.intake_status.linkActivated.connect(lambda _where: self.show_filed())
        # The email link filter (release 5.146, decisions 635 to 637 and 639): two lists of sites and Other links.
        self.links_keep = SiteList("Always keep", (), "Such as example.sharepoint.com\nor intranet.example.com")
        self.links_drop = SiteList("Never keep", layer0.DEFAULT_DROP, "Such as zoom.us")
        self.other_links = QComboBox()
        self.other_links.setAccessibleName("Other links")
        for value, words in layer0.OTHER_LINKS.items():
            self.other_links.addItem(words, value)
        self.other_links.setFixedWidth(240)
        self.outlook_card = self._card(lay, "Outlook", [
            ("Email intake", "With this on, DocRepo pulls your email into captures while it and Outlook are both open: the Inbox, "
                             "Sent Items and the folders below, through Outlook's own copy of each, as Add selected Outlook email "
                             "copies one. An email whose conversation is on one open task is saved on that task; the rest wait in "
                             "Unfiled, marked From email intake, for the sort. It pulls only while you haven't typed or clicked in "
                             "DocRepo for 10 seconds, and never starts Outlook or changes an email, but for Categories below.",
             self.intake_on),
            ("What to pull", "Every email, or only one whose conversation is already on one task: it's filed there by itself, and "
                             "nothing new waits in Unfiled. The task is open, or closed no earlier than the day the email came. The "
                             "rest stay in Outlook, never copied. Once you file an email of one of those conversations, DocRepo pulls "
                             "the others that are still in the folders it pulls, within Look back. Going back to Every email pulls "
                             "those it left there.", self.intake_pulls),
            ("Folders to pull", "Besides the Inbox and Sent Items, each folder by its path under your mailbox, as Outlook's folder "
                                "pane shows it: Inbox\\Vendors, or Projects\\Alpha. One a line.", self.intake_folders),
            ("Look back", "How far back it pulls the first time it reads a folder, newest first. Try 7 days first.", self.intake_days),
            (self.intake_status, "", _row()),
            ("Categories", "When a capture with an Outlook email is saved on a task, DocRepo adds the task's name to the email in "
                           "Outlook as a category, so Outlook's search finds it (category:\"Pump trial\"). Nothing else on the email "
                           "changes, and nobody on the email sees it.", self.categories),
            ("Category colour", "A new category goes on Outlook's list of categories in this colour, so it shows on the email. One "
                                "already on the list keeps its own colour.", self.colour),
            ("Log progress", "With this on, Enter in Log progress sends the email in front in Outlook, yours or one DocRepo opened, "
                             "after keeping the line, the wait and the follow-up. The window shows who it goes to first, and asks "
                             "again if that changes. A reply in the reading pane pops out into its own window for a moment first, since "
                             "Outlook won't let a program send it there. If Outlook won't send it, it comes back to the front for you "
                             "to send, as every email does with this off.", self.progress_sends),
            ("Log progress's category", "With this on, the copy in Sent Items of an email Log progress sent gets its task's name as a "
                                        "category, in the colour above, whatever Categories says. It goes on the copy only after it's "
                                        "sent, so nobody on the email sees it.", self.progress_category),
            ("Replies", "With this on, a reply in the Inbox to an email Log progress sent gets its task's name as a category too, "
                        "in the colour above, while its task is open, whatever Categories says. DocRepo reads only each new "
                        "email's conversation and when it came, and changes nothing else on it.", self.reply_category),
            ("Always keep", "When an email's links are pulled out, a link from one of these sites always gets its row, ticked. One "
                            "a line: a domain, which covers its subdomains, or a domain and the start of a path. Add your "
                            "SharePoint's and intranet's.", self.links_keep),
            ("Never keep", "A link from one of these sites never gets a row; the email's layer 0 line counts it as blocked. It "
                           "starts with the links a meeting invitation carries. When both lists name a link, the longer entry wins. "
                           "A link row's right-click menu adds its site to either list. Links you add yourself are never "
                           "left out, and an email's text keeps every link.", self.links_drop),
            ("Other links", "Links on neither list: kept, shown unticked (kept only if you tick them), or left out and counted as "
                            "other links.", self.other_links),
        ])

    def _build_usage(self, lay) -> None:
        """What you use (release 5.322, the design workspace's docs/mods/email-notes-2026-12-28-plan.md, decisions 1589 and
        1590): the switch, on by default, and the page that shows what's counted."""
        from docrepo.ui import usage_page

        self.usage_on = QCheckBox("Count which features I use")
        self.usage_on.setToolTip("Off, DocRepo counts nothing. What it counted before stays in its file")
        show = QPushButton(usage_page.NAME)
        show.setToolTip("Which features you use, how you reach them, and the time in each kind of window")
        show.clicked.connect(lambda _=False: usage_page.run_for(self.ctx, self))
        self._card(lay, "What you use", [
            ("Counting", "DocRepo keeps how often you use each of its features and the minutes each kind of window is in front, never what "
                         "you write, search for or open. It notes whether you came by a wheel, a hotkey, a key, a menu or a button. It keeps a "
                         "day's totals under DocRepo's own names, in System\\logs\\feature-usage.csv: no title, name, path or address, and no "
                         "time of day. Nothing leaves this computer by itself.", self.usage_on),
            (usage_page.NAME.rstrip("…"), "The last 7, 30 and 90 days: the most used first, what you never use, and a copy to plan from.",
             _row(show)),
        ])

    def _build_troubleshooting(self, lay) -> None:
        """The troubleshooting report, to bring to the personal computer (part of ``__init__``, release 5.95)."""
        self.try_category = QCheckBox("Also try a test category on the selected email")
        self.try_category.setToolTip("Adds the category DocRepo test to the email selected in Outlook, then puts its categories back")
        # The T-mail try-outs (the knowledge base's checks C1, C3 and C4, release 5.101)
        self.try_t_mail = QCheckBox("Also try a new email and a reply")
        self.try_t_mail.setToolTip("Makes a new email, and a reply to the selected email and to your newest saved one, reads each one's "
                                   "conversation index, and closes it without saving. Nothing is shown, saved or sent")
        report = QPushButton("Troubleshooting report…")
        report.setToolTip("Saved in System\\diagnostics in the data root, and shown here to copy")
        report.clicked.connect(self.troubleshooting_report)
        check = QPushButton("Check the data root")
        check.setToolTip("Lists what docs.db says is there and isn't, and checks the database. It changes nothing.")
        check.clicked.connect(self.check_data_root)
        self._card(lay, "Troubleshooting", [
            ("Troubleshooting report", "DocRepo's versions, a check of reading the email selected in Outlook, recent drags and recent "
                                       "problems. It leaves out email text, names and addresses. Select an email in Outlook first.",
             _row(report, self.try_category, self.try_t_mail)),
            ("Check the data root", "Captures whose capture.md is missing, documents and saved files that aren't there, the "
                                    "search index, and SQLite's own check of docs.db. Nothing is changed: each line says what you can do.",
             _row(check)),
        ])


    def _build_foot(self, outer: QVBoxLayout) -> None:
        """Save settings and Undo changes, under the scroll, the page's width, a hairline over them (release 5.193, decision
        868): the error at the left, Undo changes quiet, Save settings at the right end. It's the secondary button: the browse
        window's one primary is New capture. Tab reaches Save settings before Undo changes, as before."""
        foot = QWidget(objectName="settingsFoot")
        foot.setMaximumWidth(1000)
        fl = QVBoxLayout(foot)
        fl.setContentsMargins(24, 0, 24, 12)
        fl.setSpacing(12)
        rule = QFrame(objectName="divider")
        rule.setFrameShape(QFrame.Shape.HLine)
        rule.setFrameShadow(QFrame.Shadow.Plain)
        rule.setFixedHeight(1)
        fl.addWidget(rule)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self.error = QLabel(objectName="error")
        self.error.setWordWrap(True)
        self.error.hide()
        buttons.addWidget(self.error, 1)
        buttons.addStretch()
        save = QPushButton("Save settings")
        save.clicked.connect(self.save)
        undo = QPushButton("Undo changes", objectName="subtle")
        undo.clicked.connect(self.load)
        buttons.addWidget(undo)
        buttons.addWidget(save)
        fl.addLayout(buttons)
        holder = QHBoxLayout()
        holder.setContentsMargins(0, 0, 0, 0)
        holder.addWidget(foot, 1)
        holder.addStretch(0)
        outer.addLayout(holder)
        QWidget.setTabOrder(save, undo)  # once both are in the page's chain
        self.save_button, self.undo_button = save, undo

    def _card(self, lay: QVBoxLayout, title: str, rows: list) -> QWidget:
        """A group of settings: its heading, then a card with a row for each: its name and what it does, then its control."""
        lay.addSpacing(16)
        lay.addWidget(QLabel(title, objectName="heading"))
        card = QWidget(objectName="settingsCard")
        card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        grid = QGridLayout(card)
        grid.setContentsMargins(16, 4, 16, 4)
        grid.setHorizontalSpacing(24)
        grid.setVerticalSpacing(0)
        grid.setColumnStretch(0, 1)
        for i, (name, what, control) in enumerate(rows):
            if name is None:  # all the row's width, under the row above
                grid.addWidget(control, 2 * i, 0, 1, 2)
                continue
            left = QWidget()
            ll = QVBoxLayout(left)
            ll.setContentsMargins(0, 12, 0, 12)
            ll.setSpacing(2)
            label = QLabel(name) if isinstance(name, str) else name
            ll.addWidget(label)
            if what:  # its first sentence, the whole in the tooltips, and with Show hints (release 5.193, decision 868)
                ll.addWidget(Explain(what))
                label.setToolTip(what)
                if not control.toolTip():
                    control.setToolTip(what)
            ll.addStretch(1)  # beside a tall control (release 5.146's lists) the name and its line stay at the top
            grid.addWidget(left, 2 * i, 0)
            grid.addWidget(control, 2 * i, 1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if i < len(rows) - 1 and rows[i + 1][0] is not None:
                line = QFrame()
                line.setFrameShape(QFrame.Shape.HLine)
                line.setObjectName("divider")
                grid.addWidget(line, 2 * i + 1, 0, 1, 2)
        lay.addWidget(card)
        return card

    def _fill_hotkey_rows(self) -> None:
        """The further hotkeys' rows, each as a card's row (release 5.193): the topics', then each wheel's, then Use the
        suggested keys. Made again when the wheels change."""
        grid = self.more_grid
        keep = {*self.more_hotkeys.values(), *self.wheel_hotkeys.values(), self.suggest}
        while grid.count():
            w = grid.takeAt(0).widget()
            if w is not None and w not in keep:
                w.hide()
                w.deleteLater()
        rows = ([(self.hotkey_labels[k], box) for k, box in self.more_hotkeys.items()]
                + [(self.wheel_names[k], box) for k, box in self.wheel_hotkeys.items()] + [("", self.suggest)])
        for i, (name, control) in enumerate(rows):
            line = QFrame(objectName="divider")
            line.setFrameShape(QFrame.Shape.HLine)
            grid.addWidget(line, 2 * i, 0, 1, 2)
            label = QLabel(name)
            label.setContentsMargins(0, 12, 0, 12)
            grid.addWidget(label, 2 * i + 1, 0)
            grid.addWidget(control, 2 * i + 1, 1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            control.show()

    def _hints_toggled(self, on: bool) -> None:
        """Show hints applies at once, in every window (decision 7); Save settings keeps it."""
        set_hints(on)

    def suggest_hotkeys(self) -> None:
        """Use the suggested keys (mods log round 2, M0036): each empty hotkey box gets Ctrl+Shift and its letter. Nothing is
        saved until Save settings."""
        filled = [setting for setting, box in self.more_hotkeys.items() if not box.text().strip() and setting in hotkey.SUGGESTED]
        for setting in filled:
            self.more_hotkeys[setting].setText(hotkey.SUGGESTED[setting])
        self.message(f"Filled {len(filled)} hotkey{'s' if len(filled) != 1 else ''}. Save settings to use them." if filled
                     else "Every hotkey box already has keys.")

    def _load_wheel_hotkeys(self) -> None:
        """A box per wheel, from the config file: its hotkey, or none until you set one (decision 216)."""
        rows = wheels_config.hotkey_rows(self.ctx.data_root, SPECS, icon_names())
        if [w for w, _ in rows] != list(self.wheel_hotkeys):
            for box in self.wheel_hotkeys.values():
                box.hide()
                box.deleteLater()
            self.wheel_hotkeys, self.wheel_names = {}, {}
            for n, (wheel_id, name) in enumerate(rows, 1):
                box = QLineEdit()
                box.setPlaceholderText(f"Off, such as Ctrl+Shift+{n}" if n < 10 else "Off")
                box.setFixedWidth(200)
                self.wheel_hotkeys[wheel_id] = box
                self.wheel_names[wheel_id] = f"The {name} wheel"
            self._fill_hotkey_rows()
        for wheel_id, box in self.wheel_hotkeys.items():
            box.setText(self.ctx.settings.wheel_hotkeys.get(wheel_id, ""))

    # ---- filling and reading the form ----
    def load(self) -> None:
        """Show the saved settings and the data root's facts."""
        s, m = self.ctx.settings, Model(self.ctx.conn)
        choice = resolve_data_root(None)
        override = "" if choice.path and choice.path.resolve() == self.ctx.data_root.resolve() else (
            f" <span style='color:{C.caution}'>DocRepo was started with another data root (the command line or DOCREPO_DATA_ROOT), so the recorded "
            f"one ({choice.path or 'none'}) isn't in use now.</span>")
        self.where.setText(f"<b>Data root:</b> {self.ctx.data_root}{override}")
        self.me.clear()
        self.me.addItem("Not set", None)
        for p in m.active_people():
            self.me.addItem(p.name, p.id)
        self.me.setCurrentIndex(max(0, self.me.findData(s.me)))
        self.hotkey.setText(s.hotkey)
        for setting, box in self.more_hotkeys.items():
            keys = getattr(s, setting)
            box.setText("" if hotkey.is_off(keys) else keys)
        self._load_wheel_hotkeys()
        self.backup.setText(s.backup_dir or "")
        self.copilot.setText(s.copilot_folder or "")
        self.agents_models.setText(", ".join(s.meeting_agents_models))
        self.reminder.setTime(QTime.fromString(s.reminder_time, "HH:mm") if QTime.fromString(s.reminder_time, "HH:mm").isValid() else QTime(8, 0))
        for d, box in self.workdays.items():
            box.setChecked(d in s.workdays)
        self.horizon.setValue(s.capacity_horizon_years)
        self.review_day.setCurrentIndex(max(0, self.review_day.findData(s.review_day)))
        self.review_weeks.setCurrentIndex(max(0, self.review_weeks.findData(s.review_weeks)))
        self.quiet_days.setValue(s.quiet_days)
        self.events.setText(", ".join(s.event_words))
        self.references.set(s.reference_fields, s.reference_links)
        self.tagged.set(s.tagged_patterns, s.tagged_never)
        self.stock.set(s.stock_headings)
        self.cap.setValue(s.extracted_text_cap_chars)
        self.warn.setValue(s.prompt_warn_chars)
        self.check.setValue(s.doc_check_minutes)
        self.backup_days.setValue(s.backup_every_days)
        self.backup_keep.setValue(s.backup_keep)
        self.open_tasks_in.setCurrentIndex(max(0, self.open_tasks_in.findData(s.open_tasks_in)))  # release 5.174
        self.theme.setCurrentIndex(max(0, self.theme.findData(s.theme)))  # release 5.194
        self.hints.blockSignals(True)
        self.hints.setChecked(s.show_hints)
        self.hints.blockSignals(False)
        self.categories.setChecked(s.outlook_categories)
        self.colour.setCurrentIndex(max(0, self.colour.findData(s.outlook_category_colour)))
        self.meetings_on.setChecked(s.today_meetings)
        self.cards_on.setChecked(s.task_cards)  # release 5.218
        self.usage_on.setChecked(s.count_usage)  # release 5.322
        self.meeting_links.load()
        self.progress_sends.setChecked(s.progress_sends)
        self.progress_category.setChecked(s.progress_category)  # release 5.237
        self.reply_category.setChecked(s.reply_category)  # release 5.251
        self.intake_on.setChecked(s.email_intake)  # release 5.265
        self.intake_folders.set(s.intake_folders)
        self.intake_days.setValue(s.intake_days)
        self.intake_pulls.setCurrentIndex(max(0, self.intake_pulls.findData(s.intake_pulls)))
        self.show_intake_status()
        self.show_link_lists()
        self.other_links.setCurrentIndex(max(0, self.other_links.findData(s.other_links)))
        self.startup_status.setText(f"<b>Start when you sign in:</b> {startup.status()}")
        self.show_backup_status()
        self.error.hide()

    def values(self) -> dict[str, Any]:
        """The settings as the view shows them, by field, ready to check and save."""
        return {
            "me": self.me.currentData(), "hotkey": self.hotkey.text(), **{k: box.text() for k, box in self.more_hotkeys.items()},
            "wheel_hotkeys": {**self.ctx.settings.wheel_hotkeys, **{k: box.text() for k, box in self.wheel_hotkeys.items()}},
            "backup_dir": self.backup.text(),
            "copilot_folder": self.copilot.text(), "meeting_agents_models": self.agents_models.text(),
            "reminder_time": self.reminder.time().toString("HH:mm"), "workdays": [d for d, box in self.workdays.items() if box.isChecked()],
            "capacity_horizon_years": self.horizon.value(), "event_words": [w for w in self.events.text().split(",")],
            "review_day": self.review_day.currentData(), "review_weeks": self.review_weeks.currentData(), "quiet_days": self.quiet_days.value(),
            "reference_fields": self.references.names(), "reference_links": self.references.links(),
            "tagged_patterns": self.tagged.patterns(), "tagged_never": self.tagged.never(),
            "stock_headings": self.stock.headings(),
            "extracted_text_cap_chars": self.cap.value(), "prompt_warn_chars": self.warn.value(), "doc_check_minutes": self.check.value(),
            "backup_every_days": self.backup_days.value(), "backup_keep": self.backup_keep.value(),
            "show_hints": self.hints.isChecked(), "outlook_categories": self.categories.isChecked(),
            "open_tasks_in": self.open_tasks_in.currentData(), "theme": self.theme.currentData(),
            "outlook_category_colour": self.colour.currentData(), "today_meetings": self.meetings_on.isChecked(),
            "task_cards": self.cards_on.isChecked(), "count_usage": self.usage_on.isChecked(),
            "progress_sends": self.progress_sends.isChecked(), "progress_category": self.progress_category.isChecked(),
            "reply_category": self.reply_category.isChecked(),
            "email_intake": self.intake_on.isChecked(), "intake_folders": self.intake_folders.lines(), "intake_days": self.intake_days.value(),
            "intake_pulls": self.intake_pulls.currentData(),
            "links_keep": self.links_keep.lines(), "links_drop": self.links_drop.lines(), "other_links": self.other_links.currentData(),
        }

    def show_intake_status(self) -> None:
        """The email intake's two lines: what was filed by itself, its count opening the list (release 5.331, decision
        1628), while it's on; and pulled today, waiting unfiled, how far it has looked back and the last problem (release
        5.265, decision 1197)."""
        from docrepo import intake

        try:
            words = intake.status(self.ctx.conn, self.ctx.settings, self.ctx.now())
        except Exception:  # noqa: BLE001 - the line must never stop Settings from showing
            log.exception("the email intake's line couldn't be made")
            words = "Its state couldn't be read."
        filed = f"{filed_itself.line(self.ctx)}<br>" if self.ctx.settings.email_intake else ""  # off, the words after it say so
        self.intake_status.setText(f"<b>Email intake:</b> {filed}{esc(words)}")

    def show_link_lists(self) -> None:
        """Always keep and Never keep as saved (release 5.146): also when a link row's right-click menu changed one."""
        self.links_keep.set(self.ctx.settings.links_keep)
        self.links_drop.set(self.ctx.settings.links_drop)

    def save(self) -> list[str]:
        """Save what changed, and say so. Returns the fields that changed: none when nothing did or a value is refused."""
        try:
            changed = update_settings(self.ctx, self.values())
        except SettingsProblem as e:
            self.error.setText(str(e))
            self.error.show()
            return []
        self.error.hide()
        self.load()
        if not changed:
            self.message("Nothing changed.")
        else:
            n = sum(1 for k in changed if k in hotkey.HOTKEY_IDS or k == "wheel_hotkeys")
            later = f" The hotkey{'s work' if n > 1 else ' works'} from now on." if n else ""
            if "tagged_patterns" in changed or "tagged_never" in changed:  # release 5.80
                fresh = sum(1 for lb in tagged.read_labels(self.ctx.conn) if lb.status == "suggested")
                later += (f" Everything is matched again: {fresh:,} new tagged label{'s are' if fresh != 1 else ' is'} on what mentions "
                          f"{'them' if fresh != 1 else 'it'}, marked new, under Suggested in Tagged labels.")
            if "stock_headings" in changed:  # release 5.169
                later += " The heading list offers the stock headings from now on, and Views\\Stock headings.md says what belongs under each."
            self.message(f"Saved {len(changed)} setting{'s' if len(changed) > 1 else ''} to settings.json.{later}")
        return changed

    # ---- backups ----
    def show_backup_status(self) -> None:
        """The backup card's line: off, when the last backup was, or what went wrong."""
        s = self.ctx.settings
        if not s.backup_dir:
            self.backup_status.setText("<b>Backups:</b> off. Choose a backup folder and save, to turn them on.")
            return
        last = backup.last_backup(self.ctx.conn)
        trouble = backup.last_problem(self.ctx.conn)  # release 5.89: a copy that failed its check, or a backup that wasn't made
        problem = (f'<br><span style="color:{C.critical}"><b>The last try, on {esc(long_date(datetime.fromisoformat(trouble[0]).date(), self.ctx.now().date()))}'
                   f" at {esc(trouble[0][11:16])}:</b> {esc(trouble[1])}</span>") if trouble else ""
        if not last:
            self.backup_status.setText("<b>Backups:</b> none yet. The first is made at DocRepo's next start, or with Back up now." + problem)
            return
        when = datetime.fromisoformat(last)
        left = s.backup_every_days - (self.ctx.now().date() - when.date()).days
        nxt = "at DocRepo's next start" if left <= 0 else "tomorrow" if left == 1 else f"in {left} days"
        self.backup_status.setText(f"<b>Backups:</b> the last was on {long_date(when.date(), self.ctx.now().date())} at "
                                   f"{last[11:16]}. The next is due {nxt}. Each one is listed in backup-log.md in the backup folder." + problem)

    def backup_now(self) -> None:
        """Start a backup now, once the backup folder shown is the one saved."""
        if (self.backup.text().strip() or None) != self.ctx.settings.backup_dir:
            self.message("Save the settings first, so the backup goes to the folder shown.")
            return
        if self.ctx.start_backup is not None:
            if self.ctx.start_backup():
                self.message("Backing up. A notification says when it's done.")
            return
        try:
            result = backup.run_backup(self.ctx.data_root, self.ctx.settings, self.ctx.now())
        except backup.BackupError as e:
            backup.record_failure(self.ctx.conn, stamp(self.ctx.now()), f"The backup couldn't be made. {e}")
            self.show_backup_status()
            self.message(str(e))
            return
        backup.record(self.ctx.conn, result)
        self.show_backup_status()
        self.message(result.message())

    # ---- the Startup shortcut ----
    def make_shortcut(self) -> None:
        """Make the Startup shortcut, and say where it is and where to move it."""
        try:
            path = startup.make_shortcut(self.ctx.fs)
        except (startup.StartupError, OSError) as e:
            self.message(f"The shortcut couldn't be made: {e}")
            return
        folder = startup.startup_folder()
        self.reveal(path)
        if folder is not None:
            self.reveal(folder)
        self.message(f"Made {startup.SHORTCUT}. Drag it from the File Explorer window it's selected in into your Startup folder, "
                     "the other window. To stop DocRepo starting when you sign in, delete it from the Startup folder.")
        self.startup_status.setText(f"<b>Start when you sign in:</b> {startup.status()}")

    def troubleshooting_report(self) -> None:
        """Make the report (asking Outlook about the email selected there), save it and show it to copy."""
        now = self.ctx.now()
        QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            trying, colour = self.try_category.isChecked(), self.ctx.settings.outlook_category_colour
            t_mail = self.try_t_mail.isChecked()
            scratch = outlook.copy_path(self.ctx.fs, self.ctx.data_root)
            reply_to = diagnose.newest_saved_email(self.ctx.data_root) if t_mail else None
            waits = self.ctx.t_mail_report() if self.ctx.t_mail_report is not None else None
            replies = self.ctx.reply_report() if self.ctx.reply_report is not None else None  # release 5.251
            intake = self.ctx.intake_report() if self.ctx.intake_report is not None else None  # release 5.265
            text = diagnose.build_report(self.ctx.data_root, now, list(diagnose.DRAGS), drops=list(diagnose.DROPS), t_mails=waits, replies=replies,
                                         intake=intake,
                                         check_outlook=lambda: diagnose.outlook_check(try_category=trying, scratch=scratch, colour=colour,
                                                                                      try_t_mail=t_mail, reply_to=reply_to))
            try:
                path: Path | None = diagnose.save_report(self.ctx.fs, self.ctx.data_root, text, now)
            except (OSError, WriteRefused) as e:
                log.warning("troubleshooting report not saved: %s", e)
                path = None
        finally:
            QGuiApplication.restoreOverrideCursor()
        self.message(f"Saved the troubleshooting report as {path.name} in System\\diagnostics." if path
                     else "Made the troubleshooting report, but couldn't save it. Copy it from the window.")
        ReportDialog(self, text, path, self.reveal).exec()

    def check_data_root(self, show: bool = True) -> ReportDialog:
        """Check the data root against docs.db (release 5.89), keep the list as System\\check-<date>.md, and show it."""
        from docrepo.check import run_check, write_report

        QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            result = run_check(self.ctx.conn, self.ctx.data_root, self.ctx.now())
            try:
                path: Path | None = write_report(self.ctx.fs, self.ctx.data_root, result)
            except (OSError, WriteRefused) as e:
                log.warning("data root check not saved: %s", e)
                path = None
        finally:
            QGuiApplication.restoreOverrideCursor()
        found = (f"{result.problems} thing{'s' if result.problems != 1 else ''} to look at." if result.problems else "Nothing needs doing.")
        self.message(f"Checked the data root: {found}")
        kept = f"It's kept as {path.name} in System." if path else "It couldn't be saved, so copy it from here."
        dialog = ReportDialog(self, result.markdown(), path, self.reveal, "Data root check", f"{found} Nothing was changed. {kept}")
        if show:
            dialog.exec()
        return dialog

    def _pick_copilot(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Copilot's folder", self.copilot.text())
        if folder:
            self.copilot.setText(str(Path(folder)))

    def _pick_backup(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Backup folder", self.backup.text())
        if folder:
            self.backup.setText(str(Path(folder)))

    def change_data_root(self) -> None:
        """Choose another folder as the data root, set it up if it's new, and record it for DocRepo's next start."""
        folder = QFileDialog.getExistingDirectory(self, "Data root", str(self.ctx.data_root.parent))
        if not folder:
            return
        path = Path(folder)
        if path.resolve() == self.ctx.data_root.resolve():
            self.message("That's the data root DocRepo uses now.")
            return
        if not self.confirm("Change the data root?", f"DocRepo uses {path} from its next start. It's set up if it's new. "
                                                 "Nothing in the current data root moves or changes."):
            return
        try:
            self.message(set_up_data_root(path))
        except (SettingsProblem, OSError, db.DatabaseError) as e:
            self.error.setText(str(e))
            self.error.show()
