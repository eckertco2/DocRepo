"""Release 5.201 without Qt (the design workspace's notes history plan, decisions 890 to 896): which captures are
update-only, an update's block as DocRepo added it found on a page (and an edited one not), All notes By day and By topic
and a page read in place drawn quiet, the hover text of a capture's files and links, and By topic first. Display only:
the stored page doesn't change. ``test_quiet_notes_ui.py`` has the editor and the switch. Made up."""
from __future__ import annotations

import dataclasses
import re
from datetime import date, datetime

from docrepo import all_notes, detail, markup, notes_page, quiet_notes, topics
from docrepo import workspace as ws
from docrepo.captures import read_content
from docrepo.detail import PageState, Pages
from docrepo.model import Model
from docrepo.notes_page import Line
from docrepo.save import CaptureDraft, FileRow, save_capture
from notes_example import SETTINGS
from quiet_example import FILES_WORDS, NOTE_UPDATE_WORDS, UPDATE_WORDS, make

TODAY = date(2026, 11, 17)


def pages_of(conn, root, quiet: bool = True) -> Pages:
    m = Model(conn)
    return Pages(m, TODAY, lambda cid: (read_content(root, m.captures[cid]) or "") if cid in m.captures else "", SETTINGS.me, conn,
                 hints=False, quiet=quiet)


def shown(html: str) -> str:
    """What a page's HTML says in words, its tooltips left out."""
    return re.sub(r"<[^>]*>", " ", html)


def test_update_only_is_an_update_and_nothing_else(sample_root):
    conn, root, fs = sample_root
    q = make(conn, root, fs)
    m = Model(conn)
    assert quiet_notes.update_only(m.captures[q.update_only])
    assert not quiet_notes.update_only(m.captures[q.note_update]) and not quiet_notes.update_only(m.captures[q.with_files])
    assert not quiet_notes.update_only(None)


def test_an_update_s_block_as_added_is_found_and_an_edited_one_isn_t(sample_root):
    conn, root, fs = sample_root
    q = make(conn, root, fs)
    p = pages_of(conn, root)
    added, project = p.added_blocks(), q.ex.project
    assert [[x.text for x in a] for a in added.blocks(q.update_only, project)] == [[UPDATE_WORDS]]
    typed_after = [Line("text", UPDATE_WORDS), Line("text", "Typed under it on the page, later.")]
    assert added.own(q.update_only, project, typed_after) == 1  # the owner's line after it isn't the update's
    assert added.own(q.update_only, project, [Line("text", UPDATE_WORDS.replace("9th", "10th"))]) == 0  # changed on the page
    assert added.own(q.update_only, project, [Line("text", "  " + UPDATE_WORDS + " ")]) == 1  # spacing aside
    assert added.blocks(q.note_update, project) == [] and added.own(q.note_update, project, [Line("text", NOTE_UPDATE_WORDS)]) == 0


def test_a_block_is_the_same_with_its_index_of_made_captures(sample_root):
    conn, root, fs = sample_root
    q = make(conn, root, fs)
    p = pages_of(conn, root)
    m, made = p.m, p.added_blocks()._made_from()
    for c in [*m.notes_of(q.ex.project), m.captures[q.ex.kickoff_notes], m.captures[q.ex.weekly_notes]]:
        for task_id in m.capture_tasks(c):
            content = notes_page.typed_content(c, p.content_of(c.id))
            assert notes_page.block(m, p.stories, c, task_id, content, made_from=made) == notes_page.block(m, p.stories, c, task_id, content)


