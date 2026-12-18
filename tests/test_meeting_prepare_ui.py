"""Prepare for Copilot… (release 5.287, stage I of meeting processing; the design workspace's
``docs/mods/meeting-prepare-plan.md``, decisions 1258 to 1261), driven offscreen over the sample data and the made-up
debrief in ``tests/fixtures/meetings/debrief``: the link on a meeting's Summary head and in its work window, the dialog's
cases (several transcripts, one, notes only, a transcript only, neither), Prepare and its result, Copy path, and Open in VS
Code through a fake starter, so nothing is started and no window is shown."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import sqlite3  # noqa: E402
from dataclasses import replace  # noqa: E402
from datetime import datetime  # noqa: E402
from pathlib import Path  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QPoint, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog  # noqa: E402

from docrepo import agent_files, meeting_check, meeting_clean, meeting_pack, tasks, transcripts  # noqa: E402
from docrepo import db  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.detail import PageState  # noqa: E402
from docrepo.model import Model  # noqa: E402
from docrepo.save import CaptureDraft, save_capture  # noqa: E402
from docrepo.ui import meeting_prepare, work_window  # noqa: E402
from docrepo.ui.browse_window import BrowseWindow  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402

DEBRIEF = Path(__file__).resolve().parent / "fixtures" / "meetings" / "debrief"
VTT = (DEBRIEF / "transcript.vtt").read_text(encoding="utf-8")
NOTES = (DEBRIEF / "notes.md").read_text(encoding="utf-8")
NORMALIZE = (DEBRIEF / "normalize-good.json").read_text(encoding="utf-8")
NAME = "2026-12-10 Pump trip debrief"
AT = datetime(2026, 12, 10, 11, 5)
LATER = datetime(2026, 12, 10, 16, 20)
NOW = datetime(2026, 12, 18, 9, 0)
SHORT = "WEBVTT\n\n00:00:01.000 --> 00:00:03.000\nThe seal kit ships Friday.\n"
ZWSP = "​"


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def setup(qapp, sample_root, tmp_path, monkeypatch):
    conn, root, fs = sample_root
    settings = Settings(me="P001", copilot_folder=str(tmp_path / "Copilot"))
    ctx = AppContext(conn, root, fs, settings, now=lambda: NOW)
    capture = CaptureWindow(ctx)
    browse = BrowseWindow(ctx, capture)
    browse.confirm = lambda title, text: True
    said: list[tuple[str, bool]] = []
    browse.say = lambda text, error=False: said.append((text, error))
    browse.said = said
    shown: list[meeting_prepare.PrepareDialog] = []
    monkeypatch.setattr(meeting_prepare, "SHOW", shown.append)
    started: list[str] = []
    monkeypatch.setattr(meeting_prepare, "STARTER", started.append)
    browse.shown, browse.started = shown, started
    yield browse
    for win in list(browse.work_windows.values()):
        win.close()
    for d in shown:
        d.deleteLater()
    capture.deleteLater()
    browse.deleteLater()


def debrief(browse, notes: str = NOTES, transcript: str | None = VTT) -> str:
    ctx = browse.ctx
    draft = CaptureDraft(content=notes, meeting=True, meeting_name=NAME, transcript=transcript or "")
    meeting = save_capture(ctx.conn, ctx.data_root, ctx.fs, ctx.settings, draft, AT).meeting
    path = transcripts.path_of(ctx.data_root, meeting, "transcript.md")
    if path.exists():  # when it was added is its file's time
        os.utime(path, (AT.timestamp(), AT.timestamp()))
    return meeting


def add_short(browse, meeting: str) -> None:
    ctx = browse.ctx
    transcripts.add_later(ctx.conn, ctx.data_root, ctx.fs, ctx.settings, meeting, SHORT, LATER)
    os.utime(transcripts.path_of(ctx.data_root, meeting, "transcript-2.md"), (LATER.timestamp(), LATER.timestamp()))


def confirm(browse, meeting: str) -> None:
    """The good normalize file confirmed as proposed for the meeting's first transcript, kept as the command keeps it."""
    root, fs = browse.ctx.data_root, browse.ctx.fs
    conn = db.connect_read_only(root)
    conn.row_factory = sqlite3.Row
    try:
        model = Model(conn)
        said = meeting_pack.read_transcript(root, meeting, meeting_pack.choose_transcript(model, meeting, "transcript.md"))
        report = meeting_check.check_normalize(NORMALIZE.replace("T000123", meeting), meeting, said.name, said.reading,
                                               model.people)
        choices = replace(meeting_clean.as_proposed(report), answers={})
        meeting_clean.write_confirmed(fs, root, meeting_clean.confirmed(report.normalize, choices, said.fingerprint, AT))
    finally:
        conn.close()


def open_dialog(browse, meeting: str) -> meeting_prepare.PrepareDialog:
    browse.on_link(QUrl(f"prepare:{meeting}"))
    assert browse.shown, browse.said
    return browse.shown[-1]


def checked(options) -> list[str]:
    return [o.value for o in options if o.radio.isChecked()]


def settle() -> None:
    for _ in range(3):
        QApplication.processEvents()


