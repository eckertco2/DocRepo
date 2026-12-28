"""Process with Copilot, the meeting's guided window, offscreen (release 5.297; the design workspace's
``docs/mods/meeting-guide-plan.md``, MG1, MG8 to MG12, MG18 to MG20 and section 4a): opened from the Today side panel's
detail and on another meeting; Copy and Copied, Enter copying, Copy T000123; the check (two ticks alike before moving on, a
file still growing not read, coming back checking at once, F5, the timer stopped on close); Confirm… and the guide moving
on when the Confirm window confirms; Keep and settle… with Keep's Summary question; Read the record saying in the guide
what went wrong; a run that can't be read, and the next check trying again; Copilot's folder unset; and no meeting's bar
on any page. Since release 5.298 fewer stops (MG2, MG3, MG17): a file in which nothing needs the owner confirmed by DocRepo
on the guide's read, with Review…; what needs the owner said before Confirm…; and a transcript with no speaker labels used
as written, Use it as written first for a summary. The made-up debrief and a made-up summary only."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from dataclasses import replace  # noqa: E402
from datetime import datetime, timedelta  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QEvent, QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QSystemTrayIcon, QWidget  # noqa: E402

from docrepo import capacity, edits, hotkey, meeting_clean, meeting_file, meeting_record, meeting_steps, prompts, tagged  # noqa: E402
from docrepo import tasks, transcripts  # noqa: E402
from docrepo import meeting_guide as mg  # noqa: E402
from docrepo import meeting_prepare as mp  # noqa: E402
from docrepo.app import CaptureApp  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.model import Model  # noqa: E402
from docrepo.save import CaptureDraft, save_capture  # noqa: E402
from docrepo.ui import confirm, meeting_confirm, meeting_guide, meeting_workspace, task_open, today_panel, work_window  # noqa: E402
from docrepo.ui.browse_window import BrowseWindow  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from test_meeting_steps import AT, NORMALIZE, NOTES, PROPOSALS, RECORD, ZOOM_SUMMARY, World, clear, debrief  # noqa: E402

NOW = datetime(2026, 12, 15, 10, 0)


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def world(sample_root, tmp_path) -> World:
    conn, root, fs = sample_root
    folder = tmp_path / "Copilot"
    folder.mkdir()
    w = World(conn, root, fs, folder)
    tagged.add_label(conn, "V-110", AT, "Isolation valve", aliases=["V110"])
    w.meeting = debrief(w)
    return w


def close_windows(browse) -> None:
    for win in (meeting_confirm.confirm_of(browse), meeting_workspace.workspace_of(browse), meeting_guide.guide_of(browse),
                getattr(browse, "meeting_record_view", None)):
        if win is not None:
            if hasattr(win, "done"):
                win.done = True
            win.close()
            win.deleteLater()
    for each in list(browse.work_windows.values()):
        each.close()


@pytest.fixture
def w(qapp, sample_root, tmp_path, monkeypatch):
    w = world(sample_root, tmp_path)
    w.ctx = AppContext(w.conn, w.root, w.fs, w.settings, notify=lambda t, m: None, now=lambda: NOW)
    w.capture = CaptureWindow(w.ctx)
    w.browse = BrowseWindow(w.ctx, w.capture)
    w.browse.confirm = lambda title, text: True
    w.browse.show_browse()
    started: list[str] = []
    monkeypatch.setattr(meeting_guide, "STARTER", started.append)
    w.started = started
    yield w
    close_windows(w.browse)
    w.browse.meetings_timer.stop()
    w.capture._draft_timer.stop()
    w.capture.hide()
    w.capture.deleteLater()
    w.browse.hide()
    w.browse.deleteLater()


def settle() -> None:
    for _ in range(5):
        QApplication.processEvents()


def prepared(w, meeting: str | None = None) -> None:
    """The meeting's pack written, as Prepare writes it."""
    mp.prepare(w.root, w.settings, w.fs, meeting or w.meeting, None, None, NOW)


def opened(w, meeting: str | None = None) -> meeting_guide.GuideWindow:
    guide = meeting_guide.open_guide(w.browse, meeting or w.meeting)
    settle()
    return guide


def texts(widget) -> list[str]:
    QApplication.processEvents()
    return [x.text() for x in widget.findChildren(QLabel) if x.isVisibleTo(widget) and x.text()]


def button(guide, words: str) -> QPushButton:
    return next(b for b in guide.findChildren(QPushButton) if b.text() == words and b.isVisibleTo(guide))


