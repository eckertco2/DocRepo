"""``invite-try``'s own drop window (release 5.332; ``docrepo/invite_try.py``, check 10): a small window that takes one drag
out of Outlook and says what it held. It opens only when the owner runs that check, and nothing in the app reaches it. What's
dropped is read in memory for its kind and let go: nothing is saved."""
from __future__ import annotations

from PySide6.QtCore import QEventLoop, Qt, QTimer
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from docrepo.ui.drop_target import DropOverlay, DropRead


class _Place(DropOverlay):
    """The drop target, there the whole time rather than while a drag is over the window."""

    def uncover(self) -> None:
        """A drag that leaves may come back."""


class DropWindow(QWidget):
    def __init__(self, words: str) -> None:
        super().__init__(None, Qt.WindowType.WindowStaysOnTopHint)
        self.setWindowTitle("DocRepo invite-try")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(f"{words}.\nNothing is kept. Close this window to leave it out."))
        lay.addStretch(1)
        self.resize(420, 220)
        self.got: DropRead | None = None
        self.loop = QEventLoop()
        self.place = _Place(self, self.dropped)
        self.place.setText("Drop here")
        self.place.setGeometry(12, 64, 396, 144)
        self.place.show()

    def dropped(self, read: DropRead) -> None:
        self.got = read
        self.close()

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt's name
        self.place.release()
        self.loop.quit()
        super().closeEvent(event)


def one_drop(words: str) -> DropRead | None:
    """Show the window and wait for one drop; None when it's closed without one, or can't take any."""
    window = DropWindow(words)
    if not window.place.available:
        window.close()
        return None
    window.show()
    try:
        while window.isVisible():  # in short turns: Python hears Ctrl+C only between them
            QTimer.singleShot(200, window.loop.quit)
            window.loop.exec()
    finally:
        window.close()
    window.deleteLater()
    return window.got
