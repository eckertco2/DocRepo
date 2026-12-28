"""A meeting processed in one run, in Process with Copilot, offscreen (release 5.319; the design workspace's
``docs/mods/meeting-one-run-plan.md``, decisions 1566 and 1567): the first step that waits on an agent shows meeting-process's
command and the step's own under it, each Copy copying its own; a run under way says what meeting-process writes next, over
the step's own command; the guide confirms the speaker map itself when nothing in it needs the owner, with the record
already in; and a confirmation that isn't as proposed, made after the record was written, cautions the review and offers
meeting-reconcile's command, Keep and settle… staying first. The made-up debrief only."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import test_meeting_guide_ui as gu  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from test_meeting_guide_ui import NOW, button, kind, opened, prepared, settle, texts  # noqa: E402
from test_meeting_process import BY_PROCESS, RECORD_NUMBERED  # noqa: E402
from test_meeting_steps import NORMALIZE, NOTES, PROPOSALS, clear  # noqa: E402

from docrepo import meeting_clean  # noqa: E402
from docrepo import meeting_guide as mg  # noqa: E402
from docrepo import meeting_prepare as mp  # noqa: E402
from docrepo.meeting_clean import Named  # noqa: E402
from docrepo.save import CaptureDraft, save_capture  # noqa: E402
from docrepo.ui import meeting_guide  # noqa: E402

qapp = gu.qapp
w = gu.w  # the guide's world: the debrief on the sample root, the browse window, a made-up Copilot's folder


def one_run(w, normalize: str | None = NORMALIZE, record: bool = True) -> None:
    """meeting-process's files, in the order it writes them, each later than the one before."""
    written = [w.drop("extract.md", BY_PROCESS)]
    if normalize is not None:
        written.append(w.drop("normalize.json", normalize))
    if record:
        written += [w.drop("record.md", RECORD_NUMBERED), w.drop("proposals.json", PROPOSALS)]
    for n, path in enumerate(written):
        gu.later(path, n + 1)


def reread(guide) -> None:
    QTest.keyClick(guide, Qt.Key.Key_F5)
    settle()


def test_the_first_step_shows_both_commands_and_each_copy_copies_its_own(w):
    prepared(w)
    guide = opened(w)
    assert kind(guide) == mg.NORMALIZE and guide.progress.current.one_run
    shown = texts(guide)
    assert mg.ONE_RUN_LEAD in shown and mg.STEP_BY_STEP in shown and mg.LEADS[mg.NORMALIZE] not in shown
    assert shown.index(mg.ONE_RUN_LEAD) < shown.index(f"/meeting-process {w.meeting}") < shown.index(mg.STEP_BY_STEP) \
        < shown.index(f"/meeting-normalize {w.meeting}")
    assert guide.command_label.text() == f"/meeting-process {w.meeting}" and guide.command_label.objectName() == "mgCommandText"
    assert guide.step_command_label.text() == f"/meeting-normalize {w.meeting}"
    assert guide.step_command_label.objectName() == "mgCommandSmall"  # smaller, under it
    assert guide.default_button is guide.copy_button and guide.copy_button.objectName() == "primary"
    assert guide.step_copy_button is not guide.copy_button and guide.step_copy_button.objectName() == ""
    assert guide.copy_button.text() == guide.step_copy_button.text() == "Copy"
    assert mg.fallback_words("meeting-process", w.meeting) in shown and mg.fallback_words("meeting-normalize", w.meeting) not in shown

    guide.step_copy_button.click()  # the step's own
    assert QApplication.clipboard().text() == f"/meeting-normalize {w.meeting}"
    assert guide.step_copy_button.text() == "Copied" and guide.copy_button.text() == "Copy"
    assert texts(guide).count(mg.COPIED) == 1
    guide.copy_button.click()  # the one run's
    assert QApplication.clipboard().text() == f"/meeting-process {w.meeting}"
    assert guide.copy_button.text() == "Copied" and guide.step_copy_button.text() == "Copy"
    assert texts(guide).count(mg.COPIED) == 1
    guide.copied_timer.stop()
    guide.copied_timer.timeout.emit()  # its 2 s up
    assert guide.copy_button.text() == guide.step_copy_button.text() == "Copy"
    QTest.keyClick(guide, Qt.Key.Key_Return)  # Enter: the first command's Copy
    assert QApplication.clipboard().text() == f"/meeting-process {w.meeting}" and guide.copy_button.text() == "Copied"
    guide.copy_button.click()  # again, with nothing redrawn
    assert guide.copy_button.text() == "Copied" and guide.step_copy_button.text() == "Copy"


def test_a_run_under_way_says_what_meeting_process_writes_next_over_the_steps_own_command(w):
    prepared(w)
    guide = opened(w)
    guide.copy_button.click()
    one_run(w, normalize=None, record=False)
    reread(guide)
    assert kind(guide) == mg.NORMALIZE and guide.progress.one_run and not guide.progress.current.one_run
    shown = texts(guide)
    assert mg.MID_RUN[mg.NORMALIZE] in shown and mg.ONE_RUN_LEAD not in shown and mg.STEP_BY_STEP not in shown
    assert guide.command_label.text() == f"/meeting-normalize {w.meeting}" and guide.step_command_label is None
    assert guide.step_copy_button is None and mg.COPIED not in shown  # Copied was the one run's command's
    assert mg.fallback_words("meeting-normalize", w.meeting) in shown