def test_all_notes_by_day_draws_only_the_notes(sample_root):
    conn, root, fs = sample_root
    q = make(conn, root, fs)
    before = notes_page.get(conn, q.ex.project)
    html, an = pages_of(conn, root).all_notes(q.ex.project, PageState())
    words = shown(html)
    assert UPDATE_WORDS not in words and NOTE_UPDATE_WORDS in words and FILES_WORDS in words  # the update is the History's (894)
    assert "Thu 12 Nov 2026" in words and "Vendor says fill lead time" in words  # a day's line stays, as do the meetings' notes
    assert "8:30 am" not in words and "Meeting notes" not in words and "Fan deck GA" not in words  # no captions' words, no times
    assert "Cooling tower kickoff" in words  # a meeting's page named where its lines start
    m = Model(conn)
    # Since release 5.266 (release K, step 3, amending 891) the files saved to it aren't drawn, and there's no paperclip;
    # the picture is drawn, with its description, as the page draws it.
    assert 'href="files:' not in html and "Panel detail" not in words and "Attached link" not in html
    picture = m.captures[q.picture].document_ids[0]
    assert f"document:{picture}" in html or f"doc:{picture}" in html
    assert "The east cell's cracked panel" in words.replace("&#x27;", "'")
    assert any(b.capture == q.note_update for b in an.blocks()) and not any(b.capture == q.update_only for b in an.blocks())
    assert notes_page.get(conn, q.ex.project) == before  # display only (890)
    loud, _an = pages_of(conn, root, quiet=False).all_notes(q.ex.project, PageState())
    # The switch on: as before, the link by the name the lists give it (release 5.270): the owner's words, its title under it.
    assert UPDATE_WORDS in shown(loud) and "the general arrangement" in shown(loud) and "8:30 am" in shown(loud)


def test_all_notes_by_topic_draws_no_tags_or_counts(sample_root):
    conn, root, fs = sample_root
    q = make(conn, root, fs)
    html, g = pages_of(conn, root).grouped_notes(q.ex.project, PageState())  # By topic, the default (896)
    assert g.group == "topic" and topics.LOOSE in html and 'class="band"' in html  # whose page, and the lines under no topic
    assert "run" not in shown(html) and 'class="tag"' not in html and UPDATE_WORDS not in html and NOTE_UPDATE_WORDS in html
    loud, _g = pages_of(conn, root, quiet=False).grouped_notes(q.ex.project, PageState())
    assert 'class="tag"' in loud and " runs" in shown(loud) and UPDATE_WORDS in loud
    meeting, _g = pages_of(conn, root).grouped_notes(q.ex.project, PageState(notes_group="meeting"))
    assert 'class="occ"' in meeting and UPDATE_WORDS not in meeting  # By meeting keeps its occasions' lines: they're its groups


def test_emails_aren_t_drawn_in_all_notes_while_it_s_quiet(sample_root):
    conn, root, fs = sample_root
    q = make(conn, root, fs)
    m = Model(conn)
    # As an email's capture is: All notes reads its block as one line (606). A copy, as a Model's rows are shared with the
    # next Model read on this connection (release 5.302) and never changed.
    m.captures[q.note_update] = dataclasses.replace(m.captures[q.note_update], source="outlook_email")
    blocks = all_notes.blocks_of(m, q.ex.project)
    p = pages_of(conn, root)
    kept = quiet_notes.quiet_blocks(m, blocks, quiet_notes.Added(m, p.stories))
    assert any(b.capture == q.note_update for b in blocks) and not any(b.capture == q.note_update for b in kept)
    assert not any(b.capture == q.update_only for b in kept) and any(b.capture == q.with_files for b in kept)
    assert len(blocks) == len(all_notes.blocks_of(m, q.ex.project))  # the blocks given aren't changed


def test_lines_typed_after_an_update_stay_in_all_notes(sample_root):
    conn, root, fs = sample_root
    q = make(conn, root, fs)
    body = notes_page.get(conn, q.ex.project).replace(UPDATE_WORDS, UPDATE_WORDS + "\nTyped on the page after the update.")
    from docrepo import edits

    edits.save_page(conn, root, fs, q.ex.project, body, datetime(2026, 11, 12, 11, 0))
    words = shown(pages_of(conn, root).all_notes(q.ex.project, PageState())[0])
    assert UPDATE_WORDS not in words and "Typed on the page after the update." in words


