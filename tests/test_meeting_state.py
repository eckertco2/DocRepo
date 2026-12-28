"""Where each meeting's processing stands, and Activity's Meetings (release 5.312; the design workspace's
``docs/mods/meeting-workspace-build-plan.md``, decisions 1502 to 1504), without Qt: each state and each step between two on
the made-up debrief, in step with the guide (``meeting_guide.progress``); no file opened; the lines, the filters, and
Activity and the progress report as they were while Meetings isn't ticked. Made-up people and words only."""
from __future__ import annotations

import builtins
import io
import json
import os
from collections import Counter
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
import test_meeting_email as te
import test_meeting_guide as g
import test_request_pass as rq
from test_meeting_steps import NORMALIZE, PROPOSALS, RECORD, WHEN

from docrepo import activity, conversations, edits, meeting_email, meeting_file, meeting_guide, meeting_pack, meeting_record
from docrepo import meeting_state as ms
from docrepo import meeting_runs, meeting_steps, progress_report, request_pass, tasks
from docrepo import task_action as ta
from docrepo.config import Settings
from docrepo.save import CaptureDraft, save_capture

w = g.w  # the guide's world: the debrief on the sample root, a made-up Copilot's folder
DAY = date(2026, 12, 10)  # the debrief's
TODAY = WHEN.date()
WEEK = (date(2026, 12, 7), date(2026, 12, 15))


def state(w, settings: Settings | None = None) -> ms.State:
    return ms.states(w.conn, w.root, settings or w.settings, w.model(), [w.meeting])[w.meeting]


def in_step(w) -> ms.State:
    """The meeting's state, checked against the guide, which reads the files: in progress, the step it's on."""
    s, p = state(w), g.progress(w)
    if s.key == ms.IN_PROGRESS:
        assert s.next == p.current.kind and s.waits == f"Next: {ms.NEXT[p.current.kind]}"
    elif s.key == ms.PROCESSED:
        assert not p.finished and p.current.kind == meeting_guide.PACK_OUT
    elif s.key == ms.PACKED_OUT:
        assert p.finished
    return s


def meeting(w, name: str, notes: str = "", transcript: str = "", at: datetime = WHEN) -> str:
    draft = CaptureDraft(content=notes, meeting=True, meeting_name=name, transcript=transcript)
    return save_capture(w.conn, w.root, w.fs, w.settings, draft, at).meeting


# ---- the states, and each edge between two ----
def test_a_run_goes_through_every_state_in_step_with_the_guide(w):
    assert state(w) == ms.State(ms.READY)
    assert state(w).words == "Ready to process" and state(w).waits == ""

    g.prepare(w)
    assert in_step(w).next == meeting_guide.NORMALIZE
    g.drop(w, "normalize.json", NORMALIZE, WHEN + timedelta(minutes=12))
    assert in_step(w).waits == "Next: the speaker map"
    g.confirm(w, WHEN + timedelta(minutes=20))
    assert in_step(w).next == meeting_guide.EXTRACT
    g.drop(w, "extract.md", "# Extraction\n", WHEN + timedelta(minutes=31))
    assert in_step(w).next == meeting_guide.RECONCILE
    g.drop(w, "record.md", RECORD, WHEN + timedelta(minutes=44))
    g.drop(w, "proposals.json", PROPOSALS, WHEN + timedelta(minutes=44))
    assert in_step(w).next == meeting_guide.REVIEW
    assert not meeting_steps.keep_record(w.conn, w.root, w.fs, w.settings, w.meeting, WHEN).error
    assert in_step(w).next == meeting_guide.REVIEW  # kept, its proposals not settled yet
    g.settle(w)
    assert in_step(w) == ms.State(ms.PROCESSED)
    settled = g.progress(w).board.path.name
    meeting_email.set_aside_unwritten(w.conn, w.meeting, settled, WHEN)
    assert in_step(w) == ms.State(ms.PACKED_OUT)


