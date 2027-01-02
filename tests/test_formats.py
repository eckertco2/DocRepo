"""What was stored before release 5.346, when Libra was called DocRepo, is still read (decisions 1783 to 1786): each format a
JSON file or a record names is read under both names and written under the new one, and so are the sentences and values
Libra looks for in its own files and in docs.db."""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

import pytest
import test_meeting_check as tmc
import test_meeting_clean as tcl
import test_meeting_email as te
import test_meeting_file as tmf
import test_meeting_groups as tmg
import test_meeting_guide as tgu
import test_meeting_record as tmr
import test_request_pass as trp
import test_sort_file as tsf
import test_task_action as tta
import test_tree_files as ttf

from libra import agent_pack, db, formats, meeting_agents, meeting_clean, meeting_email, meeting_file, meeting_groups, meeting_record
from libra import meeting_state, meeting_steps, quick, request_pass, sent_watch, sort_file, tasks, task_action, tree_files
from libra.detail import Pages, PageState
from libra.meeting_file import Settled
from libra.model import Model
from libra.pages import Pages as FilePages

env, e, w, s, made = tmf.env, tmg.e, tgu.w, tta.s, tsf.made
AT = datetime(2026, 12, 15, 9, 0)
PACKAGE = Path(formats.__file__).parent

#: Every format Libra or an agent writes.
WRITTEN = (
    meeting_agents.NORMALIZE_FORMAT, meeting_agents.RECORD_FORMAT, meeting_agents.PROPOSALS_FORMAT, meeting_agents.EMAIL_FORMAT,
    meeting_clean.CONFIRMED_FORMAT, *meeting_email.FORMATS, meeting_email.OPENED_FORMAT, meeting_email.ACTION_FORMAT,
    *meeting_file.FORMATS, meeting_file.UNDO_FORMAT, meeting_groups.FORMAT, request_pass.OPENED_FORMAT, *sort_file.FORMATS,
    task_action.FORMAT, task_action.USED_FORMAT, tree_files.TREE_FORMAT, tree_files.EDIT_FORMAT,
)


def former(text: str) -> str:
    """A file's text with its formats as they were named until release 5.346, and there was one to change."""
    old = re.sub(r"\blibra-(?=[a-z-]+-\d\b)", "docrepo-", text)
    assert old != text
    return old


# ---- the names ----
def test_a_former_format_is_read_as_the_one_now_and_nothing_else_is_touched():
    assert formats.current("docrepo-sort-2") == "libra-sort-2" == formats.current("libra-sort-2")
    for other in ("docrepo", "my-docrepo-sort-2", "", None, 7, ["docrepo-sort-2"]):
        assert formats.current(other) == other
    assert formats.format_of({}) is None and formats.format_of({"format": "docrepo-tree-1"}) == "libra-tree-1"


def test_every_format_is_written_under_the_new_name():
    assert len(set(WRITTEN)) == 20 and all(re.fullmatch(r"libra-[a-z-]+-\d", x) for x in WRITTEN)


def test_no_module_compares_a_format_as_it_was_read():
    """A reader that skipped ``formats`` would refuse every file of before."""
    found = [f"{p.name}:{n}" for p in sorted(PACKAGE.rglob("*.py")) for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
             if re.search(r"""(get\("format"\)|\["format"\]) *(==|!=|in\b|not in\b)""", line)]
    assert found == []


# ---- the agents' files ----
def test_normalize_reads_both():
    now, before = tmc.check(tmc.GOOD), tmc.check(former(tmc.GOOD))
    assert before == now and not now.stopped


def test_the_record_and_the_proposals_read_both():
    assert tmr.record(former(tmr.RECORD)).problems == tmr.record().problems == []
    now, before = tmr.proposals(), tmr.proposals(former(tmr.PROPOSALS))
    assert now.problems == before.problems == [] and before == now


@pytest.mark.parametrize("fmt", meeting_email.FORMATS)
def test_a_meeting_email_reads_both_in_each_version(w, fmt):
    ask = te.asked_for(w)
    text = te.email_text(w, ask.digest, lambda d: d.update(format=fmt))
    now, before = te.check_email(text, te.ctx(w), ask), te.check_email(former(text), te.ctx(w), ask)
    assert now.problems == before.problems == [] and before.emails == now.emails and now.usable()


def test_a_request_reads_both(w):
    data = trp.settled(w)
    task = trp.task_of(w, data, "A1")
    rnd = meeting_email.Round([task], "a1b2c3d4e5f6", "2026-12-15 10:00:00")
    text = trp.request_text(w, task, rnd.digest)
    now, before = (request_pass.check_request(x, trp.ctx_for(w, data, "A1"), rnd) for x in (text, former(text)))
    assert now.problems == before.problems == [] and before.emails == now.emails and now.usable() == [0]


def test_an_agent_actions_answer_reads_both_and_isnt_taken_for_a_meetings(s):
    a = tta.ask(s, tta.action(s))
    text = tta.answer(s, a).read_text(encoding="utf-8")
    now, before = (task_action.check(x, s.model(), a) for x in (text, former(text)))
    assert now.problems == before.problems == [] and now.draft is not None and before.draft == now.draft
    assert meeting_email.is_action(former(text)) and meeting_email.is_action(text)
    meetings = json.dumps(json.loads(text) | {"format": "docrepo-meeting-email-3"})
    assert task_action.check(meetings, s.model(), a).other == task_action.MEETINGS_FILE


