"""The glossary lookup (release 5.172, the design workspace's ``docs/mods/glossaries-plan.md``, decisions 807 to 809; every
glossary at once since release 5.215, ``docs/mods/paths-glossaries-meetings-plan.md``, decisions 928 to 933; people, and
glossaries searched only when named, since release 5.239, ``docs/mods/group-b-2026-12-03-plan.md``, decisions 1052 to
1060): a popup modelled on Recent captures (``recent_captures``), reached from the Browse wheel's NE (``glossary.lookup``),
a hotkey of its own and the palette (decision 808), for finding a row of a glossary, or a person, while writing somewhere
else.

It always opens with an empty box over its list (decision 1052): a **People** line, then the glossaries, the last used
first (``Settings.glossary_recent``). Typing searches the active people (their name, aliases, role, group and email) and
every glossary searched by default, as one list ranked as one (``lookup.find``): a person's row says "People" at its right
end, a glossary row its glossary's name. **@** first keeps to people. A glossary can be searched **only when named**
(``Settings.glossary_named_only``, set on its page in the Glossaries view; one imported with more than 5,000 rows starts
that way): typing leaves it out, and its name and a colon first ("Plant tags: P-204") search it alone, whether or not it's
searched by default. With the box empty, Down moves into the list, and Enter, Tab or a click opens one glossary, to search
its rows alone, or puts "@" in the box for People. With nothing at all, it says where to add some.

A row matches when every word typed is somewhere in it, in any column, case and accents aside, and a word with a digit in
it matches a tag however it's written ("p204a" finds P-204A); a person when every word starts a word of theirs. At most 50
are listed, each on one line, the tag column (or the name) first and in bold, and, when its tag is on the tag list, how many
places mention it ("in 14 places", counted only for the rows listed). Under the results, the current row is shown column by
column, each column's name then its value, blanks left out (release 5.321, ``docs/mods/email-notes-2026-12-28-plan.md``, decision
1585): it follows the arrow keys, and scrolls when long, by the wheel or Page Down and Page Up.

- **Enter** (or a click) copies a row's tag, its first cell when its glossary has no tag column, or a person's name, and
  closes: the keyboard goes back to the window you were in, to paste it there.
- **Ctrl+E** copies a person's email, and **Ctrl+Shift+C** their name and email as Outlook's To box takes them.
- **Ctrl+C** copies the whole row, its cells tab-separated (with text selected in the box, it copies that, as a box does).
- **Ctrl+Enter** opens the browse tool on the tag's tagged label page, or the person's page.
- **Right-click** on a row (or the Menu key, or Shift+F10) offers a copy of any one cell (decision 1055).
- **Backspace** in an empty box goes back from one glossary to the whole search; **Esc** closes.

It changes nothing: it reads the glossaries' two tables, and the people and the tag list from the Model the app already
holds. Its one write is ``glossary_recent`` in settings.json, which glossary was used last: one opened from the list, or one
a row was copied from while searching over everything or in a glossary named first (decisions 931 and 1058).
"""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, QObject, QPoint, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetrics, QGuiApplication, QPainter
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QLabel,
    QLineEdit,
    QMenu,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QVBoxLayout,
    QWidget,
)

from docrepo import glossaries, items, lookup, tagged
from docrepo.glossaries import Found, Glossary
from docrepo.ui import tokens
from docrepo.ui.glossary_table import RowDetail
from docrepo.ui.style import style_sheet
from docrepo.ui.window_kinds import dress
from docrepo.ui.task_list import OPTION_ROLE, Row, TaskList, Words, can_pick

if TYPE_CHECKING:
    from docrepo.app import CaptureApp
    from docrepo.model import Person

log = logging.getLogger(__name__)

