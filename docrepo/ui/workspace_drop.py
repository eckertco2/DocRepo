"""The workspace's drop box (release 5.205; the design workspace's ``docs/mods/workspace-files-plan.md``, decisions 910 and
911): a slim box above At hand (above Resources until release 5.275), "Drop a file, link or email here", so a file, a link or an email reaches the task being
worked on without leaving the workspace.

- **Files from File Explorer** meet the two zones, Save in DocRepo and Link (``save_link.SaveLinkZones``, compact), over the
  right column while they're dragged: decision 633's zones, extended to the workspace. A file dropped on Save becomes a
  saved file, one dropped on Link a linked file; a folder is linked wherever it lands.
- **A web link** is taken as the capture window takes one, with the words it was dragged with (``link_labels``, release
  5.204's decision 908).
- **An email from Outlook** is read through Outlook's selection after the drop, as the Today view reads one (decision 419):
  the browse window gets no ``DropOverlay`` (910). A file only a program holds (one in a zip folder) has no file DocRepo
  can read here, so the status line says what to do, and nothing opens.
- **A file dragged out of its own work window's Files or At hand** (release 5.243, decision 1081) isn't taken: it carries that
  workspace's mark (``ignore``), so a slip of the hand doesn't add a task's file to the same task.

Each drop opens the pinned window (the small capture window: the task, the types, the text, one description at a time) as a
Note on the task the workspace acts on (``Workspace.acting``: a parent picked in the chain is read only, so it's this
task), with what was dropped in it, handed over as Find files hands its drops over (911). Update can be ticked there as
anywhere, and Ctrl+Enter saves. Its look is lane C's section of the token style sheet (``wsDrop``).
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QWidget

from docrepo.ui import file_drag, tokens
from docrepo.ui.capture_window import _accept_copy, link_labels, note_drag, read_drop
from docrepo.ui.icons import icon
from docrepo.ui.save_link import SaveLinkZones, zone_at

if TYPE_CHECKING:
    from docrepo.ui.browse_window import BrowseWindow

#: The box's words, and what its tooltip says it takes.
WORDS = "Drop a file, link or email here"
TIP = ("Opens the pinned window, the small capture window, as a note on the task, with what you dropped in it: files from File Explorer saved "
       "or linked by the zone they land on, a link from a browser, or the email selected in Outlook. Ctrl+Enter saves it.")
#: A file only a program holds, which the box can't take (no DropOverlay here, decision 910).
HELD = ("These files come from a program that doesn't hand DocRepo a file it can read, such as a zip folder. Save or "
        "extract them to a folder first, then drop them from there.")
#: The box's height: one line, slim.
HEIGHT = 34


class DropBox(QFrame):
    """The box, in ``column`` (the right column, At hand's), whose two zones cover the column from the box down while files are
    dragged. ``dropped(kind, paths, zone, names)`` gets what a drop brought, once the drop is over: ``read_drop``'s kind
    and paths, the zone files landed on, and the words each link was dragged with (or None)."""

    dropped = Signal(str, list, str, object)

    def __init__(self, column: QWidget) -> None:
        super().__init__(column, objectName="wsDrop")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setAcceptDrops(True)
        self.setFixedHeight(HEIGHT)
        self.setToolTip(TIP)
        self.setAccessibleName(WORDS)
        self.setProperty("over", False)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 0, 10, 0)
        lay.setSpacing(8)
        self.mark = QLabel(objectName="wsDropMark")
        self.words = QLabel(WORDS, objectName="wsDropWords")
        self.words.setFont(tokens.ui_font(tokens.CAPTION))
        lay.addWidget(self.mark)
        lay.addWidget(self.words, 1)
        self._draw_mark()
        self.zones = SaveLinkZones(column, lambda zone, paths: self._landed("files", paths, zone), compact=True)
        #: The key of the drags it doesn't take (release 5.243, decision 1081): its own work window's Files' and At hand's, so a file
        #: dragged from there by a slip of the hand isn't added to the same task again (``file_drag.came_from``). None: it
        #: takes every drag it can read.
        self.ignore: Callable[[], str] | None = None

    # ---- how it looks ----
    def _draw_mark(self) -> None:
        on = bool(self.property("over"))
        self.mark.setPixmap(icon("attach", tokens.colour("accent") if on else None).pixmap(QSize(16, 16)))

    def over(self, on: bool) -> None:
        """Lit in the accent while something it takes is dragged over it."""
        if bool(self.property("over")) == on:
            return
        self.setProperty("over", on)
        for w in (self, self.words):
            w.style().unpolish(w)
            w.style().polish(w)
        self._draw_mark()

    def cover(self, paths: list[str]) -> None:
        """The two zones over the right column, from the box's top down, for a drag of files."""
        self.zones.top = self.y()
        self.zones.cover(paths)

    # ---- the drag ----
    def _own(self, event) -> bool:
        """A drag out of this work window's own Files or At hand: ignored, and nothing lit (release 5.243, decision 1081)."""
        if self.ignore is not None and file_drag.came_from(event.mimeData()) == self.ignore():
            event.ignore()
            return True
        return False

    def dragEnterEvent(self, event) -> None:  # noqa: N802 - Qt's name
        if self._own(event):
            return
        kind = note_drag("enter", event.mimeData(), links=True)
        if not kind:
            event.ignore()
            return
        _accept_copy(event)
        self.over(True)
        if kind == "files":
            self.cover(read_drop(event.mimeData(), links=True)[1])

    def dragMoveEvent(self, event) -> None:  # noqa: N802
        if self._own(event):
            return
        if read_drop(event.mimeData(), links=True)[0]:
            _accept_copy(event)
        else:
            event.ignore()

    def dragLeaveEvent(self, event) -> None:  # noqa: N802
        self.over(False)

    def dropEvent(self, event) -> None:  # noqa: N802
        if self._own(event):
            return
        self.over(False)
        self.zones.uncover()
        mime = event.mimeData()
        note_drag("drop", mime, links=True)
        kind, paths = read_drop(mime, links=True)
        if not kind:
            event.ignore()
            return
        _accept_copy(event)
        # Files the zones didn't take go by the half of the box they landed in, as the zones would.
        self._landed(kind, paths, zone_at(self.width(), event.position().x()) if kind == "files" else "",
                     link_labels(mime) if kind == "links" else None)

    def _landed(self, kind: str, paths: list[str], zone: str = "", names: Mapping[str, str] | None = None) -> None:
        """After the drop, so the program dragging is let go first (as a Today row's drop is)."""
        QTimer.singleShot(0, lambda: self.dropped.emit(kind, list(paths), zone, dict(names) if names else None))


def hand_over(browse: BrowseWindow, task_id: str, kind: str, paths: list[str], zone: str = "",
              names: Mapping[str, str] | None = None, say: Callable[..., None] | None = None) -> None:
    """What the box took, in the pinned window as a Note on ``task_id`` (decision 911): opened pinned, without the
    full window first, then the drop handed to it as a drop on it would be, its description ready to type. Since release
    5.253 (decision 1156) a capture window holding words stays as it is, and the note opens in another, up to four, its
    pinned window stacked above any other; at four the last-used one's capture goes to Drafts first, and its line says
    so. ``say``: where it's said (the work window's line, its host's, since release 5.226); the browse window's line by
    default."""
    say = say or browse.say
    if kind == "virtual":
        say(HELD, error=True)
        return
    if not kind or task_id not in browse.model().tasks:
        return
    capture = browse.open_capture(task=task_id, mode="note", pinned=True)  # the window it opened in (release 5.253)
    pin = capture.pin_window if capture is not None else None
    if pin is None:
        return  # the capture window isn't running: open_capture said so
    kept = pin.message.toolTip() if not pin.message.isHidden() else ""  # "Your other capture is in Drafts."
    pin._take(kind, paths, zone, names)
    if kept and pin.message.isHidden():
        pin.show_message(kept)
    title = browse.model().task(task_id).title
    say(f"The pinned window has it, as a note on {title}. Add a word if you like; Ctrl+Enter saves it.")
