"""The progress report's window (release 5.294, the design workspace's ``docs/mods/reports-handover-plan.md``, decisions 1443
to 1445), driven offscreen over the made-up sample data: Make report on Activity with Activity's window, grouping and
People; Progress report… on a task page's More and a work window's; Make this week's report on the weekly review's Done
step; its own window, changed and made again; Copy putting rich text and Markdown on the clipboard and keeping the report
in Reports, never over another; Since the last report offered once one is kept; and Email (decision 1446), a T-mail of
kind ``report`` for one task's report and an untagged email for any other, with Outlook a fake. No window is shown:
``SHOW`` is replaced, and nothing reaches an Outlook. The sample's today is Thursday 8 October 2026. Every name here is made up."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import datetime  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QCoreApplication, QEvent  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtWidgets import QApplication, QComboBox, QPushButton  # noqa: E402

from docrepo import conversations, outlook  # noqa: E402
from docrepo import progress_report as pr  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.ui import progress_report as report_ui  # noqa: E402
from docrepo.ui import work_window  # noqa: E402
from docrepo.ui.browse_window import BrowseWindow  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from docrepo.ui.lists import review as review_list  # noqa: E402

NOW = datetime(2026, 10, 8, 16, 5)
REACTOR = "T000001"


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def shown(monkeypatch):
    """Each report window made, never shown."""
    seen: list[report_ui.ReportWindow] = []
    monkeypatch.setattr(report_ui, "SHOW", seen.append)
    return seen


@pytest.fixture
def browse(qapp, sample_root, shown):
    conn, root, fs = sample_root
    ctx = AppContext(conn, root, fs, Settings(me="P001"), now=lambda: NOW)
    capture = CaptureWindow(ctx)
    w = BrowseWindow(ctx, capture)
    w.show_browse()
    yield w
    for win in list(w.work_windows.values()):
        win.close()
    for d in shown:
        d.deleteLater()
    capture.deleteLater()
    w.deleteLater()


def settle() -> None:
    for _ in range(5):
        QApplication.processEvents()


def command(browse, words: str) -> QPushButton:
    return next(b for b in browse.head.commands() if b.text() == words)


def windows(box: QComboBox) -> list[str]:
    return [box.itemData(i) for i in range(box.count())]


def activity_show(browse) -> QComboBox:
    """Activity's Show, in its Filter panel (a report window's own Show is a child of the browse window too)."""
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)  # the box of an earlier drawing gone
    return [b for b in browse.findChildren(QComboBox) if b.accessibleName() == "Show" and b.findData("week") >= 0
            and not isinstance(b.window(), report_ui.ReportWindow)][-1]


# ---- where it's made (decision 1443) ----
def test_make_report_on_activity_takes_its_window_grouping_and_people(browse, shown):
    browse.set_view("activity")
    browse.act.update({"win": "last", "group": "person", "people": ("P006",)})
    browse.render_list()
    b = command(browse, pr.MAKE)
    assert b.toolTip() == pr.MAKE_TIP
    b.click()
    d = shown[-1]
    assert d.objectName() == "progressReport" and d.windowTitle() == "Progress report: by person"
    assert d.choice() == "last" and d.how == "person" and d.filter.people == ("P006",)
    assert d.markdown.startswith("## Progress report: by person\n\nMon 28 Sep to Sun 4 Oct\n")
    assert browse.act["win"] == "last"  # Activity's own window is left as it was


def test_progress_report_on_a_task_pages_more(browse, shown):
    browse.set_view("tasks")
    browse.go_task(REACTOR)
    more = next(browse.actions_layout.itemAt(i).widget() for i in range(browse.actions_layout.count())
                if browse.actions_layout.itemAt(i).widget().accessibleName() == "More")
    assert pr.NAME in more.toolTip()
    action = next(a for a in more.menu().actions() if a.text() == pr.MENU)
    action.trigger()
    d = shown[-1]
    assert d.scope == REACTOR and d.windowTitle() == "Progress report: Reactor impeller upgrade" and d.choice() == "week"
    assert "### Reactor impeller upgrade" in d.markdown and "New task: Rigging plan" in d.markdown


def test_progress_report_on_a_work_windows_more_opens_over_it(browse, shown):
    win = work_window.open_work_window(browse, REACTOR)
    settle()
    space = win.workspace
    assert pr.NAME in space._more.parent().toolTip()
    space._fill_more()
    action = next(a for a in space._more.actions() if a.text() == pr.MENU)
    action.trigger()
    d = shown[-1]
    assert d.scope == REACTOR and d.parent() is space.host.top()


def test_make_this_weeks_report_on_the_reviews_done_step(browse, shown):
    browse.set_view("review")
    review_list.goto(browse, 6)
    b = next(b for b in browse.filters.findChildren(QPushButton) if b.text() == pr.WEEKLY)
    b.click()
    d = shown[-1]
    assert d.how == "top" and d.choice() == "week" and d.scope is None and d.filter.people == ()
    assert d.markdown.startswith("## Progress report: by project\n\nMon 5 Oct to Thu 8 Oct\n")


# ---- its window (decision 1444) ----
def test_changing_its_window_makes_it_again(browse, shown):
    report_ui.open_report(browse)
    d = shown[-1]
    assert windows(d.show_box) == ["week", "last", "7d", "range"]  # no report kept yet: no Since the last report
    assert not d.from_field.isVisibleTo(d)
    before = d.markdown
    d.show_box.setCurrentIndex(d.show_box.findData("7d"))
    assert d.markdown != before and "Fri 2 Oct to Thu 8 Oct" in d.markdown
    d.show_box.setCurrentIndex(d.show_box.findData("range"))
    assert d.from_field.isVisibleTo(d) and d.from_field.value() == "2026-10-02"  # From and to… starts from what was shown
    d.from_field.set_value("2026-10-06")
    d._dates_edited()
    assert "Tue 6 Oct to Thu 8 Oct" in d.markdown
    assert d.view.toPlainText().startswith("Progress report: by project")


def test_copy_puts_rich_text_and_markdown_and_keeps_it_never_over_another(browse, shown):
    report_ui.open_report(browse)
    d = shown[-1]
    assert d.copy_button.objectName() == "primary" and d.copy_button.isDefault()
    assert [d.sends.itemAt(i).widget().text() for i in range(d.sends.count())] == [pr.EMAIL, "Copy"]  # Email beside Copy (1446)
    d.copy_button.click()
    data = QGuiApplication.clipboard().mimeData()
    assert data.hasHtml() and "<h2>Progress report: by project</h2>" in data.html()
    assert data.text() == d.markdown
    folder = browse.ctx.data_root / pr.REPORTS
    assert [p.name for p in folder.iterdir()] == ["2026-10-08 1605 Progress report by project.md"]
    assert d.said.text() == "Copied; kept in Reports as 2026-10-08 1605 Progress report by project.md."
    assert "since" in windows(d.show_box)  # Since the last report, now that one is kept (decision 1445)
    d.copy_button.click()
    assert sorted(p.name for p in folder.iterdir()) == ["2026-10-08 1605 Progress report by project (2).md",
                                                         "2026-10-08 1605 Progress report by project.md"]


def test_a_report_only_looked_at_isnt_kept(browse, shown):
    report_ui.open_report(browse)
    shown[-1].reject()
    assert not (browse.ctx.data_root / pr.REPORTS).exists()


def test_a_report_that_cant_be_kept_is_still_copied(browse, shown, monkeypatch):
    def refuse(*_a, **_k):
        raise OSError("no room")

    monkeypatch.setattr(pr, "keep", refuse)
    report_ui.open_report(browse)
    d = shown[-1]
    d.copy_button.click()
    assert QGuiApplication.clipboard().mimeData().text() == d.markdown
    assert d.said.text() == "Copied. It couldn't be kept in Reports (OSError)." and d.said.property("error") is True


def test_since_the_last_report_on_activity_once_one_is_kept(browse, shown):
    browse.set_view("activity")
    assert "since" not in windows(activity_show(browse))
    command(browse, pr.MAKE).click()
    shown[-1].copy_button.click()
    browse.render_list()  # as when its window closes: never shown here, it returned before Copy
    assert windows(activity_show(browse)) == ["week", "last", "7d", "since", "range"]
    report_ui.open_report(browse, window=("since", None, None))
    assert shown[-1].choice() == "since" and shown[-1].span() == (NOW.date(), NOW.date())  # kept today: today


# ---- Email (decision 1446), with Outlook a fake ----
@pytest.fixture
def mails(monkeypatch):
    """What reached the fake Outlook: each new email's kind, Subject and words, To and what it was named."""
    seen: list[tuple] = []

    def ask(now, to, subject, words, what="Ask for an update"):
        seen.append(("t-mail", subject, words, tuple(to), what))
        return outlook.AskOpened(outlook.Opened(conversations.new_index(now, bytes(range(16))), "saved", "", ""), False, "editor")

    def filled(subject, words):
        seen.append(("email", subject, words))
        return "editor"

    monkeypatch.setattr(outlook, "ask_t_mail", ask)
    monkeypatch.setattr(outlook, "filled_email", filled)
    monkeypatch.setattr(outlook, "plain_email", lambda: pytest.fail("no plain email"))
    return seen