def rows(guide) -> dict[str, QWidget]:
    """The guide's step rows, by kind."""
    return {r.property("kind"): r for r in guide.findChildren(QWidget) if r.objectName() == "mgStep" and r.isVisibleTo(guide)}


def again(guide, step_kind: str) -> QPushButton:
    """A done step's Do again…: every one has the same words (release 5.313)."""
    return button(rows(guide)[step_kind], mg.DO_AGAIN)


def come_back(window: QWidget) -> None:
    """The window becoming the active one, as Windows tells Qt (offscreen Qt has no active window of its own)."""
    window.isActiveWindow = lambda: True
    QApplication.sendEvent(window, QEvent(QEvent.Type.ActivationChange))
    settle()


def kind(guide) -> str | None:
    return guide.progress.current.kind if guide.progress is not None and guide.progress.current is not None else None


# ---- Copy (MG11) ----
def test_copy_puts_exactly_the_command_on_the_clipboard_and_says_copied_for_a_while(w):
    prepared(w)
    guide = opened(w)
    assert kind(guide) == mg.NORMALIZE and guide.default_button is guide.copy_button
    # Since release 5.319 (decision 1567) the first agent step's box holds the one-run's command, the step's own under it.
    assert guide.copy_button.text() == "Copy" and guide.command_label.text() == f"/meeting-process {w.meeting}"
    assert guide.step_command_label.text() == f"/meeting-normalize {w.meeting}"
    assert mg.fallback_words("meeting-process", w.meeting) in texts(guide) and "Waiting for its file in Copilot's folder…" in texts(guide)
    QTest.keyClick(guide, Qt.Key.Key_Return)  # Enter: the current step's first button, Copy
    assert QApplication.clipboard().text() == f"/meeting-process {w.meeting}"  # exactly that: nothing after the ID
    assert guide.copy_button.text() == "Copied" and guide.copied_timer.isActive() and mg.COPIED in texts(guide)
    guide.copied_timer.stop()
    guide.copied_timer.timeout.emit()  # its 2 s up
    assert guide.copy_button.text() == "Copy" and mg.COPIED in texts(guide)  # the line stays until the step changes
    guide.copy_button.click()
    assert guide.copy_button.text() == "Copied"
    button(guide, f"Copy {w.meeting}").click()
    assert QApplication.clipboard().text() == w.meeting
    assert guide.said.text() == f"Copied {w.meeting}. Pick the agent in VS Code's chat, then paste it and Enter."


def test_open_in_vs_code_starts_the_workspace_only_on_the_click(w):
    prepared(w)
    guide = opened(w)
    assert w.started == []
    button(guide, "Open in VS Code").click()
    assert len(w.started) == 1 and w.started[0].endswith("DocRepo.code-workspace")
    assert guide.said.text() == "Opening DocRepo.code-workspace."


# ---- the check (MG10) ----
def test_a_file_landing_is_read_after_two_ticks_alike(w):
    prepared(w)
    guide = opened(w)
    assert guide.timer.isActive() and guide.timer.interval() == meeting_guide.TICK_MS
    w.drop("normalize.json", NORMALIZE)
    guide.tick()
    assert kind(guide) == mg.NORMALIZE  # a change waits a tick
    guide.tick()
    assert kind(guide) == mg.SPEAKERS and guide.default_button.text() == "Confirm…"
    assert mg.COPIED not in texts(guide)


def test_a_file_still_growing_isnt_read_until_it_stops(w):
    prepared(w)
    w.drop("normalize.json", NORMALIZE)
    w.confirm()
    guide = opened(w)
    assert kind(guide) == mg.EXTRACT
    w.drop("extract.md", "# Extraction\n")
    guide.tick()
    w.drop("extract.md", "# Extraction\n\nMore of it.\n")  # its size changed between the ticks
    guide.tick()
    assert kind(guide) == mg.EXTRACT
    guide.tick()
    assert kind(guide) == mg.RECONCILE


def test_coming_back_checks_at_once_and_f5_reads_again(w, monkeypatch):
    prepared(w)
    guide = opened(w)
    w.drop("normalize.json", NORMALIZE)
    come_back(guide)
    assert kind(guide) == mg.SPEAKERS  # no tick needed
    read: list[str] = []
    real = mg.progress
    monkeypatch.setattr(mg, "progress", lambda *a, **k: read.append("read") or real(*a, **k))
    come_back(guide)
    assert read == []  # nothing changed since it was drawn: nothing read
    QTest.keyClick(guide, Qt.Key.Key_F5)
    assert read == ["read"] and kind(guide) == mg.SPEAKERS


