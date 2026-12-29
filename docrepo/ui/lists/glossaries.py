"""The Glossaries view and a glossary's page (release 5.171; the design workspace's ``docs/mods/glossaries-plan.md``,
decisions 804 to 806). Functions of the browse window ``w``, as a new list view is (``DocRepo/CLAUDE.md``);
``BrowseWindow`` only calls them.

- **The view**, beside Tagged labels, lists the glossaries: each with its columns, its count of rows and the day it was
  imported, and **Import…**.
- **A glossary picked** shows its rows as a table on its page, at most ``glossaries.SHOWN``, narrowed by the **Find in
  rows** box over the list: a row stays when every word typed is somewhere in it, in any column. Since release 5.321 (the
  design workspace's ``docs/mods/email-notes-2026-12-28-plan.md``, decisions 1584 and 1585) the table is a widget of its own
  (``ui/glossary_table.py``), read at any number of columns, and a row picked is shown column by column under it.
- **Its page's commands:** **Import again…** (a new file's rows, after a preview that counts what's added, gone and
  changed), **Rename…** and **Remove…** (after a confirm that says how many rows go).
- **The lookup** (release 5.239, the design workspace's ``docs/mods/group-b-2026-12-03-plan.md``, decisions 1056 and
  1057): the list's **Lookup** column, and a glossary's page's fact line, say whether the glossary lookup searches it by
  default or only when it's named; its page's command after Import again… names the change it makes, **Search it only
  when named** or **Search it by default**, as a person's Retire and Make active do. A glossary imported with more than
  5,000 rows starts only when named (Import again keeps the owner's choice). Kept in settings.json
  (``Settings.glossary_named_only``), with no schema change; Remove… takes the glossary off it, and off the lookup's last
  used, since its ID can come back for the next import.

Each change writes the glossary's page, ``Views\\Glossaries\\<name>.md``, and Contents.md's line to it (decision 806). The
Model never reads a glossary: this module asks docs.db through ``docrepo.glossaries``.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QLineEdit

from docrepo.ui.empty_state import FIRST, Empty, say  # empty states (release 5.196)
from docrepo import edits, glossaries, lookup, pages
from docrepo.detail import esc, fields_table, none_text
from docrepo.markup import page_title
from docrepo.model import Model
from docrepo.safe_fs import WriteRefused
from docrepo.ui.glossary_table import GlossaryPage
from docrepo.ui.tree_view import Line

if TYPE_CHECKING:
    from docrepo.ui.browse_window import BrowseWindow

KIND = "glossary"
#: How long after a key the picked glossary's rows are narrowed again, in ms.
TYPING_MS = 200


def _find(w: BrowseWindow) -> str:
    return getattr(w, "glossary_find", "")


def exists(w: BrowseWindow, item: str) -> bool:
    return item.isdigit() and glossaries.get(w.conn, int(item)) is not None


def first(w: BrowseWindow) -> tuple[str, str] | None:
    listed = glossaries.all_glossaries(w.conn)
    return (KIND, str(listed[0].id)) if listed else None


# ---- the view ----
def view(w: BrowseWindow) -> None:
    """The Glossaries view (decision 804): the glossaries, Import… and the box that narrows the picked one's rows."""
    listed = glossaries.all_glossaries(w.conn)
    named_only = w.ctx.settings.glossary_named_only
    total = f"{len(listed)} glossar{'ies' if len(listed) != 1 else 'y'}, {sum(g.rows for g in listed):,} rows" if listed else ""
    if lookup.not_searched(listed, named_only):  # decision 1056: what typing in the lookup searches
        total += f", {sum(g.rows for g in lookup.searched_by_default(listed, named_only)):,} searched by default"
    w._set_head("Glossaries", "Tables you imported whole from a sheet, every column kept: equipment, instruments, acronyms. "
                "They're kept in docs.db, and each has a page in Views\\Glossaries for agents.", total)
    w._button("Import…", lambda: import_new(w), tip="Import a glossary from Excel or CSV")
    box = QLineEdit(_find(w))
    box.setPlaceholderText("Find in rows: every word, any column")
    box.setAccessibleName("Find in the picked glossary's rows")
    box.setClearButtonEnabled(True)
    box.setMinimumWidth(240)
    timer = QTimer(box, singleShot=True, interval=TYPING_MS)
    timer.timeout.connect(lambda: set_find(w, box.text()))
    box.textChanged.connect(lambda _: timer.start())
    w.glossary_box = box
    w._filter_widget(box)
    w.tree.set_columns(["Glossary", "Rows", "Tag column", "Lookup"], [0, 80, 140, 110])
    if not listed:
        say(w, Empty(FIRST, "No glossaries yet. Import a table from Excel or CSV: an equipment list, an instrument list, anything "
                            "in rows. Every column is kept.", "Import…", lambda: import_new(w)))
        return
    for g in listed:
        context = f"{len(g.columns)} column{'s' if len(g.columns) != 1 else ''} · imported {g.imported[:10]}"
        cell = Line(g.name, icon="tagged", icon_tip="Glossary", context=context)
        found = "By default" if lookup.by_default(g.id, named_only) else none_text("Only when named")
        w.tree.add_row(None, (KIND, str(g.id)), [cell, f'<p align="right">{g.rows:,}</p>', esc(g.tag_name) or none_text("None"), found],
                       tip=f"{g.name}: {', '.join(g.columns)}")


