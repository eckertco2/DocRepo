"""The Agent action window, offscreen (release 5.318; the design workspace's ``docs/mods/agent-action-plan.md``, decisions
1549 to 1562): where the command is and where it isn't, the window opening on the kind used last, Ask Copilot writing the
run file and copying the command, a draft noticed and shown, a stopped one showing the check's words and none of its own,
Open in Outlook filling the new email and keeping a T-mail, Save to the task saving one Word file, and a restart keeping
it all. What's asked, checked and kept is ``test_task_action.py``'s. Outlook is faked and no window is shown: nothing is
opened, started or sent. Every name here is made up."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import types  # noqa: E402
from datetime import datetime  # noqa: E402
from pathlib import Path  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QEvent, Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication, QKeyEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QMenu  # noqa: E402
import test_task_action as tt  # noqa: E402

from docrepo import agent_files, conversations, outlook  # noqa: E402
from docrepo import task_action as ta  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.ui import agent_action, keymap  # noqa: E402
from docrepo.ui import task_tile as tile_ui  # noqa: E402
from docrepo.ui import workspace as workspace_ui  # noqa: E402
from docrepo.ui.browse_window import BrowseWindow  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.meeting_email import WordsView  # noqa: E402

NOW = datetime(2026, 12, 27, 7, 42)
PROJECT, INSTALL, PLAN = tt.PROJECT, tt.INSTALL, tt.PLAN
COLLECTION, DISCARDED, CLOSED = "T000016", "T000017", "T000007"
STOPPED_WORDS = "The stopped draft's own words"


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


class Shown(list):
    """The windows made, and what Open in VS Code would have started."""

    def __init__(self) -> None:
        super().__init__()
        self.started: list[str] = []


@pytest.fixture
def shown(monkeypatch):
    """Each Agent action window made, never shown; and nothing started for Open in VS Code."""
    seen = Shown()
    monkeypatch.setattr(agent_action, "SHOW", lambda win: None if win in seen else seen.append(win))
    monkeypatch.setattr(agent_action, "STARTER", seen.started.append)
    return seen


@pytest.fixture
def b(qapp, sample_root, tmp_path, shown):
    """The browse window on the sample root, with a made-up Copilot's folder; ``b.s`` is what the answer's helper reads."""
    conn, root, fs = sample_root
    folder = tmp_path / "Copilot"
    folder.mkdir()
    ctx = AppContext(conn, root, fs, Settings(me="P001", copilot_folder=str(folder)), now=lambda: NOW)
    capture = CaptureWindow(ctx)
    w = BrowseWindow(ctx, capture)
    w.show_browse()
    w.s = types.SimpleNamespace(root=root, folder=folder)
    yield w
    for win in list(w.work_windows.values()):
        win.close()
    for d in shown:
        d.close()
        d.deleteLater()
    capture.deleteLater()
    w.deleteLater()


@pytest.fixture
def fake_outlook(monkeypatch):
    """Outlook faked: each new email it was asked to open, with a conversation index of its own."""
    fake = types.SimpleNamespace(calls=[], sent=[])

    def ask(now, to, subject, words, what="Ask for an update", cc=(), attach=(), html="", page=None):
        fake.calls.append(dict(to=list(to), cc=list(cc), subject=subject, words=words, what=what, html=html, attach=list(attach)))
        index = conversations.new_index(now, bytes([len(fake.calls)] * 16))
        return outlook.AskOpened(outlook.Opened(index, "saved"), bool(to), "editor", bool(cc), (), (), object(), formatted=bool(html))

    monkeypatch.setattr(outlook, "ask_t_mail", ask)
    monkeypatch.setattr(outlook, "send_draft", lambda draft: fake.sent.append(draft), raising=False)
    return fake


def settle() -> None:
    for _ in range(5):
        QApplication.processEvents()


def labels(menu: QMenu) -> list[str]:
    return [a.text().split("\t")[0] for a in menu.actions() if not a.isSeparator()]


def line(menu: QMenu):
    return next((a for a in menu.actions() if a.text().startswith(ta.MENU)), None)


def texts(win) -> list[str]:
    """Every label's words in the window that would be drawn, top to bottom as made."""
    return [x.text() for x in win.findChildren(QLabel) if x.isVisibleTo(win) and x.text()]


def window(b, task: str = PLAN) -> agent_action.ActionWindow:
    win = agent_action.for_task(b, task)
    assert win is not None
    settle()
    return win


