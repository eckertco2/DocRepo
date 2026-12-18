"""The meeting's bar and the Confirm window, offscreen (release 5.286, stage E of meeting processing; the design workspace's
``docs/mods/meeting-confirm-plan.md``, decisions 1262, 1263 and 1266 to 1282 and 1296): the bar on a meeting's page and
not on another task's; the window's parts, a pick by keys, a question's answer and its link, unticking, a held correction,
the degraded band's Change…, stopped items, Close keeping the picks, Confirm writing; the empty state for a refused file;
and Keep with Read it and the Summary's question. The made-up debrief only."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import datetime  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QPushButton  # noqa: E402

from docrepo import meeting_clean, meeting_pack, meeting_record, meeting_steps, tagged, transcripts, vocabulary  # noqa: E402
from docrepo.meeting_clean import Named  # noqa: E402
from docrepo.model import Model  # noqa: E402
from docrepo.ui import confirm, meeting_bar, meeting_confirm  # noqa: E402
from docrepo.ui.browse_window import BrowseWindow  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from test_meeting_steps import AT, NORMALIZE, RECORD, World, debrief, edited  # noqa: E402

NOW = datetime(2026, 12, 15, 10, 0)


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def w(qapp, sample_root, tmp_path):
    conn, root, fs = sample_root
    folder = tmp_path / "Copilot"
    folder.mkdir()
    world = World(conn, root, fs, folder)
    tagged.add_label(conn, "V-110", AT, "Isolation valve", aliases=["V110"])
    world.meeting = debrief(world)
    world.ctx = AppContext(conn, root, fs, world.settings, notify=lambda t, m: None, now=lambda: NOW)
    world.capture = CaptureWindow(world.ctx)
    world.browse = BrowseWindow(world.ctx, world.capture)
    world.browse.show_browse()
    meeting_bar._FOUND.clear()
    yield world
    win = meeting_confirm.confirm_of(world.browse)
    if win is not None:
        win.done = True
        win.close()
        win.deleteLater()
    view = getattr(world.browse, "meeting_record_view", None)
    if view is not None:
        view.close()
        view.deleteLater()
    world.browse.meetings_timer.stop()
    world.capture._draft_timer.stop()
    world.capture.hide()
    world.capture.deleteLater()
    world.browse.hide()
    world.browse.deleteLater()


def page(w, task_id: str | None = None):
    w.browse.select("task", task_id or w.meeting)
    QApplication.processEvents()
    return w.browse.task_pane.header.bar


def texts(widget) -> str:
    QApplication.processEvents()
    return " | ".join(x.text() for x in widget.findChildren(QLabel) if x.isVisibleTo(widget) and x.text())


def opened(w) -> meeting_confirm.ConfirmWindow:
    bar = page(w)
    bar.buttons["Confirm"].click()
    win = meeting_confirm.confirm_of(w.browse)
    assert win is not None and win.isVisible()
    return win


# ---- the bar ----
def test_the_bar_is_on_a_meetings_page_with_a_file_waiting_and_on_no_other(w):
    assert page(w) is None  # nothing waiting yet
    w.drop("normalize.json", NORMALIZE)
    meeting_bar._FOUND.clear()
    bar = page(w)
    assert bar is not None and bar.property("tone") == ""
    assert bar.text() == ("Speaker map ready meeting-normalize proposes 5 speakers, 3 corrections and 2 questions for "
                          "transcript.md. The check found no problems. Confirm")
    assert "Speaker map ready" in w.browse.task_pane.header.text()
    other = next(t for t in Model(w.conn).tasks.values() if t.id != w.meeting and not t.discarded)
    assert page(w, other.id) is None
    assert not w.browse.task_pane.header.bar_slot.isVisibleTo(w.browse.task_pane.header)


def test_a_refused_file_says_why_and_details_opens_the_empty_state(w, monkeypatch):
    w.drop("normalize.json", "not json at all")
    bar = page(w)
    assert bar.property("tone") == "caution" and list(bar.buttons) == ["Details"]
    assert bar.text().startswith("meeting-normalize's file can't be used It isn't a file DocRepo can read. Have "
                                 "meeting-normalize write it again") and bar.text().endswith("not-json Details")
    bar.buttons["Details"].click()
    win = meeting_confirm.confirm_of(w.browse)
    assert win.empty is not None
    shown = texts(win)
    assert "This file can't be used" in shown and "not-json" in shown and f"/meeting-normalize {w.meeting}" in shown
    win.copy_button.click()
    assert QApplication.clipboard().text() == win.pack_path() and win.pack_path().endswith(w.meeting)
    assert win.do_confirm() is None  # nothing to confirm
    QTest.keyClick(win, Qt.Key.Key_Escape)
    assert not win.isVisible()
    assert not hasattr(w.browse, "meeting_confirm_picks") or w.meeting not in w.browse.meeting_confirm_picks


# ---- the window ----
def test_the_window_starts_as_proposed_with_its_parts_and_footer(w):
    w.drop("normalize.json", NORMALIZE)
    win = opened(w)
    assert win.windowTitle() == "Confirm · 2026-12-10 Pump trip debrief · DocRepo"
    assert list(win.speaker_rows) == ["Speaker 1", "Speaker 2", "Speaker 3", "Speaker 4", "Speaker 5"]
    assert [win.speaker_rows[x].pick.text() for x in ("Speaker 1", "Speaker 2")] == ["Priya Shah", "Keep as Speaker 2"]
    assert all(t.isChecked() for t in win.ticks.values()) and len(win.spelling_ticks) == 3
    assert [b.text() for b in win.jumps.values()][:3] == ["Speakers 5", "Corrections 3", "Questions 2"]
    assert not win.jumps["Stopped"].isVisibleTo(win)
    assert win.footer.text() == ("Confirm writes the clean transcript, 2 speakers named and 3 corrections made, and adds 3 "
                                 "heard-as spellings to the vocabulary file.")
    shown = texts(win)
    assert "From T037 on, the speakers can't be told apart: the last 4 turns, all under Speaker 2" in shown
    assert "Its file of " in shown and "<b>transcript.md</b>: 40 turns. The check found no problems." in shown
    assert "“pea 204 eh” for <b>P-204A</b>" in shown
    tip = win.turn_tip("T011")
    assert "I&#x27;ll have it by Thursday." in tip or "I'll have it by Thursday." in tip
    assert "<b>T010</b>" in tip and "Tom, can you pull the work order history" in tip  # the turn before, another's
    assert "Speaker 3 (Tom Becker)" in tip  # the label as picked
    assert "<b>T011</b>" not in win.turn_tip("T012")  # the turn before is the same speaker's


def test_a_pick_by_keys_an_answer_naming_someone_and_unticking_then_confirm_writes_them(w):
    w.drop("normalize.json", NORMALIZE)
    win = opened(w)
    picker = win.open_picker("Speaker 4")
    labels = [o.label for o in picker.list.rows()]
    assert labels[0] == "✓ Keep as Speaker 4" and labels[-1] == "A name not in People…"
    priya = next(o for o in picker.list.rows() if o.label == "Priya Shah")
    assert priya.sub == "Speaker 1"  # marked with the label she's picked for
    mike = next(o for o in picker.list.rows() if o.label == "Mike Ortiz")
    assert mike.sub == "in Q1"
    QTest.keyClicks(picker.search, "tyl")
    assert [o.label for o in picker.list.rows()] == ["Tyler Nguyen", "A name not in People…"]
    QTest.keyClick(picker.search, Qt.Key.Key_Return)
    assert not picker.isVisible() and win.choices.speakers["Speaker 4"] == Named("P005", "Tyler Nguyen")
    assert win.speaker_rows["Speaker 4"].note.text() == "your pick; proposed: keep as Speaker 4"
    win.options["Q1"]["Mike Ortiz"].click()
    assert win.name_links["Q1"].isVisibleTo(win) and win.name_links["Q1"].text() == "Name Speaker 4 Mike Ortiz too"
    win.name_links["Q1"].click()
    assert win.choices.speakers["Speaker 4"] == Named("P004", "Mike Ortiz") and not win.name_links["Q1"].isVisibleTo(win)
    win.ticks[1].setChecked(False)
    assert sorted(win.spelling_ticks) == [0, 2]
    win.spelling_ticks[2].setChecked(False)
    assert win.footer.text() == ("Confirm writes the clean transcript, 3 speakers named and 2 corrections made, adds 1 "
                                 "heard-as spelling to the vocabulary file, and keeps 1 answer.")
    QTest.keyClick(win.ticks[0], Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
    assert not win.isVisible()
    kept = meeting_clean.read_confirmed(w.root, w.meeting)
    assert (kept.how, kept.answers, [c.corrected for c in kept.corrections]) == (
        "in the Confirm window", {"Q1": "Mike Ortiz"}, ["V-110", "gland packing"])
    assert kept.speakers["Speaker 4"] == Named("P004", "Mike Ortiz")
    rows = {e.term: e for e in vocabulary.read(w.root).entries}
    assert rows["V-110"].heard_as == ["vee one ten"] and "packing" not in rows
    assert w.browse.status.text().startswith("Confirmed: 3 speakers named, 2 corrections ticked, 1 spelling added to the "
                                             "vocabulary file and 1 answer kept.")
    assert w.browse.task_pane.header.bar is None  # nothing waiting now


def test_close_keeps_the_picks_while_the_file_is_the_same(w):
    w.drop("normalize.json", NORMALIZE)
    win = opened(w)
    win.set_pick("Speaker 2", Named(None, "Dana"))
    win.ticks[0].setChecked(False)
    QTest.keyClick(win.ticks[0], Qt.Key.Key_Escape)  # a key its part doesn't use reaches the window
    assert not win.isVisible() and meeting_clean.read_confirmed(w.root, w.meeting) is None  # nothing written
    win = opened(w)
    assert win.choices.speakers["Speaker 2"] == Named(None, "Dana") and not win.ticks[0].isChecked()
    assert win.speaker_rows["Speaker 2"].pick.text() == "Dana"
    win.close()
    w.drop("normalize.json", NORMALIZE.replace("Chairs the meeting", "Chairs it"))  # written again
    meeting_bar._FOUND.clear()
    win = opened(w)
    assert win.choices.speakers["Speaker 2"] is None and win.ticks[0].isChecked()


def test_a_name_not_in_people_and_the_degraded_band_changed(w, monkeypatch):
    w.drop("normalize.json", NORMALIZE)
    win = opened(w)
    answers = iter(["  Dana  ", "t038", "T999", ""])
    monkeypatch.setattr(confirm, "ask_text", lambda *a, **k: next(answers))
    win._picked("Speaker 5", meeting_confirm.OTHER + "Da")
    assert win.choices.speakers["Speaker 5"] == Named(None, "Dana")
    win.change_degraded()
    assert win.choices.degraded_from == "T038" and win.band_words.text().startswith("From T038 on")
    win.change_degraded()
    assert win.choices.degraded_from == "T038" and win.toast.isVisible()  # no such turn: kept as it was
    win.change_degraded()
    assert win.choices.degraded_from is None and win.band_words.text().startswith("The speakers can be told apart")


def test_a_held_correction_starts_unticked_with_the_rule_and_stopped_items_are_listed_last(w):
    def edit(d):
        d["corrections"].append({"turn": "T009", "original": "9 psig", "corrected": "9 barg", "basis": "notes"})
        d["corrections"][0]["turn"] = "T031"  # its words aren't in T031: stopped
    w.drop("normalize.json", edited(edit))
    win = opened(w)
    assert sorted(win.ticks) == [1, 2, 3] and not win.ticks[3].isChecked() and win.ticks[1].isChecked()
    row = win.ticks[3].parentWidget()
    assert row.property("held") is True
    shown = texts(row)
    assert "unit changes" in shown and "The unit changes, so it starts unticked: the rules say never change a number" in shown
    assert win.jumps["Stopped"].text() == "Stopped 1" and win.parts["Stopped"].isVisibleTo(win)
    stopped = texts(win.parts["Stopped"])
    assert "A correction in" in stopped and "T031" in stopped and "original-not-found" in stopped
    assert "vee one ten" not in stopped  # its own words never shown
    assert win.footer.text().endswith("What the check stopped isn't used.")


def test_confirm_reads_the_file_again_first(w):
    w.drop("normalize.json", NORMALIZE)
    win = opened(w)
    w.drop("normalize.json", NORMALIZE.replace("Chairs the meeting", "Chairs it"))
    assert win.do_confirm() is None and win.isVisible() and win.toast.isVisible()
    assert meeting_clean.read_confirmed(w.root, w.meeting) is None


# ---- Keep ----
def test_keep_reads_and_keeps_the_record_and_asks_before_replacing_a_summary(w, monkeypatch):
    w.meeting = debrief(w, summary="A pasted summary of the debrief.")
    w.drop("normalize.json", NORMALIZE)
    run = w.run()
    meeting_steps.confirm(w.conn, w.root, w.fs, w.settings, run, meeting_clean.starting(run.report), [], NOW)
    w.drop("record.md", RECORD)
    w.browse.refresh()
    bar = page(w)
    assert bar.step.kind == "keep" and list(bar.buttons) == ["Read it", "Keep"]
    bar.buttons["Read it"].click()
    view = w.browse.meeting_record_view
    assert view.isVisible() and view.words.isReadOnly() and view.words.toPlainText().startswith("---")
    asked = []
    monkeypatch.setattr(meeting_bar, "ASK", lambda *a: asked.append(a[1:]) or True)
    bar.buttons["Keep"].click()
    assert asked == [(meeting_bar.SUMMARY_TITLE, meeting_bar.SUMMARY_TEXT, "Use the abstract", "Keep the Summary")]
    assert w.browse.status.text() == ("Kept record.md on the meeting, described Meeting record (AI, unreviewed). Its "
                                      "abstract is the meeting's Summary now, in place of the one it had.")
    assert [d.name for d in meeting_record.records_of(Model(w.conn), w.meeting)] == ["record.md"]
    assert w.browse.task_pane.header.bar is None


def test_keep_left_the_summary_when_the_owner_keeps_it(w, monkeypatch):
    w.meeting = debrief(w, summary="A pasted summary of the debrief.")
    w.drop("normalize.json", NORMALIZE)
    run = w.run()
    meeting_steps.confirm(w.conn, w.root, w.fs, w.settings, run, meeting_clean.starting(run.report), [], NOW)
    w.drop("record.md", RECORD)
    monkeypatch.setattr(meeting_bar, "ASK", lambda *a: False)
    out = meeting_bar.keep(w.browse, w.meeting)
    assert out.kept.summary == "left"
    assert w.browse.status.text().endswith("The meeting's Summary is as it was.")
    assert page(w) is None


def test_a_record_that_cant_be_kept_offers_read_it_only(w):
    w.drop("record.md", RECORD.replace("tier: full", "tier: huge"))
    bar = page(w)
    assert bar.property("tone") == "caution" and list(bar.buttons) == ["Read it"]
    assert "bad-field" in bar.text()
    assert isinstance(bar.buttons["Read it"], QPushButton)


# ---- after a separate review of 5.286 ----
def test_the_bars_confirm_with_the_window_open_raises_it_as_it_is_and_reads_again_only_a_file_written_again(w):
    w.drop("normalize.json", NORMALIZE)
    win = opened(w)
    win.set_pick("Speaker 2", Named(None, "Dana"))
    win.ticks[0].setChecked(False)
    page(w).buttons["Confirm"].click()  # the owner clicks the bar's Confirm again, the window open behind the page
    assert meeting_confirm.confirm_of(w.browse) is win and win.isVisible()
    assert win.choices.speakers["Speaker 2"] == Named(None, "Dana") and not win.ticks[0].isChecked()
    w.drop("normalize.json", NORMALIZE.replace("Chairs the meeting", "Chairs it"))  # written again
    page(w).buttons["Confirm"].click()
    assert win.choices.speakers["Speaker 2"] is None and win.ticks[0].isChecked()


def test_a_pack_locked_after_confirming_says_it_was_confirmed(w, monkeypatch):
    w.drop("normalize.json", NORMALIZE)
    win = opened(w)

    def locked(*args, **kwargs):
        raise PermissionError(13, "The process cannot access the file because it is being used by another process")

    monkeypatch.setattr(meeting_pack, "build", locked)
    assert win.do_confirm() is not None and not win.isVisible()
    said = w.browse.status.text()
    assert said.startswith("Confirmed: 2 speakers named") and "Nothing was confirmed" not in said
    assert f"The clean transcript couldn't be written (the file is in use): run kb meeting {w.meeting}" in said
    assert meeting_clean.read_confirmed(w.root, w.meeting) is not None


def test_no_bar_on_a_task_that_isnt_a_meeting_whatever_is_in_copilots_folder(w):
    other = next(t for t in Model(w.conn).tasks.values() if not t.meeting and not t.discarded)
    (w.folder / f"{other.id}-record.md").write_text(RECORD.replace("T000123", other.id), encoding="utf-8")
    assert page(w, other.id) is None


def test_the_summary_question_acts_on_the_record_just_kept(w, monkeypatch):
    w.meeting = debrief(w, summary="A pasted summary of the debrief.")
    w.drop("normalize.json", NORMALIZE)
    run = w.run()
    meeting_steps.confirm(w.conn, w.root, w.fs, w.settings, run, meeting_clean.starting(run.report), [], NOW)
    w.drop("record.md", RECORD)

    def ask(*args):  # meeting-reconcile writes its record again while the question is open
        w.drop("record.md", RECORD.replace("is left as a conflict", "is settled as psig"))
        return True

    monkeypatch.setattr(meeting_bar, "ASK", ask)
    meeting_bar.keep(w.browse, w.meeting)
    assert w.browse.status.text() == ("Kept record.md on the meeting, described Meeting record (AI, unreviewed). Its "
                                      "abstract is the meeting's Summary now, in place of the one it had.")
    model = Model(w.conn)
    assert [d.name for d in meeting_record.records_of(model, w.meeting)] == ["record.md"]
    said = [s for _, s in transcripts.summaries(model, w.meeting)]
    assert any("is left as a conflict" in s for s in said) and not any("settled as psig" in s for s in said)


def test_the_bars_reading_is_kept_until_a_file_or_setting_it_reads_changes(w):
    assert page(w) is None
    w.drop("normalize.json", NORMALIZE)
    assert page(w) is not None  # a file landing is seen with what was kept left alone
    meeting_pack.build(w.conn, w.root, w.settings, w.fs, w.meeting)
    before = meeting_bar._stamp(w.browse, w.meeting)
    meeting_pack.build(w.conn, w.root, w.settings, w.fs, w.meeting, "light")  # the pack's tier, in its meeting.md
    tier = meeting_bar._stamp(w.browse, w.meeting)
    assert tier != before
    doc = transcripts.meeting_transcripts(Model(w.conn), w.meeting)[-1]
    path = transcripts.path_of(w.root, w.meeting, doc.name)
    path.write_bytes(path.read_bytes() + b"\n")  # the transcript's bytes
    said = meeting_bar._stamp(w.browse, w.meeting)
    assert said != tier
    w.settings.tagged_patterns = [{"name": "Valve", "mask": "A-000", "space": False}]  # Settings' tag patterns
    assert meeting_bar._stamp(w.browse, w.meeting) != said