def t_mails(browse) -> list[tuple]:
    return [tuple(r) for r in browse.conn.execute("SELECT task, kind FROM t_mails ORDER BY id")]


def test_one_tasks_report_emails_as_a_t_mail_of_kind_report(browse, shown, mails):
    before = t_mails(browse)
    report_ui.open_report(browse, scope=REACTOR)
    d = shown[-1]
    assert "T-mail on Reactor impeller upgrade" in d.email_button.toolTip()
    d.email_button.click()
    assert mails == [("t-mail", "Reactor impeller upgrade: progress report, Mon 5 Oct to Thu 8 Oct", d.plain, (), pr.NAME)]
    assert d.plain.startswith("Mon 5 Oct to Thu 8 Oct\n\nReactor impeller upgrade\n") and "<" not in d.plain
    assert t_mails(browse) == [*before, (REACTOR, "report")]
    assert d.said.text() == ("Opened a T-mail on Reactor impeller upgrade in Outlook: fill in To, then send it. Kept in Reports "
                             "as 2026-10-08 1605 Progress report Reactor impeller upgrade.md.")
    assert [p.name for p in (browse.ctx.data_root / pr.REPORTS).iterdir()] == ["2026-10-08 1605 Progress report Reactor impeller upgrade.md"]


def test_a_report_of_one_tasks_block_is_a_t_mail_on_that_task(browse, shown, mails):
    report_ui.open_report(browse, how="top", people=("P006",))
    d = shown[-1]
    assert [b.task for b in d.blocks] == ["T000002"]
    d.email_button.click()
    assert mails[0][:2] == ("t-mail", "Verification walkthrough readiness: progress report, Mon 5 Oct to Thu 8 Oct")
    assert t_mails(browse)[-1] == ("T000002", "report")


