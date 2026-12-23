"""The meeting email window and Pack out in Process with Copilot, offscreen (release 5.299, stage J of meeting processing;
the design workspace's ``docs/mods/meeting-emails-plan.md``, JE2 to JE7, and PO7 and PO9): step 7's ask in the guide's
card, Ask writing the pack's three files and showing ``/meeting-email``, the draft read after two ticks and Read the draft;
the email as edited being what ``outlook.ask_t_mail`` gets (its words formatted, and Outlook's to edit, since release 5.311), a T-mail of kind ``new`` on the meeting and no
wait; Set aside and Close; edits kept while the file is the same; No email this time; and Settle's Pack out… and the
owner's own follow-up. Outlook is faked: nothing is opened or sent. The made-up debrief and made-up words only."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import json  # noqa: E402
from dataclasses import replace  # noqa: E402
from pathlib import Path  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QPoint, QUrl  # noqa: E402
from PySide6.QtWidgets import QApplication, QComboBox, QPushButton  # noqa: E402
import test_meeting_guide_ui as gu  # noqa: E402
from test_meeting_guide_ui import NOW, again, button, close_windows, kind, opened, prepared, settle, texts  # noqa: E402
from test_meeting_steps import NORMALIZE, PROPOSALS, RECORD  # noqa: E402

from docrepo import conversations, mail_words, meeting_email, meeting_file, meeting_steps, outlook, people  # noqa: E402
from docrepo import meeting_guide as mg  # noqa: E402
from docrepo.model import Model  # noqa: E402
from docrepo.ui import meeting_guide, meeting_proposals  # noqa: E402
from docrepo.ui import meeting_email as email_ui  # noqa: E402

qapp, w = gu.qapp, gu.w  # the guide's fixtures: the debrief on the sample root, the browse window, Copilot's folder
GUID = bytes(range(16))
EMAIL_GOOD = Path(__file__).resolve().parent / "fixtures" / "meetings" / "debrief" / "email-good.json"
EMAIL = EMAIL_GOOD.read_text(encoding="utf-8")


def email_good() -> str:
    return EMAIL


def kept_and_settled(w) -> None:
    """The debrief run to its record kept and its proposals settled, every row not yet decided accepted."""
    prepared(w)
    w.drop("normalize.json", NORMALIZE)
    w.confirm()
    w.drop("extract.md", "# Extraction\n")
    w.drop("record.md", RECORD)
    w.drop("proposals.json", PROPOSALS)
    assert not meeting_steps.keep_record(w.conn, w.root, w.fs, w.settings, w.meeting, NOW).error
    run = meeting_steps.read_proposals(w.conn, w.root, w.settings, w.model(), w.meeting)
    choices = {k: replace(c, accepted=True if c.accepted is None else c.accepted)
               for k, c in meeting_file.starting(run.report, run.mode).items()}
    meeting_file.settle(w.conn, w.root, w.fs, w.settings, w.meeting, run.report, run.text, choices, NOW, [], run.known_turns())


def draft(w, asked: str, change=None) -> None:
    """meeting-email's draft, a second after the ask's ``email.md``."""
    data = json.loads(email_good().replace("T000123", w.meeting))
    data["asked"] = asked
    if change is not None:
        change(data)
    path = w.drop("email.json", json.dumps(data, ensure_ascii=False))
    then = (meeting_email.pack_folder(w.root, w.meeting) / meeting_email.ASK_FILE).stat().st_mtime + 1
    os.utime(path, (then, then))


@pytest.fixture
def fake_outlook(monkeypatch):
    calls: list[dict] = []

    def ask(now, to, subject, words, what="Ask for an update", cc=(), attach=(), html="", page=None):
        calls.append(dict(to=list(to), cc=list(cc), subject=subject, words=words, what=what, html=html, page=page))
        return outlook.AskOpened(outlook.Opened(conversations.new_index(now, GUID), "saved"), bool(to),
                                 "html" if html else "editor", bool(cc), formatted=bool(html))

    monkeypatch.setattr(outlook, "ask_t_mail", ask)
    return calls


def asked_in_guide(w) -> meeting_guide.GuideWindow:
    """The guide on step 7, Ask clicked with the summary email alone ticked, as 5.299 asked."""
    kept_and_settled(w)
    guide = opened(w)
    assert kind(guide) == mg.PACK_OUT and guide.ask_form is not None
    guide.ask_form.summary.setChecked(True)
    guide.default_button.click()
    settle()
    return guide


# ---- step 7 in the guide (PO9) ----
def test_step_7_asks_in_the_card_then_shows_the_command_then_the_draft(w):
    kept_and_settled(w)
    guide = opened(w)
    assert kind(guide) == mg.PACK_OUT and mg.ASK_LEAD_REQUESTS in texts(guide)  # release 5.300: its follow-ups too
    form = guide.ask_form
    assert form is not None and guide.default_button.text() == "Ask"
    form.summary.setChecked(True)  # nothing starts ticked since release 5.310 (decision 1493)
    form.tick_only(list(form.ticks)[:2])
    assert form.part().to == ["P002", "P003", "P005"] and form.part().parameters == meeting_email.DEFAULTS
    combos = form.findChildren(QComboBox)
    assert len(combos) == 5
    depth = next(c for c in combos if c.findData("full") >= 0)
    depth.setCurrentIndex(depth.findData("full"))
    guide.default_button.click()
    settle()
    a = meeting_email.load_ask(w.conn, w.meeting)
    assert a is not None and a.parts[0].parameters["depth"] == "full"
    pack = meeting_email.pack_folder(w.root, w.meeting)
    assert all((pack / name).is_file() for name in meeting_email.ASK_FILES)
    assert guide.progress.current.title == mg.ASKED_TITLE and guide.command_label.text() == f"/meeting-email {w.meeting}"
    # Release 5.300: the follow-ups ticked beside it (PO1).
    assert guide.said.text().startswith("Asked for the summary email and 2 requests: email.md, record.md and settled.md are "
                                        "in the pack.")
    draft(w, a.digest)
    guide.tick()
    guide.tick()
    assert guide.progress.current.title == mg.READY_TITLE and guide.default_button.text() == "Read the draft"
    # The draft was written to the defaults, not the depth asked: usable, with the warning's code on the card.
    assert "Checked: no problems, 1 warning." in texts(guide) and "not-as-asked" in texts(guide)


def test_a_draft_that_cant_be_used_is_said_with_its_codes_and_the_command_again(w):
    guide = asked_in_guide(w)
    a = meeting_email.load_ask(w.conn, w.meeting)
    draft(w, a.digest, lambda d: d["emails"][0].update(words=d["emails"][0]["words"] + " [T014]"))
    guide.tick()
    guide.tick()
    assert guide.progress.current.title == mg.STOPPED_TITLE and "citation-left" in texts(guide)
    assert guide.command_label.text() == f"/meeting-email {w.meeting}" and button(guide, "Details…")


def test_no_email_this_time_finishes_the_run(w):
    kept_and_settled(w)
    guide = opened(w)
    button(guide, "No email this time").click()
    settle()
    assert guide.progress.finished and guide.progress.current is None
    assert any(t.startswith("Set aside today, 10:00: no summary email this time.") for t in texts(guide))


# ---- the email window (JE5, JE6) ----
def test_the_email_as_edited_is_what_outlook_gets_and_a_new_t_mail_is_kept_on_the_meeting(w, fake_outlook):
    guide = asked_in_guide(w)  # asked To Priya Shah, Tom Becker and Tyler Nguyen, as the attendees start it
    people.update_person(w.conn, "P005", email=None)  # Tyler Nguyen has no address in People now
    draft(w, meeting_email.load_ask(w.conn, w.meeting).digest, lambda d: d["emails"][0].update(to=["P002", "P003", "P005"]))
    guide.tick()
    guide.tick()
    guide.default_button.click()
    settle()
    win = email_ui.email_of(w.browse)
    assert win is not None and win.isVisible() and win.meeting == w.meeting
    assert win.subject.text() == "Pump trip debrief: what we found and what's next"
    assert win.to.values() == ["P002", "P003", "P005"] and win.cc.values() == []
    assert meeting_email.code_words("no-address") in texts(win)
    assert win.words.isReadOnly()  # since release 5.311 its words are changed in Outlook (decision 1499)
    win.subject.setText("Pump trip debrief: what we agreed")
    waits_before = len(Model(w.conn).waits)
    win.open_button.click()
    settle()
    [call] = fake_outlook
    assert call["subject"] == "Pump trip debrief: what we agreed" and call["words"] == json.loads(EMAIL)["emails"][0]["words"]
    assert call["html"] == ""  # a format 1 draft: plain text, in as it always was
    m = Model(w.conn)
    assert call["what"] == meeting_email.WHAT and call["cc"] == []
    assert call["to"] == [m.people["P002"].email, m.people["P003"].email] and all(call["to"])  # People's addresses only
    assert "Tyler Nguyen has no email address in People, so add them in Outlook." in win.said.text()  # left out, named
    t = m.t_mails[-1]
    assert (t.task, t.kind) == (w.meeting, "new")
    assert len(m.waits) == waits_before  # a summary email asks nothing: no wait
    [kept] = sorted((w.root / "Imports").glob(f"* {w.meeting} email opened.json"))
    data = json.loads(kept.read_text(encoding="utf-8"))
    assert data["changed"] is True and data["as_opened"]["subject"] == "Pump trip debrief: what we agreed"
    assert win.open_button.text() == "Open in Outlook again"
    guide.reread()
    assert guide.progress.finished
    assert any(t.startswith("Opened in Outlook today, 10:00: the summary email.") for t in texts(guide))
    win.close()


def test_set_aside_closes_the_window_and_finishes_step_7_and_close_keeps_the_edits(w, fake_outlook):
    guide = asked_in_guide(w)
    draft(w, meeting_email.load_ask(w.conn, w.meeting).digest)
    guide.reread()
    win = email_ui.open_email(w.browse, w.meeting, guide)
    settle()
    win.subject.setText("Short and made up")
    win.close()  # Close keeps the edits while the file is the same
    settle()
    again = email_ui.open_email(w.browse, w.meeting, guide)
    settle()
    assert again.subject.text() == "Short and made up"
    next(b for b in again.findChildren(QPushButton) if b.text() == "Set aside").click()
    settle()
    assert not again.isVisible() and fake_outlook == []
    guide.reread()
    assert guide.progress.finished


def test_a_new_draft_drops_the_edits_on_the_old_one(w):
    guide = asked_in_guide(w)
    digest = meeting_email.load_ask(w.conn, w.meeting).digest
    draft(w, digest)
    win = email_ui.open_email(w.browse, w.meeting, guide)
    settle()
    win.subject.setText("An edit on the first draft")
    win.close()
    draft(w, digest, lambda d: d["emails"][0].update(subject="Pump trip debrief: the second draft"))
    again = email_ui.open_email(w.browse, w.meeting, guide)
    settle()
    assert again.subject.text() == "Pump trip debrief: the second draft"
    assert again.words.toPlainText() == json.loads(EMAIL)["emails"][0]["words"]  # as the second draft wrote it
    # The first draw's rows are hidden as they go, never left to paint under the second's (after the pictures of 5.300).
    assert [x for x in again.findChildren(email_ui.WordsView) if x.isVisibleTo(again)] == [again.words]
    again.close()


# ---- after a separate review of 5.299 ----
def test_open_in_outlook_reads_again_first_and_refuses_when_asked_again_since(w, fake_outlook):
    guide = asked_in_guide(w)
    a = meeting_email.load_ask(w.conn, w.meeting)
    draft(w, a.digest)
    win = email_ui.open_email(w.browse, w.meeting, guide)
    settle()
    assert win.open_button.isEnabled()
    meeting_email.write_ask(w.conn, w.root, w.fs, w.model(), w.meeting,  # asked again behind the window
                            [replace(a.parts[0], parameters={**a.parts[0].parameters, "depth": "full"})], NOW)
    asked = meeting_email.pack_folder(w.root, w.meeting) / meeting_email.ASK_FILE
    later = meeting_email.email_path(w.folder, w.meeting).stat().st_mtime + 60  # the new email.md after the draft
    os.utime(asked, (later, later))
    win.open_button.click()
    settle()
    assert fake_outlook == [] and not win.open_button.isEnabled()
    assert "It wasn't opened in Outlook" in texts(win)
    assert "You asked again since this draft was read, so it may not be what you asked for now." in texts(win)
    assert win.reload_button is not None and win.reload_button.text() == "Read the draft again"
    win.reload_button.click()
    settle()
    assert win.stale is None and win.reload_button is None and "There's no draft to read" in texts(win)  # it's older than the ask
    win.close()


def test_the_window_survives_a_draft_it_cant_read(w, monkeypatch):
    guide = asked_in_guide(w)
    path = w.drop("email.json", "[" * 100_000 + "]" * 100_000)  # nested too deep for Python's JSON reader
    then = (meeting_email.pack_folder(w.root, w.meeting) / meeting_email.ASK_FILE).stat().st_mtime + 1
    os.utime(path, (then, then))
    win = email_ui.open_email(w.browse, w.meeting, guide)
    settle()
    assert "The draft can't be used" in texts(win) and "not-json" in texts(win)
    assert not win.open_button.isEnabled()

    def broken(*args, **kwargs):
        raise RuntimeError("made up")

    monkeypatch.setattr(meeting_email, "pack_out", broken)
    win.check_now()  # coming back: a caution, never an exception in a Qt slot
    settle()
    assert win.said.text() == "The draft couldn't be read again: what's shown is as it was read."
    win.load(w.meeting)
    settle()
    assert "There's no draft to read" in texts(win) and not win.open_button.isEnabled()
    win.close()


def test_an_email_asked_for_and_missing_is_said_on_step_7_and_in_the_window(w):
    kept_and_settled(w)
    guide = opened(w)
    guide.ask_form.summary.setChecked(True)
    combos = guide.ask_form.findChildren(QComboBox)
    apart = next(c for c in combos if c.findData("apart") >= 0)
    apart.setCurrentIndex(apart.findData("apart"))
    guide.default_button.click()
    settle()
    a = meeting_email.load_ask(w.conn, w.meeting)
    assert [k for k, _ in a.emails()] == ["summary", "follow-ups"]
    draft(w, a.digest, lambda d: d["emails"][0]["parameters"].update(follow_ups="apart"))  # the summary alone
    guide.reread()
    line = "The follow-ups email you asked for isn't in the draft."
    assert guide.progress.current.title == mg.READY_TITLE and line in texts(guide) and "missing-email" in texts(guide)
    win = email_ui.open_email(w.browse, w.meeting, guide)
    settle()
    assert line in texts(win) and win.open_button.isEnabled()
    win.close()


def test_ask_again_on_step_7s_done_line_opens_the_ask_for_the_same_settle(w):
    kept_and_settled(w)
    guide = opened(w)
    button(guide, "No email this time").click()
    settle()
    assert guide.progress.finished and guide.ask_form is None
    again(guide, mg.PACK_OUT).click()
    settle()
    assert guide.ask_form is not None and button(guide, "Cancel") and guide.default_button.text() == "Ask"
    button(guide, "Cancel").click()
    settle()
    assert guide.ask_form is None and again(guide, mg.PACK_OUT)
    again(guide, mg.PACK_OUT).click()
    settle()
    assert not guide.default_button.isEnabled()  # nothing was asked before, so nothing is ticked (release 5.310)
    guide.ask_form.summary.setChecked(True)
    guide.default_button.click()  # Ask
    settle()
    assert not guide.progress.finished and guide.progress.current.title == mg.ASKED_TITLE
    assert meeting_email.load_ask(w.conn, w.meeting).settled == meeting_email.settled_file(w.conn, w.root, w.meeting)[0].name


def test_the_current_steps_card_is_scrolled_into_view_but_not_while_the_owner_types(w):
    kept_and_settled(w)
    guide = opened(w)
    settle()
    assert kind(guide) == mg.PACK_OUT and len(guide.progress.shown()) == 7
    vp, bar = guide.scroll.viewport(), guide.scroll.verticalScrollBar()
    assert guide.focusWidget() is guide.ask_form.first()  # nothing ticked: the first tick has the keys (release 5.310)
    guide.ask_form.summary.setChecked(True)
    guide.draw()
    settle()
    card, go = guide.current_card, button(guide, "Ask")
    # Enter asks as the form stands; To's People list isn't unfolded over the ask (after the pictures of 5.299).
    assert guide.default_button is go and guide.focusWidget() is not guide.ask_form.to.edit and not guide.ask_form.to.list.isVisible()
    assert card is not None and card.mapTo(vp, QPoint(0, 0)).y() >= 0  # the card's top in view, its title over it
    if card.height() + 2 * meeting_guide.SCROLL_MARGIN <= vp.height():  # and its Ask button, when it all fits: since 5.300
        assert go.mapTo(vp, QPoint(0, go.height())).y() <= vp.height()  # the follow-ups' ticks can make it taller
    assert bar.maximum() > 0 and bar.value() > 0  # seven steps and the ask run past the foot: scrolled to it
    mid = bar.maximum() // 2
    bar.setValue(mid)
    guide.draw()  # drawn again with the same step current, as while the owner picks in the form: no jump either way
    settle()
    assert bar.value() == mid
    assert guide.focusWidget() is guide.default_button and guide.default_button.text() == "Ask"  # drawn while shown: never To
    guide.reread()  # F5: the same, where the owner left it (after the pictures of 5.299: it went back to the top)
    settle()
    assert bar.value() == mid

    def in_view(name: str) -> None:
        b = button(guide, name)
        assert b.mapTo(vp, QPoint(0, 0)).y() >= 0 and b.mapTo(vp, QPoint(0, b.height())).y() <= vp.height(), name

    button(guide, "Ask").click()  # Ask (the button drawn last): the same step, its next state, its card in view again
    settle()
    assert guide.progress.current.title == mg.ASKED_TITLE
    assert guide.current_card.mapTo(vp, QPoint(0, 0)).y() >= 0
    in_view("Copy")
    draft(w, meeting_email.load_ask(w.conn, w.meeting).digest)
    guide.tick()
    guide.tick()
    settle()
    assert guide.progress.current.title == mg.READY_TITLE
    in_view("Read the draft")


# ---- Settle's Pack out… and the owner's own follow-up (JE7, PO7) ----
def settle_window(w) -> meeting_proposals.SettleWindow:
    prepared(w)
    w.drop("normalize.json", NORMALIZE)
    w.confirm()
    w.drop("extract.md", "# Extraction\n")
    w.drop("record.md", RECORD)
    w.drop("proposals.json", PROPOSALS)
    assert not meeting_steps.keep_record(w.conn, w.root, w.fs, w.settings, w.meeting, NOW).error
    win = meeting_proposals.open_settle(w.browse, w.meeting)
    settle()
    return win


def test_an_added_follow_up_is_settled_and_pack_out_brings_the_guide_to_step_7(w):
    win = settle_window(w)
    added = win.add_follow_up()
    settle()
    assert added == "O1" and [c.id for c in win.added] == ["O1"] and win.added[0].accepted is True
    assert win.opened == "O1"
    win.editors["words"].setText("Order a spare seal kit")
    for k, c in list(win.choices.items()):
        if c.accepted is None:
            win.choices[k] = replace(c, accepted=True)
    win.do_settle()
    settle()
    model = Model(w.conn)
    assert any(t.title == "Order a spare seal kit" for t in model.tasks.values())
    assert win.pack_out_button.isVisible()
    win.pack_out_button.click()
    settle()
    guide = meeting_guide.guide_of(w.browse)
    assert guide is not None and guide.isVisible() and kind(guide) == mg.PACK_OUT
    settled = meeting_email.settled_file(w.conn, w.root, w.meeting)
    assert settled is not None
    rows = {r["id"]: r for r in json.loads(settled[0].read_text(encoding="utf-8"))["rows"]}
    assert rows["O1"]["added"] == "owner" and rows["O1"]["item"]["text"] == "Order a spare seal kit"
    close_windows(w.browse)
    QApplication.processEvents()


# ---- the words as they'll look (release 5.311, decisions 1498 to 1500) ----
FORMATTED = EMAIL_GOOD.with_name("email-formatted.json").read_text(encoding="utf-8")
MARKED = json.loads(FORMATTED)["emails"][0]["words"]


def marked(data) -> None:
    data.update(format=meeting_email.FORMAT)
    data["emails"][0]["words"] = MARKED


def shown(w, change=marked) -> email_ui.MeetingEmail:
    guide = asked_in_guide(w)
    draft(w, meeting_email.load_ask(w.conn, w.meeting).digest, change)
    guide.reread()
    win = email_ui.open_email(w.browse, w.meeting, guide)
    settle()
    return win


def test_the_words_are_shown_formatted_read_only_with_edit_it_in_outlook_beside_them(w, fake_outlook):
    win = shown(w)
    view = win.words
    assert view.isReadOnly() and not view.openLinks() and not view.openExternalLinks()
    assert "**" not in view.toPlainText() and "seal weeping at the gland" in view.toPlainText()
    cursor = view.document().find("seal weeping at the gland")
    assert cursor.charFormat().fontWeight() > 400 and view.document().find("Replace the V-110").currentList() is not None
    assert view.document().find("Pull the pump").currentList().format().indent() == 2
    assert view.loadResource(2, QUrl("file:///made-up.png")) is None
    win.edit_link.click()  # there's one draft to edit: Outlook's
    settle()
    [call] = fake_outlook
    assert call["html"] == mail_words.outlook_html(MARKED) and call["words"] == mail_words.plain(MARKED) and call["page"] is not None
    assert "formatting" not in win.said.text() and "clipboard" not in win.said.text()
    [kept] = sorted((w.root / "Imports").glob(f"* {w.meeting} email opened.json"))
    data = json.loads(kept.read_text(encoding="utf-8"))
    assert data["changed"] is False and data["as_opened"]["words"] == MARKED
    win.close()


def test_a_drafts_tags_and_addresses_are_only_words_in_the_view(w, fake_outlook):
    words = "Hi,\n\n<b>not bold</b> <img src='file:///made-up.png'>\n\nThanks,"

    def change(data):
        marked(data)
        data["emails"][0]["words"] = words

    win = shown(w, change)
    if win.words is None:  # an address in it: stopped, and none of it shown
        assert "made-up.png" not in " ".join(texts(win))
    else:
        assert win.words.toPlainText() == words
    win.close()
    draft(w, meeting_email.load_ask(w.conn, w.meeting).digest, lambda d: (marked(d), d["emails"][0].update(words="<b>not bold</b>")))
    win = email_ui.open_email(w.browse, w.meeting)
    settle()
    assert win.words.toPlainText() == "<b>not bold</b>" and meeting_email.code_words("markup") in texts(win)
    win.close()


def test_words_typed_over_this_very_draft_before_the_release_are_shown_and_used_as_plain_text(w, fake_outlook):
    guide = asked_in_guide(w)
    draft(w, meeting_email.load_ask(w.conn, w.meeting).digest, marked)
    guide.reread()
    digest = meeting_email.pack_out(w.conn, w.root, w.settings, w.model(), w.meeting).digest
    old = meeting_email.Written(("P002",), (), "My subject", "Typed **by me**\n- as text")
    meeting_email.save_edits(w.conn, w.meeting, digest, {0: old})
    win = email_ui.open_email(w.browse, w.meeting)
    settle()
    assert win.words.toPlainText() == old.words and win.subject.text() == "My subject"
    assert "These are the words you typed over this draft, as plain text." in texts(win)
    win.close()  # and closing keeps them, whatever else changed
    assert meeting_email.load_edits(w.conn, w.meeting, digest)[0] == old
    win = email_ui.open_email(w.browse, w.meeting)
    settle()
    win.open_button.click()
    settle()
    assert (fake_outlook[0]["words"], fake_outlook[0]["html"]) == (old.words, "")
    win.close()
    assert meeting_email.load_edits(w.conn, w.meeting, "another draft") == {}  # a new draft drops them


@pytest.mark.parametrize("taken", ["plain", "nothing"])
def test_formatting_that_didnt_go_in_is_said_and_words_not_taken_are_on_the_clipboard_both_ways(w, monkeypatch, taken):
    put: list = []
    monkeypatch.setattr(email_ui.clip, "put", lambda html, text: put.append((html, text)))
    monkeypatch.setattr(outlook, "ask_t_mail", lambda now, to, *a, **k: outlook.AskOpened(
        outlook.Opened(conversations.new_index(now, GUID), "saved"), bool(to), "editor" if taken == "plain" else "", False))
    win = shown(w)
    win.open_button.click()
    settle()
    if taken == "plain":
        assert email_ui.PLAIN_WORDS in win.said.text() and put == []
    else:
        assert email_ui.PASTE_WORDS in win.said.text() and put == [(mail_words.clip(MARKED), mail_words.plain(MARKED))]
    win.close()
