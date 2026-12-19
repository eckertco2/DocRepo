"""Requests from a meeting's follow-ups and Pack out's pass, without Qt (release 5.300; the design workspace's
``docs/mods/meeting-emails-plan.md``, RQ1 to RQ13 and PO1 to PO6): the follow-ups a settle made, the ask's Requests part
and what it gathers (the turns cited, quoted from the transcript as confirmed; three conversations, each cut to 1,500
characters; the project's latest update), the request's check (a good one passes; ``not-offered`` for anyone but the
task's owner and the attendees; the rest of its codes), six at a time and each draft judged against its own run, the pass
from the summary through each request to logged, read back from the database, and Draft the request…'s task. The made-up
debrief on the sample root; Outlook isn't reached and nothing is sent."""
from __future__ import annotations

import json
import os
import types
from datetime import timedelta
from pathlib import Path

import pytest
import test_meeting_email as te
import test_meeting_guide as g
import test_meeting_steps as steps
from test_meeting_steps import MEETING, WHEN

from docrepo import conversations, meeting_email, progress, request_pass, tree_files
from docrepo.dates import stamp
from docrepo import meeting_guide as mg
from docrepo.model import Model

w = g.w
REQUEST = (steps.DEBRIEF / "request-good.json").read_text(encoding="utf-8")
NOT_OFFERED = (steps.DEBRIEF / "request-not-offered.json").read_text(encoding="utf-8")
ASKED = WHEN + timedelta(hours=1)


def settled(w) -> dict:
    te.to_settled(w)
    return meeting_email.settled_file(w.conn, w.root, w.meeting)[1]


def task_of(w, data: dict, row: str) -> str:
    return next(f.task for f in request_pass.follow_ups(w.model(), data, None) if row in f.rows)


def summary(w) -> meeting_email.Part:
    return meeting_email.starting_part(w.model(), w.meeting, w.settings.me)


def request_text(w, task: str, asked: str, change=None, source: str = REQUEST) -> str:
    data = json.loads(source.replace(MEETING, w.meeting).replace("T000460", task))
    data["asked"] = asked
    if change is not None:
        change(data["emails"][0])
    return json.dumps(data, ensure_ascii=False, indent=2)


def drop_request(w, task: str, text: str, after: int = 60) -> Path:
    path = request_pass.request_path(w.folder, task)
    path.write_text(text, encoding="utf-8")
    then = (te.pack(w) / meeting_email.ASK_FILE).stat().st_mtime + after
    os.utime(path, (then, then))
    return path


def the_pass(w) -> request_pass.Pass:
    return request_pass.read(w.conn, w.root, w.settings, w.model(), w.meeting)


# ---- the follow-ups (PO1) ----
def test_the_follow_ups_are_the_tasks_the_settle_made_with_their_owners_and_yours_marked(w):
    data = settled(w)
    found = request_pass.follow_ups(w.model(), data, "P003")
    assert len(found) == 9 and all(f.open for f in found)
    a1 = next(f for f in found if "A1" in f.rows)
    a9 = next(f for f in found if "A9" in f.rows)
    assert (a1.owner, a1.mine, a1.due) == ("P003", True, "2026-12-17") and a1.cites[:2] == ("T010", "T011")
    assert a9.owner == "P002" and not a9.mine
    assert w.model().tasks[a1.task].title == a1.title


