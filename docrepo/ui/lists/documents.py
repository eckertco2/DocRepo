"""The Documents view, and Search's results. Methods of ``BrowseWindow``, as a mixin it inherits (release 5.95, the review's F11): moved from
``browse_window.py`` unchanged, so they still use the window's own helpers through ``self``."""
from __future__ import annotations


import re
from datetime import date


from docrepo.ui.empty_state import FIRST, LEFT, MATCHING, Empty, say as empty_say  # empty states (release 5.196)
from docrepo import decisions, search
from docrepo.dates import short
from docrepo.detail import esc
from docrepo.file_rows import GROUP_NAMES, dated_name, doc_places, place_words, type_colour, type_icon, type_name, without_title
from docrepo.links import document_lines, link_type
from docrepo.overview import file_type
from docrepo.ui.tree_view import OPENS_ROLE, Line, group_ground, state_icon
from docrepo.ui.widgets import DropButton
from docrepo.views import (
    documents_tree,
    full_path,
)

#: A Saved file or Notes result's tooltip says what its click and its double-click do (release 5.228, decision 1012).
FOUND_TIPS = {"Saved file": "\nClick: its task's page. Double-click or Enter: the file",
              "Notes": "\nClick: its task's page. Double-click or Enter: where the words are in its notes"}