def test_the_check_stops_on_close_and_reopening_finds_the_same_step(w):
    prepared(w)
    w.drop("normalize.json", NORMALIZE)
    guide = opened(w)
    assert kind(guide) == mg.SPEAKERS and guide.timer.isActive()
    QTest.keyClick(guide, Qt.Key.Key_Escape)
    assert not guide.isVisible() and not guide.timer.isActive()
    again = opened(w)
    assert again is guide and kind(again) == mg.SPEAKERS and again.timer.isActive()


def test_one_guide_moving_to_another_meeting(w):
    prepared(w)
    first = opened(w)
    other = debrief(w)
    w.browse.refresh()
    second = opened(w, other)
    assert second is first and second.meeting == other and kind(second) == mg.PREPARE  # other has no pack yet
    assert meeting_guide.guide_of(w.browse) is second and second.picks is not None


def test_a_meetings_picks_arent_carried_to_the_next_meeting(w):
    """Light picked on one meeting's Prepare, then the guide moved to another: its own default, Full (after a separate
    review of 5.297)."""
    guide = opened(w)
    guide.picks.pick(None, "light")
    assert guide.picks.picked_tier() == "light"
    other = debrief(w)
    w.browse.refresh()
    opened(w, other)
    assert guide.meeting == other and guide.picks.picked_tier() == "full"


def test_with_prepare_again_open_enter_prepares_never_keeps(w, monkeypatch):
    """Prepare's Do again… opened above the review: Enter is Prepare's, not Keep and settle… (after a separate review)."""
    prepared(w)
    w.drop("normalize.json", NORMALIZE)
    w.confirm()
    w.drop("record.md", RECORD)
    w.drop("proposals.json", PROPOSALS)
    guide = opened(w)
    assert kind(guide) == mg.REVIEW and guide.default_button.text() == "Keep and settle…"
    again(guide, mg.PREPARE).click()
    settle()
    assert guide.picks is not None and guide.default_button is guide.picks.go
    kept: list[str] = []
    monkeypatch.setattr(meeting_guide, "keep", lambda *a, **k: kept.append(a[1]))
    monkeypatch.setattr(guide.picks, "run", lambda: None)  # Prepare refused: nothing written, nothing kept
    QTest.keyClick(guide, Qt.Key.Key_Return)
    assert kept == [] and meeting_record.records_of(Model(w.conn), w.meeting) == []


# ---- Confirm… and Keep and settle… (MG1, MG12) ----
def test_confirm_opens_the_confirm_window_and_confirming_moves_the_guide_on(w):
    prepared(w)
    w.drop("normalize.json", NORMALIZE)
    guide = opened(w)
    QTest.keyClick(guide, Qt.Key.Key_Return)  # Enter: Confirm…
    win = meeting_confirm.confirm_of(w.browse)
    assert win is not None and win.isVisible()
    assert win.do_confirm() is not None
    assert kind(guide) == mg.EXTRACT  # the window's write read again in the guide, no tick needed
    assert guide.progress.step(mg.SPEAKERS).done.startswith("Confirmed in the Confirm window, ")


def test_details_on_a_file_that_cant_be_used_opens_the_confirm_windows_empty_state(w):
    prepared(w)
    w.drop("normalize.json", "not json at all")
    guide = opened(w)
    assert kind(guide) == mg.SPEAKERS and "not-json" in texts(guide)
    assert guide.default_button is guide.copy_button and guide.command_label.text() == f"/meeting-normalize {w.meeting}"
    button(guide, "Details…").click()
    win = meeting_confirm.confirm_of(w.browse)
    assert win is not None and win.empty is not None


def test_keep_and_settle_asks_about_the_summary_keeps_the_record_and_opens_settle(w, monkeypatch):
    w.meeting = debrief(w, summary="A pasted summary of the debrief.")
    w.browse.refresh()
    prepared(w)
    w.drop("normalize.json", NORMALIZE)
    w.confirm()
    w.drop("record.md", RECORD)
    w.drop("proposals.json", PROPOSALS)
    guide = opened(w)
    assert kind(guide) == mg.REVIEW and guide.default_button.text() == "Keep and settle…"
    assert mg.KEEP_NOTE in texts(guide)
    asked: list[tuple] = []
    monkeypatch.setattr(meeting_guide, "ASK", lambda *a: asked.append(a[1:]) or True)
    QTest.keyClick(guide, Qt.Key.Key_Return)
    assert asked == [(meeting_guide.SUMMARY_TITLE, meeting_guide.SUMMARY_TEXT, "Use the abstract", "Keep the Summary")]
    assert [d.name for d in meeting_record.records_of(Model(w.conn), w.meeting)] == ["record.md"]
    assert guide.said.text().startswith("Kept record.md on the meeting, described Meeting record (AI, unreviewed).")
    assert guide.progress.review.kept and guide.default_button.text() == "Settle…"
    win = meeting_workspace.workspace_of(w.browse)
    assert win is not None and win.isVisible()