def test_an_earlier_step_done_again_moves_it_back(w):
    g.prepare(w)
    g.drop(w, "normalize.json", NORMALIZE, WHEN + timedelta(minutes=12))
    g.confirm(w, WHEN + timedelta(minutes=20))
    g.drop(w, "extract.md", "# Extraction\n", WHEN + timedelta(minutes=31))
    g.drop(w, "record.md", RECORD, WHEN + timedelta(minutes=44))
    assert in_step(w).next == meeting_guide.REVIEW
    g.drop(w, "extract.md", "# Extraction again\n", WHEN + timedelta(minutes=50))  # newer than the record
    assert in_step(w).next == meeting_guide.RECONCILE
    g.confirm(w, WHEN + timedelta(minutes=55))
    assert in_step(w).next == meeting_guide.EXTRACT
    g.drop(w, "normalize.json", NORMALIZE + "\n", WHEN + timedelta(minutes=60))
    assert in_step(w).next == meeting_guide.SPEAKERS


def test_a_settle_undone_goes_back_to_in_progress(w):
    done = te.to_settled(w)
    assert state(w).key == ms.PROCESSED
    meeting_file.undo_settle(w.conn, w.root, w.fs, w.settings, done, WHEN)
    assert in_step(w) == ms.State(ms.IN_PROGRESS, meeting_guide.REVIEW)


@pytest.mark.parametrize("kind", meeting_guide.CAN_MARK)
def test_a_step_being_done_again_on_a_settled_meeting_is_said_until_its_file_is_in_or_cancel(w, kind):
    """Release 5.313's Do again…: the list says the step the guide is on, and Cancel puts it back."""
    te.to_settled(w)
    assert in_step(w).key == ms.PROCESSED
    now = datetime.now() + timedelta(minutes=1)
    meeting_guide.mark_again(w.conn, w.settings, w.meeting, kind, now)
    assert in_step(w) == ms.State(ms.IN_PROGRESS, kind)
    meeting_guide.clear_again(w.conn, w.meeting)
    assert in_step(w).key == ms.PROCESSED


def test_a_newer_file_on_a_settled_meeting_moves_it_on_to_the_step_after(w):
    te.to_settled(w)
    now = datetime.now() + timedelta(minutes=1)
    meeting_guide.mark_again(w.conn, w.settings, w.meeting, meeting_guide.EXTRACT, now)
    g.drop(w, "extract.md", "# Extraction again\n", now + timedelta(minutes=1))
    assert in_step(w) == ms.State(ms.IN_PROGRESS, meeting_guide.RECONCILE)  # the mark answered, and not cleared yet
    g.drop(w, "record.md", RECORD.replace("its flush line partly blocked", "its flush line half blocked"), now + timedelta(minutes=2))
    assert in_step(w) == ms.State(ms.IN_PROGRESS, meeting_guide.REVIEW)


def test_no_transcript_and_a_run_of_the_notes_alone(w):
    m = meeting(w, "2026-12-11 Seal kit check", "The seal kit is on site.")
    assert ms.states(w.conn, w.root, w.settings, w.model(), [m])[m] == ms.State(ms.NO_TRANSCRIPT)
    w.meeting = m
    g.prepare(w)
    assert in_step(w) == ms.State(ms.IN_PROGRESS, meeting_guide.RECONCILE)  # no turns to number, name or extract
    # A record its check refuses is meeting-reconcile's again in the guide; its time alone can't say so here.
    g.drop(w, "record.md", RECORD, WHEN + timedelta(minutes=5))
    assert state(w).next == meeting_guide.REVIEW and g.progress(w).current.kind == meeting_guide.RECONCILE


def test_a_pack_made_again_from_the_notes_alone_is_told_by_its_retired_transcript(w):
    """The numbered transcript of the pack before stays, rewritten as one line saying why: told by its size, unopened."""
    g.prepare(w)
    assert in_step(w).next == meeting_guide.NORMALIZE
    numbered = meeting_guide.pack_path(w.root, w.meeting).parent / meeting_pack.NUMBERED
    from docrepo import agent_pack

    numbered.write_text(agent_pack.retired_line("this run has no transcript", WHEN), encoding="utf-8", newline="")
    assert state(w).next == meeting_guide.RECONCILE


def test_a_confirmation_or_a_record_with_no_pack_is_in_progress_at_prepare(w):
    g.drop(w, "record.md", RECORD, WHEN)
    assert state(w) == ms.State(ms.IN_PROGRESS, meeting_guide.PREPARE)
    (w.folder / f"{w.meeting}-record.md").unlink()
    assert state(w).key == ms.READY
    g.drop(w, "normalize.json", NORMALIZE, WHEN)  # an agent's file alone isn't one of the three
    assert state(w).key == ms.READY