#: The popup's list: as wide as its widest row, between these; this many rows in view before it scrolls.
LIST_MIN_W, LIST_MAX_W, ROWS = 520, 860, 12
WIDTH = LIST_MIN_W + 8
#: On a short screen the list shows fewer rows, but this many at least.
LEAST_ROWS = 5
#: What a person's values are called under the results (release 5.321, decision 1585), as ``lookup.person_cells`` gives them.
PERSON_COLUMNS = ("Name", "Email", "Role", "Group")
#: The line under the box (decision 1059): what the keys do over rows of everything, after "@", in one glossary picked from
#: the list (and in one with no tag column, where Enter copies a row's first cell and there's no tag's page), and in one
#: glossary named first, where Backspace is the box's own.
HINT_ALL = "Enter copies the tag or name · Ctrl+E the email · Ctrl+C the row · Right-click: one cell"
HINT_PEOPLE = "Enter copies the name · Ctrl+E the email · Ctrl+Shift+C both · Right-click: one cell"
HINT_ROWS = "Enter copies the tag · Ctrl+C the row · Ctrl+Enter its page · Right-click: one cell · Backspace: back"
HINT_NO_TAGS = "Enter copies the first column · Ctrl+C the row · Right-click: one cell · Backspace: back"
HINT_NAMED = HINT_ROWS.removesuffix(" · Backspace: back")
HINT_NAMED_NO_TAGS = HINT_NO_TAGS.removesuffix(" · Backspace: back")
#: The box's words over everything (decision 1059).
SEARCH_ALL = "Search people and glossaries: every word, any column"
#: The list's grey lines (decisions 1052 and 1053): no glossary yet; nothing at all yet; nothing found; nothing named.
NONE_YET = "No glossaries yet: import one in the browse tool's Glossaries view."
NOTHING_YET = "Nothing to look up yet: add people in the People view, or import a glossary in the Glossaries view."
NO_MATCH = "Nothing has every word of “{typed}”."
NO_NAME = "No glossary is called “{name}”, and nothing has every word of “{typed}”."
#: The People line's grey words (decision 1052).
PEOPLE_WORDS = "name, email, role and group · @ for these alone"
#: The hint line when nothing's found and a glossary is only searched when named (decision 1053), and what the copy keys
#: say on a row they don't copy from, or for a person with no email (decision 1054).
NOT_SEARCHED = "Searched only when named: {names}. Type “{first}:” and the words to search it."
EMAIL_ONLY = "Ctrl+E copies a person's email."
BOTH_ONLY = "Ctrl+Shift+C copies a person's name and email."
NO_EMAIL = "{name} has no email in People."
#: The longest a cell shows in the right-click menu (decision 1055); the copy takes it whole.
MENU_CELL = 60
#: A row's ref: a glossary in the list, a glossary's row ("r:<glossary>:<place>"), a person ("p:<People ID>"), and the People
#: line.
_G, _R, _P, _PEOPLE = "g:", "r:", "p:", "people"


def hint_list(listed: list[Glossary], named_only: list[str]) -> str:
    """The hint under the empty box (decision 1059), naming the first glossary searched only when named, else the first."""
    parts = ["Type to search", "@ for people only"]
    if listed:
        g = next(iter(lookup.not_searched(listed, named_only)), listed[0])
        parts.append(f"“{g.name}:” for one glossary")
    return " · ".join([*parts, "Down, then Enter: pick one"])


def not_searched_hint(listed: list[Glossary], named_only: list[str]) -> str:
    """What wasn't searched, for when nothing's found (decision 1053): at most three names, then "and N more"; or ""."""
    out = lookup.not_searched(listed, named_only)
    if not out:
        return ""
    names = ", ".join(g.name for g in out[:3]) + (f" and {len(out) - 3} more" if len(out) > 3 else "")
    return NOT_SEARCHED.format(names=names, first=out[0].name)


def menu_cell(text: str) -> str:
    """A cell as the right-click menu shows it (decision 1055): its spacing single, cut to 57 characters and "…" past
    ``MENU_CELL``, and every "&" doubled, or Qt would underline the next letter."""
    text = " ".join(text.split())
    if len(text) > MENU_CELL:
        text = text[:MENU_CELL - 3] + "…"
    return text.replace("&", "&&")


class LookupDelegate(QStyledItemDelegate):
    """A row as a line of parts: a glossary's name and, in grey, its rows and its tag column; a glossary row's cells, the
    tag first in bold, the others separated by grey dots, and at its right end, in grey, its glossary and how many places
    mention it; or a person, their name in bold, then their email, role and group. What doesn't fit is cut at the right
    edge."""

    PAD, GAP = 8, 12
    DOT = "  ·  "

    def __init__(self, popup: LookupList) -> None:
        super().__init__(popup)
        self.popup = popup
        self.font = tokens.ui_font(tokens.BODY)
        self.bold = QFont(self.font)
        self.bold.setBold(True)
        self.small = tokens.ui_font(tokens.CAPTION)

    def row_height(self) -> int:
        return max(30, QFontMetrics(self.font).height() + 10)

    def sizeHint(self, option, index) -> QSize:  # noqa: N802 - Qt's name
        return QSize(1, self.row_height())

    def _metrics(self, kind: str) -> QFontMetrics:
        return QFontMetrics(self.bold if kind == "bold" else self.small if kind == "grey" else self.font)

    def natural_width(self, o: Row, head: bool) -> int:
        """The row's width with nothing cut (``TaskList._fit`` asks)."""
        if isinstance(o, Words):
            return 2 * self.PAD + QFontMetrics(self.small).horizontalAdvance(o.label)
        parts, right = self.popup.parts(o)
        w = 2 * self.PAD + sum(self._metrics(k).horizontalAdvance(t) for t, k in parts)
        return w + (self.GAP + QFontMetrics(self.small).horizontalAdvance(right) if right else 0)

    def paint(self, p: QPainter, option: QStyleOptionViewItem, index) -> None:
        o: Row = index.data(OPTION_ROLE)
        rect = option.rect
        fn = QFontMetrics(self.font)
        base = int(rect.top() + (rect.height() + fn.ascent() - fn.descent()) / 2)
        left, right = rect.left() + self.PAD, rect.left() + rect.width() - self.PAD
        grey = QColor(tokens.colour("text2"))
        if isinstance(o, Words):
            p.save()
            p.setFont(self.small)
            p.setPen(grey)
            p.drawText(QPoint(left, base), QFontMetrics(self.small).elidedText(o.label, Qt.TextElideMode.ElideRight, max(0, right - left)))
            p.restore()
            return
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        opt.text = ""
        style = opt.widget.style() if opt.widget is not None else QApplication.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, p, opt.widget)  # the row's back and selection
        parts, at_right = self.popup.parts(o)
        p.save()
        if at_right:
            fs = QFontMetrics(self.small)
            p.setFont(self.small)
            p.setPen(grey)
            p.drawText(QPoint(right - fs.horizontalAdvance(at_right), base), at_right)
            right -= fs.horizontalAdvance(at_right) + self.GAP
        text = QColor(tokens.colour("text"))
        for t, kind in parts:
            room = right - left
            if room <= 0:
                break
            fm = self._metrics(kind)
            shown = t if fm.horizontalAdvance(t) <= room else fm.elidedText(t, Qt.TextElideMode.ElideRight, room)
            p.setFont(self.bold if kind == "bold" else self.small if kind == "grey" else self.font)
            p.setPen(grey if kind in ("grey", "dot") else text)
            p.drawText(QPoint(left, base), shown)
            left += fm.horizontalAdvance(shown)
        p.restore()


