"""The pinned capture window (mods log round 3: M0053 and M0054, decisions 53 and 54; M0062 to M0064, decisions 61 to 63).

Pin (F12, the pin button beside Expand, or the Pin hotkey once it's set in Settings) shrinks the capture window to a
small window at the bottom right of its screen, above the taskbar and on top of other windows, for dropping files,
Outlook emails and web links on while finding them in Outlook and File Explorer. It's the same capture, in 320 × 236 px:

- the top line: the task picker (the capture window's own, opened under it) and buttons back to the full window and to
  hide it; the pin mark beside it moves the window;
- the capture types, Note, New task and Update, as small toggles;
- a box with the capture window's own content text (the same document);
- a landing row, which lights up while something is dragged over the window: a box for typing or pasting a file's path
  or a web link (Enter adds it), and a button that adds the email selected in Outlook. Files from File Explorer split
  it in two, as the full window does (release 5.145, the save or link plan's decision 627): Save in DocRepo on the
  left and Link on the right, over the window below its top line;
- the description of each file, link or email part added, one at a time, with ‹ and › between them;
- a line for what's been added ("2 files, 1 link added"), or a problem with a drop.

The main hotkey, its open button, F12, or double-clicking its top line bring the full window back, on the same capture.
Ctrl+Enter saves; Esc closes it, and anything unsaved goes to Drafts, as the full window's does (release 5.77, decision
334). It stays where it's moved to until DocRepo restarts.

Since release 5.253 (decision 1160) each of up to four capture windows can be pinned: each pinned window stacks up from
the bottom right, one above another, then in a column to the left on a screen too short for them.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, QPoint, QRect, Qt
from PySide6.QtGui import QCursor, QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import QCheckBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QToolButton, QVBoxLayout, QWidget

from docrepo.links import is_folder, is_link
from docrepo.save import held_text
from docrepo.text import typed_path
from docrepo.ui import capture_file_links, tokens
from docrepo.ui.capture_window import ContentEdit, FileEntry, _accept_copy, link_labels, note_drag, read_drop
from docrepo.ui.icons import icon, icon_size
from docrepo.ui.drop_target import DropOverlay
from docrepo.ui.save_link import SaveLinkZones, zone_at
from docrepo.ui.items_panel import RefPopup
from docrepo.ui.look import floating, tip
from docrepo.ui.style import style_sheet
from docrepo.ui.window_kinds import dress

if TYPE_CHECKING:
    from docrepo.ui.capture_window import CaptureWindow

#: The pinned window's size (it stays this size, whatever it holds: M0064), and its distance from the screen's edges.
WIDTH, HEIGHT, MARGIN = 320, 236, 16
#: The top line's height: dragging it (outside its buttons) moves the window, and double-clicking it brings the full
#: window back.
HEAD = 32
#: Each row's height, so nothing moves as rows fill and empty.
ROW = 26
#: The room between two pinned windows stacked up from the bottom right (release 5.253, decision 1160).
STACK_GAP = 8


def what_was_added(capture: CaptureWindow) -> str:
    """The pinned window's line for what's in the capture: "3 files, 1 email, 1 link added", or that there's nothing yet.
    In a note split by # task, what goes with each task's capture: "Installation: 2 emails · Rigging plan: 1 file"."""
    parts = capture.split()
    if parts:
        m = capture.ctx.model()
        said = [f"{m.tasks[p.task].title if p.task in m.tasks else 'Unfiled'}: {held}" for p in parts if (held := held_text(p.files))]
        return " · ".join(said) if said else "Nothing added yet"
    files = emails = links = folders = 0
    for e in capture.files:
        if e.src == "outlook":
            emails += 1
        elif e.src != "email":  # an email's attachments, links and pictures count with the email
            if is_link(e.row.path or ""):
                links += 1
            elif is_folder(e.row.path):
                folders += 1
            else:
                files += 1
    parts = [f"{n} {word}{'s' if n != 1 else ''}" for n, word in ((files, "file"), (folders, "folder"), (emails, "email"), (links, "link")) if n]
    return ", ".join(parts) + " added" if parts else "Nothing added yet"


def describable(capture: CaptureWindow) -> list[FileEntry]:
    """The rows that take a description: files, links, and an email's kept attachments, links and pictures."""
    return [e for e in capture.files if e.desc is not None and (e.row.of is None or e.row.keep)]