def set_find(w: BrowseWindow, text: str) -> None:
    """Narrow the picked glossary's rows to those with every word typed (decision 804)."""
    w.glossary_find = text
    if w.sel and w.sel[0] == KIND:
        w.render_detail()


# ---- a glossary's page ----
#: A glossary's page's command, named by the change it makes (decision 1056), and its tooltip.
ONLY_WHEN_NAMED = ("Search it only when named", "Leave its rows out of the lookup unless you type its name and a colon first, "
                   "or pick it from its list, so typing stays quick")
BY_DEFAULT = ("Search it by default", "Search its rows whenever you type in the lookup")


def actions(w: BrowseWindow, item: str) -> None:
    w._action("Import again…", lambda: import_again(w, int(item)), "Replace its rows with a new file's, after a preview", primary=True)
    on = lookup.by_default(int(item), w.ctx.settings.glossary_named_only)
    name, tip = ONLY_WHEN_NAMED if on else BY_DEFAULT
    w._action(name, lambda: set_by_default(w, int(item), not on), tip)
    w._action("Rename…", lambda: rename(w, int(item)), "Give the glossary another name", icon_name="edit")
    w._action("Remove…", lambda: remove(w, int(item)), "Remove the glossary and its rows; the backups and dump keep them")


def page(w: BrowseWindow, item: str) -> None:
    """A glossary's page shown: its facts, then its rows as a table of its own (``glossary_table``, release 5.321, decisions
    1584 and 1585), narrowed by the box (decision 804)."""
    g = glossaries.get(w.conn, int(item))
    if g is None:
        w.page.setHtml('<p class="note">That glossary isn\'t there any more.</p>')
        return
    find = _find(w)
    rows, total = glossaries.rows_of(w.conn, g.id, find)
    view = page_of(w)
    view.show_glossary(g, _facts(w, g), _said(find, len(rows), total), rows,
                       "No row has every word." if find.strip() else "It has no rows.")
    w.detail_stack.setCurrentWidget(view)


def page_of(w: BrowseWindow) -> GlossaryPage:
    """The browse window's glossary page, made the first time one is shown."""
    view = getattr(w, "glossary_page", None)
    if view is None:
        view = w.glossary_page = GlossaryPage()
        w.detail_stack.addWidget(view)
    return view