class LookupList(TaskList):
    """The `#` list's rows and keys (``task_list.TaskList``), drawn as people and glossaries, or as rows; a right-click on a
    row of results opens its menu of copies (decision 1055)."""

    def __init__(self, parent: GlossaryPopup) -> None:
        super().__init__(parent)
        self.popup = parent
        self.delegate = LookupDelegate(self)
        self.setItemDelegate(self.delegate)
        self.min_width, self.max_width, self.max_rows = LIST_MIN_W, LIST_MAX_W, ROWS

    def parts(self, o: Row) -> tuple[list[tuple[str, str]], str]:
        return self.popup.parts(o)

    def contextMenuEvent(self, event) -> None:  # noqa: N802 - Qt's name
        """The row under the pointer made current, and its menu opened at the pointer, as the quick summary's list does; the
        list of people and glossaries has none."""
        item = self.itemAt(event.pos())
        o = item.data(OPTION_ROLE) if item is not None else None
        if o is None or not self.popup.has_menu(o):
            return
        self.setCurrentItem(item)
        self.popup.show_menu(o, event.globalPos())


class GlossaryPopup(QFrame):
    """The popup: a line naming what's searched and its counts, a box to type in, a line saying what the keys do, and the
    list. ``done(opened)`` is called as it closes after a pick: True when it opened the browse tool."""

    def __init__(self, parent: QWidget | None, app: CaptureApp, done) -> None:
        super().__init__(parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.setObjectName("taskPicker")  # the task picker's frame and list, so they look alike
        dress(self, "lookup", "Glossary lookup")
        self.app = app
        self.done = done
        self._at = QPoint()
        #: The glossaries, the last used first; the one open from the list (None over everything); the one named first.
        self.listed: list[Glossary] = []
        self.glossary: Glossary | None = None
        self.named: Glossary | None = None
        #: True after "@": people alone.
        self.people_only = False
        #: The rows listed, by their ref, and each one's glossary; each one's tagged label, when its tag is on the tag list,
        #: and its count of places; the people listed, by their ref; and every ref in the list's order.
        self.found: dict[str, Found] = {}
        self.where: dict[str, Glossary] = {}
        self.labels: dict[str, tagged.Label] = {}
        self.places: dict[str, int] = {}
        self.people: dict[str, Person] = {}
        self.order: list[str] = []
        self._hits: tuple[int, dict[int, int]] | None = None  # the Model's id, and its tasks' mentions (glossaries.task_hits)
        self._people_index: tuple[int, list[lookup.PersonWords]] | None = None  # the Model's id, and its people to match
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)
        self.title = QLabel("", objectName="hint")
        self.title.setContentsMargins(4, 0, 4, 0)
        layout.addWidget(self.title)
        self.search = QLineEdit()
        self.search.setAccessibleName("Glossary lookup")
        self.search.textChanged.connect(self.refill)
        self.search.installEventFilter(self)
        layout.addWidget(self.search)
        self.note = QLabel("", objectName="hint")
        self.note.setContentsMargins(4, 0, 4, 0)
        layout.addWidget(self.note)
        self.list = LookupList(self)
        self.list.setObjectName("taskPickerList")
        self.list.picked.connect(self._picked)
        self.list.refitted.connect(self._place)
        layout.addWidget(self.list)
        #: The current row, column by column (release 5.321, decision 1585), and the height it holds while the rows are the same.
        self.detail = RowDetail(tokens.SIZE["gr_lookup"], selectable=False)
        layout.addWidget(self.detail)
        self._held, self._filling = 0, False
        self.list.currentItemChanged.connect(lambda *_: self._show_detail())

    # ---- opening ----
    def popup(self, at: QPoint) -> None:
        """Open with its top left at ``at``, kept on the screen, over everything (decision 1052)."""
        self._at = QPoint(at)
        self._hits = None  # counted again for each opening, as the tag list may have changed
        self._people_index = None  # and the people
        self._read_glossaries()
        self._fit_rows(at)
        self.back_to_list()
        self.show()
        self._place()
        self.raise_()
        self.search.setFocus()

    def _fit_rows(self, at: QPoint) -> None:
        """Fewer rows before the list scrolls on a short screen, so the current row's values have their room under them."""
        area = (QGuiApplication.screenAt(at) or QGuiApplication.primaryScreen()).availableGeometry()
        row = self.list.delegate.row_height()
        chrome = self.title.sizeHint().height() + self.search.sizeHint().height() + self.note.sizeHint().height() + 2 * row
        self.list.max_rows = max(LEAST_ROWS, min(ROWS, (area.height() - chrome - tokens.SIZE["gr_lookup"]) // row))

    def _show_detail(self) -> None:
        """The current row's columns and values under the results (decision 1585), a person's the same way; nothing over the
        list of people and glossaries. While the rows are the same it only grows, so arrowing down them doesn't jump."""
        if self._filling:
            return
        ref = "" if self.choosing() else getattr(self.list.current(), "ref", None) or ""
        f, g, p = self.found.get(ref), self.where.get(ref), self.people.get(ref)
        if f is not None and g is not None:
            pairs = glossaries.row_pairs(g, f.cells)
        elif p is not None:
            pairs = [(n, v) for n, v in zip(PERSON_COLUMNS, lookup.person_cells(p), strict=True) if v]
        else:
            pairs = []
        was = self.detail.height() if not self.detail.isHidden() else 0
        self.detail.show_pairs(pairs)
        if pairs:
            self._held = self.detail.fit(self.list.width(), self._held)
        if was != (self.detail.height() if pairs else 0):
            self._place()

    def _place(self) -> None:
        if not self.isVisible():
            return
        self.adjustSize()
        screen = QGuiApplication.screenAt(self._at) or self.screen() or QGuiApplication.primaryScreen()
        area = screen.availableGeometry()
        x = max(area.left(), min(self._at.x(), area.left() + area.width() - self.width()))
        y = max(area.top(), min(self._at.y(), area.top() + area.height() - self.height()))
        self.move(x, y)

    def _clear_box(self, placeholder: str) -> None:
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self.search.setPlaceholderText(placeholder)

    def _say(self, label: QLabel, text: str) -> None:
        """A line over or under the box, cut to the list's widest so the popup is never wider than it (a glossary's name
        may be 80 characters), the whole line in its tooltip when cut."""
        fm = QFontMetrics(label.font())
        room = LIST_MAX_W - 16
        shown = text if fm.horizontalAdvance(text) <= room else fm.elidedText(text, Qt.TextElideMode.ElideRight, room)
        label.setText(shown)
        label.setToolTip(text if shown != text else "")

    def _read_glossaries(self) -> None:
        """The glossaries, the last used first, read from docs.db."""
        ctx = self.app.ctx
        self.listed = glossaries.by_recent(glossaries.summaries(ctx.conn), ctx.settings.glossary_recent)

    def _index(self) -> list[lookup.PersonWords]:
        """The active people, ready to match, built once while the Model is the same (decision 1052)."""
        m = self.app.ctx.model()
        if self._people_index is None or self._people_index[0] != id(m):
            self._people_index = (id(m), lookup.people_index(m.active_people()))
        return self._people_index[1]

    def _named_only(self) -> list[str]:
        return self.app.ctx.settings.glossary_named_only

    def back_to_list(self) -> None:
        """Over everything, the box empty: People and the glossaries under it, none of them current (decisions 928, 929 and
        1052)."""
        self.glossary = None
        anything = bool(self.listed or self._index())
        self._clear_box(SEARCH_ALL if anything else "")
        self._say(self.note, hint_list(self.listed, self._named_only()) if anything else "")
        self.refill()

    def open_glossary(self, g: Glossary, remember: bool = True) -> None:
        """A glossary's rows, the box empty; kept as the last used (decision 807)."""
        self.glossary = g
        self._clear_box(f"Search {g.name}: every word, any column")
        self._say(self.note, HINT_ROWS if g.tag_column is not None else HINT_NO_TAGS)
        if remember:
            self._remember(g)
        self.refill()

    def _remember(self, g: Glossary) -> None:
        """``g`` kept as the last used, first in the list of glossaries the next time (decisions 807 and 931)."""
        st = self.app.ctx.settings
        if st.glossary_recent[:1] != [str(g.id)]:
            st.glossary_recent = glossaries.remember(st.glossary_recent, g.id)
            try:
                st.save(self.app.ctx.fs, self.app.ctx.data_root)
            except OSError as e:
                log.warning("glossary lookup: settings not saved (%s)", type(e).__name__)

    # ---- what it lists ----
    def choosing(self) -> bool:
        """True while the list of people and glossaries shows: over everything, with nothing typed."""
        return self.glossary is None and not self.search.text().strip()

    def refill(self) -> None:
        """What the box holds, listed: in one glossary picked from the list, its rows; else, with something typed (if only
        "@"), what ``lookup.find`` finds (people and the glossaries searched by default, people alone, or one glossary named
        first); else People and the glossaries. On every key: the budgets allow it (decisions 932 and 1060)."""
        self._filling = True
        try:
            self._refill()
        finally:
            self._filling, self._held = False, 0
        self._show_detail()

    def _refill(self) -> None:
        typed = self.search.text().strip()
        if self.glossary is not None:
            self._list_rows(self.glossary, typed)
        elif typed:
            ctx = self.app.ctx
            self._list_found(lookup.find(ctx.conn, self._index(), typed, self.listed, ctx.settings.glossary_recent,
                                         self._named_only()), typed)
        else:
            self._list_sources()

    def _clear_rows(self) -> None:
        self.found, self.where, self.labels, self.places, self.people, self.order = {}, {}, {}, {}, {}, []
        self.named, self.people_only = None, False

    def _list_sources(self) -> None:
        """People, then the glossaries, the last used first, none of them current: Down moves into them (decisions 929 and
        1052)."""
        self.title.setText("Glossary lookup")
        people = len(self._index())
        if self.listed or people:
            self._say(self.note, hint_list(self.listed, self._named_only()))
        self._clear_rows()
        options: list[Row] = []
        if people:
            options.append(items.Option("@", "People", f"{people:,} {'person' if people == 1 else 'people'}", ref=_PEOPLE))
        options += [items.Option(g.name, g.name, self._glossary_right(g), ref=f"{_G}{g.id}") for g in self.listed]
        if not self.listed:
            options.append(Words(NONE_YET if people else NOTHING_YET, heading=False))
        self.list.show_rows(options)
        self.list.setCurrentRow(-1)
        self.list.clearSelection()

    def _glossary_right(self, g: Glossary) -> str:
        """A glossary's line's right end: its rows, and whether it's searched only when named (decision 1056)."""
        return f"{g.rows:,} rows" + ("" if lookup.by_default(g.id, self._named_only()) else " · only when named")

    def _list_found(self, listing: lookup.Listing, typed: str) -> None:
        """What ``lookup.find`` listed (decisions 1052, 1053 and 1058): people and rows ranked as one, each person with
        "People" and each row with its glossary's name at the right end; or people alone; or one glossary named first."""
        by_id = {g.id: g for g in self.listed}
        if any(isinstance(x, glossaries.FoundIn) and x.glossary not in by_id for x in listing.rows):  # imported while open
            self._read_glossaries()
            by_id = {g.id: g for g in self.listed}
        if listing.named is not None:
            by_id[listing.named.id] = listing.named
        self._clear_rows()
        self.named, self.people_only = listing.named, listing.people_only
        for x in listing.rows:
            if isinstance(x, lookup.PersonFound):
                ref = f"{_P}{x.person.id}"
                self.people[ref] = x.person
            else:
                g = by_id.get(x.glossary)
                if g is None:
                    continue
                ref = f"{_R}{g.id}:{x.pos}"
                self.found[ref], self.where[ref] = x, g
            self.order.append(ref)
        self._count()
        named_only = self._named_only()
        self.title.setText(lookup.title(listing, self.listed, named_only, len(self._index())))
        g = listing.named
        if listing.people_only:
            note = HINT_PEOPLE
        elif g is not None:
            note = HINT_NAMED if g.tag_column is not None else HINT_NAMED_NO_TAGS
        else:
            note = (not self.order and not_searched_hint(self.listed, named_only)) or HINT_ALL
        self._say(self.note, note)
        if g is not None:
            rest = lookup.named_first(typed, self.listed)[1]
            empty = f"No row of {g.name} has every word of “{rest}”." if rest else f"{g.name} has no rows."
        elif listing.unnamed:
            empty = NO_NAME.format(name=listing.unnamed, typed=typed)
        else:
            empty = NO_MATCH.format(typed=typed)
        self.list.show_rows(self._options() or [Words(empty, heading=False)])

    def _list_rows(self, g: Glossary, typed: str) -> None:
        conn = self.app.ctx.conn
        found, total = glossaries.lookup(conn, g, typed)
        self._clear_rows()
        self.found = {f"{_R}{g.id}:{f.pos}": f for f in found}
        self.where = dict.fromkeys(self.found, g)
        self.order = list(self.found)
        self._count()
        of = f"{len(found)} of {total:,}" if total > len(found) else f"{total:,}"
        self.title.setText(f"{g.name} · {of} row{'s' * (total != 1)}" if typed else f"{g.name} · {g.rows:,} rows")
        empty = f"No row of {g.name} has every word of “{typed}”." if typed else f"{g.name} has no rows."
        self.list.show_rows(self._options() or [Words(empty, heading=False)])

    def _options(self) -> list[Row]:
        """The rows found, as the list's options: each one's tag or name (what Enter copies) and its cells, for a screen
        reader."""
        options: list[Row] = []
        for ref in self.order:
            p = self.people.get(ref)
            if p is not None:
                options.append(items.Option(p.name, " · ".join(x for x in lookup.person_cells(p) if x), "People", ref=ref))
                continue
            f, g = self.found[ref], self.where[ref]
            words = " · ".join(t for t, _bold in glossaries.shown_cells(g, f.cells))
            sub = g.name if self.glossary is None and self.named is None else ""
            options.append(items.Option(glossaries.tag_of(g, f.cells), words, sub, ref=ref))
        return options

    def _count(self) -> None:
        """Each listed row's tagged label and its count of places (decision 807), for the rows listed only, each by its own
        glossary's tag column."""
        self.labels, self.places = {}, {}
        tagged_rows = [(ref, f, self.where[ref]) for ref, f in self.found.items() if self.where[ref].tag_column is not None]
        if not tagged_rows:
            return
        m = self.app.ctx.model()
        for ref, f, g in tagged_rows:
            key = tagged.key_of(glossaries.tag_of(g, f.cells))
            lb = m.tagged.by_key.get(key) if key else None
            if lb is not None:
                self.labels[ref] = lb
        if not self.labels:
            return
        if self._hits is None or self._hits[0] != id(m):
            self._hits = (id(m), glossaries.task_hits(m))
        for ref, lb in self.labels.items():
            self.places[ref] = glossaries.places_of(m, lb, self._hits[1])

    def parts(self, o: Row) -> tuple[list[tuple[str, str]], str]:
        """A row's parts, each (text, kind: "bold", "text", "dot" or "grey"), and its grey words at the right end: the
        People line and its count; a glossary's line and its rows; a person, their name in bold, then their email, role and
        group, "People" at the right over everything (decision 1053); a glossary row, its cells, its glossary's name over
        everything (decision 930), then how many places mention it."""
        ref = getattr(o, "ref", None) or ""
        if ref == _PEOPLE:
            return [("People", "text"), ("   ", "dot"), (PEOPLE_WORDS, "grey")], o.sub
        if ref.startswith(_G):
            g = next((x for x in self.listed if f"{_G}{x.id}" == ref), None)
            if g is None:
                return [(o.label, "text")], ""
            tag = f" · tags in {g.tag_name}" if g.tag_name else ""
            return [(g.name, "text"), ("   ", "dot"), (f"{len(g.columns)} columns{tag}", "grey")], self._glossary_right(g)
        p = self.people.get(ref)
        if p is not None:
            out = [(lookup.person_cells(p)[0], "bold")]
            for cell in lookup.person_cells(p)[1:]:
                if cell:
                    out += [(LookupDelegate.DOT, "dot"), (cell, "text")]
            return out, "" if self.people_only else "People"
        f, g = self.found.get(ref), self.where.get(ref)
        if f is None or g is None:
            return [(o.label, "text")], ""
        out = []
        for n, (t, bold) in enumerate(glossaries.shown_cells(g, f.cells)):
            if n:
                out.append((LookupDelegate.DOT, "dot"))
            out.append((t, "bold" if bold else "text"))
        n = self.places.get(ref)
        right = [g.name] if self.glossary is None and self.named is None else []
        if n is not None:
            right.append(f"in {n} place{'s' * (n != 1)}")
        return out, LookupDelegate.DOT.join(right)

    # ---- keys and picks ----
    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt's name
        """The box keeps the keyboard. Up and Down move in the list; over the list of people and glossaries, Enter and Tab
        open the one moved to (none is current until Down or Up); over rows, Enter copies a row's tag or a person's name,
        Ctrl+Enter opens its page, Ctrl+E copies a person's email, Ctrl+Shift+C their name and email, and Ctrl+C the row
        (decision 1054); the Menu key and Shift+F10 open the current row's menu (decision 1055); Backspace in an empty box
        goes back from one glossary to the whole search, however many there are; Esc closes."""
        if watched is self.search and event.type() == QEvent.Type.KeyPress:
            key, mods = event.key(), event.modifiers()
            ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
            shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)
            if key == Qt.Key.Key_Escape:
                self.close()
                return True
            if key == Qt.Key.Key_Backspace and not self.search.text() and self.glossary is not None:
                self.back_to_list()
                return True
            if key in (Qt.Key.Key_Down, Qt.Key.Key_Up):
                if key == Qt.Key.Key_Up and self.choosing() and self.list.currentRow() < 0:
                    last = next((i for i in reversed(range(self.list.count())) if can_pick(self.list.item(i).data(OPTION_ROLE))), -1)
                    if last >= 0:
                        self.list.setCurrentRow(last)  # into the list from its end
                    return True
                return self.list.handle_key(key)
            if key in (Qt.Key.Key_PageDown, Qt.Key.Key_PageUp) and self.detail.pairs:  # the box has no use for them
                bar = self.detail.verticalScrollBar()
                bar.setValue(bar.value() + (bar.pageStep() if key == Qt.Key.Key_PageDown else -bar.pageStep()))
                return True
            if key == Qt.Key.Key_Menu or (shift and key == Qt.Key.Key_F10):  # the box's own menu never opens from here
                o = None if self.choosing() else self.list.current()
                if o is not None and self.has_menu(o):
                    self.show_menu(o, self._menu_at(o))
                return True
            if self.choosing():
                if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Tab):
                    if self.list.currentRow() >= 0:
                        return self.list.handle_key(key)
                    return True  # none moved to yet: Enter waits for Down, and the box keeps the keyboard
                return super().eventFilter(watched, event)
            o = self.list.current()
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                if o is not None:
                    (self.open_page if ctrl else self.copy_main)(o)
                return True
            if key == Qt.Key.Key_Tab:
                return True  # the box keeps the keyboard
            if ctrl and key == Qt.Key.Key_E:
                if o is not None:
                    self.copy_email(o)
                return True
            if ctrl and shift and key == Qt.Key.Key_C:  # before Ctrl+C, which would take it
                if o is not None:
                    self.copy_name_and_email(o)
                return True
            if ctrl and key == Qt.Key.Key_C and not self.search.hasSelectedText():
                if o is not None:
                    self.copy_row(o)
                return True
        return super().eventFilter(watched, event)

    def _picked(self, o: Row) -> None:
        ref = getattr(o, "ref", None) or ""
        if ref == _PEOPLE:
            self.search.setText("@")  # People, from the list: every person, A to Z
        elif ref.startswith(_G):
            g = next((x for x in self.listed if f"{_G}{x.id}" == ref), None)
            if g is not None:
                self.open_glossary(g)
        else:
            self.copy_main(o)

    def _person(self, o: Row) -> Person | None:
        return self.people.get(getattr(o, "ref", None) or "")

    def copy_main(self, o: Row) -> None:
        """Enter or a click (decision 1054): a person's name, or a row's tag."""
        p = self._person(o)
        if p is not None:
            self.copy_text(lookup.person_cells(p)[0], None)
        else:
            self.copy_tag(o)

    def copy_tag(self, o: Row) -> None:
        """Enter on a row: its tag, by its own glossary's tag column, on the clipboard, and closed (decisions 807 and 931)."""
        ref = getattr(o, "ref", None) or ""
        f, g = self.found.get(ref), self.where.get(ref)
        if f is not None and g is not None:
            self.copy_text(glossaries.tag_of(g, f.cells), g)

    def copy_email(self, o: Row) -> None:
        """Ctrl+E (decision 1054): a person's email; on a glossary row, or for a person with no email, the hint line says
        so and the lookup stays."""
        p = self._person(o)
        if p is None:
            self._say(self.note, EMAIL_ONLY)
        elif not lookup.person_cells(p)[1]:
            self._say(self.note, NO_EMAIL.format(name=p.name))
        else:
            self.copy_text(lookup.person_cells(p)[1], None)

    def copy_name_and_email(self, o: Row) -> None:
        """Ctrl+Shift+C (decision 1054): "Name <email>", which Outlook's To box takes; as Ctrl+E when there's none."""
        p = self._person(o)
        if p is None:
            self._say(self.note, BOTH_ONLY)
        elif not lookup.name_and_email(p):
            self._say(self.note, NO_EMAIL.format(name=p.name))
        else:
            self.copy_text(lookup.name_and_email(p), None)

    def copy_row(self, o: Row) -> None:
        """Ctrl+C: the whole row, tab-separated, on the clipboard, and closed; a person's name, email, role and group, empty
        cells kept so a sheet keeps its columns (decision 1054)."""
        p = self._person(o)
        if p is not None:
            self.copy_text(glossaries.row_text(lookup.person_cells(p)), None)
            return
        ref = getattr(o, "ref", None) or ""
        f, g = self.found.get(ref), self.where.get(ref)
        if f is not None and g is not None:
            self.copy_text(glossaries.row_text(f.cells), g)

    def copy_text(self, text: str, g: Glossary | None) -> None:
        """The one place that sets the clipboard: ``text`` on it, and closed. Over everything, or in a glossary named first,
        the row's glossary is kept as the last used, so the list's order follows use (decisions 931 and 1058). One opened
        from the list was kept as it opened."""
        QGuiApplication.clipboard().setText(text)
        if g is not None and self.glossary is None:
            self._remember(g)
        self._close_after(False)

    def open_page(self, o: Row) -> None:
        """Ctrl+Enter: a person's page in the People view (decision 1054), or the tag's tagged label page, in the browse
        tool; a tag not on the tag list says so and stays."""
        p = self._person(o)
        browse = self.app.browse
        if p is not None:
            self._close_after(True)
            browse.view = "people"
            browse.select("person", p.id, update_list=True)
            self.app.show_browse()
            return
        ref = getattr(o, "ref", None) or ""
        lb = self.labels.get(ref)
        if lb is None:
            f, g = self.found.get(ref), self.where.get(ref)
            tag = glossaries.tag_of(g, f.cells) if f is not None and g is not None else ""
            self._say(self.note, f"{tag} isn't on the tag list, so it has no page." if tag else "This row has no tag, so it has no page.")
            return
        self._close_after(True)
        browse.view = "tagged"
        browse.select("tagged", lb.key, update_list=True)
        self.app.show_browse()

    # ---- the right-click menu (decision 1055) ----
    def has_menu(self, o: Row) -> bool:
        """Whether a row has a menu: a person or a glossary row, not the list of people and glossaries."""
        ref = getattr(o, "ref", None) or ""
        return ref in self.people or ref in self.found

    def row_menu(self, o: Row) -> QMenu | None:
        """A row's menu (decision 1055): a copy of each of its cells, the one Enter copies first, then a copy of the row
        and its page; each copies, or opens, and closes the lookup, as the keys do. Built and returned, for tests to read."""
        ref = getattr(o, "ref", None) or ""
        p, f, g = self.people.get(ref), self.found.get(ref), self.where.get(ref)
        if p is None and (f is None or g is None):
            return None
        menu = QMenu(self)

        def add(what: str, cell: str, keys: str, copy: str) -> None:
            text = f"Copy {menu_cell(what)}: {menu_cell(cell)}" + (f"\t{keys}" if keys else "")
            menu.addAction(text, lambda: self.copy_text(" ".join(copy.split()), g))
        if p is not None:
            name, email, role, group = lookup.person_cells(p)
            add("name", name, "Enter", name)
            if email:
                add("email", email, "Ctrl+E", email)
                menu.addAction("Copy name and email\tCtrl+Shift+C", lambda: self.copy_name_and_email(o))
            if role:
                add("role", role, "", role)
            if group:
                add("group", group, "", group)
            menu.addSeparator()
            menu.addAction("Copy the row\tCtrl+C", lambda: self.copy_row(o))
            menu.addAction("Open their page\tCtrl+Enter", lambda: self.open_page(o))
            return menu
        assert f is not None and g is not None
        first = g.tag_column if g.tag_column is not None and g.tag_column < len(f.cells) else 0
        for i in [first, *(i for i in range(len(f.cells)) if i != first)]:
            cell = " ".join(f.cells[i].split())
            if cell:
                column = g.columns[i] if i < len(g.columns) else f"Column {i + 1}"
                add(column, cell, "Enter" if i == first else "", cell)
        menu.addSeparator()
        menu.addAction("Copy the row\tCtrl+C", lambda: self.copy_row(o))
        if ref in self.labels:
            menu.addAction("Open its page\tCtrl+Enter", lambda: self.open_page(o))
        return menu

    def _menu_at(self, o: Row) -> QPoint:
        """Where the Menu key opens a row's menu: under the start of its row."""
        ref = getattr(o, "ref", None)
        for i in range(self.list.count()):
            if getattr(self.list.item(i).data(OPTION_ROLE), "ref", None) == ref:
                self.list.setCurrentRow(i)
                rect = self.list.visualItemRect(self.list.item(i))
                return self.list.viewport().mapToGlobal(QPoint(rect.left() + LookupDelegate.PAD, rect.bottom()))
        return self.list.mapToGlobal(QPoint(0, 0))

    def show_menu(self, o: Row, at: QPoint) -> None:
        """A row's menu at ``at``; Esc on it closes only the menu, and the lookup's box still takes the keys."""
        menu = self.row_menu(o)
        if menu is None:
            return
        try:
            menu.exec(at)
        finally:
            menu.deleteLater()

    def _close_after(self, opened: bool) -> None:
        self.done(opened)
        self.close()