def asked(b, task: str = PLAN, **to) -> agent_action.ActionWindow:
    win = window(b, task)
    if to:
        win.change(**to)
    win.ask_button.click()
    settle()
    return win


def answered(b, win, change=None, raw: str | None = None) -> Path:
    """The agent's answer dropped into Copilot's folder, and looked at twice, as two ticks of the window's timer."""
    path = tt.answer(b.s, win.action, change, raw=raw)
    win.tick()
    win.tick()
    settle()
    return path


def more_of(b) -> QMenu:
    return next(b.actions_layout.itemAt(i).widget() for i in range(b.actions_layout.count())
                if b.actions_layout.itemAt(i).widget().accessibleName() == "More").menu()


def put_aside(b) -> None:
    """A collection and a discarded task, as the lists would have them."""
    b.conn.execute("UPDATE tasks SET collection = 1 WHERE id = ?", (COLLECTION,))
    b.conn.execute("UPDATE tasks SET discarded = 1 WHERE id = ?", (DISCARDED,))
    b.conn.commit()
    b.refresh()


# ---- where it's offered (decision 1550) ----
def test_agent_action_is_on_the_tiles_menu_with_g_and_opens_the_tasks_window(b, shown):
    menu = tile_ui.tile_menu(b, PLAN, None)
    a = line(menu)
    assert a.text() == f"{ta.MENU}\tG" and a.toolTip() == ta.TIP
    words = labels(menu)
    assert words.index(ta.MENU) == words.index("Ask for an update") + 1  # under it, on a task someone else is on
    b.conn.execute("DELETE FROM task_people WHERE task = ? AND person != 'P001'", (INSTALL,))
    b.conn.commit()
    mine = labels(tile_ui.tile_menu(b, INSTALL, None))  # the owner's own: no ask, and the action all the same
    assert "Ask for an update" not in mine and mine.index(ta.MENU) == mine.index("Add to") + 1
    a.trigger()
    assert [w.task for w in shown] == [PLAN] and shown[0].windowTitle() == "Copilot · Agent action · Draft monitoring plan"
    assert agent_action.for_task(b, PLAN) is shown[0] and len(shown) == 1  # one a task: asked for again, the same window
    assert agent_action.for_task(b, INSTALL) is not shown[0]


def test_it_is_on_the_task_pages_more_and_in_the_palette(b, shown):
    b.set_view("tasks")
    b.go_task(PLAN)
    a = line(more_of(b))
    assert a is not None and a.text().split("\t")[-1] == "G"
    a.trigger()
    assert [w.task for w in shown] == [PLAN]
    command = next(c for c in b.palette_commands() if c.name == ta.NAME)
    assert (command.group, command.key) == ("Task", "G")
    b.go_task(INSTALL)
    next(c for c in b.palette_commands() if c.name == ta.NAME).run()
    assert [w.task for w in shown] == [PLAN, INSTALL]


def test_it_is_on_the_work_windows_bar_and_its_more(b, shown):
    workspace_ui.open_workspace(b, PLAN)
    settle()
    w = workspace_ui.opened(b)
    assert not w.agents.isHidden() and w.buttons["agent"].text() == ta.NAME and "(G)" in w.buttons["agent"].toolTip()
    w.buttons["agent"].click()
    assert [x.task for x in shown] == [PLAN]
    w._fill_more()
    a = line(w._more)
    assert a is not None and labels(w._more).index(ta.MENU) == labels(w._more).index("Handover folder…") + 1
    shown[0].close()
    a.trigger()
    assert len(shown) == 1 and agent_action.windows(b)[PLAN] is shown[0]


def test_g_opens_it_wherever_m_opens_a_discussion(b, shown):
    b.set_view("tasks")
    b.go_task(PLAN)
    b.capture_for_selected("agent")  # what the browse window's G does on its selection
    assert [w.task for w in shown] == [PLAN]
    workspace_ui.open_workspace(b, INSTALL)
    settle()
    work = workspace_ui.opened(b).window()
    work.letter("agent")  # the work window's G, on its own task
    assert [w.task for w in shown] == [PLAN, INSTALL]
    from docrepo.ui import work_window

    assert ("G", "agent") in work_window.LETTERS
    assert dict(keymap.PANEL_KEYS)["G"].startswith("Agent action") and "G" in keymap.WORK_WINDOW_KEYS[0][0]
    assert any(k == "G" and name == "Agent action" for k, name, *_ in keymap.KEY_MAP)