def test_ask_with_requests_quotes_each_follow_up_with_its_block_turns_and_background(w, monkeypatch):
    data = settled(w)
    a1, a9 = task_of(w, data, "A1"), task_of(w, data, "A9")
    project = next(t.id for t in w.model().tasks.values() if not t.discarded and t.id not in (w.meeting, a1, a9))
    monkeypatch.setattr(Model, "project_of", lambda self, task_id: project)
    real_model = Model.__init__

    def with_status(self, *args, **kwargs):
        real_model(self, *args, **kwargs)
        if project in self.tasks:
            self.tasks[project].current_status = "On track: the outage is booked. " + "x" * 2000

    monkeypatch.setattr(Model, "__init__", with_status)
    newest = types.SimpleNamespace(sent="2026-12-09 08:00:00", saved="", sender="Mike Ortiz")
    convs = [types.SimpleNamespace(subject=f"Outage scope {i}", newest=newest) for i in range(4)]
    monkeypatch.setattr(request_pass.email_conversations, "for_tasks", lambda model, ids: convs)
    monkeypatch.setattr(request_pass.email_conversations, "newest_words", lambda model, cv, content_of: "y" * 2000)
    asked = meeting_email.write_ask(w.conn, w.root, w.fs, w.model(), w.meeting, [summary(w)], ASKED, [a1, a9])
    assert asked.ticked == [a1, a9] and [r.tasks for r in asked.rounds] == [[a1, a9]] and asked.rounds[0].digest == asked.digest
    text = (te.pack(w) / meeting_email.ASK_FILE).read_text(encoding="utf-8")
    assert text.startswith(meeting_email.agent_pack.DATA_LINE)
    assert "the summary email and 2 requests from its follow-ups" in text and "## Requests" in text
    quoted = json.loads(text.split("### Quoted from DocRepo")[1].split("```json\n")[1].split("\n```")[0])
    first = quoted[0]
    assert first["task"] == a1 and first["owner"] == {"id": "P003", "name": "Tom Becker"}
    assert "Asked:" in first["from_the_meeting"] and "Said in:" in first["from_the_meeting"]
    turns = first["background"]["turns"]
    assert [t["turn"] for t in turns][:2] == ["T010", "T011"] and all(t["words"] for t in turns)
    assert first["background"]["transcript"] == "as the owner confirmed it"
    emails = first["background"]["emails"]
    assert len(emails) == request_pass.MAX_CONVERSATIONS and all(len(e["words"]) == 1501 for e in emails)  # 1,500 and "…"
    update = first["background"]["project"]["latest_update"]
    assert update.startswith("On track: the outage is booked.") and len(update) == 1501
    assert set(first["offered"]) == {"P002", "P003", "P005"}  # the owner and the attendees People has
    assert f'"asked": "{asked.digest}"' in text and f"`{a1}-email.json`" in text


def test_a_follow_ups_block_gone_from_its_page_is_quoted_from_the_settled_words(w):
    data = settled(w)
    a1 = task_of(w, data, "A1")
    f = next(x for x in request_pass.follow_ups(w.model(), data, None) if x.task == a1)
    page = w.model().pages.get(a1, "")
    assert request_pass.block_text(page, f.capture).startswith("Asked:")
    assert request_pass.block_text("Some other notes", f.capture) == ""
    assert request_pass.cited_turns("", f) == ["T010", "T011"]  # N left out


def test_requests_only_for_open_follow_ups_this_settle_made(w):
    settled(w)
    with pytest.raises(meeting_email.AskError, match="isn't an open follow-up"):
        meeting_email.write_ask(w.conn, w.root, w.fs, w.model(), w.meeting, [summary(w)], ASKED, [w.meeting])


# ---- the check (RQ3, PO4) ----
def ctx_for(w, data, row: str) -> request_pass.RequestContext:
    f = next(x for x in request_pass.follow_ups(w.model(), data, None) if row in x.rows)
    return request_pass.context(w.model(), w.root, w.meeting, f)


def test_a_good_request_passes_and_a_stranger_is_not_offered(w):
    data = settled(w)
    a1 = task_of(w, data, "A1")
    ctx = ctx_for(w, data, "A1")
    rnd = meeting_email.Round([a1], "a1b2c3d4e5f6", "2026-12-15 10:00:00")
    r = request_pass.check_request(request_text(w, a1, rnd.digest), ctx, rnd)
    assert (r.problems, r.warnings, r.usable()) == ([], [], [0])
    e = r.emails[0]
    assert (e.task, e.line, e.state, e.sources) == (a1, "Asked Tom for the pump's work order history, wanted by Thursday",
                                                    request_pass.ASKS, ["T010", "T011", "The record's follow-ups"])
    r = request_pass.check_request(request_text(w, a1, rnd.digest, source=NOT_OFFERED), ctx, rnd)
    assert [f.kind for f in r.problems] == [request_pass.NOT_OFFERED] and r.usable() == [] and not r.emails[0].words