def test_a_record_kept_with_no_proposals_is_processed(w):
    g.prepare(w)
    g.drop(w, "normalize.json", NORMALIZE, WHEN + timedelta(minutes=12))
    g.confirm(w, WHEN + timedelta(minutes=20))
    g.drop(w, "record.md", RECORD, WHEN + timedelta(minutes=44))
    assert not meeting_steps.keep_record(w.conn, w.root, w.fs, w.settings, w.meeting, WHEN).error
    assert state(w) == ms.State(ms.PROCESSED)
    # With the folder unset, or gone, nobody can say no proposals came: in progress, saying which.
    unset = state(w, Settings(me="P001"))
    assert (unset.key, unset.waits) == (ms.IN_PROGRESS, "Copilot's folder isn't set")
    gone = state(w, Settings(me="P001", copilot_folder=str(w.folder / "nowhere")))
    assert (gone.key, gone.waits) == (ms.IN_PROGRESS, "Copilot's folder can't be reached")


def test_reviewed_is_told_from_unreviewed():
    assert not meeting_record.RECORD_DESCRIPTION.startswith(ms.REVIEWED)
    assert f"{meeting_record.DESCRIBED}, reviewed Tue 15 Dec)".startswith(ms.REVIEWED)


# ---- packed out ----
def test_the_summary_asked_opened_and_drafted_again(w):
    te.to_settled(w)
    asked = te.ask(w)
    assert in_step(w).key == ms.PROCESSED  # asked for, no draft yet
    te.drop_email(w, te.email_text(w, asked.digest))
    assert in_step(w).key == ms.PROCESSED
    po = te.out(w)
    written = meeting_email.written_of(po.report.emails[0])
    # ``email.md`` and the draft have the computer's own times here, so what's done after them does too.
    now = datetime.now()
    meeting_email.kept_opened(w.conn, w.root, w.fs, w.meeting, asked.digest, po.digest, 0, "summary", written, written,
                              now + timedelta(minutes=5), [])
    assert in_step(w).key == ms.PACKED_OUT
    path = te.drop_email(w, te.email_text(w, asked.digest, lambda e: e["emails"][0].update(subject="Pump trip, again")))
    g.at(path, now + timedelta(minutes=10))  # another draft since: offered again
    assert in_step(w).key == ms.PROCESSED


def test_the_emails_asked_for_opened_logged_and_put_back(w):
    data = rq.settled(w)
    a1, a9 = rq.task_of(w, data, "A1"), rq.task_of(w, data, "A9")
    digest, _ = rq.asked(w, a1, a9)
    assert in_step(w).key == ms.PROCESSED
    rq.drop_request(w, a1, rq.request_text(w, a1, digest))
    r = rq.request_of(w, a1)
    now = datetime.now()  # as the draft's own time is
    kept = conversations.record_t_mail(w.conn, a1, "new", f"{now:%Y-%m-%d %H:%M:%S}", "", untagged=True)
    words = meeting_email.written_of(r.email())
    request_pass.kept_opened(w.conn, w.root, w.fs, w.meeting, a1, r.round.digest, r.digest, words, words, {"files": []}, kept,
                             now + timedelta(minutes=10), [])
    meeting_runs.put_back(w.conn, rq.the_board(w).standing(a9).card)
    assert in_step(w).key == ms.PROCESSED  # opened, not logged: the guide still says to log it
    with w.conn:
        w.conn.execute("UPDATE t_mails SET kind = 'progress' WHERE id = ?", (kept,))
    assert in_step(w).key == ms.PACKED_OUT


def action_asked(w, task: str, at: datetime) -> None:
    """An agent action asked on a task, a document, as if at ``at`` (its run file has the computer's own time)."""
    m = w.model()
    a = ta.ask(w.conn, w.root, w.fs, m, w.settings, ta.changed(m, ta.load(w.conn, m, "P001", task), kind=ta.DOCUMENT), rq.ASKED)
    ta.save(w.conn, replace(a, run={**a.run, "asked_ns": int(at.timestamp() * 1e9)}))