def test_it_hides_itself_on_a_discarded_task_and_a_collection(b, shown):
    put_aside(b)
    assert line(tile_ui.tile_menu(b, COLLECTION, None)) is None and tile_ui.tile_menu(b, DISCARDED, None) is None
    menu = QMenu()
    agent_action.add_menu(b, COLLECTION, menu)
    agent_action.add_menu(b, DISCARDED, menu)
    agent_action.add_menu(b, "T999999", menu)
    assert menu.isEmpty()
    b.set_view("tasks")
    b.go_task(COLLECTION)
    assert line(more_of(b)) is None and not [c for c in b.palette_commands() if c.name == ta.NAME]
    assert agent_action.for_task(b, COLLECTION) is None and agent_action.for_task(b, DISCARDED) is None and not shown
    assert b.model().tasks[CLOSED].state == "Closed" and line(tile_ui.tile_menu(b, CLOSED, None)) is not None  # a closed task keeps it


# ---- the window (decisions 1551 to 1553) ----
def test_the_window_starts_as_an_email_to_the_tasks_lead_with_its_prompt_written(b):
    win = window(b)
    assert win.title_label.text() == "Draft monitoring plan" and win.under_label.text() == f"{PLAN} · in Reactor impeller upgrade"
    assert win.kind.buttons[ta.EMAIL].isChecked() and [x.text() for x in win.kind.buttons.values()] == [
        "An email", "A document", "An answer in the chat"]
    assert win.to.values() == ["P002"] and win.prompt.toPlainText() == "Write an email to Priya about this task."
    assert win.reads.buttons[ta.SEARCH].isChecked() and win.ticks["search-project"].isChecked()
    assert win.ask_button.isEnabled() and win.state_label.text() == "Not asked" and win.copy_button is None
    assert not win.isModal() and win.windowFlags() & Qt.WindowType.Window


def test_a_choice_changes_the_prompt_while_its_untouched_and_is_kept_at_once(b):
    win = window(b)
    win.kind.buttons[ta.DOCUMENT].click()
    assert win.prompt.toPlainText() == "Write a document about this task." and win.to_box.isHidden()
    win.kind.buttons[ta.EMAIL].click()
    win.prompt.setPlainText("Ask Priya for the draft plan by Thursday.")
    win.kind.buttons[ta.ANSWER].click()  # typed a moment ago: kept with the choice, never lost to it
    kept = ta.kept(b.conn, PLAN)
    assert (kept.kind, kept.prompt) == (ta.ANSWER, "Ask Priya for the draft plan by Thursday.")
    assert win.prompt.toPlainText() == kept.prompt


def test_the_window_opens_on_the_kind_used_last(b):
    window(b).kind.buttons[ta.DOCUMENT].click()
    other = window(b, INSTALL)
    assert other.kind.buttons[ta.DOCUMENT].isChecked() and other.prompt.toPlainText() == "Write a document about this task."
    assert other.to_box.isHidden()


def test_an_email_needs_someone_and_says_so_and_one_with_no_address_says_that(b):
    win = window(b, INSTALL)  # led by the owner: no one picked yet
    assert win.to.values() == [] and not win.ask_button.isEnabled() and win.needs.text() == ta.NO_ONE
    win.change(to="P006")  # Todd, who has no address in People
    assert win.ask_button.isEnabled() and win.needs.isHidden()
    assert win.to_note.text() == ta.NO_ADDRESS.format(name="Todd") and not win.to_note.isHidden()
    win.change(to="P003")
    assert win.to_note.isHidden() and win.prompt.toPlainText() == "Write an email to Tom about this task."


def test_only_what_i_tick_lists_the_tasks_own_things_and_keeps_each_tick(b):
    win = window(b, PROJECT)
    win.reads.buttons[ta.TICKS].click()
    things = ta.things(b.model(), b.ctx.data_root, PROJECT)
    assert things.files and things.emails
    assert list(win.ticks) == ["page", *(x.key for x in things.files), *(x.key for x in things.emails)]  # itself a project
    assert win.ticks["page"].isChecked() and not win.ticks["page"].box.isEnabled()
    win.ticks[things.files[0].key].setChecked(True)
    win.ticks[things.emails[0].key].setChecked(True)
    assert ta.kept(b.conn, PROJECT).ticked == [things.files[0].key, things.emails[0].key]
    win.ticks[things.files[0].key].setChecked(False)
    assert ta.kept(b.conn, PROJECT).ticked == [things.emails[0].key]
    under = window(b, INSTALL)
    under.reads.buttons[ta.TICKS].click()
    assert ta.PROJECT in under.ticks and under.ticks[ta.PROJECT].text().endswith("Reactor impeller upgrade")