# ---- where it is (decision 1258) ----
def test_the_summary_heads_link_opens_the_dialog_over_the_browse_window(setup):
    browse = setup
    meeting = debrief(browse)
    d = open_dialog(browse, meeting)
    assert d.parentWidget() is browse and d.windowTitle() == "Prepare for Copilot" and d.width() == meeting_prepare.WIDTH


def test_the_work_windows_meetings_page_has_it_and_opens_it_over_that_window(setup):
    browse = setup
    meeting = debrief(browse)
    win = work_window.open_work_window(browse, meeting)
    settle()
    w = win.workspace
    assert "Prepare for Copilot…" in w.meetings_page.commands.text()
    w.on_link(f"prepare:{meeting}")
    assert browse.shown and browse.shown[-1].parentWidget() is win.host.top()


def test_a_meeting_with_nothing_to_prepare_says_so_and_opens_nothing(setup):
    browse = setup
    ctx = browse.ctx
    empty = tasks.create_task(ctx.conn, ctx.settings, title="2026-12-11 Seal kit call", at=AT, created_by="test", meeting=True)
    ctx.conn.commit()
    browse.refresh()
    browse.on_link(QUrl(f"prepare:{empty}"))
    assert browse.shown == []
    assert browse.said[-1] == (f"{empty} has no notes and no transcript: there's nothing to prepare.", False)


def test_a_task_that_isnt_a_meeting_has_no_link_and_is_refused(setup):
    """Decision 1258, nowhere else: the sample's T000001 has a Summary section (its capture's summary), but isn't a meeting."""
    browse = setup
    assert not browse.model().tasks["T000001"].meeting
    browse.go_task("T000001")
    assert "prepare:" not in browse.pages().task_parts("T000001", PageState()).get("summary_summary", "")
    browse.on_link(QUrl("prepare:T000001"))
    assert browse.shown == [] and not (browse.ctx.data_root / "System" / "Agent" / "meetings" / "T000001").exists()
    assert browse.said[-1] == ("T000001 isn't a meeting: Prepare for Copilot is for a meeting's notes and transcripts.", False)


# ---- the picks (decisions 1259 and 1260) ----
def test_several_transcripts_newest_first_the_newest_picked_and_full(setup):
    browse = setup
    meeting = debrief(browse)
    add_short(browse, meeting)
    d = open_dialog(browse, meeting)
    assert [o.value for o in d.transcript_options] == ["transcript-2.md", "transcript.md"]
    assert checked(d.transcript_options) == ["transcript-2.md"] and checked(d.tier_options) == ["full"]
    newest = d.transcript_options[0]
    assert newest.marks_label.text() == "· the newest" and newest.what_label.text() == "1 turn, no speakers · added Thu 10 Dec, 16:20"
    assert d.transcript_options[1].what_label.text() == "40 turns, 5 speakers · added Thu 10 Dec, 11:05"
    assert newest.property("picked") is True and d.transcript_options[1].property("picked") is False
    assert [o.name_label.text() for o in d.tier_options] == ["Full", "Light"]
    assert d.tier_options[0].marks_label.text() == "· the default with a transcript"
    assert d.tier_options[0].what_label.text().startswith("Abstract, Background (what the meeting explained), Timeline")


def test_after_a_confirmation_the_confirmed_transcript_is_picked_and_marked(setup):
    """Decision 1259 read with 1359: transcript-2.md added after transcript.md was confirmed; the confirmed one is picked,
    as a plain kb meeting reads it, and the newest is still marked the newest."""
    browse = setup
    meeting = debrief(browse)
    confirm(browse, meeting)
    add_short(browse, meeting)
    d = open_dialog(browse, meeting)
    assert checked(d.transcript_options) == ["transcript.md"]
    assert [o.marks_label.text() for o in d.transcript_options] == ["· the newest", "· confirmed"]
    d.go.click()
    assert d.prepared.pack.transcript == "transcript.md" and d.prepared.pack.confirmed_at


def test_a_click_on_a_card_picks_it_and_prepare_writes_that(setup):
    browse = setup
    meeting = debrief(browse)
    add_short(browse, meeting)
    d = open_dialog(browse, meeting)
    QTest.mouseClick(d.transcript_options[1], Qt.MouseButton.LeftButton, pos=QPoint(200, 10))
    QTest.mouseClick(d.tier_options[1], Qt.MouseButton.LeftButton, pos=QPoint(200, 10))
    assert checked(d.transcript_options) == ["transcript.md"] and checked(d.tier_options) == ["light"]
    assert d.transcript_options[1].property("picked") is True and d.transcript_options[0].property("picked") is False
    d.go.click()
    pack = d.prepared.pack
    assert (pack.transcript, pack.tier) == ("transcript.md", "light")
    assert pack.folder == browse.ctx.data_root / "System" / "Agent" / "meetings" / meeting


def test_one_transcript_is_a_line_under_the_heading(setup):
    browse = setup
    d = open_dialog(browse, debrief(browse))
    assert d.transcript_options == [] and d.one_line.text().startswith("transcript.md · 40 turns, 5 speakers · added ")
    assert checked(d.tier_options) == ["full"] and d.picked_transcript() == "transcript.md"