def test_read_the_record_says_in_the_guide_what_went_wrong_never_on_the_browse_window(w, monkeypatch):
    """Release 5.292's rule, kept from the bar: what a button did is said in the window it was pressed in."""
    prepared(w)
    w.drop("normalize.json", NORMALIZE)
    w.confirm()
    w.drop("record.md", RECORD)
    guide = opened(w)
    assert kind(guide) == mg.REVIEW and guide.default_button.text() == "Keep"
    browse_said: list[str] = []
    monkeypatch.setattr(w.browse, "say", lambda text, error=False: browse_said.append(text))
    (w.folder / f"{w.meeting}-record.md").unlink()
    button(guide, "Read the record").click()
    settle()
    assert guide.said.text() == "meeting-reconcile's record isn't in Copilot's folder any more."
    assert guide.said.property("error") is True and browse_said == []


# ---- what can go wrong (4a, MG19) ----
def test_a_run_that_cant_be_read_is_a_caution_and_the_next_check_tries_again(w, monkeypatch):
    prepared(w)
    guide = opened(w)

    def broken(*_a, **_k):
        raise RuntimeError("made up")

    real = mg.progress
    monkeypatch.setattr(mg, "progress", broken)
    guide.reread()
    shown = texts(guide)
    assert guide.progress is None and meeting_steps.ERROR_TITLE in shown and "RuntimeError" in shown
    assert mg.ERROR_LINE in shown and mg.WATCH in shown and "made up" not in " ".join(shown)
    assert guide.default_button is guide.close_button
    monkeypatch.setattr(mg, "progress", real)
    guide.tick()  # the files unchanged: tried again all the same
    assert kind(guide) == mg.NORMALIZE and meeting_steps.ERROR_TITLE not in texts(guide)


def test_copilots_folder_unset_is_a_caution_with_settings(w):
    w.ctx.settings = Settings(me="P001")
    prepared(w)
    guide = opened(w)
    assert guide.caution_line.text() == mg.FOLDER_UNSET and guide.progress.current is None
    assert mg.WATCH not in texts(guide)
    button(guide, "Settings…").click()
    settle()
    assert w.browse.middle.currentWidget() is w.browse.settings_view


def test_notes_only_draws_four_steps(w):
    w.meeting = debrief_notes_only(w)
    w.browse.refresh()
    prepared(w)
    guide = opened(w)
    steps = [x for x in guide.findChildren(QWidget) if x.objectName() == "mgStep"]
    assert [x.property("kind") for x in steps] == [mg.PREPARE, mg.RECONCILE, mg.REVIEW, mg.PACK_OUT]  # 5.299's step 7
    assert mg.NOTES_ONLY_LINE in texts(guide) and kind(guide) == mg.RECONCILE


def debrief_notes_only(w) -> str:
    draft = CaptureDraft(content=NOTES, meeting=True, meeting_name="2026-12-11 Seal kit call")
    return save_capture(w.conn, w.root, w.fs, w.settings, draft, AT).meeting


# ---- no bar anywhere (4a) ----
def test_no_bar_in_the_work_window(w):
    prepared(w)
    w.drop("normalize.json", NORMALIZE)
    win = work_window.open_work_window(w.browse, w.meeting)
    settle()
    ws = win.workspace
    assert not hasattr(ws, "bar_slot") and not hasattr(ws, "_draw_meeting_bar")
    assert not [f for f in win.findChildren(QWidget) if f.objectName() == "meetingBar"]
    assert "Process with Copilot…" in ws.meetings_page.commands.text()


@pytest.fixture
def app(qapp, sample_root, tmp_path, monkeypatch):
    w = world(sample_root, tmp_path)
    capacity.rebuild_all(w.conn, NOW.date(), w.settings)
    prompts.write_defaults(w.fs, w.root)
    edits.add_to_today(w.conn, w.root, w.fs, w.meeting, "", NOW)
    ctx = AppContext(w.conn, w.root, w.fs, w.settings, now=lambda: NOW)
    monkeypatch.setattr(hotkey, "register", lambda *a: True)
    monkeypatch.setattr(hotkey, "unregister", lambda *a: None)
    monkeypatch.setattr(QSystemTrayIcon, "showMessage", lambda *a, **k: None)
    monkeypatch.setattr(today_panel, "_full_screen_candidates", lambda own: [])
    monkeypatch.setattr(task_open, "shift_held", lambda: False)
    a = CaptureApp(qapp, ctx)
    a.world = w
    yield a
    close_windows(a.browse)
    if a.panel is not None:
        a.panel.close_panel()
        a.panel.preview.hide()
        a.panel.deleteLater()
    for each in (a.wheels.window, a.window, a.browse):
        each.hide()
    a.tray.hide()
    qapp.removeNativeEventFilter(a.filter)