class DocumentLists:
    """The Documents view, and Search's results."""


    def _docs_view(self) -> None:
        m = self.model()
        self._set_head("Documents", "Files DocRepo tracks, under the tasks they belong to. Originals stay where they are; their text is kept in Documents.",
                       str(sum(1 for d in m.documents if not m.only_in_discarded(d))))
        # In the Filter panel since release 5.184 (decision 855): the task, with a chip of its title while one is picked.
        picker = DropButton(full_path(m, self.doc_task) if self.doc_task in m.tasks else "Any task")
        picker.setAccessibleName("Task")
        picker.clicked.connect(lambda: self._pick_task(picker, self._set_doc_task, ("Any task", "Show every document")))
        self._filter_widget(picker, "filter", label="Task")
        if self.doc_task in m.tasks:
            self.head.add_chip(f"Task: {m.task(self.doc_task).title}", lambda: self._set_doc_task(None))
        if self.doc_task:
            self._check("Include subtasks", self.doc_subs, self._set_doc_subs, default=True, chip="Without subtasks")
            self._button("Show all", lambda: self._set_doc_task(None), where="filter")
        self.tree.set_columns(["Document", "Added"], [0, 76])  # no Status column: a chip says when one isn't current (release 5.114)
        nodes = documents_tree(m, self.doc_task if self.doc_task in m.tasks else None, self.doc_subs)
        # A task's row holds its documents: only its title, so nothing stands under Status and Checked but a document's.
        self._add_nodes(nodes, filtered=True, row=lambda n: (self._task_cells(n.id, n.depth, context=not n.match)[:1], full_path(m, n.id)))
        if not nodes and not m.documents:
            empty_say(self, Empty(FIRST, "No documents yet. Files you save or link on a task show here, under their task."))
        elif not nodes:
            empty_say(self, Empty(LEFT, "No documents for this task."))

    def _set_doc_task(self, task_id: str | None) -> None:
        self.doc_task, self.doc_subs = task_id, True
        self.render_list()

    def _set_doc_subs(self, on: bool) -> None:
        self.doc_subs = on
        self.render_list()

    def _search_view(self) -> None:
        m, today = self.model(), self.today()
        results = search.search(self.conn, m, self.query, today)
        scope, rest = search.read(self.query, m, today)  # File search's filters and the #task (release 5.121): the heading names them
        count = f"{len(results)} result{'s' if len(results) != 1 else ''}"
        if scope and scope.tasks is not None and not scope.tasks:
            self._set_head(f"Search: {self.query}", "No task matches what follows the #. Pick one from the list # opens.")
        elif scope and scope.name:
            self._set_head(f"Search {scope.name}: {rest}" if rest else f"Search {scope.name}",
                           f"{count}, only what the filters keep. " + ("Every word after them must be in the item." if rest else "Type words to narrow it."), count)
        else:
            self._set_head(f"Search: {rest if scope else self.query}", f"{count}. Every word you type must be in the item. "
                           "Narrow it as File search does, with type:pdf, from:name, after:1 sep, is:pinned or tag:, or a #task first.", count)
        self.tree.set_columns(["Result", "When"], [0, 76])  # a date at the row's end, as Documents has (release 5.114, decision 430)
        grey, group = group_ground(), ""
        places = doc_places(m)

        def say(text: str) -> None:  # a line of its own above or in place of the results
            self.tree.add_row(None, None, [f'<span class="sub">{esc(text)}</span>', ""], selectable=False,
                              span=True, tip=text)  # a long one is cut at the list's edge: hovering says it all

        for hint in scope.hints if scope else ():  # a filter still being typed, or one that names nothing (decision 452)
            say(hint)
        for r in results:
            if r.group != group:
                group = r.group
                n = sum(1 for x in results if x.group == group)
                head = f"<b>{esc(GROUP_NAMES.get(group, group))}</b>" + f' <span class="faint">&nbsp;{n}</span>'
                self.tree.add_row(None, None, [head, ""], grey, selectable=False, span=True)
            line, when = self._result_line(m, r, places)
            opens = self._opens(r)
            item = self.tree.add_row(None, (r.kind, r.id), [line, f'<p align="right">{esc(when)}</p>'],
                                     tip=f"{r.title}\n{r.sub}" + (FOUND_TIPS.get(r.group, "") if opens is not None else ""))
            if opens is not None:
                item.setData(0, OPENS_ROLE, opens)
        if not results and self.query.lower().startswith("search "):  # 5.108's place words went (decision 454)
            say(search.OLD_WAY)
        elif not results and scope and scope.senders and not scope.hints:
            who = " or ".join(f"“{s}”" for s in sorted(scope.senders))
            say(f"No email from {who} holds every word." if rest else f"No email's sender has {who} in it.")
        elif not results and not (scope and scope.hints):
            empty_say(self, Empty(MATCHING, "Nothing matches what you searched for. Every word must be in the item."))

    def _opens(self, r: search.Result):
        """What a result's double-click or Enter opens when it isn't its task (release 5.228, the design workspace's
        ``docs/mods/views-standard-plan.md``, decision 1012): a Saved file's file, a Notes page's block; None for the rest,
        which open as their key says."""
        from docrepo.ui.lists.page_commands import open_notes_words, open_saved_copy

        if not r.found:
            return None
        if r.group == "Saved file":
            return lambda: open_saved_copy(self, r.found)
        if r.group == "Notes":
            return lambda: open_notes_words(self, r.id, r.found)
        return None

    def _result_line(self, m, r: search.Result, places: dict) -> tuple[Line, str]:
        """A result as a file's row is everywhere (release 5.114, decisions 427 to 430): its icon in its type's colour, its name,
        then one quiet line, where it is and the words that matched (or its description), and one short date at the end."""
        snippet = without_title(r.snippet, r.title)
        when, where, rest, title = "", "", snippet, r.title
        if r.kind == "doc" and r.id in m.documents:
            d = m.documents[r.id]
            kind = file_type(d.name, d.original)
            link = kind == "link"
            kind = link_type(d.original or "") if link else kind  # its file's type or its app's (release 5.270, decision 1322)
            icon, colour, tip = type_icon(kind), type_colour(kind), type_name(kind)
            place = places.get(d.id)
            where = place_words(m, place)
            # A link: its second line (release 5.270, decision 1322, amending 5.204's 907); its name is the result's title.
            rest = snippet or (document_lines(d)[1] if link else d.description)
            when = self._day(place.added if place else "")
        elif r.kind == "capture" and r.id in m.captures:
            c = m.captures[r.id]
            icon, colour, tip = ("type-mail", "type_mail", "Email") if c.emails or c.source == "outlook_email" else ("note", "text2", "Capture")
            where = m.task(c.task).title if c.task and c.task in m.tasks else "Unfiled"
            if c.item == "decision":  # release 5.124 (decision 478): its mark, its task and the meeting it came from
                icon, tip = "decision", "Decision"
                meeting, name, day = decisions.meeting_of(m, c)
                if name:  # a decision on the meeting itself is named once
                    said = "in " + (f"{name}, {self._day(day)}" if day else name)
                    where = said if meeting == c.task else f"{where} · {said}"
            when = self._day(c.saved)
        elif r.group == "Saved file":  # its name without the day it starts with, which is the row's date (decision 429)
            kind = file_type(r.title)
            icon, colour, tip = type_icon(kind), type_colour(kind), "Saved file"
            where = m.task(r.id).title if r.id in m.tasks else ""
            day, title = dated_name(r.title)
            when = self._day(day)
        elif r.group == "Notes":
            icon, colour, tip = "note", "text2", "Notes page"
        elif r.kind == "task" and r.id in m.tasks:  # a task's state, as everywhere else (decision L7)
            t = m.task(r.id)
            (icon, colour), tip = state_icon(t.state), t.state
            where = " › ".join(m.task(x).title for x in m.chains_of(t.id)[0][:-1])  # the tasks it's under
            rest = snippet or ("" if where else t.state)
        else:
            icon, colour, tip = {"person": "person", "label": "labels", "tagged": "tagged"}.get(r.kind, "file"), "text2", r.kind.capitalize()
            rest = snippet or re.sub(rf"^{re.escape(r.id)}( · )?", "", r.sub)  # no ID (decision L4): it's in the tooltip
        second = " · ".join(x for x in (where, rest) if x)
        if r.kind == "task" and r.group not in ("Saved file", "Notes") and r.id in m.tasks:
            # A task tile (release 5.138, the task tile plan's decision 563): its depth ticks (search is flat), flag, two-parents
            # mark and marks; no days, as the When column keeps a task's empty (decision 430).
            from docrepo.ui.lists.common import tile_cells

            line, _days = tile_cells(m, r.id, self.today(), flat=True)
            line.second = second or None
            return line, when
        return Line(title, icon=icon, icon_colour=colour, icon_tip=tip, second=second or None), when

    def _day(self, at: str | None) -> str:
        """A short date ("7 Oct"), or nothing."""
        try:
            return short(date.fromisoformat(at[:10]), self.today()) if at else ""
        except ValueError:
            return ""
