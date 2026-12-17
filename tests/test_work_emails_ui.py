"""The work window's Emails page (release 5.277, the design workspace's ``docs/mods/file-navigation-plan.md``, release C,
decisions 1327 to 1332), driven offscreen over the sample data with a fake Outlook: the conversations two lines each and
their order, kept; a conversation opened as a tree under its row; the reading pane; every key; a gap's row and Find in
Outlook; a ``conv:`` link from At hand opening the page, and Alt+Left back; the list's width, kept. Every email, name and
address here is made up."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import datetime, timedelta  # noqa: E402
from types import SimpleNamespace  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QEvent, QPoint, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from docrepo import conversations, db, msg, outlook  # noqa: E402
from docrepo import email_threads as et  # noqa: E402
from docrepo import email_conversations as ec  # noqa: E402
from docrepo.config import Settings  # noqa: E402
from docrepo.save import CaptureDraft, email_rows, save_capture  # noqa: E402
from docrepo.ui import t_mails, work_emails, work_files, work_window  # noqa: E402
from docrepo.ui.browse_window import BrowseWindow  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402
from files_example import make_files  # noqa: E402
from msg_builder import FakeEmail, build  # noqa: E402
from workspace_example import AT  # noqa: E402

SEAL = bytes.fromhex("0F1E2D3C4B5A69788796A5B4C3D2E1F0")
REV_B = bytes.fromhex("11111111222222223333333344444444")
SKETCH = bytes.fromhex("AAAAAAAABBBBBBBBCCCCCCCCDDDDDDDD")
START = datetime(2026, 10, 1, 9, 0)


def level(after: datetime, start: datetime = START, n: int = 0) -> bytes:
    """A response level sent at ``after``: its time since the header's, from bit 18 up (code 0)."""
    ticks = int((after.astimezone() - start.astimezone()) / timedelta(microseconds=1)) * 10
    return ((ticks >> 18) & 0x7FFFFFFF).to_bytes(4, "big") + bytes([n])


