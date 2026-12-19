"""A progress report's Email (release 5.294, the design workspace's ``docs/mods/reports-handover-plan.md``, decision 1446),
without Qt: its Subject and plain lines, and Outlook's side with a fake Outlook (``test_ask_update``'s): ``filled_email``
fills only Subject and the words above the signature, and never saves, tags or sends it; a report on one task goes through
``ask_t_mail`` with no To and is tagged as an ask is; the T-mail's kind ``report`` is kept. Every name here is made up."""
from __future__ import annotations

from datetime import date, datetime

import pytest

from docrepo import activity, conversations, outlook
from docrepo import progress_report as pr
from docrepo.model import Model
from test_ask_update import GUID, App, Item

TODAY = date(2026, 10, 8)
WEEK = activity.window("week", TODAY)
NOW = datetime(2026, 10, 8, 16, 5)
WORDS = "Mon 5 Oct to Thu 8 Oct\n\nReactor impeller upgrade\n- New task: Rigging plan"


@pytest.fixture
def made(monkeypatch):
    holder: dict[str, Item] = {}
    monkeypatch.setattr(outlook, "connect", lambda: (App(holder["item"]), "GetActiveObject"))
    return holder


# ---- its words ----
def test_the_subject_for_one_task_and_for_any_other():
    assert pr.subject("Rigging plan", WEEK, TODAY, "Rigging plan") == "Rigging plan: progress report, Mon 5 Oct to Thu 8 Oct"
    assert pr.subject("by project", WEEK, TODAY) == "Progress report: by project, Mon 5 Oct to Thu 8 Oct"


def test_the_words_are_plain_lines_the_heading_left_to_the_subject(sample_conn):
    blocks = pr.make(Model(sample_conn), TODAY, WEEK, "top")
    words = pr.plain(blocks, WEEK, TODAY, "by project")
    lines = words.split("\n")
    assert lines[:3] == ["Mon 5 Oct to Thu 8 Oct", "", "Reactor impeller upgrade"]
    assert "What happened" in lines and "- New task: Rigging plan" in lines
    assert not any(x.startswith(("#", "**", "<")) for x in lines) and "Progress report" not in words
    assert lines[lines.index("What happened") - 1] == ""  # a blank line before each section


# ---- Outlook's side, with a fake Outlook ----
def test_an_untagged_email_fills_subject_and_words_only_and_is_never_saved(made):
    item = made["item"] = Item(on_save=conversations.new_index(NOW, GUID))
    assert outlook.filled_email("Progress report: by project, Mon 5 Oct to Thu 8 Oct", WORDS) == "editor"
    assert item.events == ["display", "words"]  # no To, no save
    assert item.Subject == "Progress report: by project, Mon 5 Oct to Thu 8 Oct"
    assert item.text.startswith("Mon 5 Oct to Thu 8 Oct\r\rReactor impeller upgrade\r- New task: Rigging plan\r") and item.text.endswith("Me\rLead engineer")
    assert item.ConversationIndex == "" and item.PropertyAccessor.props == {}  # given no conversation index: no T-mail


def test_an_untagged_emails_words_outlook_wont_take_leave_it_open(made):
    item = made["item"] = Item(editor_fails=True, html_fails=True)
    assert outlook.filled_email("Progress report: by project", WORDS) == ""
    assert item.events == ["display"] and item.closed == []


def test_an_untagged_email_outlook_wont_show_is_closed_unsaved(made):
    item = made["item"] = Item(display_fails=True)
    with pytest.raises(outlook.OutlookError, match="didn't open the new email"):
        outlook.filled_email("Progress report: by project", WORDS)
    assert item.closed == [outlook.OL_DISCARD] and "save" not in item.events


def test_one_tasks_report_goes_as_an_ask_does_with_no_to(made):
    item = made["item"] = Item(on_save=conversations.new_index(NOW, GUID))
    asked = outlook.ask_t_mail(NOW, (), "Rigging plan: progress report, Mon 5 Oct to Thu 8 Oct", WORDS, what=pr.NAME)
    assert item.events == ["display", "words", "save"] and "to" not in item.events and not asked.to_filled
    assert conversations.key(asked.opened.index) == GUID.hex().upper()


def test_a_report_t_mail_is_kept_as_kind_report(sample_conn):
    kept = conversations.record_t_mail(sample_conn, "T000012", pr.T_MAIL_KIND, "2026-10-08 16:05:00",
                                       conversations.new_index(NOW, GUID), untagged=True)
    assert kept is not None
    row = sample_conn.execute("SELECT task, kind FROM t_mails WHERE id = ?", (kept,)).fetchone()
    assert tuple(row) == ("T000012", "report")
    assert [x.kind for x in Model(sample_conn).t_mails if x.id == kept] == ["report"]


def test_the_untagged_email_saves_sends_tags_and_reads_nothing_in_the_source():
    """Decision 1446, in the source: ``filled_email`` writes its Subject and, through ``put_words_first``, its words, and
    nothing else: no Save, Send, To, recipients or conversation index; and the one Send in DocRepo is still Log
    progress's (``test_ask_update``'s scan)."""
    import ast
    from pathlib import Path

    text = (Path(outlook.__file__)).read_text(encoding="utf-8")
    node = next(f for f in ast.walk(ast.parse(text)) if isinstance(f, ast.FunctionDef) and f.name == "filled_email")
    body = ast.get_source_segment(text, node) or ""
    assert "item.Subject = subject" in body and "put_words_first(item, words)" in body
    for word in (".Save(", ".Send(", "PropertyAccessor", ".To", "Recipients", "index_of", "give_index", "where_kept"):
        assert word not in body, word
