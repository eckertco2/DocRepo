"""DocRepo's own words on the clipboard (release 5.249, the design workspace's ``docs/mods/notes-tasks-plan.md``,
release J): rich text (HTML) and its plain text at once, in data Qt made.

A ``QMimeData`` made in Python is Python's own object: left on the clipboard, it's still the clipboard's as the app
closes, after Python has gone, and DocRepo crashed as it closed after a copy (found in the Qt suite's runs, joined with
release 5.248). So every copy of DocRepo's own puts its words in a ``QMimeData`` Qt made, as a text box's copy is
(``rich_edit.RichEdit.createMimeDataFromSelection``). The decision register's Copy (release 5.124) and the quick summary's
(release 5.131) come here; ``tests/test_clipboard_ui.py`` checks that no other module puts data on the clipboard itself.
"""
from __future__ import annotations

from PySide6.QtCore import QMimeData
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QTextEdit


class _Maker(QTextEdit):
    """A text box with nothing in it, only for its copy: an empty ``QMimeData``, made by Qt."""

    def made(self) -> QMimeData:
        return self.createMimeDataFromSelection()  # Qt's own, not overridden here: nothing selected, so nothing in it


def put(html: str, text: str) -> None:
    """``html`` and ``text`` on the clipboard together, so it pastes as rich text where that's taken, and as ``text``
    (Markdown, say) where it isn't."""
    data = _Maker().made()
    data.setHtml(html)
    data.setText(text)
    QGuiApplication.clipboard().setMimeData(data)