@pytest.mark.parametrize("code, change", [
    (meeting_email.NOT_ASKED, lambda e: e.update(kind="summary")),
    (meeting_email.NOT_ASKED, lambda e: e.update(task="T000001")),
    (meeting_email.UNKNOWN_FIELD, lambda e: e.update(parameters={})),
    (meeting_email.MISSING_FIELD, lambda e: e.pop("sources")),
    (meeting_email.BAD_FIELD, lambda e: e["progress"].update(state="Parked")),
    (meeting_email.ADDRESS, lambda e: e["sources"].append("tom.becker@example.com")),
    (meeting_email.CITATION_LEFT, lambda e: e.update(words=e["words"] + " [T010]")),
    (meeting_email.UNKNOWN_PERSON, lambda e: e.update(cc=["P999"])),
])
def test_each_code_that_stops_a_request(w, code, change):
    data = settled(w)
    a1 = task_of(w, data, "A1")
    rnd = meeting_email.Round([a1], "a1b2c3d4e5f6", "2026-12-15 10:00:00")
    r = request_pass.check_request(request_text(w, a1, rnd.digest, change), ctx_for(w, data, "A1"), rnd)
    assert code in [f.kind for f in r.problems] and r.usable() == []


def test_two_emails_or_no_run_is_not_asked_and_a_closed_task_is_gone(w):
    data = settled(w)
    a1 = task_of(w, data, "A1")
    rnd = meeting_email.Round([a1], "a1b2c3d4e5f6", "2026-12-15 10:00:00")
    two = json.loads(request_text(w, a1, rnd.digest))
    two["emails"] *= 2
    ctx = ctx_for(w, data, "A1")
    assert request_pass.check_request(json.dumps(two), ctx, rnd).problems[0].kind == meeting_email.NOT_ASKED
    assert request_pass.check_request(request_text(w, a1, rnd.digest), ctx, None).problems[0].kind == meeting_email.NOT_ASKED
    closed = request_pass.RequestContext(ctx.meeting, ctx.task, ctx.people, False, ctx.owner, ctx.offered, ctx.files)
    assert request_pass.check_request(request_text(w, a1, rnd.digest), closed, rnd).problems[0].kind == request_pass.TASK_GONE


def test_the_warnings_and_what_they_drop(w):
    data = settled(w)
    a1 = task_of(w, data, "A1")
    rnd = meeting_email.Round([a1], "a1b2c3d4e5f6", "2026-12-15 10:00:00")

    def change(e):
        e.update(to=["P002"], attach=["D999999"])
        e["progress"]["line"] = "x" * 121

    r = request_pass.check_request(request_text(w, a1, rnd.digest, change), ctx_for(w, data, "A1"), rnd)
    kinds = {f.kind for f in r.warnings}
    assert kinds == {request_pass.NOT_THE_OWNER, request_pass.UNKNOWN_FILE, request_pass.PROGRESS_LONG}
    assert r.usable() == [0] and r.emails[0].attach == [] and r.emails[0].line == ""


def test_a_draft_naming_an_ask_docrepo_didnt_make_is_waited_past(w):
    """After a separate review of 5.300: ``asked`` naming no run of this ask is stale, as 5.299 waits past an older draft:
    never read as the request, never usable."""
    data = settled(w)
    a1 = task_of(w, data, "A1")
    meeting_email.write_ask(w.conn, w.root, w.fs, w.model(), w.meeting, [], ASKED, [a1])
    drop_request(w, a1, request_text(w, a1, "000000000000"))
    r = the_pass(w).requests[0]
    assert r.state == request_pass.WAITING and r.report is None and r.email() is None and r.problem == request_pass.STALE_WORDS
    assert g.progress(w).current.line == request_pass.STALE_WORDS


def test_the_agents_line_is_made_inert_and_makes_no_agenda_item_or_today(w):
    """After a separate review of 5.300: the progress line is an LLM's words bound for an update's text, made inert at the
    check as ``meeting_file`` makes the proposals' words, and warned on. A control logged as typed shows what it would do."""
    data = settled(w)
    a1, a9 = task_of(w, data, "A1"), task_of(w, data, "A9")
    rnd = meeting_email.Round([a1], "a1b2c3d4e5f6", "2026-12-15 10:00:00")
    words = "Asked Tom for the history **agenda, @Mike Ortiz. **today"
    r = request_pass.check_request(request_text(w, a1, rnd.digest, lambda e: e["progress"].update(line=words)),
                                   ctx_for(w, data, "A1"), rnd)
    line = r.emails[0].line
    assert meeting_email.ID_IN_WORDS in {f.kind for f in r.warnings} and "\u2060" in line and not request_pass._OPERATOR.search(line)
    agenda = len(Model(w.conn).agenda)
    progress.log_progress(w.conn, w.root, w.fs, w.settings, task_id=a1, line=line, state=progress.WAITING, on=["P003"],
                          follow_up=None, at=ASKED)
    m = Model(w.conn)
    assert len(m.agenda) == agenda and not any(a.subject == a1 for a in m.today_items())
    progress.log_progress(w.conn, w.root, w.fs, w.settings, task_id=a9, line=words, state=progress.WAITING, on=["P002"],
                          follow_up=None, at=ASKED)  # the control: the same words as typed
    assert len(Model(w.conn).agenda) > agenda