# ---- Ask Copilot (decisions 1554 and 1561) ----
def test_ask_copilot_writes_the_run_file_and_puts_the_command_on_the_clipboard(b, shown):
    win = asked(b, prompt="Ask Priya for the draft plan by Thursday.")
    text = ta.run_path(b.ctx.data_root, PLAN).read_text(encoding="utf-8")
    assert "> Ask Priya for the draft plan by Thursday." in text and ta.kept(b.conn, PLAN).asks == 1
    assert QGuiApplication.clipboard().text() == "/task-action T000011" == win.command
    assert win.state_label.text() == "Waiting for Copilot" and win.said_words == (
        f"/task-action T000011 is copied. {agent_action.PASTE}", False)
    assert agent_action.SEND_LEAD in texts(win) and ta.fallback_words(PLAN) in texts(win)
    QGuiApplication.clipboard().setText("")
    win.copy_button.click()
    assert QGuiApplication.clipboard().text() == "/task-action T000011"
    win.code_button.click()  # the data root's workspace isn't written in this root: said, and nothing started
    assert shown.started == [] and win.said_words[1] and agent_action.MISSING in win.said_words[0]
    b.ctx.fs.write_text(agent_files.workspace_file(b.ctx.data_root), "{}")
    win.code_button.click()
    assert shown.started == [str(agent_files.workspace_file(b.ctx.data_root))] and win.said_words == ("Opening VS Code.", False)


def press(win, key, mods=Qt.KeyboardModifier.NoModifier) -> None:
    """A key as the window itself gets it (sent through the application, the browse window's own F5 would take it here,
    where no window is the active one)."""
    win.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, key, mods))