def index(guid: bytes, *levels: bytes, start: datetime = START) -> bytes:
    return bytes.fromhex(conversations.new_index(start, guid)) + b"".join(levels)


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def setup(qapp, sample_root, monkeypatch):
    """Two made-up conversations on Crane, beside the Weld map that's on Rig: the seal flush plan's review, which forks
    (You and Lee Chen each answer Dana Ortiz; Sam Patel answers you, Dana answers Lee, then Dana's rev B under a new subject
    joins by In-Reply-To), and a tie-in sketch with an email DocRepo doesn't hold between Tom Becker's two."""
    conn, root, fs = sample_root
    files = make_files(conn, root, fs)
    settings = Settings(me="P001")  # the sample's owner, named "Me"
    n = [0]

    def mail(sender, at, guid, *levels, to="Me; Lee Chen; Sam Patel", mid="", irt=None, subject="Seal flush plan review",
             body="See the plan.", start=START):
        n[0] += 1
        e = msg.read(build(FakeEmail(subject=subject, sender=sender, to=to, body=body, sent=at.astimezone(),
                                     conversation_index=index(guid, *levels, start=start), message_id=mid or f"<m{n[0]}@example.com>",
                                     in_reply_to=irt)))
        e.entry_id, e.store_id = f"E{n[0]}", "S1"
        r = save_capture(conn, root, fs, settings, CaptureDraft(content="", task=files.work.crane, files=email_rows(e)[:1]), at + timedelta(minutes=5))
        assert r.capture_id
        return r.capture_id

    a, b = level(datetime(2026, 10, 1, 11, 40)), level(datetime(2026, 10, 1, 12, 20))
    mail("Dana Ortiz", START, SEAL, body="Attached is the seal flush plan for review.", mid="<sf1@example.com>")
    mail("Me", datetime(2026, 10, 1, 11, 40), SEAL, a, body="Looks fine apart from the cooler size.")
    mail("Lee Chen", datetime(2026, 10, 1, 12, 20), SEAL, b, body="The cooler in section 4 is undersized.")
    mail("Sam Patel", datetime(2026, 10, 2, 7, 50), SEAL, a, level(datetime(2026, 10, 2, 7, 50)), to="Dana Ortiz; Lee Chen",
         body="Procurement can hold the order.")
    mail("Dana Ortiz", datetime(2026, 10, 2, 8, 30), SEAL, b, level(datetime(2026, 10, 2, 8, 30)), mid="<sf5@example.com>",
         body="Agreed on the 2 kW unit.")
    rev_b = mail("Dana Ortiz", datetime(2026, 10, 5, 16, 20), REV_B, mid="<sf6@example.com>", irt="<sf5@example.com>",
                 subject="Seal flush plan rev B", body="Rev B attached, with the 2 kW cooler. Please approve by Wednesday.",
                 start=datetime(2026, 10, 5, 16, 20))
    s2 = datetime(2026, 10, 1, 9, 30)
    mail("Tom Becker", s2, SKETCH, subject="Tie-in sketch 1062", to="Dana Ortiz", body="The sketch for tie-in 1062.", start=s2)
    tom2 = mail("Tom Becker", datetime(2026, 10, 9, 8, 0), SKETCH, level(datetime(2026, 10, 1, 15, 20), s2),
                level(datetime(2026, 10, 9, 8, 0), s2), subject="RE: Tie-in sketch 1062", to="Dana Ortiz", body="Moved the valve.", start=s2)
    ctx = AppContext(conn, root, fs, settings, now=lambda: AT)
    capture = CaptureWindow(ctx)
    browse = BrowseWindow(ctx, capture)
    browse.confirm = lambda title, text: True
    browse.show_browse()
    browse.resize(1500, 900)
    monkeypatch.setattr(work_files, "STARTER", lambda _p: None)
    shown: list[tuple[str, str]] = []
    monkeypatch.setattr(outlook, "show_email", lambda entry, store: shown.append((entry, store)) or True)
    browse.shown = shown
    yield browse, files, rev_b, tom2
    for win in list(browse.work_windows.values()):
        win.close()
    capture.deleteLater()
    browse.deleteLater()


def settle() -> None:
    for _ in range(5):
        QApplication.processEvents()


def emails_of(browse, task_id: str):
    win = work_window.open_work_window(browse, task_id)
    settle()
    w = win.workspace
    w.show_page("emails")
    settle()
    return w, w.emails


def key(widget, k, text: str = "", mods=Qt.KeyboardModifier.NoModifier) -> None:
    QApplication.sendEvent(widget, QKeyEvent(QEvent.Type.KeyPress, k, mods, text))
    settle()


def conv_rows(page) -> list[str]:
    return [r.title for r in page.list.rows if r.kind == "conv"]


def chosen(page) -> work_emails.Row:
    return page.list.rows[page.list.current()]


def open_(page, subject: str) -> None:
    page.list.choose(next(i for i, r in enumerate(page.list.rows) if r.kind == "conv" and r.title == subject))
    key(page.list, Qt.Key.Key_Return)


def tree(page) -> list[tuple[str, int, int]]:
    return [(r.title if r.kind == "email" else r.words, r.tree_line.level, r.tree_line.lane) for r in page.list.rows if r.kind in ("email", "gap")]