def test_an_agent_actions_file_is_no_new_draft_of_the_meetings(w):
    """Release 5.318 (decision 1556; after a separate review): a task's agent action shares its card's file's name, and a
    meeting's its summary's. No file is opened here, so one written since the action was asked, when that was after what
    the owner did with the meeting's draft, leaves the meeting packed out."""
    data = rq.settled(w)
    a9 = rq.task_of(w, data, "A9")
    [digest] = rq.asked(w, a9)
    now = datetime.now()
    request_pass.kept_saved(w.conn, w.meeting, a9, digest, "abc", "D000001", now + timedelta(minutes=5))
    assert in_step(w).key == ms.PACKED_OUT
    path = request_pass.request_path(w.folder, a9)
    path.write_text("{}", encoding="utf-8")
    g.at(path, now + timedelta(minutes=10))
    assert in_step(w).key == ms.PROCESSED  # a file since, and no agent action: a draft written again
    action_asked(w, a9, now + timedelta(minutes=2))
    assert in_step(w).key == ms.PROCESSED  # an action asked before the document was saved: still taken as a new draft
    path.write_text(json.dumps({"format": ta.FORMAT}), encoding="utf-8")  # as the guide reads it: the action's own format
    g.at(path, now + timedelta(minutes=10))
    action_asked(w, a9, now + timedelta(minutes=7))
    assert in_step(w).key == ms.PACKED_OUT  # asked after it, and the file written since: the action's
    g.at(path, now + timedelta(minutes=6))
    # Written before that ask: by its time it's not that ask's, so it's taken as a draft. (The guide, which opens the file,
    # knows it for an action's; the two agree again once the action's answer is in.)
    assert state(w).key == ms.PROCESSED
    g.at(path, now + timedelta(minutes=10))
    ta.save(w.conn, replace(ta.kept(w.conn, a9), run=None))  # no ask kept: nothing to go by
    assert state(w).key == ms.PROCESSED


def test_an_agent_actions_file_on_the_meeting_leaves_its_opened_summary_packed_out(w):
    te.to_settled(w)
    asked = te.ask(w)
    te.drop_email(w, te.email_text(w, asked.digest))
    po = te.out(w)
    written = meeting_email.written_of(po.report.emails[0])
    now = datetime.now()
    meeting_email.kept_opened(w.conn, w.root, w.fs, w.meeting, asked.digest, po.digest, 0, "summary", written, written,
                              now + timedelta(minutes=5), [])
    assert in_step(w).key == ms.PACKED_OUT
    action_asked(w, w.meeting, now + timedelta(minutes=7))
    g.at(meeting_email.email_path(w.folder, w.meeting), now + timedelta(minutes=10))
    assert in_step(w).key == ms.PACKED_OUT  # the action's file, not the summary drafted again
    assert request_pass.action_asked_ns(None) is None and request_pass.action_asked_ns("{") is None
    assert request_pass.action_asked_ns('{"run": {"kind": "answer", "asked_ns": 5}}') is None  # an answer writes no file
    assert request_pass.action_asked_ns('{"run": {"kind": "email", "asked_ns": true}}') is None
    assert request_pass.action_asked_ns('{"run": {"kind": "email", "asked_ns": 5}}') == 5


def test_a_request_whose_task_is_closed_is_finished(w):
    data = rq.settled(w)
    a1 = rq.task_of(w, data, "A1")
    rq.asked(w, a1)
    assert in_step(w).key == ms.PROCESSED
    edits.set_states(w.conn, w.root, w.fs, w.settings, {a1: "Closed"}, rq.ASKED)
    assert in_step(w).key == ms.PACKED_OUT


