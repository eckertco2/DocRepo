"""Split off the doing's form (release 5.240, the design workspace's docs/mods/group-b-2026-12-03-plan.md, decisions 1063
and 1064): the new task's name and a tick for each part that moves to it, each showing the task's own values.

A note at the top says what stays with the task, now the project. **New task** holds the task's title and "execution",
all selected, for the owner to type over. **Move to the new task** has a tick for each part with something to move, all
ticked: Dates, Reminder, Key dates, Hours, Same people, State, On Today and Now, Agenda items (``split.Moves``). With an
hours rate set, Hours follows the Dates tick, greyed, since the rate counts the dates' days. A line at the bottom says
that an open wait stays with the task. Split off (Ctrl+Enter) splits; Esc closes, asking first when a tick or the name
was changed, as every form does (``widgets.FormDialog``). ``docrepo.split`` does the split; this module only asks.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QLabel, QLineEdit, QVBoxLayout, QWidget

from docrepo import split, waits
from docrepo.ui.dialogs import _Form

#: The form's title, and its commit button's words.
TITLE = "Split off the doing"
COMMIT = "Split off"


def _s(n: int) -> str:
    return "" if n == 1 else "s"


def labels(moves: split.Moves) -> dict[str, str]:
    """Each part's tick, as labelled (decision 1064): its name and the task's own values."""
    n_keys, n_items = len(moves.key_dates), len(moves.agenda)
    return {
        "dates": f"Dates: {moves.dates}",
        "reminder": f"Reminder: {moves.reminder}",
        "key_dates": f"Key dates: {n_keys}",
        "hours": f"Hours: {moves.hours}",
        "people": f"Same people: {moves.people}",
        "state": f"State: {moves.state}",
        "today": moves.today,
        "agenda": f"Agenda items: {n_items}, on {', '.join(dict.fromkeys(moves.agenda))}",
    }


def tips(title: str, moves: split.Moves) -> dict[str, str]:
    """Each tick's tooltip (decision 1064)."""
    tied = moves.tied
    dates = "Its dates, and the ties on them."
    if tied:
        dates += f" The {tied} task{_s(tied)} tied to its dates follow{'s' if tied == 1 else ''} the new task, keeping {'its' if tied == 1 else 'their'} dates."
    if moves.own_state == "Closed":
        state = f"The new task takes its state, closed on the day it closed. {title} opens again as In progress, as the project"
    else:
        state = f"The new task takes its state. {title} stays {moves.own_state} as the project (a Closed one opens again)"
    state += f", and the new task goes just after it in {moves.bucket}." if moves.bucket else "."
    where = "on Today and on Now" if moves.today == "On Today and Now" else "on Today" if moves.today == "On Today" else "on Now"
    return {
        "dates": dates,
        "reminder": "It comes up on Today for the new task instead.",
        "key_dates": "\n".join(moves.key_dates),
        "hours": "Its hours go to the new task, so capacity counts them once.",
        "people": f"The new task gets the same lead and assignees. {title} keeps them.",
        "state": state,
        "today": f"The new task takes its place {where}.",
        "agenda": "\n".join(moves.agenda),
    }


#: The Hours tick's tooltip while it follows the Dates tick.
BY_RATE_TIP = "Set as hours a day or a week, so they go with the dates."


class SplitDialog(_Form):
    """The split's form: ``name``, a ``QLineEdit``; ``ticks``, a ``QCheckBox`` for each part shown, keyed by
    ``split.SplitChoice``'s fields; ``choice()``, the answer."""

    def __init__(self, parent: QWidget | None, title: str, moves: split.Moves) -> None:
        super().__init__(parent, TITLE)
        self.task_title, self.moves = title, moves
        self.commit_button.setText(COMMIT)  # type: ignore[attr-defined]
        note = QLabel(f"{title} stays as the project, with its notes, files, captures, links, emails, history, labels and latest "
                      "update. The new task goes under it, with what's ticked below.", objectName="splitNote")
        note.setWordWrap(True)
        self.layout_.insertWidget(0, note)
        self.name = QLineEdit(f"{title}{split.SUFFIX}")
        self.name.setAccessibleName("New task")
        self.form.addRow("New task", self.name)
        box = QWidget()
        rows = QVBoxLayout(box)
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setSpacing(8)
        words, tip = labels(moves), tips(title, moves)
        self.ticks: dict[str, QCheckBox] = {}
        for part in split.PARTS:
            if not moves.has(part):
                continue
            tick = QCheckBox(words[part])
            tick.setObjectName(f"split_{part}")
            tick.setChecked(True)
            tick.setToolTip(tip[part])
            rows.addWidget(tick)
            self.ticks[part] = tick
        self.form.addRow("Move to the new task", box)
        if moves.by_rate and "hours" in self.ticks and "dates" in self.ticks:
            hours = self.ticks["hours"]
            hours.setEnabled(False)
            hours.setToolTip(BY_RATE_TIP)
            self.ticks["dates"].toggled.connect(hours.setChecked)
        self.wait_line: QLabel | None = None
        if moves.wait:
            replies = "" if moves.wait == waits.THE_MEETING else ": replies to its emails come to it"  # decision 1759
            self.wait_line = QLabel(f"The wait on {moves.wait} stays with {title}{replies}.", objectName="hint")
            self.wait_line.setTextFormat(Qt.TextFormat.PlainText)
            self.wait_line.setWordWrap(True)
            self.form.addRow(self.wait_line)
        self.check = lambda: None if self.name.text().strip() else split.NAME_IT
        self.name.selectAll()
        self.name.setFocus()
        self.mark_clean()

    def choice(self) -> split.SplitChoice:
        """The form's answer: a part not shown is True, and ``split.split_off`` ignores it."""
        return split.SplitChoice(" ".join(self.name.text().split()), **{part: self.ticks[part].isChecked() if part in self.ticks else True for part in split.PARTS})