def test_the_guide_confirms_a_one_runs_speaker_map_itself_and_goes_on_from_its_files(w):
    prepared(w)
    one_run(w, normalize=clear(), record=False)
    guide = opened(w)  # nothing in the speaker map needs the owner: confirmed on the read, after the extraction was written
    assert guide.progress.confirmed.how == meeting_clean.BY_DOCREPO and guide.progress.one_run
    assert kind(guide) == mg.RECONCILE and mg.MID_RUN[mg.RECONCILE] in texts(guide)
    assert guide.command_label.text() == f"/meeting-reconcile {w.meeting}" and guide.step_command_label is None
    assert guide.progress.step(mg.EXTRACT).done.startswith("meeting-process wrote the extraction, ")
    newest = meeting_clean.confirmed_path(w.root, w.meeting).stat().st_mtime_ns
    for name in ("record.md", "proposals.json"):  # the record and its proposals, written after the confirmation
        path = w.drop(name, RECORD_NUMBERED if name == "record.md" else PROPOSALS)
        os.utime(path, ns=(newest + 60 * 10**9, newest + 60 * 10**9))
    reread(guide)
    assert kind(guide) == mg.REVIEW and guide.default_button.text() == "Keep and settle…"
    assert guide.progress.changed is None and guide.changed_line is None
    assert guide.current_card.property("tone") != "caution"


def test_all_four_in_with_nothing_needing_the_owner_opens_on_the_review(w):
    prepared(w)
    one_run(w, normalize=clear())
    guide = opened(w)  # the record was in before the speaker map was confirmed, by DocRepo, as proposed
    assert guide.progress.confirmed.how == meeting_clean.BY_DOCREPO
    assert kind(guide) == mg.REVIEW and guide.default_button.text() == "Keep and settle…"
    assert guide.changed_line is None and guide.current_card.property("tone") != "caution"
    assert mg.CHANGED_LEAD not in texts(guide)


def test_a_changed_speaker_map_cautions_the_review_with_reconciles_command_and_keep_stays_first(w):
    prepared(w)
    one_run(w)
    guide = opened(w)
    assert kind(guide) == mg.SPEAKERS and guide.default_button.text() == "Confirm…"  # something in it needs the owner
    choices = meeting_clean.starting(w.run().report)
    choices.speakers["Speaker 2"] = Named("P004", "Mike Ortiz")
    choices.answers["Q1"] = "Mike Ortiz"
    w.confirm(choices)  # what the Confirm window does, a name picked and a question answered
    gu.later(meeting_clean.confirmed_path(w.root, w.meeting), 10)
    reread(guide)
    assert kind(guide) == mg.REVIEW and guide.progress.changed == meeting_clean.Changed(names=1, answers=1)
    said = ("The speaker map was confirmed after meeting-process wrote this record, and not as it proposed: 1 name picked "
            "differently and 1 answer given. The record has it as proposed. You can keep it and fix owners as you settle.")
    assert guide.changed_line is not None and guide.changed_line.text() == said and said in texts(guide)
    assert guide.current_card.property("tone") == "caution"
    assert guide.default_button.text() == "Keep and settle…" and guide.default_button.isEnabled()  # Keep stays, and Enter's
    shown = texts(guide)
    assert mg.CHANGED_LEAD in shown and shown.index(said) < shown.index(mg.CHANGED_LEAD)
    assert guide.command_label.text() == f"/meeting-reconcile {w.meeting}" and guide.copy_button.objectName() == ""
    guide.copy_button.click()
    assert QApplication.clipboard().text() == f"/meeting-reconcile {w.meeting}"
    assert button(guide, "Read the record").isEnabled()
    # meeting-reconcile writes the record again, from the confirmed transcript: the caution goes.
    for name in ("record.md", "proposals.json"):
        gu.later(w.folder / f"{w.meeting}-{name}", 60)
    reread(guide)
    assert kind(guide) == mg.REVIEW and guide.changed_line is None and guide.current_card.property("tone") != "caution"
    assert mg.CHANGED_LEAD not in texts(guide)


def test_notes_only_offers_the_one_command_at_its_first_agent_step(w):
    w.meeting = save_capture(w.conn, w.root, w.fs, w.settings,
                             CaptureDraft(content=NOTES, meeting=True, meeting_name="2026-12-11 Notes only"), gu.AT).meeting
    w.browse.refresh()
    mp.prepare(w.root, w.settings, w.fs, w.meeting, None, None, NOW)
    guide = opened(w)
    assert kind(guide) == mg.RECONCILE and guide.progress.pack.mode == mg.NOTES_ONLY
    assert guide.command_label.text() == f"/meeting-process {w.meeting}"
    assert guide.step_command_label.text() == f"/meeting-reconcile {w.meeting}"
    assert mg.ONE_RUN_LEAD in texts(guide) and mg.STEP_BY_STEP in texts(guide)
    assert isinstance(guide, meeting_guide.GuideWindow)