def _facts(w: BrowseWindow, g: glossaries.Glossary) -> str:
    if lookup.by_default(g.id, w.ctx.settings.glossary_named_only):  # decision 1056
        found = "Searched by default: typing in the lookup finds its rows"
    else:
        found = (f"Only when named: the lookup searches it when you type “{esc(g.name)}:” first, or pick it from its list")
    facts = [("Columns", esc(", ".join(g.columns))), ("Rows", f"{g.rows:,}"),
             ("Tag column", esc(g.tag_name) if g.tag_name else none_text("None: no column of tags")),
             ("Lookup", found),
             ("Imported", f"{esc(g.imported[:10])}" + (f" · from {esc(g.source)}" if g.source else "")),
             ("Page", f"Views\\Glossaries\\{esc(pages.page_names(glossaries.all_glossaries(w.conn))[g.id])} in the data root")]
    return f'<p class="crumbs">Glossary</p>{page_title(esc(g.name))}{fields_table(facts)}'


def _said(find: str, shown: int, total: int) -> str:
    """How many rows there are, those the box finds, and that only the first are shown when there are more."""
    if find.strip():
        return f"{total:,} row{'s' if total != 1 else ''} with “{find.strip()}”" + (f", the first {shown:,} shown" if total > shown else "")
    return f"{total:,} row{'s' if total != 1 else ''}" + (f", the first {shown:,} shown: Find in rows narrows them" if total > shown else "")


# ---- the changes ----
def _write_pages(w: BrowseWindow, out: edits.Outcome, glossary_id: int | None, all_pages: bool = False) -> None:
    """The glossary's page, and Contents.md's line (decision 806); every Task.md too after the tag list changed."""
    now = w._now()
    try:
        if glossary_id is not None:
            pages.write_glossary_page(w.conn, w.ctx.data_root, w.ctx.fs, glossary_id)
        pages.write_pages(Model(w.conn), w.ctx.data_root, w.ctx.fs, now.date(), now, None if all_pages else [])
    except (OSError, WriteRefused) as e:
        out.problems.append(f"The generated pages weren't all updated ({type(e).__name__}).")


def _after(w: BrowseWindow, out: edits.Outcome, sel: tuple[str, str] | None) -> None:
    w.refresh(render=False)
    w.view = "glossaries"
    w.sel = sel
    w.render_all()
    w.say(out.message + (" Problems: " + " ".join(out.problems) if out.problems else ""), bool(out.problems))


def _save_settings(w: BrowseWindow, out: edits.Outcome) -> None:
    """settings.json saved after the lookup's lists changed; a problem said when it can't be written."""
    try:
        w.ctx.settings.save(w.ctx.fs, w.ctx.data_root)
    except OSError as e:
        out.problems.append(f"The settings couldn't be saved ({type(e).__name__}), so the change lasts only until DocRepo closes.")


def _named_only(w: BrowseWindow, glossary_id: int, on: bool) -> None:
    """``glossary_id`` put on the list of glossaries searched only when named, or taken off it (decision 1056)."""
    st, key = w.ctx.settings, str(glossary_id)
    kept = [x for x in st.glossary_named_only if x != key]
    st.glossary_named_only = [*kept, key] if on else kept


def _run_import(w: BrowseWindow, against: glossaries.Glossary | None) -> None:
    from docrepo.ui.glossary_import_dialog import GlossaryImportDialog

    dialog = GlossaryImportDialog(w, w.ctx, against)
    if not (w.run_dialog(dialog) and dialog.outcome):
        return
    out = edits.Outcome(dialog.outcome)
    g = glossaries.get(w.conn, dialog.glossary_id) if against is None and dialog.glossary_id is not None else None
    if g is not None:
        # Decision 1057: a new glossary of more than 5,000 rows starts only when named; a smaller one by default, in case
        # its ID was a removed glossary's. Import again keeps the owner's choice.
        big = lookup.starts_named_only(g.rows)
        before = list(w.ctx.settings.glossary_named_only)
        _named_only(w, g.id, big)
        if w.ctx.settings.glossary_named_only != before:
            _save_settings(w, out)
        if big:
            out.message += (f" It has {g.rows:,} rows, so the lookup searches it only when it's named: type “{g.name}:” first. "
                            "Its page can change that.")
    _write_pages(w, out, dialog.glossary_id, all_pages=dialog.tags_changed)
    _after(w, out, (KIND, str(dialog.glossary_id)) if dialog.glossary_id is not None else None)