@pytest.mark.parametrize("change", [
    lambda e: e["progress"].update(state=["Waiting on a reply"]),
    lambda e: e["progress"].update(state={"x": 1}),
    lambda e: e["progress"].update(line=7),
    lambda e: e.update(attach={"D000001": True}),
    lambda e: e.update(to="P003"),
    lambda e: e.update(sources={"T010": 1}),
    lambda e: e.update(progress=["Waiting on a reply"]),
])
def test_odd_field_types_are_a_stop_code_and_the_guide_still_reads(w, change):
    """After a separate review of 5.300: whatever type the agent wrote, the check stops with a code and never raises."""
    data = settled(w)
    a1 = task_of(w, data, "A1")
    meeting_email.write_ask(w.conn, w.root, w.fs, w.model(), w.meeting, [], ASKED, [a1])
    digest = meeting_email.load_ask(w.conn, w.meeting).rounds[0].digest
    drop_request(w, a1, request_text(w, a1, digest, change))
    r = the_pass(w).requests[0]
    assert r.state == request_pass.STOPPED and r.report.problems
    assert {f.kind for f in r.report.problems} <= {meeting_email.BAD_FIELD, meeting_email.MISSING_FIELD}
    assert g.progress(w).current.title == "Request 1 of 1 can't be used"


def test_the_from_the_meeting_block_is_cut_and_its_turns_read_whole(w, monkeypatch):
    data = settled(w)
    a1 = task_of(w, data, "A1")
    long_block = "Asked: the pump's history\n" + "z" * 3000 + "\nSaid in: T012"
    monkeypatch.setattr(request_pass, "block_text", lambda page, capture: long_block)
    meeting_email.write_ask(w.conn, w.root, w.fs, w.model(), w.meeting, [], ASKED, [a1])
    text = (te.pack(w) / meeting_email.ASK_FILE).read_text(encoding="utf-8")
    quoted = json.loads(text.split("### Quoted from DocRepo")[1].split("```json\n")[1].split("\n```")[0])
    block = quoted[0]["from_the_meeting"]
    assert len(block) == request_pass.QUOTE_CHARS + 1 and block.endswith("…") and "Said in" not in block
    assert [t["turn"] for t in quoted[0]["background"]["turns"]] == ["T012"]  # read from the whole block


# ---- the pass (PO2, PO3, RQ6, RQ10) ----
def test_the_pass_from_the_summary_through_a_request_opened_and_logged(w):
    data = settled(w)
    a1, a9 = task_of(w, data, "A1"), task_of(w, data, "A9")
    asked = meeting_email.write_ask(w.conn, w.root, w.fs, w.model(), w.meeting, [summary(w)], ASKED, [a1, a9])
    p = g.progress(w)
    assert p.current.title == mg.ASKED_TITLE and p.requests.head() == "0 of 3 sent"
    assert request_pass.request_path(w.folder, a1) in mg.watched(w.root, str(w.folder), w.meeting, (a1, a9))
    # The summary opened: the pass is on request 1, waiting for its draft.
    te.drop_email(w, te.email_text(w, asked.digest))
    po = te.out(w)
    meeting_email.kept_opened(w.conn, w.root, w.fs, w.meeting, asked.digest, po.digest, 0, "summary",
                              meeting_email.written_of(po.report.emails[0]), meeting_email.written_of(po.report.emails[0]),
                              ASKED + timedelta(minutes=5), [])
    p = g.progress(w)
    assert p.current.title == "meeting-email drafts request 1 of 2" and p.requests.head() == "1 of 3 sent"
    drop_request(w, a1, request_text(w, a1, asked.digest))
    p = g.progress(w)
    assert p.current.title == "Request 1 of 2 is ready"
    r = p.requests.current()
    assert r.task == a1 and r.state == request_pass.READY and r.email().line.startswith("Asked Tom")
    # Opened in Outlook as a T-mail of kind new on its task: "log it", then logged when Log progress takes the T-mail over.
    kept = conversations.record_t_mail(w.conn, a1, "new", "2026-12-15 11:10:00", "", untagged=True)
    email = r.email()
    problems: list[str] = []
    request_pass.kept_opened(w.conn, w.root, w.fs, w.meeting, a1, r.round.digest, r.digest, meeting_email.written_of(email),
                             meeting_email.written_of(email), {"files": []}, kept, ASKED + timedelta(minutes=10), problems)
    assert problems == []
    p = g.progress(w)
    assert p.current.title == "Request 1 of 2: log it"
    [opened] = sorted((w.root / tree_files.IMPORTS).glob(f"* {a1} request opened.json"))
    assert json.loads(opened.read_text(encoding="utf-8"))["task"] == a1
    with w.conn:
        w.conn.execute("UPDATE t_mails SET kind = 'progress' WHERE id = ?", (kept,))
    p = g.progress(w)
    assert p.current.title == "meeting-email drafts request 2 of 2" and p.requests.head() == "2 of 3 sent"
    # Request 2 set aside: step 7 done, its line and the last panel.
    r2 = p.requests.current()
    request_pass.set_aside(w.conn, w.meeting, a9, r2.round.digest, "", ASKED + timedelta(minutes=20))
    p = g.progress(w)
    assert p.finished and p.step(mg.PACK_OUT).done == "The summary email opened in Outlook, 1 request sent and logged and 1 set aside."
    heads = dict(request_pass.last_panel(p.requests, w.model()))
    assert set(heads) >= {"Set aside"} and any(a1 in line for lines in heads.values() for line in lines)