# ---- the list (decisions 1328 and 1331) ----
def test_the_conversations_two_lines_each_your_turn_first(setup):
    browse, f, _rev_b, _tom2 = setup
    _w, page = emails_of(browse, f.work.crane)
    assert conv_rows(page) == ["Seal flush plan review", "Weld map", "Tie-in sketch 1062"]  # your turn first, then the newest
    seal = page.list.rows[0]
    assert seal.turn and seal.when == "5 Oct"
    assert seal.words == "Dana, you, Lee and Sam · 6 emails · 2 branches · your turn on Lee's"
    tom = next(r for r in page.list.rows if r.title == "Tie-in sketch 1062")
    assert not tom.turn and tom.words == "Tom Becker · 2 emails"  # he wrote to Dana, not to you
    assert page.order_button.text() == "Your turn first"
    page.set_order("newest")
    assert conv_rows(page) == ["Tie-in sketch 1062", "Seal flush plan review", "Weld map"]
    assert db.get_state(browse.conn, work_emails.ORDER_KEY) == "newest"  # kept for every work window
    page.filter.setText("sketch")
    assert conv_rows(page) == ["Tie-in sketch 1062"]
    key(page.filter, Qt.Key.Key_Escape)  # Esc clears the filter first
    assert page.filter.text() == "" and len(conv_rows(page)) == 3


def test_the_orders_words_follow_settings_me_and_keeping_it_doesnt_reload(setup):
    browse, f, _rev_b, _tom2 = setup
    w, page = emails_of(browse, f.work.crane)
    page.set_order("turn")
    model = browse.model()
    page.set_order("newest")
    page.set_order("turn")
    assert browse.model() is model  # kept as the window's state: no reload of every table
    assert page.order_button.text() == "Your turn first"
    browse.ctx.settings.me = None
    w.render()
    settle()
    assert page.order_button.text() == "Newest first"  # said again as the list is drawn


def test_the_order_is_newest_first_and_says_why_with_no_owner(setup):
    browse, f, _rev_b, _tom2 = setup
    browse.ctx.settings.me = None
    _w, page = emails_of(browse, f.work.crane)
    assert page.order_button.text() == "Newest first" and conv_rows(page)[0] == "Tie-in sketch 1062"
    assert not any(r.turn for r in page.list.rows)
    page._fill_order()
    acts = {a.text(): a.isEnabled() for a in page.order_button.menu().actions() if not a.isSeparator()}
    assert acts == {"Your turn first": False, "Newest first": True, work_emails.NO_OWNER: False}


def test_an_empty_page_says_where_emails_come_from(setup):
    browse, f, _rev_b, _tom2 = setup
    _w, page = emails_of(browse, f.work.survey)
    assert [r.kind for r in page.list.rows] == ["empty"] and page.list.rows[0].title == work_emails.EMPTY
    assert "New T-mail" in page.commands.text()


# ---- a conversation opened (1328 and 1329) ----
def test_a_conversation_opens_as_a_tree_on_your_turn(setup):
    browse, f, _rev_b, _tom2 = setup
    w, page = emails_of(browse, f.work.crane)
    open_(page, "Seal flush plan review")
    assert page.open_id and page.list.rows[0].opened
    assert tree(page) == [("Dana Ortiz", 0, -1), ("You", 1, 0), ("Sam Patel", 1, 0), ("Lee Chen", 1, 1), ("Dana Ortiz", 1, 1),
                          ("Dana Ortiz", 1, 1)]
    whens = [r.when for r in page.list.rows if r.kind == "email"]
    assert whens == ["Thu 1 Oct", "11:40", "Fri 2 Oct", "Thu 1 Oct", "Fri 2 Oct", "Mon 5 Oct"]
    r = chosen(page)  # the newest email of Lee's branch, where it's your turn
    assert r.kind == "email" and r.when == "Mon 5 Oct" and r.words.startswith("Rev B attached")
    read = page.reader.toPlainText()
    assert "Answers Dana Ortiz, Fri 2 Oct 08:30, on Lee's branch · subject now “Seal flush plan rev B”" in read
    assert "Rev B attached, with the 2 kW cooler." in read and "to you, Lee Chen, Sam Patel" in read
    assert page.acts.text().count("href=") >= 3 and "Open in Outlook" in page.acts.text()
    assert work_emails.KEYS_WORDS == page.keys_line.text()
    open_(page, "Weld map")  # another closes it
    assert [r.title for r in page.list.rows if r.opened and r.kind == "conv"] == ["Weld map"]
    assert w.text().count("Seal flush plan review") == 1