@pytest.mark.parametrize("fmt", sort_file.FORMATS)
def test_a_sort_file_reads_both_in_each_version(sample_root, made, fmt):
    text = json.dumps(tsf.valid(made) | {"format": fmt})
    now, before = tsf.run(sample_root, text), tsf.run(sample_root, former(text))
    assert now.ok and before.ok and before.dropped == now.dropped == []


def test_a_tree_file_and_an_edit_file_read_both(sample_conn):
    text = json.dumps(ttf.TALK)
    now, before = (tree_files.check_text(sample_conn, ttf.SETTINGS, x, ttf.AT) for x in (text, former(text)))
    assert before == now and now[0] == [] and now[2].startswith("A tree file: Coating qualification")
    edit = json.dumps({"format": tree_files.EDIT_FORMAT, "of": "task T000001", "rows": []})
    now, before = (tree_files.check_text(sample_conn, ttf.SETTINGS, x, ttf.AT) for x in (edit, former(edit)))
    assert before == now and now[2].startswith("An edit file for ")


# ---- Libra's own files and kept values ----
def test_a_confirmation_reads_both_and_who_made_it(fs, data_root):
    c = tcl.proposed()
    c.how = meeting_clean.BY_APP
    path = meeting_clean.write_confirmed(fs, data_root, c)
    text = path.read_text(encoding="utf-8")
    assert "as proposed, by Libra: nothing needed the owner" in text
    fs.write_text(path, former(text).replace("by Libra", "by DocRepo"))
    assert meeting_clean.read_confirmed(data_root, tcl.MEETING) == c


@pytest.mark.parametrize("fmt", meeting_file.FORMATS)
def test_a_settled_file_reads_both_in_each_version(env, fmt):
    conn, root, fs = env
    fs.makedirs(root / tree_files.IMPORTS)
    for name, text in (("a", json.dumps({"format": fmt, "digest": "a"})), ("b", former(json.dumps({"format": fmt, "digest": "b"})))):
        fs.write_text(root / tree_files.IMPORTS / f"2026-12-15 0900 T000123 proposals settled {name}.json", text)
    assert meeting_file.is_settled(conn, root, "a") and meeting_file.is_settled(conn, root, "b")


def test_a_settles_undo_reads_both(env):
    conn = env[0]
    m, _ = tmf.kept_debrief(env)
    text, report = tmf.proposals(env, m)
    done: Settled = tmf.settle(env, m, text, report, tmf.choose(report)).undo
    key = meeting_file.UNDO_KEY + done.digest
    db.set_state(conn, key, former(db.get_state(conn, key)))
    assert meeting_file.load_settled(conn, done.digest) == done


def test_a_kept_workspace_reads_both(e):
    g = e.groups()
    g.choice("A2").text = "Reworded"
    meeting_groups.save_workspace(e.conn, "d", g.ws)
    key = meeting_file.WORKSPACE_KEY + "d"
    db.set_state(e.conn, key, former(db.get_state(e.conn, key)))
    assert e.groups(every=False).ws == g.ws


def test_a_kept_records_day_reads_both(w):
    te.to_settled(w)
    kept = meeting_record.records_of(w.model(), w.meeting)[-1]
    path = meeting_steps.transcripts.path_of(w.root, w.meeting, kept.name)
    day, text = meeting_steps.kept_on(w.model(), w.root, w.meeting), path.read_text(encoding="utf-8")
    assert day is not None and "checked by Libra on" in text
    w.fs.write_text(path, text.replace("checked by Libra on", "checked by DocRepo on"))
    assert meeting_steps.kept_on(w.model(), w.root, w.meeting) == day


def test_a_file_retired_under_the_former_name_stays_retired(fs, data_root):
    path = data_root / "old.md"
    line = agent_pack.retired_line("this run has no transcript", AT)
    was = line.replace("Libra", "DocRepo")
    fs.write_text(path, was)
    assert agent_pack.is_retired(path) and not agent_pack.retire(fs, path, "another reason", AT)
    assert path.read_text(encoding="utf-8") == was  # left as it was written
    # a pack's transcript retired then isn't taken for a transcript by its size (``meeting_state``)
    assert len(line.encode("utf-8")) < len(was.encode("utf-8")) <= meeting_state._RETIRED_TURNS


# ---- docs.db ----
def test_what_docs_db_stores_by_the_former_name_is_kept_and_shown_under_the_new_one(sample_root):
    conn, _root, _fs = sample_root
    assert (sent_watch.BY_APP, quick.CREATOR) == ("docrepo", "DocRepo")
    top = quick.parent_id(conn) or quick.ensure_parent(conn, ttf.SETTINGS, AT)
    assert tasks.get_task(conn, top).created_by == "DocRepo"
    m = Model(conn)
    pages = Pages(m, AT.date(), lambda _capture: "")
    for state in (PageState(), PageState(details=True)):
        html = pages.details(m.task(top), state)
        assert "from Libra" in html and "DocRepo" not in html
    assert "DocRepo" not in FilePages(m, AT.date(), AT).task_page(m.task(top))