def test_a_card_moved_in_put_back_saved_or_done_with(w):
    """Release 5.315 (decision 1533): Packed out as the workspace's Execute counts it, from ``app_state`` alone."""
    data = rq.settled(w)
    a1, a9 = rq.task_of(w, data, "A1"), rq.task_of(w, data, "A9")
    meeting_runs.bring_in(w.conn, w.model(), rq.the_board(w), a1, rq.ASKED)
    assert in_step(w).key == ms.PROCESSED
    meeting_runs.put_back(w.conn, rq.the_board(w).standing(a1).card)
    assert in_step(w).key == ms.PROCESSED  # nothing was ever asked for
    meeting_runs.done_with(w.conn, rq.the_board(w), rq.ASKED)
    assert in_step(w).key == ms.PACKED_OUT
    [digest] = rq.asked(w, a9)  # moved in and asked for: no longer done with
    assert in_step(w).key == ms.PROCESSED
    request_pass.kept_saved(w.conn, w.meeting, a9, digest, "abc", "D000001", datetime.now() + timedelta(minutes=5))
    assert in_step(w).key == ms.PACKED_OUT
    card = rq.the_board(w).standing(a9).card
    meeting_runs.keep(w.conn, replace(card, again=True))  # Draft again…
    assert in_step(w).key == ms.PROCESSED


def test_a_summary_card_waits_until_its_opened_or_put_back(w):
    rq.settled(w)
    meeting_runs.add_summary(w.conn, w.model(), w.settings, rq.the_board(w), rq.ASKED)
    assert in_step(w).key == ms.PROCESSED
    meeting_runs.ask(w.conn, w.root, w.fs, w.model(), rq.the_board(w), rq.ASKED)
    assert in_step(w).key == ms.PROCESSED
    meeting_runs.put_back(w.conn, rq.the_board(w).summary.card)
    assert in_step(w).key == ms.PACKED_OUT


# ---- no file opened, folders listed once ----
def test_no_file_is_opened_and_each_folder_is_listed_once(w, monkeypatch):
    te.to_settled(w)
    te.ask(w)
    others = [meeting(w, f"2026-12-11 Walkdown {n}", "Notes.") for n in range(5)]
    m, seen = w.model(), []
    scandir = os.scandir

    def refuse(*args, **kwargs):
        raise AssertionError(f"opened {args[0]}")

    monkeypatch.setattr(os, "scandir", lambda p: (seen.append(str(p)), scandir(p))[1])
    for where, name in ((builtins, "open"), (io, "open"), (os, "open"), (Path, "read_text"), (Path, "read_bytes")):
        monkeypatch.setattr(where, name, refuse)
    found = ms.states(w.conn, w.root, w.settings, m, [w.meeting, *others])
    assert found[w.meeting].key == ms.PROCESSED and len(found) == 6
    assert len(seen) == len(set(seen)) == 3


# ---- Activity's lines (decision 1502) ----
def lines(w, *span, today: date = TODAY) -> list[activity.Line]:
    return ms.lines(w.conn, w.root, w.settings, w.model(), *(span or WEEK), today)


def test_a_line_a_meeting_with_nothing_captured_too(w):
    te.to_settled(w)
    with w.conn:
        empty = tasks.create_task(w.conn, w.settings, title="2026-12-14 Vendor call", at=WHEN, created_by="test", parents=[],
                                  meeting=True)
    found = {x.about: x for x in lines(w)}
    line = found[w.meeting]
    assert (line.key, line.at, line.when, line.kinds, line.state) == (f"m:{w.meeting}", "2026-12-10", "", ["meeting"], ms.PROCESSED)
    assert line.text == "2026-12-10 Pump trip debrief" and line.open == ("task", w.meeting)
    made = ms.made_words(w.model(), w.meeting)
    assert line.facts == ["Processed", made] and "tasks" in made and "decision" in made
    assert found[empty].facts == ["No transcript"] and found[empty].at == "2026-12-14"


def test_the_window_is_the_day_it_was_held_and_never_ahead_of_today(w):
    ahead = meeting(w, "2026-12-18 Start-up review", "Agenda to come.")
    assert w.meeting in ms.held(w.model(), DAY, DAY, TODAY)
    assert w.meeting not in ms.held(w.model(), DAY + timedelta(days=1), TODAY, TODAY)
    assert ahead not in ms.held(w.model(), date(2026, 12, 1), date(2026, 12, 31), TODAY)
    assert ahead in ms.held(w.model(), date(2026, 12, 1), date(2026, 12, 31), date(2026, 12, 18))


