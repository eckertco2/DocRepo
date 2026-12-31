"""Unfiled and Discarded. Methods of ``BrowseWindow``, as a mixin it inherits (release 5.95, the review's F11): moved from
``browse_window.py`` unchanged, so they still use the window's own helpers through ``self``."""
from __future__ import annotations




from docrepo.ui.empty_state import FIRST, LEFT, Empty, say  # empty states (release 5.196)
from docrepo.detail import esc
from docrepo.model import Model
from docrepo.ui.tree_view import Line
from docrepo.views import (
    INTAKE_CHIP,
    VIEW_IDS,
    discarded_rows,
    unfiled_rows,
)
from docrepo.ui.lists.common import (
    SOURCE_ICONS,
    UNFILED_NOTE,
)


def first_unfiled(m: Model) -> tuple[str, str] | None:
    """The first row of Unfiled: its newest meeting with no place (release 5.343), else its newest capture."""
    meetings = m.unfiled_meetings()
    if meetings:
        return ("task", meetings[0].id)
    caps = m.unfiled_captures()
    return ("capture", caps[-1].id) if caps else None


class CaptureLists:
    """Unfiled and Discarded."""


    def _unfiled_view(self) -> None:
        from docrepo.ui import filed_itself, meeting_place, sort_review

        self._set_head("Unfiled", UNFILED_NOTE)
        sort_review.add_band(self)  # the sort's band, while something of the latest sort waits (release 5.264, decision 1221)
        if self.view == "unfiled":  # what was filed by itself (release 5.331); the weekly review's step goes without
            filed_itself.add_line(self)
        self.tree.set_columns(["Capture", "Saved"])
        meetings = meeting_place.rows(self)  # the meetings with no place, above the captures (release 5.343, decision 1731)
        rows = unfiled_rows(self.model(), self.today())
        for r in rows:  # one line: its source's icon, its title and how many documents; no ID (decision L4)
            name, colour = SOURCE_ICONS.get(r.source, ("note", "text2"))
            line = Line(r.title, icon=name, icon_colour=colour, icon_tip=r.source, context=r.sub,
                        chips=((INTAKE_CHIP, "st-ns"),) if r.intake else ())  # release 5.265 (decision 1198)
            self.tree.add_row(None, ("capture", r.id), [line, f'<p align="right">{esc(r.saved)}</p>'], tip=f"{r.id} · {r.source}")
        if not rows and meetings:
            return
        if not rows and not self.model().captures:
            say(self, Empty(FIRST, "Unfiled holds captures saved without a task, until you file them. Your capture hotkey makes "
                                   "the first one.", "New capture", lambda: self.open_capture()))
        elif not rows:
            say(self, Empty(LEFT, "Every capture is filed."))

    def _discarded_view(self) -> None:
        """Tasks and captures discarded as made by mistake (mods log round 1, M0021), the latest first."""
        self._set_head("Discarded", VIEW_IDS["discarded"].note)
        self.tree.set_columns(["Item", "Why", "Discarded"], [0, 180, 80])
        rows = discarded_rows(self.model(), self.today(), self.templates.discarded())
        for r in rows:
            line = Line(r.title, icon={"task": "task", "capture": "note"}.get(r.kind, "templates"), icon_tip=r.kind.capitalize(), context=r.sub)
            self.tree.add_row(None, (r.kind, r.id), [line, esc(r.reason), f'<p align="right">{esc(r.when)}</p>'], tip=f"{r.id} · {r.reason}" if r.reason else r.id)
        if not rows:
            say(self, Empty(FIRST, "Nothing is discarded. A task or capture discarded as made by mistake waits here."))
