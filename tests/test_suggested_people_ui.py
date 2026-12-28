"""Suggested people… in the browse tool, and the reading at idle (release 5.320, decisions 1571 to 1580), driven offscreen over
the sample data, with made-up people and example.com addresses."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import datetime  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QAction  # noqa: E402
from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402

from docrepo import email_people as ep  # noqa: E402
from docrepo import people  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.model import Model  # noqa: E402
from docrepo.ui import suggested_people as ui  # noqa: E402
from docrepo.ui.browse_window import BrowseWindow  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from test_email_people import mail  # noqa: E402
from unfiled_emails import capture  # noqa: E402

NOW = datetime(2026, 12, 28, 9, 30)


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def ctx(qapp, sample_root):
    conn, root, fs = sample_root
    people.add_person(conn, "Petra Vogel", email="petra.vogel@example.com")
    capture(sample_root, mail(to=[("Haddad, Omar", "omar@example.com"), ("Shift Leads", "shift.leads@example.com"), ("P. Vogel", None)]))
    capture(sample_root, mail(sent=datetime(2026, 12, 22, 9, 30)))
    return AppContext(conn, root, fs, Settings(me="P001"), now=lambda: NOW, settings_changed=lambda _: None)


@pytest.fixture
def browse(ctx):
    window = CaptureWindow(ctx)
    w = BrowseWindow(ctx, window)
    w.confirm = lambda title, text: True
    w.show_browse("people")
    yield w
    w.hide()
    window.deleteLater()
    w.deleteLater()


@pytest.fixture
def dialog(ctx):
    while ep.read_some(ctx.conn, ctx.data_root):
        pass
    d = ui.SuggestedPeopleDialog(None, ctx)
    yield d
    d.deleteLater()


def names(d) -> list[str]:
    return [d.lines.topLevelItem(i).text(ui.NAME_COLUMN) for i in range(d.lines.topLevelItemCount())]


def item(d, name):
    return d.lines.topLevelItem(names(d).index(name))


def tick(d, *wanted) -> None:
    for name in wanted:
        item(d, name).setCheckState(ui.TICK, Qt.CheckState.Checked)


def on_list(ctx) -> set[str]:
    return {p.name for p in Model(ctx.conn).people.values()}


def test_the_window_lists_them_with_nothing_ticked(dialog):
    assert names(dialog) == ["Lena Fischer", "Omar Haddad", "P. Vogel", "Shift Leads"]
    first = item(dialog, "Lena Fischer")
    assert [first.text(c) for c in (ui.ADDRESS, ui.EMAILS, ui.LAST, ui.WHAT)] == ["lena.fischer@example.com", "2", "Tue 22 Dec", "New person"]
    assert not dialog.ticked and not dialog.add_button.isEnabled() and not dialog.add_button.autoDefault()
    assert item(dialog, "P. Vogel").text(ui.ADDRESS) == "–"
    assert "4 on your emails who aren’t on your list" in dialog.summary.text()


def test_add_acts_on_the_ticked_ones(dialog, ctx):
    tick(dialog, "Lena Fischer", "Omar Haddad")
    assert dialog.add_button.text() == "Add 2" and dialog.ticked_words.text() == "2 ticked"
    dialog.add_button.click()
    assert {"Lena Fischer", "Omar Haddad"} <= on_list(ctx) and "Shift Leads" not in on_list(ctx)
    assert names(dialog) == ["P. Vogel", "Shift Leads"] and dialog.said.text() == "2 people added." and dialog.changed


def test_the_selected_one_when_none_is_ticked_and_a_name_corrected_first(dialog, ctx):
    row = item(dialog, "Omar Haddad")
    dialog.lines.setCurrentItem(row)
    row.setText(ui.NAME_COLUMN, "  ")
    assert row.text(ui.NAME_COLUMN) == "Omar Haddad"  # a cleared name comes back
    row.setText(ui.NAME_COLUMN, "Omar J. Haddad")
    dialog.add_button.click()
    assert "Omar J. Haddad" in on_list(ctx) and "Omar Haddad" not in names(dialog)


def test_find_narrows_the_list_and_keeps_the_ticks(dialog, ctx):
    tick(dialog, "Omar Haddad")
    dialog.find.setText("shift")
    assert names(dialog) == ["Shift Leads"] and dialog.ticked_words.text() == "1 ticked, 1 of them not shown"
    dialog.find.setText("omar@")
    assert names(dialog) == ["Omar Haddad"] and item(dialog, "Omar Haddad").checkState(ui.TICK) == Qt.CheckState.Checked


def test_same_as_picks_someone_on_the_list(dialog, ctx):
    tick(dialog, "P. Vogel")
    seen = {}
    dialog.choose_person = lambda listed, label: seen.update(listed=listed, label=label) or "petra vogel"
    dialog.same_button.click()
    assert "Petra Vogel" in seen["listed"] and seen["label"] == "P. Vogel"
    p = next(x for x in Model(ctx.conn).people.values() if x.name == "Petra Vogel")
    assert list(p.aliases) == ["P. Vogel"] and "P. Vogel" not in names(dialog) and dialog.said.text() == "P. Vogel is Petra Vogel."
    tick(dialog, "Shift Leads")
    dialog.choose_person = lambda *a: "Nobody Here"
    dialog.same_button.click()
    assert "isn't on your people list" in dialog.error.text() and "Shift Leads" in names(dialog)


def test_not_a_person_and_put_back(dialog):
    tick(dialog, "Shift Leads")
    dialog.not_button.click()
    assert "Shift Leads" not in names(dialog) and not dialog.changed
    dialog.show_left.setChecked(True)
    assert names(dialog) == ["Shift Leads"] and dialog.add_button.isHidden() and not dialog.back_button.isHidden()
    tick(dialog, "Shift Leads")
    dialog.back_button.click()
    assert names(dialog) == [] and dialog.summary.text() == "Nobody is left out."
    dialog.show_left.setChecked(False)
    assert "Shift Leads" in names(dialog)


def test_the_people_view_counts_them_and_opens_the_window(browse, ctx, monkeypatch):
    assert ui.count(ctx) == 0  # nothing read yet
    while ep.read_some(ctx.conn, ctx.data_root):
        pass
    assert ui.count(ctx) == 4
    browse.render_list()
    labels = [w.text() for w in browse.findChildren(QPushButton)] + [a.text() for a in browse.findChildren(QAction)]
    assert "Suggested people (4)…" in labels
    shown = next(w for w in browse.findChildren(QPushButton) if w.text() == "Suggested people (4)…")
    assert shown.isVisible()  # under the heading, not folded under More
    assert ui.NAME in {c.label for c in browse.palette_commands()}

    def answer(d):
        tick(d, "Lena Fischer")
        d.add_button.click()
        return 0
    monkeypatch.setattr(browse, "run_dialog", answer)
    ui.run(browse)
    assert "Lena Fischer" in on_list(ctx) and ui.count(ctx) == 3


def test_the_reading_waits_for_idle_stops_for_the_owner_and_goes_on(browse, ctx):
    idle, later = [0.0], []
    run = ui.PeopleRun(browse, later.append, lambda: idle[0])
    assert not run.tick() and not later  # in use
    idle[0] = 60.0
    assert run.tick() and not run.tick()  # one at a time
    idle[0] = 0.0
    later.pop()()  # the owner is back before the first step
    assert not run.running and not later and ep.unread(ctx.conn) > 0
    idle[0] = 60.0
    assert run.tick()
    while later:
        later.pop()()
    assert not run.running and ep.unread(ctx.conn) == 0 and not run.tick()


def test_a_failing_read_never_leaves_it_running(browse, monkeypatch):
    later = []
    run = ui.PeopleRun(browse, later.append, lambda: 60.0)
    monkeypatch.setattr(ep, "read_some", lambda *a, **k: 1 / 0)
    assert run.tick()
    later.pop()()
    assert not run.running and not later