def test_an_update_on_the_task_after_it_was_opened_is_logged_too(w):
    data = settled(w)
    a1 = task_of(w, data, "A1")
    meeting_email.write_ask(w.conn, w.root, w.fs, w.model(), w.meeting, [], ASKED, [a1])
    asked = meeting_email.load_ask(w.conn, w.meeting)
    drop_request(w, a1, request_text(w, a1, asked.rounds[0].digest))
    r = the_pass(w).current()
    assert isinstance(r, request_pass.Request) and r.state == request_pass.READY
    request_pass.kept_opened(w.conn, w.root, w.fs, w.meeting, a1, r.round.digest, r.digest, meeting_email.written_of(r.email()),
                             meeting_email.written_of(r.email()), {}, None, ASKED + timedelta(minutes=10), [])
    assert the_pass(w).current().state == request_pass.OPENED_STATE
    progress.log_progress(w.conn, w.root, w.fs, w.settings, task_id=a1, line="Asked Tom for the history",
                          state=progress.WAITING, on=["P003"], follow_up=None, at=ASKED + timedelta(minutes=12))
    ps = the_pass(w)
    assert ps.current() is None and ps.finished and ps.head() == "1 of 1 sent"


def test_six_a_run_then_draft_the_next_each_draft_judged_against_its_own_run(w):
    data = settled(w)
    tasks = [f.task for f in request_pass.follow_ups(w.model(), data, None)][:8]
    first = meeting_email.write_ask(w.conn, w.root, w.fs, w.model(), w.meeting, [], ASKED, tasks)
    assert first.rounds[0].tasks == tasks[:6] and first.waiting_tasks() == tasks[6:]
    ps = the_pass(w)
    assert ps.summary_asked is False and [r.state for r in ps.requests] == [request_pass.WAITING] * 6 + [request_pass.TICKED] * 2
    assert not ps.at_last() and not ps.finished
    for t in tasks[:5]:
        request_pass.set_aside(w.conn, w.meeting, t, first.rounds[0].digest, "", ASKED)
    assert the_pass(w).at_last()  # on the sixth: Draft the next 2 shows
    later = meeting_email.add_round(w.conn, w.root, w.fs, w.model(), w.meeting, tasks[6:], ASKED + timedelta(minutes=30))
    assert [r.tasks for r in later.rounds] == [tasks[:6], tasks[6:]] and later.rounds[1].digest != later.rounds[0].digest
    assert later.digest == first.digest  # the first run's own digest stays: no summary asked again
    # A draft written for the first run, after the second's email.md, is still judged against the first.
    drop_request(w, tasks[5], request_text(w, tasks[5], later.rounds[0].digest))
    drop_request(w, tasks[6], request_text(w, tasks[6], later.rounds[0].digest))
    ps = the_pass(w)
    sixth, seventh = ps.requests[5], ps.requests[6]
    assert meeting_email.OLD_ASK not in [f.kind for f in sixth.report.warnings]
    assert meeting_email.OLD_ASK in [f.kind for f in seventh.report.warnings]
    meeting_email.leave_rest(w.conn, w.meeting)
    assert the_pass(w).waiting() == []