def test_a_click_opens_and_closes_its_tree(setup):
    browse, f, _rev_b, _tom2 = setup
    _w, page = emails_of(browse, f.work.crane)
    page.toggle(0)
    assert page.list.rows[0].opened and len(page.list.rows) == 3 + 6
    page.toggle(0)
    assert not page.list.rows[0].opened and len(page.list.rows) == 3 and page.list.current() == 0


# ---- the keys (1332) ----
def test_the_trees_keys(setup):
    browse, f, _rev_b, _tom2 = setup
    _w, page = emails_of(browse, f.work.crane)
    lst = page.list
    assert lst.current() == 0  # the keyboard starts on the first conversation
    key(lst, Qt.Key.Key_Down)
    assert chosen(page).title == "Weld map"  # Down in the list: the next conversation, not opened
    key(lst, Qt.Key.Key_Up)
    key(lst, Qt.Key.Key_Right)  # Right opens it, on your turn
    assert chosen(page).when == "Mon 5 Oct"
    key(lst, Qt.Key.Key_Left)  # to the email it answers
    assert (chosen(page).title, chosen(page).when) == ("Dana Ortiz", "Fri 2 Oct")
    key(lst, Qt.Key.Key_Left)
    assert chosen(page).title == "Lee Chen"
    key(lst, Qt.Key.Key_BracketLeft, "[")  # the branch before: yours
    assert chosen(page).title == "You"
    key(lst, Qt.Key.Key_BracketRight, "]")  # the branch after: Lee's
    assert chosen(page).title == "Lee Chen"
    key(lst, Qt.Key.Key_Up)
    assert chosen(page).title == "Sam Patel"
    key(lst, Qt.Key.Key_Left)
    key(lst, Qt.Key.Key_Left)
    assert chosen(page).title == "Dana Ortiz" and chosen(page).when == "Thu 1 Oct"
    key(lst, Qt.Key.Key_Right)  # its first answer, in time order
    assert chosen(page).title == "You"
    key(lst, Qt.Key.Key_Return)  # Enter: Open in Outlook, by its place there
    assert browse.shown == [("E2", "S1")]
    key(lst, Qt.Key.Key_Left)
    key(lst, Qt.Key.Key_Left)  # from the first email, back to its row, closing it
    assert chosen(page).kind == "conv" and not chosen(page).opened and page.open_id == ""


# ---- a gap (1330) ----
def test_a_gaps_row_and_find_in_outlook(setup, monkeypatch):
    browse, f, _rev_b, tom2 = setup
    w, page = emails_of(browse, f.work.crane)
    open_(page, "Tie-in sketch 1062")
    rows = [(r.kind, r.title if r.kind == "email" else r.words) for r in page.list.rows if r.kind in ("email", "gap")]
    assert rows == [("email", "Tom Becker"), ("gap", "1 email not here, about 15:20"), ("email", "Tom Becker")]
    lst = page.list
    key(lst, Qt.Key.Key_Left)  # to the email it answers, past the gap
    assert chosen(page).kind == "email" and chosen(page).when == "Thu 1 Oct"
    key(lst, Qt.Key.Key_Down)  # Down doesn't stop on the gap
    assert chosen(page).kind == "email" and chosen(page).when == "Fri 9 Oct"
    assert "Answers an email DocRepo doesn't hold, about Thu 1 Oct 15:20" in page.reader.toPlainText()
    gap = next(i for i, r in enumerate(lst.rows) if r.kind == "gap")
    lst.choose(gap)  # clicked
    assert ("DocRepo doesn't hold this email. Tom Becker's of Fri 9 Oct answers it: Find in Outlook opens that one, and "
            "Outlook shows its conversation with this one in it.") in page.reader.toPlainText()
    assert "Find in Outlook" in page.acts.text()
    page.on_link(page.acts.text().split('href="')[1].split('"')[0])
    assert browse.shown == [("E8", "S1")]  # the email after it
    menus: list[list[str]] = []
    monkeypatch.setattr(w.host, "run_menu", lambda menu, at: menus.append([a.text() for a in menu.actions()]) or menu.actions()[0].trigger())
    page.row_menu(gap, QPoint(0, 0))
    assert menus == [["Find in Outlook"]] and browse.shown[-1] == ("E8", "S1")
    assert tom2