def test_a_regular_meetings_own_task_isnt_a_row_and_each_time_it_met_is(w):
    with w.conn:
        weekly = tasks.create_task(w.conn, w.settings, title="Weekly pump review", at=WHEN, created_by="test", parents=[],
                                   meeting=True, recurrence="Weekly", start="2026-12-08")
        met = [tasks.create_task(w.conn, w.settings, title=f"{d} Weekly pump review", at=WHEN, created_by="test",
                                 parents=[weekly], meeting=True) for d in ("2026-12-08", "2026-12-15")]
    found = ms.held(w.model(), *WEEK, TODAY)
    assert weekly not in found and set(met) <= set(found)


# ---- Activity unchanged while Meetings isn't ticked (decision 1504) ----
def test_activitys_own_lines_counts_and_report_have_no_meeting_in_them(w, monkeypatch):
    te.to_settled(w)
    m = w.model()
    assert activity.KINDS[-1] == ("meeting", "Meetings") and [k for k, _ in activity.KINDS[:-1]] == [
        "capture", "task", "update", "note", "email", "change", "doc", "agenda"]
    act = activity.Activity(m, TODAY)
    own = act.lines(*WEEK)
    assert own and not any(x.state or "meeting" in x.kinds for x in own)
    assert all(x.when == x.at[11:16] and len(x.when) == 5 for x in own)
    assert "Meetings" not in Counter(x.chip for x in own)
    # Nothing but the view's own ticked choice asks where a meeting stands.
    monkeypatch.setattr(ms, "states", lambda *a: pytest.fail("a state was asked for"))
    blocks = progress_report.make(m, TODAY, WEEK)
    text = progress_report.markdown(blocks, WEEK, TODAY, "Everything")
    assert blocks and not any(words in text for words in ms.WORDS.values() if words != "In progress")


def test_the_filters(w):
    other = meeting(w, "2026-12-11 Seal kit check", "The seal kit is on site.")
    m = w.model()
    act = activity.Activity(m, TODAY)
    everything = act.lines(*WEEK) + lines(w)
    F = activity.Filter

    def shown(f: activity.Filter) -> list[str]:
        return [x.key for x in everything if act.passes(x, f)]

    assert set(shown(F(kinds=("meeting",)))) == {f"m:{w.meeting}", f"m:{other}"}
    assert shown(F(kinds=("meeting",), processing=(ms.READY,))) == [f"m:{w.meeting}"]
    assert shown(F(kinds=("meeting",), processing=(ms.NO_TRANSCRIPT,))) == [f"m:{other}"]
    assert set(shown(F(kinds=("meeting",), processing=(ms.NO_TRANSCRIPT, ms.READY)))) == {f"m:{w.meeting}", f"m:{other}"}
    # With another kind ticked too, Processing still leaves only the meetings that stand there.
    assert shown(F(kinds=("meeting", "note"), processing=(ms.READY,))) == [f"m:{w.meeting}"]


def test_the_filter_with_people_and_under_a_project(w):
    with w.conn:
        mine = tasks.create_task(w.conn, w.settings, title="2026-12-14 Alignment check", at=WHEN, created_by="test",
                                 parents=["T000008"], meeting=True, assignees=["P002"])
    m = w.model()
    act = activity.Activity(m, TODAY)
    found = [x for x in lines(w) if act.passes(x, activity.Filter(people=("P002",), kinds=("meeting",), processing=(ms.NO_TRANSCRIPT,)))]
    assert [x.about for x in found] == [mine]
    assert not [x for x in lines(w) if act.passes(x, activity.Filter(people=("P002",), kinds=("meeting",), processing=(ms.READY,)))
                and x.about == mine]
    groups = act.groups(found, "top", activity.Filter())
    assert len(groups) == 1 and groups[0].task == m.chains_of(mine)[0][0] and [x.about for x in groups[0].lines] == [mine]


def test_the_words_copied_and_put_on_an_agenda(w):
    m = w.model()
    act = activity.Activity(m, TODAY)
    [line] = [x for x in lines(w) if x.about == w.meeting]
    text = act.markdown_rows(act.rows([line]), WEEK)
    assert "- 10 Dec, meeting: 2026-12-10 Pump trip debrief. Ready to process." in text
    assert "10 Dec, meeting: 2026-12-10 Pump trip debrief. Ready to process." in act.markdown(act.groups([line], "top", activity.Filter()), WEEK)
    assert act.agenda_items([line], {f"l:{line.key}"}) == [(w.meeting, "Held on 10 Dec: Ready to process.")]
