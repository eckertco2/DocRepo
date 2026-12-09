"""Pictures and files in the capture window's text, without Qt (release 5.255, the design workspace's
``docs/mods/notes-tasks-plan.md``, release G: decisions 1108 and 1109): their lines' markup, Save making each line name its
document, the notes page writing each where it sat, a drawing's clipboard told from Word's, and the other readers of the
text. ``test_text_pictures.py`` has the window itself. Every name here is made up."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from docrepo import clip_html, drafts, edits, items, markup, notes_page, paste
from docrepo.captures import capture_folder
from docrepo.config import Settings
from docrepo.layer0 import Part
from docrepo.model import Model
from docrepo.save import Attachment, CaptureDraft, FileRow, save_capture

AT = datetime(2026, 10, 8, 14, 10)
SETTINGS = Settings(me="P001")
PICTURE = "Picture 2026-10-08 1410.png"
CLIPBOARDS = Path(__file__).parent / "fixtures" / "clipboard"
PNG = bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806000000"
                    "1f15c4890000000d49444154789c6360f8cf00000301010018dd8db00000000049454e44ae426082")


# ---- the lines ----
def test_a_picture_s_and_a_file_s_line_read_back_as_they_were_written():
    for kind, name in (("picture", PICTURE), ("file", "Lift plan (rev B).pdf"), ("picture", "Sketch #2 ?.png"), ("file", "Odd ] name\\.txt")):
        line = markup.placed_line(kind, name)
        p = markup.placed_of(line)
        assert p == markup.Placed(kind, name, key=name), line
        saved = markup.placed_line(kind, name, "D000123")
        assert markup.placed_of(saved) == markup.Placed(kind, name, document="D000123")
        assert markup.placed_key(markup.placed_url(kind, name)) == (kind, name)  # a name with # or ? stays one name
    assert markup.placed_line("picture", PICTURE) == f"![{PICTURE}](capimg:{PICTURE})"
    assert markup.placed_line("file", "Lift plan.pdf", "D000040") == "[File: Lift plan.pdf](document:D000040)"
    # Anything else stays words: a link, a file line without its words, a key that isn't its name, a document not an ID.
    for line in ("[the plan](https://example.com/plan)", "[Lift plan.pdf](capfile:Lift plan.pdf)", "![a.png](capimg:b.png)",
                 "![a.png](capfile:a.png)", "![a.png](document:plan)", "Rigging plan ![a.png](capimg:a.png)"):
        assert markup.placed_of(line) is None, line


def test_a_placed_line_is_markup_with_no_words_of_its_own():
    text = f"Rigging plan for P-204A\n{markup.placed_line('picture', PICTURE)}\n- Dana checks the slings"
    assert markup.is_formatted(markup.placed_line("picture", PICTURE)) and markup.has_placed(text)
    assert markup.to_plain(text) == "Rigging plan for P-204A\n\n- Dana checks the slings"  # titles, search and items as before
    html = markup.to_html(text)
    assert f'<img src="{markup.placed_url("picture", PICTURE)}">' in html
    assert "Picture: Lift plan.pdf" not in html
    # Saved, it names its document: a page that shows the capture's text says its name.
    saved = markup.to_html(markup.placed_line("file", "Lift plan.pdf", "D000040"))
    assert "File: Lift plan.pdf" in saved and "<img" not in saved
    assert markup.to_line_html(markup.placed_line("picture", PICTURE, "D000041")) == f"Picture: {PICTURE}"
    assert not markup.has_placed("Rigging plan\n![a.png](https://example.com/a.png)")


def test_save_s_swap_names_each_line_s_document_and_drops_a_line_with_no_file():
    text = "\n".join(["Before", markup.placed_line("picture", PICTURE), markup.placed_line("file", "Lift plan.pdf"),
                      markup.placed_line("picture", "Gone.png"), "After"])
    swapped = markup.swap_placed(text, {PICTURE: ("D000041", PICTURE), "Lift plan.pdf": ("D000042", "2026-10-08 Lift plan.pdf")})
    assert swapped.split("\n") == ["Before", f"![{PICTURE}](document:D000041)", "[File: 2026-10-08 Lift plan.pdf](document:D000042)", "After"]
    assert markup.swap_placed("No lines here", {}) == "No lines here"


def test_items_keep_a_placed_line_as_it_is():
    text = f"@Dana to check the slings\n{markup.placed_line('picture', PICTURE)}"
    names = items.Names([], [])
    assert items.store(text, names, True).split("\n")[1] == markup.placed_line("picture", PICTURE)


def test_a_copy_of_the_text_says_each_picture_and_file_by_name():
    lines = clip_html.from_markup(["Before", markup.placed_line("picture", PICTURE), markup.placed_line("file", "Lift plan.pdf")])
    assert [notes_page.read_line(x).text for x in lines] == ["Before", f"Picture: {PICTURE}", "File: Lift plan.pdf"]


def test_a_draft_s_entry_counts_its_text_s_pictures_and_skips_their_lines():
    d = drafts.Draft("X1", {"content": f"{markup.placed_line('picture', PICTURE)}\nCrane pad photo", "formatted": True,
                            "files": [], "text_pictures": [{"name": PICTURE, "stored": f"pictures/1 {PICTURE}"}]})
    assert d.words() == "Crane pad photo" and d.file_count() == 1
    alone = drafts.Draft("X2", {"content": markup.placed_line("picture", PICTURE), "formatted": True, "files": [],
                                "text_pictures": [{"name": PICTURE, "stored": f"pictures/1 {PICTURE}"}]})
    assert alone.words() == PICTURE


# ---- a drawing's clipboard ----
def test_a_drawing_is_told_by_its_html_s_program():
    assert paste.is_drawing((CLIPBOARDS / "powerpoint.html").read_text(encoding="utf-8"))
    assert paste.is_drawing('<html><head><meta name="Generator" content="Microsoft Visio 16"></head><body>V-110</body></html>')
    assert paste.is_drawing("<meta content='Microsoft PowerPoint 15' name='generator'>")
    for name in ("word", "outlook", "web", "word-pictures"):
        assert not paste.is_drawing((CLIPBOARDS / f"{name}.html").read_text(encoding="utf-8")), name
    assert not paste.is_drawing('<meta name=Generator content="Microsoft Excel 15">') and not paste.is_drawing("")
    assert not paste.is_drawing("<p>Microsoft PowerPoint 15 generator notes</p>")


# ---- Save and the page ----
def _picture_row(name: str, fs) -> FileRow:
    attachment = Attachment(name, save=lambda target: fs.write_picture(target, PNG), size=len(PNG))
    return FileRow(name, None, part=Part("picture", name, attachment=attachment, size=len(PNG), pasted=True), placed=name)


def test_save_names_each_line_s_document_and_the_page_shows_it_where_it_sat(sample_root, tmp_path):
    conn, data_root, fs = sample_root
    plan = tmp_path / "Lift notes.txt"
    plan.write_text("Sling angle 60 degrees", encoding="utf-8")
    content = "\n".join(["Rigging plan for P-204A", markup.placed_line("picture", PICTURE), "The sling angle, as Mike set it",
                         markup.placed_line("file", "Lift notes.txt"), markup.placed_line("picture", "Left out.png"), "Tom to sign it off"])
    files = [_picture_row(PICTURE, fs), FileRow("Lift notes.txt", str(plan), placed="Lift notes.txt")]
    r = save_capture(conn, data_root, fs, SETTINGS, CaptureDraft(content=content, formatted=True, task="T000012", files=files), AT)
    m = Model(conn)
    c = m.captures[r.capture_id]
    picture, notes = (m.documents[d] for d in c.document_ids)
    assert picture.name == PICTURE and notes.name == "Lift notes.txt" and c.formatted
    # capture.md keeps each line, naming its document; the one with no file (its row gone) isn't kept.
    kept = (capture_folder(data_root, c.id, c.saved) / "capture.md").read_text(encoding="utf-8")
    assert f"Rigging plan for P-204A\n![{PICTURE}](document:{picture.id})\nThe sling angle, as Mike set it\n" \
           f"[File: Lift notes.txt](document:{notes.id})\nTom to sign it off" in kept
    assert "Left out" not in kept and "capimg" not in kept and "capfile" not in kept
    # The page: each where it sat, a picture with its line for what it shows, and no file lines after the text.
    page = notes_page.get(conn, "T000012").split("\n")
    i = page.index("Rigging plan for P-204A")
    assert page[i:i + 6] == ["Rigging plan for P-204A", notes_page.item_line("picture", PICTURE, picture.id), "  - ",
                             "The sling angle, as Mike set it", notes_page.file_line(f"File: Lift notes.txt, {notes.description}", notes.id),
                             "Tom to sign it off"]
    assert sum(picture.id in x for x in page) == 1 and sum(notes.id in x for x in page) == 1
    # The PNG is in the capture's folder, and each file has its card (release 5.254).
    saved = edits.source_of(data_root, m, picture.id)
    assert saved.parent.name == "attachments" and saved.read_bytes() == PNG
    for d in (picture, notes):
        assert (data_root / "Documents" / d.id / "card.md").is_file()


def test_a_capture_of_a_picture_alone_keeps_it_and_has_no_caption(sample_root):
    conn, data_root, fs = sample_root
    content = markup.placed_line("picture", PICTURE)
    r = save_capture(conn, data_root, fs, SETTINGS,
                     CaptureDraft(content=content, formatted=True, task="T000012", files=[_picture_row(PICTURE, fs)]), AT)
    m = Model(conn)
    c = m.captures[r.capture_id]
    assert c.formatted and len(c.document_ids) == 1
    page = notes_page.get(conn, "T000012")
    assert page.endswith(f"\n{notes_page.item_line('picture', PICTURE, c.document_ids[0])}\n  - ")
    assert not any(notes_page.read_line(x).kind == "caption" and c.id in x for x in page.split("\n"))


def test_a_capture_saved_before_keeps_its_files_after_its_text(sample_root):
    conn, data_root, fs = sample_root
    m, stories = edits.stories_for(conn, data_root, AT)
    c = next(x for x in sorted(m.captures.values(), key=lambda x: x.id) if x.document_ids and x.task and not x.page_made)
    block = notes_page.block(m, stories, c, c.task, "Words of its own")
    assert "Words of its own" in block
    i = block.index("Words of its own")
    assert all(d in " ".join(block[i + 1:]) for d in c.document_ids)  # each file after the words, as before
