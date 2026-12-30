"""A task form's word about a Reminder later than the task's date (release 5.335, the design workspace's
``docs/mods/work-and-places-plan.md``, decision 1643): "It's due before this reminder.", under Reminder. A task goes on
Today the day its Due, or else its Deadline, comes, but not before its Reminder, so such a reminder keeps an overdue task off
Today. The form refuses nothing for it. A reminder that repeats holds nothing back, so nothing is said of one."""
from __future__ import annotations

from PySide6.QtWidgets import QLabel, QWidget

from docrepo.lists import BEFORE_REMINDER, before_reminder
from docrepo.ui.repeat_field import RepeatField
from docrepo.ui.widgets import DateField


def watch(box: QWidget, reminder: DateField, due: DateField, deadline: DateField, repeat: RepeatField | None = None) -> QLabel:
    """Add the words to ``box``, Reminder's own field (``widgets.field``), shown while they're true, as the dates
    change. ``repeat`` is the form's Reminder repeats, when it has one."""
    label = QLabel(BEFORE_REMINDER, objectName="reminderLate")
    label.setWordWrap(True)
    label.hide()
    box.layout().addWidget(label)

    def look() -> None:
        days = [f.value() if f.is_valid() else None for f in (reminder, due, deadline)]
        label.setVisible(not (repeat is not None and repeat.kind.currentData()) and before_reminder(*days))

    for f in (reminder, due, deadline):
        f.line.textChanged.connect(lambda _text: look())
    if repeat is not None:
        repeat.changed.connect(look)
    look()
    return label