def test_any_other_report_emails_untagged_and_kept_nowhere(browse, shown, mails):
    before = t_mails(browse)
    report_ui.open_report(browse)
    d = shown[-1]
    assert "A new email" in d.email_button.toolTip()
    d.email_button.click()
    assert mails == [("email", "Progress report: by project, Mon 5 Oct to Thu 8 Oct", d.plain)]
    assert t_mails(browse) == before  # no T-mail kept
    assert d.said.text() == "Opened a new email in Outlook: fill in To, then send it. Kept in Reports as 2026-10-08 1605 Progress report by project.md."
    assert "since" in windows(d.show_box)


def test_words_outlook_wont_take_go_on_the_clipboard(browse, shown, mails, monkeypatch):
    monkeypatch.setattr(outlook, "filled_email", lambda subject, words: "")
    report_ui.open_report(browse)
    d = shown[-1]
    d.email_button.click()
    assert QGuiApplication.clipboard().mimeData().text() == d.markdown and d.said.property("error") is True
    assert "paste it above your signature" in d.said.text()


def test_an_email_outlook_refuses_is_said_and_nothing_kept(browse, shown, mails, monkeypatch):
    def refuse(subject, words):
        raise outlook.OutlookError("Outlook isn't running.", "connecting", "no Outlook")

    monkeypatch.setattr(outlook, "filled_email", refuse)
    report_ui.open_report(browse)
    d = shown[-1]
    d.email_button.click()
    assert d.said.text() == "Email: Outlook isn't running." and d.said.property("error") is True
    assert not (browse.ctx.data_root / pr.REPORTS).exists()