def test_notes_only_picks_light_with_no_transcripts(setup):
    browse = setup
    d = open_dialog(browse, debrief(browse, transcript=None))
    assert d.transcript_options == [] and not hasattr(d, "one_line")
    assert checked(d.tier_options) == ["light"] and d.picked_transcript() is None


def test_a_transcript_only_says_theres_nothing_to_reconcile_with(setup):
    browse = setup
    d = open_dialog(browse, debrief(browse, notes=""))
    assert checked(d.tier_options) == ["full"]
    assert any(label.text() == meeting_prepare.mp.TRANSCRIPT_ONLY for label in d.findChildren(type(d.error)))


# ---- Prepare and its result (decision 1261) ----
def test_enter_prepares_and_the_result_has_the_folder_the_counts_and_the_next_step(setup):
    browse = setup
    meeting = debrief(browse)
    d = open_dialog(browse, meeting)
    d.show()
    settle()
    QTest.keyClick(d, Qt.Key.Key_Return)
    assert d.prepared is not None and d.isVisible()  # Enter prepared; the dialog shows the result
    root = browse.ctx.data_root
    folder = root / "System" / "Agent" / "meetings" / meeting
    assert d.path_label.text().replace(ZWSP, "") == str(folder)
    texts = [label.text().replace(ZWSP, "") for label in d.findChildren(type(d.path_label))]
    assert "Transcript" in texts and "transcript.md, read as vtt: 40 turns, 5 speakers" in texts
    assert "Record" in texts and "Full, from notes and transcript" in texts
    words = d.next_label.text().replace(ZWSP, "")
    assert words.startswith("<b>Next:</b> in VS Code, open DocRepo.code-workspace, and in a new chat, /meeting-normalize ")
    assert str(root) not in words  # the workspace by its name, as board 2 says it
    assert d.done_button.isDefault()
    d.copy_button.click()
    assert QGuiApplication.clipboard().text() == str(folder)
    d.hide()


def test_with_no_copilots_folder_the_pack_is_written_and_next_says_to_set_it(setup):
    browse = setup
    browse.ctx.settings = Settings(me="P001")
    d = open_dialog(browse, debrief(browse))
    d.run()
    assert d.prepared.pack.folder.is_dir()
    assert d.next_label.text().startswith("Copilot&#x27;s folder isn&#x27;t set in Settings")


def test_a_refusal_is_said_in_the_dialog_and_the_picks_stay(setup):
    browse = setup
    meeting = debrief(browse)
    add_short(browse, meeting)
    d = open_dialog(browse, meeting)
    (browse.ctx.data_root / "Tasks" / meeting / "Files" / "transcript-2.md").unlink()
    d.run()
    assert d.prepared is None and not d.error.isHidden()
    assert d.error.text() == f"transcript-2.md can't be read from {meeting}'s Files folder (No such file or directory)."
    assert d.go.isVisibleTo(d)


def test_esc_cancels_and_writes_nothing(setup):
    browse = setup
    meeting = debrief(browse)
    d = open_dialog(browse, meeting)
    d.show()
    settle()
    QTest.keyClick(d, Qt.Key.Key_Escape)
    assert d.result() == QDialog.DialogCode.Rejected and d.prepared is None
    assert not (browse.ctx.data_root / "System" / "Agent" / "meetings" / meeting).exists()


def test_open_in_vs_code_hands_the_workspace_to_windows_on_the_click(setup, monkeypatch):
    browse = setup
    d = open_dialog(browse, debrief(browse))
    d.run()
    assert browse.started == []  # nothing started before the click
    d.code_button.click()
    assert browse.started == [str(agent_files.workspace_file(browse.ctx.data_root))]
    assert d.problem.isHidden() and d.said.text() == "Opening DocRepo.code-workspace."

    def refuse(path: str) -> None:
        raise OSError("no program")

    monkeypatch.setattr(meeting_prepare, "STARTER", refuse)
    d.code_button.click()
    assert not d.problem.isHidden() and d.problem.text().startswith("Windows has no program for DocRepo.code-workspace (OSError).")


def test_the_meeting_is_unchanged_by_preparing(setup):
    browse = setup
    meeting = debrief(browse)
    before = Model(browse.ctx.conn)
    d = open_dialog(browse, meeting)
    d.run()
    after = Model(browse.ctx.conn)
    assert after.pages[meeting] == before.pages[meeting] and after.tasks[meeting] == before.tasks[meeting]


def test_the_arrow_keys_move_the_pick_within_a_group_and_show_the_cards_ring(setup):
    browse = setup
    meeting = debrief(browse)
    add_short(browse, meeting)
    d = open_dialog(browse, meeting)
    d.show()
    settle()
    first, second = d.transcript_options
    assert first.radio.hasFocus() and first.property("focused") is False  # the dialog opening draws no ring
    QTest.keyClick(first.radio, Qt.Key.Key_Down)
    settle()
    assert checked(d.transcript_options) == ["transcript.md"] and second.radio.hasFocus()
    assert second.property("focused") is True
    assert checked(d.tier_options) == ["full"]  # the other group's pick stays
    d.hide()