def test_a_change_line_s_words_alone_and_no_set_line(sample_root):
    conn, root, fs = sample_root
    q = make(conn, root, fs)
    quiet, loud = pages_of(conn, root), pages_of(conn, root, quiet=False)
    change = Line("change", "Rigging plan", 1, q.ex.crane, "Due Mon 30 Nov")
    set_line = Line("set", "Set from the weekly's notes", 0, q.ex.crane, "Due Mon 30 Nov")
    assert "Due Mon 30 Nov" not in quiet.note_line_html(change) and "Rigging plan" in quiet.note_line_html(change)
    assert quiet.note_line_html(set_line) == "" and "Due Mon 30 Nov" in loud.note_line_html(change) + loud.note_line_html(set_line)


def test_attached_text_lists_files_then_links_without_a_made_up_description(sample_root, tmp_path):
    conn, root, fs = sample_root
    q = make(conn, root, fs)
    sheet = tmp_path / "Fill spec.txt"
    sheet.write_text("Made-up fill media spec.", encoding="utf-8")
    both = save_capture(conn, root, fs, SETTINGS, CaptureDraft(content="The spec and its page.", task=q.ex.fill, files=[
        FileRow("Vendor page", "https://example.com/vendor-b", "vendor B's page"), FileRow("Fill spec.txt", str(sheet), "")]),
        datetime(2026, 11, 13, 9, 0)).capture_id
    m = Model(conn)
    # A link by its two lines as the lists show them (release 5.270, decision 1322): the owner's words lead the title it came
    # with when its address names nothing, and a link with neither has its host under it.
    assert detail.attached_text(m, q.with_files) == "the general arrangement — Fan deck GA\nPanel detail — example.com"
    assert detail.attached_text(m, both) == "Fill spec.txt\nvendor B's page — Vendor page"  # its files first, then its links
    assert detail.attached_text(m, q.update_only) == "" and detail.attached_text(m, "C999999") == ""


def test_a_run_of_files_leaves_out_a_made_up_description(sample_root):
    conn, root, fs = sample_root
    q = make(conn, root, fs)
    m = Model(conn)
    lines = [x for x in notes_page.lines_of(m.pages[q.ex.project]) if x.kind == "file"]
    files, end = detail.run_files(m.documents, lines, 0)
    # A link by its two lines as the lists show them (release 5.270, decision 1322), as ``attached_text`` has them.
    assert [(n, d) for _id, n, d in files] == [("the general arrangement", "Fan deck GA"), ("Panel detail", "example.com")] and end == 2
    alone, _end = detail.run_files({}, lines, 0)  # without the documents (the editor before it has them): from the lines' words
    assert [(n, d) for _id, n, d in alone] == [("Fan deck GA", "the general arrangement"), ("Panel detail", "")]


def test_by_topic_is_the_default_grouping():
    assert PageState().notes_group == topics.DEFAULT_GROUP == "topic" and "day" in topics.GROUPS


def test_a_page_read_in_place_draws_no_files_saved_to_it_and_is_quiet(sample_root):
    conn, root, fs = sample_root
    q = make(conn, root, fs)
    html, places = ws.read_html(pages_of(conn, root), q.ex.project)
    words = shown(html)
    assert UPDATE_WORDS not in words and NOTE_UPDATE_WORDS in words and "Fan deck GA" not in words and "files:" not in html  # 5.266
    assert "Thu 12 Nov 2026" in words and "Note ·" not in words  # its days stay, as By day's do; no caption's words
    loud, _places = ws.read_html(pages_of(conn, root, quiet=False), q.ex.project)
    assert UPDATE_WORDS in shown(loud) and "the general arrangement" in shown(loud) and "File: Fan deck GA" not in shown(loud)  # one line