def test_requests_left_by_leave_the_rest_arent_counted(w):
    data = settled(w)
    tasks = [f.task for f in request_pass.follow_ups(w.model(), data, None)][:8]
    meeting_email.write_ask(w.conn, w.root, w.fs, w.model(), w.meeting, [], ASKED, tasks)
    assert the_pass(w).head() == "0 of 8 sent"  # waiting their turn: counted
    meeting_email.leave_rest(w.conn, w.meeting)
    ps = the_pass(w)
    assert (ps.total, ps.head()) == (6, "0 of 6 sent")


def test_a_discarded_or_closed_follow_up_is_finished_and_done_states_hold_without_copilots_folder(w):
    """After a separate review of 5.300: a follow-up discarded or closed before its request was opened or set aside is
    finished with nothing to send, so step 7 can finish; what the owner did applies whatever else is missing."""
    data = settled(w)
    a1, a9 = task_of(w, data, "A1"), task_of(w, data, "A9")
    asked = meeting_email.write_ask(w.conn, w.root, w.fs, w.model(), w.meeting, [], ASKED, [a1, a9])
    request_pass.set_aside(w.conn, w.meeting, a1, asked.rounds[0].digest, "", ASKED)
    assert not the_pass(w).finished
    from docrepo import edits

    edits.discard_task(w.conn, w.root, w.fs, w.settings, a9, "Made by mistake", ASKED)
    ps = the_pass(w)
    assert [r.state for r in ps.requests] == [request_pass.ASIDE, request_pass.GONE]
    assert ps.finished and ps.head() == "0 of 1 sent, 1 set aside"
    assert g.progress(w).step(mg.PACK_OUT).done == "1 set aside and 1 no longer open."
    w.settings.copilot_folder = ""
    ps = the_pass(w)
    assert ps.requests[0].state == request_pass.ASIDE and ps.finished


def test_a_closed_follow_up_waiting_its_turn_is_finished(w):
    data = settled(w)
    a1, a9 = task_of(w, data, "A1"), task_of(w, data, "A9")
    asked = meeting_email.write_ask(w.conn, w.root, w.fs, w.model(), w.meeting, [], ASKED, [a1, a9])
    request_pass.set_aside(w.conn, w.meeting, a1, asked.rounds[0].digest, "", ASKED)
    from docrepo import edits

    edits.set_states(w.conn, w.root, w.fs, w.settings, {a9: "Closed"}, ASKED)
    ps = the_pass(w)
    assert ps.requests[1].state == request_pass.GONE and ps.finished


def test_a_follow_up_closed_after_its_request_was_opened_and_not_logged_is_finished(w):
    data = settled(w)
    a1 = task_of(w, data, "A1")
    meeting_email.write_ask(w.conn, w.root, w.fs, w.model(), w.meeting, [], ASKED, [a1])
    r = the_pass(w).current()
    nobody = meeting_email.Written((), (), "", "")
    request_pass.kept_opened(w.conn, w.root, w.fs, w.meeting, a1, r.round.digest, "", nobody, nobody, {}, None, ASKED, [])
    assert the_pass(w).requests[0].state == request_pass.OPENED_STATE
    from docrepo import edits

    edits.set_states(w.conn, w.root, w.fs, w.settings, {a1: "Closed"}, ASKED + timedelta(minutes=1))
    ps = the_pass(w)
    assert ps.requests[0].state == request_pass.GONE and ps.finished