def test_the_side_panels_detail_opens_the_guide_and_draws_no_bar(app):
    w = app.world
    prepared(w)
    w.drop("normalize.json", NORMALIZE)
    app.today_panel_action("open")
    panel = app.panel
    panel._check_full_screen()
    panel.refresh()
    panel.open_detail(next(r for r in panel.rows if r.task_id == w.meeting).item_id)
    panel.place_window(animate=False)
    settle()
    pane = panel.side.pane
    assert pane.task_id == w.meeting and not hasattr(pane.header, "bar_slot")
    assert not [f for f in panel.findChildren(QWidget) if f.objectName() == "meetingBar"]
    panel.side.on_link(f"prepare:{w.meeting}")
    guide = meeting_guide.guide_of(app.browse)
    assert guide is not None and guide.isVisible() and kind(guide) == mg.SPEAKERS


# ---- fewer stops (release 5.298; MG2, MG3 and MG17) ----
def test_nothing_needing_you_is_confirmed_by_docrepo_on_the_guides_read_and_review_opens_confirm(w):
    prepared(w)
    guide = opened(w)
    assert kind(guide) == mg.NORMALIZE
    w.drop("normalize.json", clear())
    guide.tick()
    guide.tick()  # two ticks alike: read, the gate clears, DocRepo confirms, read again
    assert kind(guide) == mg.EXTRACT
    assert meeting_clean.read_confirmed(w.root, w.meeting).how == meeting_clean.BY_DOCREPO
    done = guide.progress.step(mg.SPEAKERS).done
    assert done.startswith("Confirmed by DocRepo as proposed: 5 speakers named, 2 corrections. Nothing needed you.")
    assert done in texts(guide) and guide.default_button is guide.copy_button  # extract's Copy
    again(guide, mg.SPEAKERS).click()
    win = meeting_confirm.confirm_of(w.browse)
    assert win is not None and win.isVisible() and win.started == "It starts on what was confirmed by DocRepo last."
    assert win.do_confirm() is not None  # confirming again in the window: the owner's
    assert guide.progress.step(mg.SPEAKERS).done.startswith("Confirmed in the Confirm window, ")


def test_a_file_that_needs_you_says_what_before_confirm_and_isnt_confirmed(w):
    prepared(w)
    w.drop("normalize.json", NORMALIZE)
    guide = opened(w)
    assert kind(guide) == mg.SPEAKERS and guide.default_button.text() == "Confirm…"
    assert ("What needs you: 2 questions, a correction by inference, Speaker 2, Speaker 4 and Speaker 5 unknown, the "
            "speakers can't be told apart from T037.") in texts(guide)
    assert meeting_clean.read_confirmed(w.root, w.meeting) is None


def test_a_confirmation_docrepo_cant_write_is_said_and_not_tried_at_every_check(w, monkeypatch):
    prepared(w)
    w.drop("normalize.json", clear())
    tried: list[str] = []

    def refused(*_a, **_k):
        tried.append("confirm")
        raise PermissionError("made up")

    monkeypatch.setattr(meeting_steps, "confirm_by_docrepo", refused)
    guide = opened(w)
    assert kind(guide) == mg.SPEAKERS and tried == ["confirm"]
    assert guide.said.text() == ("DocRepo couldn't confirm the speaker map: the confirmation couldn't be written "
                                 "(PermissionError). Confirm… opens it.")
    assert guide.said.property("error") is True and guide.default_button.text() == "Confirm…"
    QTest.keyClick(guide, Qt.Key.Key_F5)
    assert tried == ["confirm"] and kind(guide) == mg.SPEAKERS


def test_failed_tries_are_forgotten_when_the_guide_closes_or_moves_to_another_meeting(w, monkeypatch):
    """After a separate review of 5.298: a file DocRepo couldn't confirm is tried again once the guide's opened again."""
    prepared(w)
    w.drop("normalize.json", clear())
    tried: list[str] = []

    def refused(*_a, **_k):
        tried.append("confirm")
        raise PermissionError("made up")

    monkeypatch.setattr(meeting_steps, "confirm_by_docrepo", refused)
    guide = opened(w)
    assert tried == ["confirm"] and guide.not_confirmed
    guide.close()
    assert not guide.not_confirmed
    assert opened(w) is guide and tried == ["confirm", "confirm"] and guide.not_confirmed
    other = debrief(w)
    w.browse.refresh()
    opened(w, other)
    assert guide.meeting == other and not guide.not_confirmed