def test_ctrl_enter_asks_f5_reads_and_esc_closes(b):
    win = window(b)
    press(win, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
    assert win.standing.state == ta.WAITING
    tt.answer(b.s, win.action)
    press(win, Qt.Key.Key_F5)
    assert win.standing.state == ta.READY
    closed = []
    win.close = lambda: closed.append(True)
    press(win, Qt.Key.Key_Escape)
    assert closed == [True]


def test_an_answer_in_the_chat_is_asked_with_nothing_to_come_back(b):
    win = asked(b, kind=ta.ANSWER)
    assert win.state_label.text() == "Asked. The answer is in VS Code's chat." and win.copy_button is not None
    assert win.go is None and win.words is None and agent_action.ITSELF not in texts(win)


# ---- the draft (decisions 1552 and 1557) ----
def test_a_good_answer_file_shows_the_draft_once_two_looks_agree(b):
    win = asked(b)
    tt.answer(b.s, win.action)
    win.tick()  # the file is new: it waits a look, so a half-written file isn't read
    assert win.standing.state == ta.WAITING and win.words is None
    win.tick()
    assert win.standing.state == ta.READY and win.state_label.text() == "Draft ready"
    said = texts(win)
    assert "To Priya Shah" in said and "The monitoring plan" in said and "· C000004, the task's note" in said
    assert "Asked Priya for the monitoring plan" in said and "None." in said
    assert isinstance(win.words, WordsView) and "Could you send the plan by Thursday?" in win.words.toPlainText()
    assert "**" not in win.words.toPlainText()  # its few marks drawn, as the run card draws them
    assert win.go.text() == "Open in Outlook" and win.again.text() == "Ask again"
    QGuiApplication.clipboard().setText("")
    win.line_copy.click()
    assert QGuiApplication.clipboard().text() == "Asked Priya for the monitoring plan"
    assert line(tile_ui.tile_menu(b, PLAN, None)).text() == f"{ta.MENU_READY}\tG"  # the menu's line says so


def test_a_choice_made_as_the_draft_lands_doesnt_swallow_it(b):
    """A choice keeps the action, which is one of the things the looks compare: only that is taken as seen (after a
    separate review), so a file that landed a moment before is still read at the next two looks."""
    win = asked(b)
    tt.answer(b.s, win.action)
    win.tick()  # the first look: the file is new, so it waits one
    win.change(project=not win.action.project)  # ticked just then
    assert win.standing.state == ta.WAITING
    win.tick()
    win.tick()
    assert win.standing.state == ta.READY and win.state_label.text() == "Draft ready"


def test_a_stopped_draft_shows_the_checks_words_and_none_of_its_own(b):
    win = asked(b)

    def spoil(d):
        d["words"], d["to"] = f"{STOPPED_WORDS}, with someone@example.com in them.", ["P003"]

    answered(b, win, spoil)
    assert win.standing.state == ta.STOPPED and win.state_label.text() == "Draft can't be used"
    said = "\n".join(texts(win))
    assert "This draft can't be used, so none of its words are shown" in said
    for code in win.standing.report.problems:
        assert ta.code_words(code) in said
    assert len(win.standing.report.problems) >= 2 and STOPPED_WORDS not in said and "someone@example.com" not in said
    assert win.words is None and win.go is None and win.copy_button is not None  # the command again, to ask for another


def test_a_file_for_another_ask_is_waited_past(b):
    win = asked(b)
    answered(b, win, lambda d: d.update(asked="an older ask"))
    assert win.standing.state == ta.WAITING and ta.OTHER_ASK in texts(win) and win.words is None


def test_ask_again_replaces_the_ask_and_waits_for_a_new_draft(b):
    win = asked(b)
    answered(b, win)
    first = win.action.run["digest"]
    win.prompt.setPlainText("Shorter, and ask for Friday.")
    win.again.click()
    settle()
    assert win.action.asks == 2 and win.action.run["digest"] != first and win.standing.state == ta.WAITING
    assert "> Shorter, and ask for Friday." in ta.run_path(b.ctx.data_root, PLAN).read_text(encoding="utf-8")


# ---- Open in Outlook (decision 1558) ----
def test_open_in_outlook_fills_the_new_email_and_keeps_a_t_mail_on_the_task(b, fake_outlook):
    win = asked(b)
    answered(b, win)
    win.go.click()
    settle()
    assert len(fake_outlook.calls) == 1 and not fake_outlook.sent
    call = fake_outlook.calls[0]
    assert call["to"] == [b.model().people["P002"].email] and call["cc"] == [] and call["attach"] == []
    assert call["subject"] == "The monitoring plan" and call["what"] == ta.WHAT
    assert "Could you send the plan by Thursday?" in call["words"] and "<b>the plan</b>" in call["html"]
    rows = b.conn.execute("SELECT task, kind, capture FROM t_mails").fetchall()
    assert [(r["task"], r["kind"], r["capture"]) for r in rows] == [(PLAN, "new", None)]
    assert not b.conn.execute("SELECT 1 FROM waits WHERE task = ?", (PLAN,)).fetchall()  # no wait, and nothing logged
    assert win.standing.state == ta.OPENED and win.state_label.text().startswith("Opened in Outlook on 2026-12-27 at 07:42.")
    assert win.go is None and win.again is not None and win.words is not None  # shown as it was, not offered again
    assert win.said_words == (f"Opened the email from {PLAN} in Outlook. Nothing is sent from here.", False)
    kept = list((b.ctx.data_root / "Imports").glob(f"* {PLAN} action.json"))
    assert len(kept) == 1
    assert line(tile_ui.tile_menu(b, PLAN, None)).text() == f"{ta.MENU}\tG"  # used: the menu's line is plain again


def test_the_email_it_opened_is_one_log_progress_never_sends(b, fake_outlook):
    """It's kept among the emails DocRepo opened, with no one kept to send it to: found from Log progress's hotkey, it's
    logged and brought to the front, never sent by Enter (``ui/log_progress``'s ``no_send``; after a separate review)."""
    from docrepo import progress
    from docrepo import request_pass as rp

    win = asked(b)
    answered(b, win)
    win.go.click()
    settle()
    [kept] = rp.request_mails(b.conn)
    t_mail = b.conn.execute("SELECT id FROM t_mails").fetchone()["id"]
    assert kept["task"] == PLAN and kept["meeting"] == "" and kept["t_mail"] == t_mail and kept["to"] == [] and kept["cc"] == []
    assert kept["subject"] == "The monitoring plan" and kept["index"]
    draft = progress.Email("The monitoring plan, changed in Outlook", index=kept["index"])
    assert rp.is_request_email(b.conn, draft) and rp.found_request(b.conn, b.model(), None, draft) is None
    assert not rp.is_request_email(b.conn, progress.Email("Another email", index="01" * 22))


def test_a_task_discarded_while_its_window_is_open_opens_nothing(b, fake_outlook):
    win = asked(b)
    answered(b, win)
    b.conn.execute("UPDATE tasks SET discarded = 1 WHERE id = ?", (PLAN,))
    b.conn.commit()
    b.refresh()
    win.open_in_outlook()
    settle()
    assert not fake_outlook.calls and not b.conn.execute("SELECT 1 FROM t_mails").fetchall()
    assert win.said_words[1] is True


def test_a_draft_written_again_since_it_was_read_opens_nothing(b, fake_outlook):
    win = asked(b)
    answered(b, win)
    tt.answer(b.s, win.action, lambda d: d.update(subject="Another subject"), after=120)  # written again, not yet looked at
    win.go.click()
    settle()
    assert fake_outlook.calls == [] and win.said_words[1] and "wrote the draft again" in win.said_words[0]
    assert win.standing.state == ta.READY and "Another subject" in texts(win)  # shown as it is now
    assert not b.conn.execute("SELECT 1 FROM t_mails").fetchall()


def test_outlook_refusing_says_so_and_marks_nothing(b, monkeypatch):
    win = asked(b)
    answered(b, win)

    def refuse(*_a, **_k):
        raise outlook.OutlookError("Outlook isn't running.")

    monkeypatch.setattr(outlook, "ask_t_mail", refuse)
    win.go.click()
    assert win.said_words == (f"{ta.WHAT}: Outlook isn't running.", True) and win.standing.state == ta.READY
    assert not b.conn.execute("SELECT 1 FROM t_mails").fetchall()


# ---- Save to the task (decision 1559) ----
def test_save_to_the_task_saves_one_word_file_and_its_record(b):
    win = asked(b, kind=ta.DOCUMENT)
    answered(b, win)
    assert win.go.text() == "Save to the task" and "Monitoring plan: where it stands" in texts(win) and win.line_copy is None
    before = len(b.model().documents)
    win.go.click()
    settle()
    files = [p.name for p in (b.ctx.data_root / "Tasks" / PLAN / "Files").iterdir() if p.is_file()]
    assert files == ["Monitoring plan- where it stands.docx"]
    m = b.model()
    doc = m.documents[win.action.done["document"]]
    assert len(m.documents) == before + 1 and (doc.name, doc.description) == (files[0], ta.DESCRIPTION)
    assert win.standing.state == ta.SAVED and win.go is None
    assert win.state_label.text() == f"Saved to the task on 2026-12-27 at 07:42, as {files[0]}."
    assert win.said_words == (f"Saved {files[0]} on {PLAN}.", False)
    assert len(list((b.ctx.data_root / "Imports").glob(f"* {PLAN} action.json"))) == 1


# ---- a restart, and a meeting's card (decisions 1552 and 1556) ----
def test_a_restart_keeps_the_windows_state(b, shown):
    win = asked(b, kind=ta.DOCUMENT, prompt="Write up where the plan stands.", reads=ta.TICKS, ticked=[ta.PROJECT])
    answered(b, win)
    win.close()
    agent_action.windows(b).clear()  # DocRepo started again: the window made afresh, from docs.db and the files
    again = window(b)
    assert again is not win and again.kind.buttons[ta.DOCUMENT].isChecked() and again.reads.buttons[ta.TICKS].isChecked()
    assert again.prompt.toPlainText() == "Write up where the plan stands." and again.ticks[ta.PROJECT].isChecked()
    assert again.standing.state == ta.READY and again.go.text() == "Save to the task"
    assert "Monitoring plan: where it stands" in texts(again)


def test_a_window_opened_again_reads_copilots_folder_as_it_is_now(b):
    win = asked(b)
    win.close()
    tt.answer(b.s, win.action)
    assert window(b) is win and win.standing.state == ta.READY  # no tick needed: read as it comes back


def test_the_line_about_a_meetings_card_shows_only_with_one(b):
    win = window(b)
    assert win.shared.isHidden()
    from docrepo import meeting_runs as mr

    mr.save_card(b.conn, mr.Card("T000010", "settled", PLAN))
    win.reread()
    assert not win.shared.isHidden() and win.shared.text() == ta.SHARED_FILE
    win.kind.buttons[ta.ANSWER].click()  # nothing comes back for an answer, so there's no file to share
    assert win.shared.isHidden()


def test_the_line_about_a_meetings_summary_shows_on_a_meeting_whose_summary_is_asked(b, monkeypatch):
    win = window(b)
    win.kind.buttons[ta.DOCUMENT].click()
    assert win.shared.isHidden()
    monkeypatch.setattr(ta, "shared_words", lambda conn, task: ta.SHARED_SUMMARY)  # as ``test_task_action`` makes one
    win.reread()
    assert not win.shared.isHidden() and win.shared.text() == ta.SHARED_SUMMARY