def test_requests_alone_and_a_hotkey_draft_of_a_request_is_known(w):
    data = settled(w)
    a1 = task_of(w, data, "A1")
    meeting_email.write_ask(w.conn, w.root, w.fs, w.model(), w.meeting, [], ASKED, [a1])
    text = (te.pack(w) / meeting_email.ASK_FILE).read_text(encoding="utf-8")
    assert "Quoted from DocRepo" in text and "## Requests" in text and "Write the summary as" not in text
    po = te.out(w)
    assert po.ask is not None and po.report is None and not po.finished
    nobody = meeting_email.Written((), (), "", "")

    def opened(guid: int, at, entry_id: str = "") -> str:
        index = conversations.new_index(at, bytes([guid] * 16))
        kept = conversations.record_t_mail(w.conn, a1, "new", stamp(at), index)
        r = the_pass(w).current()
        request_pass.kept_opened(w.conn, w.root, w.fs, w.meeting, a1, r.round.digest, "", nobody, nobody, {}, kept, at, [],
                                 index, entry_id, "S1")
        return index

    first = opened(1, ASKED - timedelta(days=15), "E-FIRST")  # 15 days old: no window on how old
    meeting_email.write_ask(w.conn, w.root, w.fs, w.model(), w.meeting, [], ASKED, [a1])  # Ask again, opened again
    second = opened(2, ASKED)
    for index in (first, second):
        assert request_pass.is_request_email(w.conn, progress.Email("Pump work order history", index, "", "", False))
    assert request_pass.is_request_email(w.conn, progress.Email("Pump work order history", "", "E-FIRST", "S1", False))
    assert not request_pass.is_request_email(w.conn, progress.Email("x", "", "E-FIRST", "S2", False))  # another store
    other = progress.Email("Something else", conversations.new_index(ASKED, bytes(range(1, 17))), "", "", False)
    assert not request_pass.is_request_email(w.conn, other)
    reply = progress.Email("RE: Pump work order history", first + "0A0B0C0D0E", "", "", False)
    assert conversations.key(reply.index) == conversations.key(first)  # the same conversation, a reply's own index
    assert not request_pass.is_request_email(w.conn, reply)
    assert len(request_pass.request_mails(w.conn)) == 2  # kept for good, never replaced


def test_a_request_outlook_gave_no_index_or_place_is_known_by_its_subject(w):
    """After the recheck of 5.300: Outlook refused both Save and the written index, so the request is kept by its
    subject; a draft of that subject is a request (never sent by Enter), another subject or none isn't."""
    data = settled(w)
    a1 = task_of(w, data, "A1")
    meeting_email.write_ask(w.conn, w.root, w.fs, w.model(), w.meeting, [], ASKED, [a1])
    r = the_pass(w).current()
    asked = meeting_email.Written(("P003",), (), "Pump work order history", "Hi Tom,")
    request_pass.kept_opened(w.conn, w.root, w.fs, w.meeting, a1, r.round.digest, "", asked, asked, {}, None, ASKED, [])
    assert request_pass.is_request_email(w.conn, progress.Email(" pump work order history ", "", "", "", False))
    assert not request_pass.is_request_email(w.conn, progress.Email("Something else", "", "", "", False))
    assert not request_pass.is_request_email(w.conn, progress.Email("", "", "", "", False))


def test_an_email_with_a_recipient_that_couldnt_be_read_has_no_recipients_known():
    """After the recheck of 5.300: one row of the recipient table unread, and the set compared would miss it."""
    from docrepo.save import Recipient

    copy = types.SimpleNamespace(recipients=[Recipient("Tom", "to", "Tom@example.com", "smtp")], recipients_unread=1)
    assert request_pass.recipients_of(copy) is None
    copy.recipients_unread = 0
    assert request_pass.recipients_of(copy) == (frozenset({"tom@example.com"}), frozenset(), frozenset())


def test_logged_counts_a_progress_t_mail_only_on_the_requests_own_task(w):
    data = settled(w)
    a1, a9 = task_of(w, data, "A1"), task_of(w, data, "A9")
    meeting_email.write_ask(w.conn, w.root, w.fs, w.model(), w.meeting, [], ASKED, [a1])
    elsewhere = conversations.record_t_mail(w.conn, a9, "new", "2026-12-15 11:10:00", "", untagged=True)
    r = the_pass(w).current()
    nobody = meeting_email.Written((), (), "", "")
    request_pass.kept_opened(w.conn, w.root, w.fs, w.meeting, a1, r.round.digest, "", nobody, nobody, {}, elsewhere, ASKED, [])
    with w.conn:
        w.conn.execute("UPDATE t_mails SET kind = 'progress' WHERE id = ?", (elsewhere,))
    assert the_pass(w).requests[0].state == request_pass.OPENED_STATE  # logged on another task: not this request's log


def test_draft_the_request_finds_the_meeting_that_made_the_task_and_no_other(w):
    data = settled(w)
    a1 = task_of(w, data, "A1")
    assert request_pass.made_by(w.conn, w.root, w.model(), a1) == w.meeting
    assert request_pass.made_by(w.conn, w.root, w.model(), w.meeting) is None