def test_docrepo_confirms_nothing_after_one_tick_nor_while_the_guide_is_hidden(w):
    """After a separate review of 5.298: a stamp read once waits a tick, and a hidden guide reads nothing; read while hidden
    (as it's opened), it confirms only once it's on the screen."""
    prepared(w)
    guide = opened(w)
    w.drop("normalize.json", clear())
    guide.tick()  # one tick: the file seen, not read
    assert kind(guide) == mg.NORMALIZE and meeting_clean.read_confirmed(w.root, w.meeting) is None
    guide.hide()
    guide.tick()
    guide.tick()
    meeting_guide.changed(w.browse)
    assert kind(guide) == mg.NORMALIZE and meeting_clean.read_confirmed(w.root, w.meeting) is None
    guide.load(w.meeting)  # as open_guide reads before showing it
    assert kind(guide) == mg.SPEAKERS and guide.progress.clears
    assert meeting_clean.read_confirmed(w.root, w.meeting) is None
    opened(w)  # on the screen: DocRepo confirms
    assert kind(guide) == mg.EXTRACT
    assert meeting_clean.read_confirmed(w.root, w.meeting).how == meeting_clean.BY_DOCREPO


def test_the_owners_tier_pick_is_kept_when_the_guide_is_drawn_again(w):
    """After a separate review of 5.298: whether the owner picked the tier is kept with the picks, not guessed from the
    default; "picked: a summary" only while Light is the summary's own pick."""
    transcripts.add_later(w.conn, w.root, w.fs, w.settings, w.meeting, ZOOM_SUMMARY, AT + timedelta(hours=1))
    w.browse.refresh()
    guide = opened(w)
    assert kind(guide) == mg.PREPARE

    def tiers() -> list[str]:
        return [o.value for o in guide.picks.tier_options if o.radio.isChecked()]

    def marks() -> list[str]:
        return [o.marks_label.text() for o in guide.picks.tier_options]

    def click(option) -> None:
        QTest.mouseClick(option, Qt.MouseButton.LeftButton, pos=QPoint(200, 10))

    summary, voiced = guide.picks.transcript_options
    assert (summary.value, voiced.value) == ("transcript-2.md", "transcript.md")
    assert tiers() == ["light"] and marks() == ["", "· picked: a summary"]
    guide.reread()  # untouched, drawn again: the tier still follows the transcript
    click(guide.picks.transcript_options[1])
    assert tiers() == ["full"] and not guide.picks.tier_touched
    click(guide.picks.tier_options[1])  # the owner picks Light, then Full: Full is theirs, though it's the default
    click(guide.picks.tier_options[0])
    assert tiers() == ["full"] and guide.picks.tier_touched
    guide.reread()
    assert guide.picks.tier_touched and guide.picks.picked_transcript() == "transcript.md"
    click(guide.picks.transcript_options[0])  # the summary: Full stays, the owner's
    assert tiers() == ["full"] and marks() == ["", ""]
    assert mp.SUMMARY_LINE in texts(guide)
    guide.reread()
    assert tiers() == ["full"] and marks() == ["", ""] and guide.picks.picked_transcript() == "transcript-2.md"


def summary_meeting(w) -> str:
    draft = CaptureDraft(content=NOTES, meeting=True, meeting_name="2026-12-11 Seal kit call", transcript=ZOOM_SUMMARY)
    meeting = save_capture(w.conn, w.root, w.fs, w.settings, draft, AT).meeting
    w.browse.refresh()
    return meeting


def marker(guide, step_kind: str) -> QLabel:
    row = next(x for x in guide.findChildren(QWidget) if x.objectName() == "mgStep" and x.property("kind") == step_kind)
    return next(x for x in row.findChildren(QLabel) if x.objectName() == "mgMarker")