def set_by_default(w: BrowseWindow, glossary_id: int, on: bool) -> None:
    """Search it by default, or Search it only when named (decision 1056): the glossary taken off, or put on, the list of
    those the lookup searches only when named, in settings.json."""
    g = glossaries.get(w.conn, glossary_id)
    if g is None:
        return
    _named_only(w, glossary_id, not on)
    out = edits.Outcome(f"The lookup searches {g.name} by default now." if on else
                        f"The lookup searches {g.name} only when it's named now: type “{g.name}:” first.")
    _save_settings(w, out)
    _after(w, out, (KIND, str(glossary_id)))


def import_new(w: BrowseWindow) -> None:
    """Import… (decision 804)."""
    _run_import(w, None)


def import_again(w: BrowseWindow, glossary_id: int) -> None:
    """Import again… (decision 804): the glossary's rows from a new file, after a preview that counts the changes."""
    g = glossaries.get(w.conn, glossary_id)
    if g is not None:
        _run_import(w, g)


def rename(w: BrowseWindow, glossary_id: int) -> None:
    """Rename…: the glossary's new page is written, and its old one says where it went."""
    g = glossaries.get(w.conn, glossary_id)
    if g is None:
        return
    text = w.ask_text("Rename the glossary", "Its name:", g.name)
    if text is None or glossaries.tidy_name(text) == g.name:
        return
    old_file = pages.page_names(glossaries.all_glossaries(w.conn))[g.id]
    try:
        name = glossaries.rename(w.conn, g.id, text)
    except glossaries.GlossaryError as e:
        w.say(str(e), error=True)
        return
    out = edits.Outcome(f"Renamed {g.name} to {name}.")
    _write_pages(w, out, g.id)
    new_file = pages.page_names(glossaries.all_glossaries(w.conn))[g.id]
    if new_file != old_file:
        try:
            pages.write_gone_page(w.ctx.data_root, w.ctx.fs, old_file, g.name,
                                  f"This glossary was renamed {name}: its page is [{name}]({pages.rel_link([], [new_file])}).")
        except (OSError, WriteRefused) as e:
            out.problems.append(f"The old page couldn't be updated ({type(e).__name__}).")
    _after(w, out, (KIND, str(g.id)))


def remove(w: BrowseWindow, glossary_id: int) -> None:
    """Remove…, after a confirm that says how many rows go (decision 804). Its page stays, saying it was removed."""
    g = glossaries.get(w.conn, glossary_id)
    if g is None:
        return
    if not w.confirm("Remove this glossary?", f"{g.name} and its {g.rows:,} rows leave DocRepo. The backups and the dump "
                     "command keep the old ones. Nothing else changes: the tag list keeps any tags imported from it."):
        return
    file_name = pages.page_names(glossaries.all_glossaries(w.conn))[g.id]
    n = glossaries.remove(w.conn, g.id)
    out = edits.Outcome(f"Removed {g.name} and its {n:,} rows.")
    st, key = w.ctx.settings, str(g.id)
    if key in st.glossary_named_only or key in st.glossary_recent:  # decision 1056: its ID can come back for the next import
        st.glossary_named_only = [x for x in st.glossary_named_only if x != key]
        st.glossary_recent = [x for x in st.glossary_recent if x != key]
        _save_settings(w, out)
    try:
        pages.write_gone_page(w.ctx.data_root, w.ctx.fs, file_name, g.name,
                              f"The owner removed this glossary on {w._now().date().isoformat()}. The backups of docs.db keep its rows.")
    except (OSError, WriteRefused) as e:
        out.problems.append(f"Its page couldn't be updated ({type(e).__name__}).")
    _write_pages(w, out, None)
    _after(w, out, first(w))