class GlossaryLookup(QWidget):
    """The host window, and the popup that opens from it, as Recent captures has them: a popup opened from no window can't
    take the keyboard."""

    def __init__(self, app: CaptureApp) -> None:
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self.app = app
        self.setFixedSize(1, 1)
        self.setObjectName("capture")
        self.setStyleSheet(style_sheet())
        self.popup = GlossaryPopup(self, app, self._done)
        self.popup.installEventFilter(self)
        self._opened = False

    def open_it(self, screen) -> None:
        """At the centre of ``screen``, a sixth of the way down, as Recent captures opens."""
        self._opened = False
        area = screen.availableGeometry()
        at = QPoint(area.x() + (area.width() - WIDTH) // 2, area.y() + area.height() // 6)
        self.move(at)
        self.show()
        self.raise_()
        self.activateWindow()
        self.popup.popup(at)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt's name
        if watched is self.popup and event.type() == QEvent.Type.Hide:
            QTimer.singleShot(0, self._hidden)
        return super().eventFilter(watched, event)

    def _hidden(self) -> None:
        """Just after the popup closes: unless it opened the browse tool, the keyboard goes back to the window you were in,
        where a copied tag is pasted."""
        if not self._opened:
            self.app.wheels.give_back()
        self.hide()

    def _done(self, opened: bool) -> None:
        self._opened = opened