def test_a_summary_offers_use_it_as_written_first_and_enter_uses_it(w):
    w.meeting = summary_meeting(w)
    prepared(w)
    guide = opened(w)
    assert kind(guide) == mg.NORMALIZE and guide.default_button.text() == mg.USE_AS_WRITTEN
    shown = texts(guide)
    assert mg.NO_SPEAKERS in shown and mg.SUMMARY_SAID in shown and mg.NORMALIZE_INSTEAD in shown
    assert "transcript.md has no speaker labels, so there's no one to map." in shown
    assert guide.command_label.text() == f"/meeting-normalize {w.meeting}" and guide.copy_button.objectName() == ""
    assert not [b for b in guide.findChildren(QPushButton) if b.text() == "Open in VS Code" and b.isVisibleTo(guide)]
    assert mg.NOT_NEEDED_TITLE in shown
    dash = marker(guide, mg.SPEAKERS)
    assert dash.text() == "\u2013" and dash.property("state") == mg.NOT_NEEDED
    assert marker(guide, mg.EXTRACT).text() == "4"
    QTest.keyClick(guide, Qt.Key.Key_Return)  # Enter: Use it as written
    assert kind(guide) == mg.EXTRACT
    assert meeting_clean.read_confirmed(w.root, w.meeting).how == meeting_clean.NO_SPEAKER_MAP
    assert guide.said.text() == "Used transcript.md as written: meeting-extract is next."
    assert guide.progress.step(mg.NORMALIZE).done.startswith("transcript.md used as written, ")
    assert marker(guide, mg.SPEAKERS).property("state") == mg.NOT_NEEDED


def test_a_recording_with_no_labels_offers_normalize_first_and_use_it_as_written_under_it(w):
    short = "WEBVTT\n\n00:00:01.000 --> 00:00:03.000\nThe seal kit ships Friday.\n"
    transcripts.add_later(w.conn, w.root, w.fs, w.settings, w.meeting, short, AT)
    w.browse.refresh()
    mp.prepare(w.root, w.settings, w.fs, w.meeting, None, "transcript-2.md", NOW)
    guide = opened(w)
    assert kind(guide) == mg.NORMALIZE and guide.default_button is guide.copy_button
    assert guide.copy_button.objectName() == "primary"
    shown = texts(guide)
    # Since release 5.319 the one-run's command is first, and meeting-normalize's under it, said as the other way.
    assert guide.command_label.text() == f"/meeting-process {w.meeting}" and mg.ONE_RUN_LEAD in shown
    assert guide.step_command_label.text() == f"/meeting-normalize {w.meeting}" and mg.NORMALIZE_INSTEAD in shown
    assert mg.NORMALIZE_FIRST not in shown and mg.SUMMARY_SAID not in shown and mg.AS_WRITTEN_NOTE in shown
    use = button(guide, mg.USE_AS_WRITTEN)
    assert use.objectName() == ""
    use.click()
    settle()
    assert kind(guide) == mg.EXTRACT


# ---- going back a step (release 5.313, decisions 1505 to 1508) ----
def run_to_review(w) -> None:
    prepared(w)
    w.drop("normalize.json", NORMALIZE)
    w.confirm()
    w.drop("extract.md", "# Extraction\n")
    w.drop("record.md", RECORD)
    w.drop("proposals.json", PROPOSALS)


def run_to_settled(w) -> None:
    run_to_review(w)
    assert not meeting_steps.keep_record(w.conn, w.root, w.fs, w.settings, w.meeting, NOW).error
    run = meeting_steps.read_proposals(w.conn, w.root, w.settings, w.model(), w.meeting)
    choices = {k: replace(c, accepted=True)
               for k, c in meeting_file.starting(run.report, run.mode).items()}
    meeting_file.settle(w.conn, w.root, w.fs, w.settings, w.meeting, run.report, run.text, choices, NOW, [], run.known_turns())


def answer(monkeypatch, which: str) -> list[confirm.Confirm]:
    """Every question answered so, and those asked."""
    asked: list[confirm.Confirm] = []

    def run(d):
        asked.append(d)
        d._answer(which)
        return d.result()
    monkeypatch.setattr(confirm, "run", run)
    return asked


def later(path, minutes: int = 5) -> None:
    """A file written later than it was, as an agent writing it again leaves it."""
    ns = path.stat().st_mtime_ns + minutes * 60 * 10**9
    os.utime(path, ns=(ns, ns))