def test_an_emails_menu_and_links(setup, monkeypatch):
    browse, f, rev_b, _tom2 = setup
    w, page = emails_of(browse, f.work.crane)
    open_(page, "Seal flush plan review")
    replied: list[tuple] = []
    monkeypatch.setattr(t_mails, "reply_all", lambda b, c, pos, task, say=None: replied.append((c, pos, task)))
    page.on_link(f"replyall:{rev_b}:0")
    assert replied == [(rev_b, 0, f.work.crane)]
    page.on_link(f"outlook:{rev_b}:0")
    assert browse.shown[-1] == ("E6", "S1")
    menus: list[list[str]] = []
    monkeypatch.setattr(w.host, "run_menu", lambda menu, at: menus.append([a.text() for a in menu.actions()]))
    page.row_menu(page.list.current(), QPoint(0, 0))
    assert menus == [["Open in Outlook", "Reply all", "Open capture"]]
    before = page.reader.toPlainText()
    assert "Show the quoted emails" not in before  # nothing quoted in this one


# ---- opened from anywhere (1327) ----
def test_a_conv_link_from_at_hand_opens_emails_and_alt_left_comes_back(setup):
    browse, f, _rev_b, _tom2 = setup
    win = work_window.open_work_window(browse, f.work.crane)
    settle()
    w = win.workspace
    assert w.page == "notes"
    href = next(r.href for name, rows in w.hand.groups if name == "Newest emails" for r in rows if r.name.startswith("Tie-in sketch 1062"))
    assert href.startswith("conv:")
    w.on_link(href)
    settle()
    assert w.page == "emails" and w.emails.open_id
    r = chosen(w.emails)
    assert r.kind == "email" and r.when == "Fri 9 Oct"  # its newest email
    assert w.came_from_pages == [("notes", "", False)]
    w.back()  # Alt+Left
    assert w.page == "notes"
    w.show_page("files")
    seal = next(t for t in w.emails.threads if t.conversation.subject == "Seal flush plan review")
    w.on_link(f"conv:{f.work.crane}/{seal.conversation.id}")
    assert w.page == "emails" and chosen(w.emails).when == "Mon 5 Oct"  # its newest, whose turn it is too
    w.back()
    assert w.page == "files"


def test_a_conversation_on_another_task_opens_here_too(setup):
    browse, f, _rev_b, _tom2 = setup
    w, page = emails_of(browse, f.work.survey)
    weld = next(cv for cv in ec.all_of(browse.model()) if cv.subject == "Weld map")  # on Rig, not under the survey
    w.on_link(f"conv:{f.work.rig}/{weld.id}")
    assert w.page == "emails" and conv_rows(page) == ["Weld map"] and chosen(page).kind == "email"
    page.close_conversation()
    assert conv_rows(page) == []  # listed only while it's open
    w.on_link(f"conv:{f.work.rig}/{weld.id}")
    assert conv_rows(page) == ["Weld map"]
    w.on_link("conv:T000001/nothing-like-it")
    assert w.page == "emails"