def two_lines(text: str, metrics, width: int) -> str:
    """``text`` as it fits in two lines ``width`` px wide, cut at a word with "…" when it doesn't."""
    flags = int(Qt.TextFlag.TextWordWrap)
    if metrics.boundingRect(0, 0, width, 10_000, flags, text).height() <= 2 * metrics.lineSpacing():
        return text
    words = text.split()
    while words and metrics.boundingRect(0, 0, width, 10_000, flags, " ".join(words) + "…").height() > 2 * metrics.lineSpacing():
        words.pop()
    return " ".join(words) + "…"


class DropZone(QFrame):
    """The landing row: it lights up while something DocRepo can take is dragged over the window (``over``)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("dropZone")
        self.setFixedHeight(ROW + 6)

    def over(self, on: bool) -> None:
        self.setProperty("over", on)
        self.style().unpolish(self)
        self.style().polish(self)


class PinWindow(QWidget):
    """The small window the capture window is pinned as. ``sync`` shows the capture's task, types, files and descriptions."""

    def __init__(self, capture: CaptureWindow) -> None:
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self.capture = capture
        self.setObjectName("pinWindow")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)  # so the style sheet draws its background and edge
        floating(self)  # Windows' round corners and edge (release 5.187, decision 862)
        dress(self, "capture", "Pinned")
        self.setStyleSheet(style_sheet())
        self.setAcceptDrops(True)
        self.setFixedSize(WIDTH, HEIGHT)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 4, 8, 6)
        lay.setSpacing(4)
        # ---- the top line: the pin mark (it moves the window), the task picker, back to full, hide ----
        head = QHBoxLayout()
        head.setSpacing(2)
        mark = QLabel()
        mark.setPixmap(icon("pin", tokens.colour("text2")).pixmap(icon_size(16)))
        mark.setCursor(Qt.CursorShape.SizeAllCursor)
        mark.setToolTip("Drag to move it")
        head.addWidget(mark)
        self.task_button = QPushButton(objectName="pinTask")
        self.task_button.setIcon(icon("chevron-down"))
        self.task_button.setLayoutDirection(Qt.LayoutDirection.RightToLeft)  # the arrow at the right end
        self.task_button.setFixedHeight(ROW)
        tip(self.task_button, "The task this capture belongs to")
        self.task_button.clicked.connect(lambda _=False: capture._open_picker(self.task_button))
        head.addWidget(self.task_button, 1)
        self.open_button = self._button("expand", "Back to the full capture window", "F12", capture.unpin)
        head.addWidget(self.open_button)
        head.addWidget(self._button("close", "Close it; anything unsaved goes to Drafts", "Esc", capture.hide_pinned))
        lay.addLayout(head)
        # ---- the capture types, small ----
        types = QHBoxLayout()
        types.setSpacing(2)
        self.type_boxes: dict[str, QCheckBox] = {}
        for key, label in (("note", "Note"), ("new_task", "New task"), ("update", "Update")):
            box = QCheckBox(label, objectName="typeToggle")
            box.setProperty("compact", True)
            box.setFixedHeight(ROW - 4)
            box.clicked.connect(lambda checked, k=key: capture.set_type(k, checked))
            self.type_boxes[key] = box
            types.addWidget(box)
        types.addStretch()
        lay.addLayout(types)
        # ---- the content text ----
        self.text = ContentEdit()
        self.text.take_links = True
        self.text.show_text_of(capture.content)  # the capture window's own text
        self.text.setPlaceholderText("Type a note, or drop files, emails or links")
        self.text.dropped.connect(self._take)
        self.text.message.connect(self.show_message)  # pictures a paste of words left out (release 5.249)
        # A picture of the text it shows, double-clicked, opens the markup window over it (release 5.256, decision 1110).
        self.text.marks_picture = capture.mark_up_picture
        self.text.original_of = lambda name: capture.marked.get(name)
        self.text.drag_entered = capture._drag_entered
        self.text.zone_of = lambda point: zone_at(self.width(), self.mapFromGlobal(point).x())
        lay.addWidget(self.text, 1)
        # The @ and # list (release 5.32): a window of its own, as the pinned window is too small to hold it, which
        # never takes the keyboard from the text, so typing goes on while it's open.
        self.ref_popup = self._popup()
        capture_file_links.follow(capture, self.text, self._popup)  # ``[[``'s list of files (release 5.324), as one of these
        self.ref_popup.picked.connect(capture._pick_ref)
        self.text.cursorPositionChanged.connect(capture._ref_list)
        self.text.cursorPositionChanged.connect(capture._keep_unfound_paths)  # a path line left behind is kept (release 5.214)
        self.text.list_keys = lambda key: self.ref_popup.handle_key(key)
        self.text.left = lambda: self.ref_popup.hide()
        self.text.link_pasted = capture._paste_link  # a pasted link is added, as a dropped one is (release 5.66)
        # ---- the landing row: a path or link, typed or pasted; the email selected in Outlook ----
        self.drop = DropZone()
        dl = QHBoxLayout(self.drop)
        dl.setContentsMargins(6, 2, 2, 2)
        dl.setSpacing(2)
        self.path = QLineEdit()
        self.path.setPlaceholderText("Drop here, or type a path or link")
        self.path.setAccessibleName("A file's path or a web link")
        self.path.setAcceptDrops(False)  # a dropped file is added, not typed in
        self.path.setFixedHeight(ROW - 2)
        self.path.returnPressed.connect(self.add_typed)
        dl.addWidget(self.path, 1)
        self.outlook_button = self._button("mail", "Add the email selected in Outlook", "", self._add_outlook)
        dl.addWidget(self.outlook_button)
        lay.addWidget(self.drop)
        # ---- a description, one file at a time ----
        self.desc_row = QWidget()
        self.desc_row.setFixedHeight(ROW)
        rl = QHBoxLayout(self.desc_row)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(2)
        self.prev_button = self._button("chevron-left", "The one before", "", lambda: self._step(-1))
        self.desc = QLineEdit()
        self.desc.setFixedHeight(ROW - 2)
        self.desc.textEdited.connect(self._described)
        self.next_button = self._button("chevron-right", "The next one", "", lambda: self._step(1))
        for w in (self.prev_button, self.desc, self.next_button):
            rl.addWidget(w, 1 if w is self.desc else 0)
        lay.addWidget(self.desc_row)
        # ---- what's been added, or a problem ----
        self.status = QLabel(objectName="hint")
        self.status.setFixedHeight(16)
        lay.addWidget(self.status)
        self.message = QLabel(objectName="error")  # two lines at most; the text box gives up the room
        self.message.setWordWrap(True)
        self.message.setFixedHeight(2 * self.message.fontMetrics().lineSpacing() + 2)
        lay.addWidget(self.message)
        self.message.hide()
        for keys, handler in (("Ctrl+Return", capture.save), ("Ctrl+Enter", capture.save), ("Esc", self._escape),
                              ("F12", capture.unpin)):
            QShortcut(QKeySequence(keys), self, handler)
        # DocRepo's own drop target, for emails from Outlook (release 5.33): a cover over the whole window while one is dragged.
        self.drop_overlay = DropOverlay(self, capture.take_drop)
        # Files from File Explorer: the two zones, below the top line (release 5.145, decision 627).
        self.zones = SaveLinkZones(self, lambda zone, paths: self._take("files", paths, zone), top=HEAD, compact=True)
        self._index = 0  # which description shows
        self._count = 0  # how many there were at the last sync, to show a new one as it comes
        self._moved: QPoint | None = None  # where it was dragged to, kept until DocRepo restarts
        self._drag_from: QPoint | None = None

    def _button(self, name: str, text: str, key: str, clicked) -> QToolButton:
        button = QToolButton(objectName="iconButton")
        button.setIcon(icon(name))
        button.setIconSize(icon_size(16))
        button.setFixedSize(24, 24)
        button.setAccessibleName(text.split(";")[0])
        tip(button, text, key)
        button.clicked.connect(lambda _=False: clicked())
        return button

    # ---- what it shows ----
    def _popup(self) -> RefPopup:
        """A list at the text: a window of its own, as this one is too small to hold it, that never takes the keyboard."""
        popup = RefPopup(self)
        popup.setWindowFlags(Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                             | Qt.WindowType.WindowDoesNotAcceptFocus)
        floating(popup)
        popup.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        popup.setStyleSheet(style_sheet())
        return popup

    def sync(self) -> None:
        """The capture's task and types, the current file's description, and what's been added."""
        capture = self.capture
        t = capture.ctx.model().tasks.get(capture.task) if capture.task else None
        # A task from the text's one # task shows as "#Installation"; several # tasks split the note (release 5.32).
        name = (f"#{t.title}" if capture.task_auto else t.title) if t else "Split by #task" if capture.split() else "No task picked"
        # A task from the emails' conversation (stage K8, release 5.101) says where it came from in the tooltip.
        if not t and capture.conv_mixed and name == "No task picked":
            name = "Emails of " + " and ".join(capture.conv_mixed)
        self.task_button.setToolTip(f"{t.title}, from the # in the text. The task this capture belongs to" if t and capture.task_auto else
                                    f"{t.title}. {capture.conv_note}" if t and capture.task_conv else
                                    "These emails' conversations belong to different tasks: pick the task" if not t and capture.conv_mixed else
                                    "Several #tasks in the text: Save makes a capture per task" if not t and name != "No task picked" else
                                    f"{name}. The task this capture belongs to")
        self.task_button.setText(self.task_button.fontMetrics().elidedText(name, Qt.TextElideMode.ElideRight, WIDTH - 120))
        for key, box in self.type_boxes.items():
            box.setChecked(key in capture.types)
        rows = describable(capture)
        if len(rows) > self._count:
            self._index = len(rows) - 1  # the one just added
        self._count = len(rows)
        self._index = max(0, min(self._index, len(rows) - 1))
        self._show_desc(rows)
        self.status.setText(what_was_added(capture))

    def _show_desc(self, rows: list[FileEntry]) -> None:
        self.desc_row.setVisible(bool(rows))
        if not rows:
            return
        e = rows[self._index]
        self.desc.setText(e.desc.text())
        # A link by the name it will be listed by (release 5.270, decision 1324), and what the owner's words do for it.
        name, link = self.capture.listed_as(e, ""), is_link(e.row.path)
        self.desc.setPlaceholderText(f"{name}: {e.what or 'what is it?'}")
        self.desc.setToolTip(f"{name} ({self._index + 1} of {len(rows)}). " + (e.desc.placeholderText() if link else f"Left empty: {e.desc.placeholderText()}"))
        self.desc.setAccessibleName(f"Description of {name}")
        for button, on in ((self.prev_button, self._index > 0), (self.next_button, self._index < len(rows) - 1)):
            button.setEnabled(on)

    def _step(self, by: int) -> None:
        self._index += by
        self._show_desc(describable(self.capture))
        self.desc.setFocus()

    def _described(self, text: str) -> None:
        """The description typed here is the file's own, in the full window too."""
        rows = describable(self.capture)
        if rows:
            rows[self._index].desc.setText(text)
            self.capture._apply_same_all()

    def show_message(self, text: str) -> None:
        """A problem with something added (a folder, a zip folder's file, an email Outlook wouldn't give), in place of
        what's been added: two lines, cut with "…" when it's longer, and all of it in its tooltip."""
        self.message.setText(two_lines(text, self.message.fontMetrics(), WIDTH - 20))
        self.message.setToolTip(text)
        self.message.setVisible(bool(text))
        self.status.setVisible(not text)

    # ---- adding ----
    def _take(self, kind: str, paths: list[str], zone: str = "", names: Mapping[str, str] | None = None) -> None:
        """A drop, here or on its box: as on the full window, then the new file's description, ready to type. Files go by
        the zone they were dropped on (release 5.145); links keep the words they were dragged with (release 5.204)."""
        before = len(describable(self.capture))
        self.capture.dropped(kind, paths, zone, names)
        if len(describable(self.capture)) > before:
            self.desc.setFocus()

    def add_typed(self) -> None:
        """Enter in the landing row: a web link, or a file's or folder's path (quoted or not), is added as if dropped.
        It's read as ``links.read_address`` reads it (release 5.66), so a space in a link is its own, and anything else
        says why it isn't kept."""
        text = typed_path(self.path.text())
        if not text:
            return
        before = len(self.capture.files)
        self.capture.dropped("links", [text])
        if len(self.capture.files) > before:
            self.path.clear()
            self.desc.setFocus()

    def _add_outlook(self) -> None:
        """The email selected in Outlook (M0063), as Attach does in the full window; a problem shows on the bottom line."""
        self.show_message("")
        before = len(describable(self.capture))
        self.capture.add_outlook()
        self.sync()
        if len(describable(self.capture)) > before:
            self.desc.setFocus()

    def place(self) -> None:
        """At the bottom right of the screen the capture window (or the mouse) is on, or where it was last moved to. With
        another capture window pinned there (release 5.253, decision 1160), it stacks up above it, one above another, and
        when there's no room above, in a column to the left, from the bottom again."""
        if self._moved is not None and any(s.availableGeometry().contains(self._moved) for s in QGuiApplication.screens()):
            self.move(self._moved)
            return
        at = self.capture.geometry().center() if self.capture.isVisible() else QCursor.pos()
        screen = QGuiApplication.screenAt(at) or QGuiApplication.primaryScreen()
        area = screen.availableGeometry()
        right, bottom = area.x() + area.width() - WIDTH - MARGIN, area.y() + area.height() - HEIGHT - MARGIN
        x, y = right, bottom
        taken = self._others()
        while any(QRect(x, y, WIDTH, HEIGHT).intersects(g) for g in taken):
            if y - HEIGHT - STACK_GAP >= area.y():  # the next place up
                y -= HEIGHT + STACK_GAP
            elif x - WIDTH - STACK_GAP >= area.x():  # no room above: a column to the left, from the bottom again
                x, y = x - WIDTH - STACK_GAP, bottom
            else:  # no room anywhere: the bottom right, over the others
                x, y = right, bottom
                break
        self.move(x, y)

    def _others(self) -> list[QRect]:
        """Where the other capture windows' pinned windows are, those shown (release 5.253)."""
        host = getattr(self.capture, "host", None)
        if host is None:
            return []
        return [w.pin_window.geometry() for w in host.windows
                if w is not self.capture and w.pin_window is not None and w.pin_window.isVisible()]

    def changeEvent(self, event) -> None:  # noqa: N802 - Qt's name
        """Activated, its capture window is the last-used one, which the hotkeys act on (release 5.253, decision 1157)."""
        super().changeEvent(event)
        if event.type() == QEvent.Type.ActivationChange and self.isActiveWindow():
            self.capture._used()

    # ---- the top line moves it; double-clicking it brings the full window back ----
    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        if event.button() == Qt.MouseButton.LeftButton and event.position().y() < HEAD:
            self._drag_from = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._drag_from is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_from)
            self._moved = self.pos()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        self._drag_from = None
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        if event.position().y() < HEAD:
            self.capture.unpin()
            return
        super().mouseDoubleClickEvent(event)

    # ---- drops anywhere on it; the landing row lights up ----
    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if kind := note_drag("enter", event.mimeData(), links=True):
            _accept_copy(event)
            self.drop.over(True)
            self.capture._drag_entered(kind, read_drop(event.mimeData(), links=True)[1])

    def dragMoveEvent(self, event) -> None:  # noqa: N802
        if read_drop(event.mimeData(), links=True)[0]:
            _accept_copy(event)

    def dragLeaveEvent(self, event) -> None:  # noqa: N802
        self.drop.over(False)

    def dropEvent(self, event) -> None:  # noqa: N802
        self.drop.over(False)
        self.zones.uncover()
        note_drag("drop", event.mimeData(), links=True)
        kind, paths = read_drop(event.mimeData(), links=True)
        if kind:
            _accept_copy(event)
            # Files the zones didn't take go by the half they landed in, as the zones would.
            self._take(kind, paths, zone_at(self.width(), event.position().x()) if kind == "files" else "",
                       link_labels(event.mimeData()) if kind == "links" else None)

    def _escape(self) -> None:
        """Esc closes the @ or # list when it's open, and otherwise closes the pinned window, its capture to Drafts."""
        if self.ref_popup.isVisible():
            self.ref_popup.hide()
        else:
            self.capture.hide_pinned()

    def hideEvent(self, event) -> None:  # noqa: N802 - the list goes with the window
        self.ref_popup.hide()
        self.text.file_links.hide()
        super().hideEvent(event)

    def closeEvent(self, event) -> None:  # noqa: N802 - Alt+F4 closes it as Esc does: its capture goes to Drafts
        event.ignore()
        self.capture.hide_pinned()