def test_every_done_step_has_do_again_and_an_agents_puts_its_command_back_with_cancel(w, monkeypatch):
    run_to_review(w)
    guide = opened(w)
    assert kind(guide) == mg.REVIEW
    monkeypatch.setattr(confirm, "run", lambda d: pytest.fail("Asked before any task was made."))
    for k in (mg.PREPARE, mg.NORMALIZE, mg.SPEAKERS, mg.EXTRACT, mg.RECONCILE):
        assert again(guide, k).toolTip() == mg.AGAIN_TIPS[k]
    again(guide, mg.EXTRACT).click()
    settle()
    assert kind(guide) == mg.EXTRACT and guide.command_label.text() == f"/meeting-extract {w.meeting}"
    assert guide.default_button is guide.copy_button
    assert any(t.startswith("You're doing this step again.") for t in texts(guide))
    guide.close()  # kept across closing
    guide = opened(w)
    assert kind(guide) == mg.EXTRACT
    button(guide, "Cancel").click()
    settle()
    assert kind(guide) == mg.REVIEW and mg.read_again(w.conn, w.meeting) is None
    again(guide, mg.EXTRACT).click()
    later(w.drop("extract.md", "# Extraction, again\n"))
    guide.tick()
    guide.tick()
    assert kind(guide) == mg.RECONCILE and mg.read_again(w.conn, w.meeting) is None  # answered, so its mark went


def test_do_again_after_a_settle_asks_first_on_cancel(w, monkeypatch):
    run_to_settled(w)
    guide = opened(w)
    asked = answer(monkeypatch, confirm.NO)
    again(guide, mg.EXTRACT).click()
    settle()
    q = asked[0]
    assert q.stay.isDefault() and [b.text() for b in (q.stay, q.other, q.go)] == ["Cancel", "Undo the tasks first", "Go on"]
    assert q.text_label.text() == ("9 tasks were made from this meeting. Doing this again won't change them, and settling again "
                                   "would make more.")
    assert mg.read_again(w.conn, w.meeting) is None and guide.progress.settled is not None

    answer(monkeypatch, confirm.YES)  # Go on: the tasks stay
    again(guide, mg.EXTRACT).click()
    settle()
    assert kind(guide) == mg.EXTRACT and len(meeting_file.live_tasks(w.conn, w.root, w.model(), w.meeting)) == 9
    button(guide, "Cancel").click()
    settle()

    asked = answer(monkeypatch, confirm.OTHER)  # Undo the tasks first, and no second question
    again(guide, mg.EXTRACT).click()
    settle()
    assert len(asked) == 1 and kind(guide) == mg.EXTRACT
    assert meeting_file.live_tasks(w.conn, w.root, w.model(), w.meeting) == []


def test_do_again_offers_no_undo_first_when_a_task_had_work_since(w, monkeypatch):
    run_to_settled(w)
    guide = opened(w)
    t = guide.progress.settled.follow_ups[0][0]
    tasks.update_task(w.conn, w.settings, t, at=NOW, via="test", state="In progress")
    asked = answer(monkeypatch, confirm.NO)
    again(guide, mg.PREPARE).click()
    assert asked[0].other is None and asked[0].stay.isDefault() and "They can't be undone first: " in asked[0].text_label.text()
    assert guide.picks is None


def test_the_settled_line_has_undo_which_asks_and_puts_the_proposals_back(w, monkeypatch):
    run_to_settled(w)
    guide = opened(w)
    asked = answer(monkeypatch, confirm.NO)
    button(rows(guide)[mg.REVIEW], "Undo…").click()
    assert asked[0].stay.isDefault() and asked[0].go.text() == "Undo the settle" and guide.progress.settled is not None
    answer(monkeypatch, confirm.YES)
    button(rows(guide)[mg.REVIEW], "Undo…").click()
    settle()
    assert kind(guide) == mg.REVIEW and guide.default_button.text() == "Settle…"
    assert any(t.startswith("Undid the settle: 9 follow-ups") for t in texts(guide))


def test_the_settled_lines_undo_is_refused_by_name_and_there_is_none_for_a_settle_before_5_313(w, monkeypatch):
    run_to_settled(w)
    guide = opened(w)
    settled = guide.progress.settled
    t = settled.follow_ups[0][0]
    tasks.update_task(w.conn, w.settings, t, at=NOW, via="test", state="In progress")
    guide.reread()
    link = button(rows(guide)[mg.REVIEW], "Undo…")
    title = w.model().task(t).title
    assert link.toolTip() == f"Can't be undone: {title} ({t}): its state changed."
    monkeypatch.setattr(confirm, "run", lambda d: pytest.fail("Asked about an Undo that can't be done."))
    link.click()
    assert f"Nothing was taken back, because of work done since. {title} ({t}): its state changed." in texts(guide)
    settle()
    line = guide.said.mapTo(guide.scroll.viewport(), QPoint(0, 0)).y()
    assert 0 <= line < guide.scroll.viewport().height()  # in view, under Pack out's tall card
    w.conn.execute("DELETE FROM app_state WHERE key = ?", (meeting_file.UNDO_KEY + settled.digest,))
    guide.reread()
    assert not [b for b in rows(guide)[mg.REVIEW].findChildren(QPushButton) if b.text() == "Undo…"]