def test_a_conversation_from_a_meetings_notes_comes_back_to_them_then_to_meetings(setup):
    browse, f, _rev_b, _tom2 = setup
    win = work_window.open_work_window(browse, f.work.crane)
    settle()
    w = win.workspace
    w.meeting = f.work.rig  # a stand-in for a meeting whose notes were opened from Meetings' row "m1"
    w.came_from_pages[:] = [("meetings", "m1", True)]
    w.render()
    settle()
    seal = next(t for t in w.emails.threads if t.conversation.subject == "Seal flush plan review")
    w.on_link(f"conv:{f.work.crane}/{seal.conversation.id}")
    settle()
    assert w.page == "emails" and w.came_from_pages == [("meetings", "m1", True), ("notes", "", False)]
    w.render()  # a redraw while on Emails: the notes' banner still names Meetings
    w.back()
    assert w.page == "notes" and w.meeting == f.work.rig and w.came_from_pages == [("meetings", "m1", True)]
    w.back()
    assert w.page == "meetings" and w.meeting == "" and w.came_from_pages == []


def test_a_redraw_keeps_the_email_read_where_it_was(setup, monkeypatch):
    browse, f, _rev_b, _tom2 = setup
    w, page = emails_of(browse, f.work.crane)
    open_(page, "Seal flush plan review")
    monkeypatch.setattr(page.pages, "email_block", lambda *a, **k: "<p>A long email.</p>" * 400)
    page.read(page.list.current())
    settle()
    bar = page.reader.verticalScrollBar()
    assert bar.maximum() > 300
    bar.setValue(300)
    page.draw()  # as the email intake's redraw does
    settle()
    assert bar.value() == 300
    key(page.list, Qt.Key.Key_Up)  # another email read starts at its top
    assert bar.value() == 0


def test_bracket_right_goes_to_the_nearest_branch_below_past_a_fork_in_a_fork():
    start, g = datetime(2026, 10, 1, 9, 0), bytes.fromhex("0F1E2D3C4B5A69788796A5B4C3D2E1F0")
    n = [0]

    def mail(sender: str, at: datetime, idx: bytes) -> ec.Email:
        n[0] += 1
        return ec.Email(f"C{n[0]:06d}", 0, ["T000001"], "Seal flush plan review", sender, f"{at:%Y-%m-%d %H:%M}",
                        f"{at:%Y-%m-%d %H:%M}:00", key=conversations.key(idx.hex()), message_id=f"<n{n[0]}@example.com>",
                        index=idx.hex().upper())

    def at(h: int) -> datetime:
        return datetime(2026, 10, 1, h, 0)

    dana = mail("Dana Ortiz", start, index(g, start=start))
    lee = mail("Lee Chen", at(10), index(g, level(at(10)), start=start))
    sam = mail("Sam Patel", at(11), index(g, level(at(11), n=1), start=start))
    tom = mail("Tom Becker", at(12), index(g, level(at(10)), level(at(12)), start=start))
    pat = mail("Pat Example", at(13), index(g, level(at(10)), level(at(13), n=1), start=start))
    t = et.build(ec.Conversation("X", [dana, lee, sam, tom, pat]), None)
    assert [x.email.sender for x in t.lines] == ["Dana Ortiz", "Lee Chen", "Tom Becker", "Pat Example", "Sam Patel"]
    went: list[int] = []
    page = SimpleNamespace(_to_line=lambda _t, line: went.append(line))
    for here in (1, 2, 3):
        work_emails.EmailsPage._to_branch(page, SimpleNamespace(thread=t, line=here), 1)
    work_emails.EmailsPage._to_branch(page, SimpleNamespace(thread=t, line=4), -1)
    assert went == [2, 3, 4, 3]  # Lee's to Tom's, Tom's to Pat's, Pat's to Sam's; [ from Sam's back to Pat's


# ---- the width (1328) ----
def test_the_lists_width_starts_at_410_and_is_kept(setup):
    browse, f, _rev_b, _tom2 = setup
    _w, page = emails_of(browse, f.work.crane)
    assert work_emails.read_width(browse.conn) == 410
    page.split.setSizes([500, 700])
    page._width_kept()
    assert work_emails.read_width(browse.conn) == page.split.sizes()[0]