def test_files_saved_to_a_task_aren_t_in_the_quiet_blocks(sample_root):
    """Release 5.266 (release K, step 3, amending 891's paperclip, whose runs of files were merged across blocks): a block's
    file lines are left out, a block of files alone with them; a file dropped on the page (an attachment) and a picture
    stay, and so does a file its capture placed among its words (``quiet_notes.placed``)."""
    conn, root, fs = sample_root
    q = make(conn, root, fs)
    m = Model(conn)
    day = date(2026, 11, 12)
    files_only = all_notes.Block(q.ex.project, day, "09:00", 0, lines=[Line("file", "File: Fan deck GA", ref="D000005"), Line("text", "")])
    mixed = all_notes.Block(q.ex.project, day, "09:10", 1, lines=[Line("text", "Typed with them."), Line("file", "File: Panel detail", ref="D000006"),
                                                                 Line("attachment", "File: Pump curve.pdf", 1, "D000007"),
                                                                 Line("picture", "Picture.png", 1, "D000008")])
    added = quiet_notes.Added(m, pages_of(conn, root).stories)
    kept = quiet_notes.quiet_blocks(m, [files_only, mixed], added)
    assert [[x.kind for x in b.lines] for b in kept] == [["text", "attachment", "picture"]]
    assert len(mixed.lines) == 4  # the blocks given aren't changed
    assert quiet_notes.quiet_lines(mixed.lines, lambda d: d == "D000006") == mixed.lines  # placed among its words: drawn


def test_a_file_placed_among_a_capture_s_words_is_placed(sample_root, tmp_path):
    """``quiet_notes.placed``: a file its capture placed among its own words (release 5.255, ``notes_page.in_place``) is,
    a file saved with a capture's words above it isn't; each answer kept per model."""
    conn, root, fs = sample_root
    q = make(conn, root, fs)
    m = Model(conn)
    p = pages_of(conn, root)
    docs = m.captures[q.with_files].document_ids
    assert docs and not any(quiet_notes.placed(m, p.content_of, d) for d in docs)
    sheet = tmp_path / "Lift plan.txt"
    sheet.write_text("Made-up lift plan.", encoding="utf-8")
    content = "\n".join(["Before the plan.", markup.placed_line("file", "Lift plan.txt"), "After it, more words."])
    r = save_capture(conn, root, fs, SETTINGS, CaptureDraft(content=content, formatted=True, task=q.ex.crane,
                                                         files=[FileRow("Lift plan.txt", str(sheet), placed="Lift plan.txt")]),
                     datetime(2026, 11, 13, 9, 0))
    m = Model(conn)
    placed = m.captures[r.capture_id].document_ids
    assert placed and quiet_notes.placed(m, pages_of(conn, root).content_of, placed[0])
    other = tmp_path / "Sling sheet.txt"
    other.write_text("Made-up sling sheet.", encoding="utf-8")
    alone = save_capture(conn, root, fs, SETTINGS, CaptureDraft(content=markup.placed_line("file", "Sling sheet.txt"), formatted=True,
                                                             task=q.ex.crane, files=[FileRow("Sling sheet.txt", str(other), placed="Sling sheet.txt")]),
                         datetime(2026, 11, 13, 9, 30))
    m = Model(conn)
    assert not quiet_notes.placed(m, pages_of(conn, root).content_of, m.captures[alone.capture_id].document_ids[0])  # no words


def test_log_progress_s_block_and_its_email_s_file_aren_t_drawn(sample_root, tmp_path):
    """Release 5.266 (step 3): an update Log progress saved (an Update and nothing else, release 5.139) with the email it
    sent as its file, as ``progress.log`` saves it, isn't drawn in All notes or a page read in place: its words are the
    History's (894), and its file is a file saved to the task."""
    conn, root, fs = sample_root
    q = make(conn, root, fs)
    sent = tmp_path / "Crane booking.msg"
    sent.write_bytes(b"made-up email")
    save_capture(conn, root, fs, SETTINGS, CaptureDraft(content="Asked Tom to confirm the crane.", task=q.ex.project, types={"update"},
                                                        update={"current_status": "Asked Tom to confirm the crane."},
                                                        files=[FileRow("Crane booking.msg", str(sent), "")]), datetime(2026, 11, 13, 9, 0))
    assert "Crane booking" in notes_page.get(conn, q.ex.project)  # on the page as DocRepo added it
    for html in (pages_of(conn, root).all_notes(q.ex.project, PageState())[0], ws.read_html(pages_of(conn, root), q.ex.project)[0]):
        assert "Asked Tom to confirm the crane." not in shown(html) and "Crane booking" not in shown(html)
    loud = pages_of(conn, root, quiet=False).all_notes(q.ex.project, PageState())[0]
    assert "Asked Tom to confirm the crane." in shown(loud) and "Crane booking" in shown(loud)
