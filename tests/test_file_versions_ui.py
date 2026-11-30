"""Versions of a file caught at Save, in the windows (release 5.206, the design workspace's docs/mods/workspace-files-plan.md,
decisions 915 and 916, as the data-safety review of 2026-11-30 ruled), driven offscreen over the sample data: a file DocRepo
holds already is asked about once, with Use the one there on Enter only for the same bytes in a saved file; a likely version
with Keep both on Enter and Replace it a click; Keep both saves as before; Esc stops the save; the pinned window asks over
itself; an answer that comes back with its draft is only the next question's default; a row on Link isn't offered Replace
it; a row answered Use the one there keeps its own description; and a save with no window never asks. ``confirm.run`` is
replaced, so no window waits. The examples are made up."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import datetime  # noqa: E402
from pathlib import Path  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog  # noqa: E402

from docrepo.config import Settings  # noqa: E402
from docrepo.duplicates import BOTH, REPLACE, USE  # noqa: E402
from docrepo.model import Model  # noqa: E402
from docrepo.save import CaptureDraft, FileRow, save_capture  # noqa: E402
from docrepo.ui import confirm  # noqa: E402
from docrepo.ui.capture_window import CaptureWindow  # noqa: E402
from docrepo.ui.context import AppContext  # noqa: E402

BEFORE = datetime(2026, 11, 2, 9, 30)
NOW = datetime(2026, 11, 9, 10, 0)
INSTALLATION, RIGGING = "T000008", "T000012"


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def ctx(qapp, sample_root):
    conn, root, fs = sample_root
    messages: list[tuple[str, str]] = []
    context = AppContext(conn, root, fs, Settings(me="P001"), notify=lambda t, m: messages.append((t, m)), now=lambda: NOW)
    context.messages = messages  # type: ignore[attr-defined]
    return context


@pytest.fixture
def window(ctx):
    w = CaptureWindow(ctx)
    w.resize(900, 700)
    w.show_capture(task=INSTALLATION)
    yield w
    w.hide()
    if w.pin_window is not None:
        w.pin_window.hide()
        w.pin_window.deleteLater()
    w.deleteLater()


def a_file(tmp_path: Path, name: str, text: str) -> Path:
    path = tmp_path / "share" / name
    path.parent.mkdir(exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def held_before(ctx, path: Path, task: str = RIGGING, saved: bool = True) -> str:
    """The file saved (or linked) on a task a week before, with no window: its document."""
    r = save_capture(ctx.conn, ctx.data_root, ctx.fs, ctx.settings, CaptureDraft(task=task, types={"note"},
                     files=[FileRow(path.name, str(path), "Lifts for the fan deck.", save_a_copy=saved)]), BEFORE)
    return Model(ctx.conn).captures[r.capture_id].documents[0].document


def answering(monkeypatch, button: str = "", key=None) -> list[confirm.Confirm]:
    """Each question shown offscreen, then a button clicked ("go", "other" or "stay") or a key pressed where the keyboard
    is; the questions asked, in order."""
    seen: list[confirm.Confirm] = []

    def run(box: confirm.Confirm) -> bool:
        seen.append(box)
        box.show()
        if button:
            getattr(box, button).click()
        else:
            QTest.keyClick(box.focusWidget() or box, key)
        accepted = box.result() == QDialog.DialogCode.Accepted
        box.close()
        return accepted

    monkeypatch.setattr(confirm, "run", run)
    return seen


def never_asked(monkeypatch) -> None:
    def run(box: confirm.Confirm) -> bool:
        raise AssertionError(f"asked: {box.title_label.text()}")

    monkeypatch.setattr(confirm, "run", run)


def files_of(ctx, task: str) -> list[str]:
    folder = ctx.data_root / "Tasks" / task / "Files"
    return sorted(p.name for p in folder.iterdir() if p.is_file()) if folder.is_dir() else []


def test_a_file_thats_there_already_is_asked_about_once_with_use_the_one_there_on_enter(window, ctx, tmp_path, monkeypatch):
    doc = held_before(ctx, a_file(tmp_path, "Pump curve.txt", "Design point 38 kW"))
    seen = answering(monkeypatch, key=Qt.Key.Key_Return)
    window.add_paths([str(a_file(tmp_path, "Pump curve from Dana.txt", "Design point 38 kW"))], saved=True)
    window.save()
    (box,) = seen
    assert box.title_label.text() == "DocRepo has Pump curve from Dana.txt already"
    assert box.text_label.text().startswith("It's the same file as Pump curve.txt, on Rigging plan, saved 2 Nov.")
    assert [b.text() for b in (box.stay, box.other, box.go)] == ["Keep both", "Replace it", "Use the one there"]
    assert box.go.isDefault() and box.go.objectName() == "primary" and box.other.objectName() == box.stay.objectName() == ""
    m = Model(ctx.conn)
    c = max(m.captures.values(), key=lambda x: x.id)
    assert [(d.document, d.save_a_copy) for d in c.documents] == [(doc, False)]
    assert files_of(ctx, INSTALLATION) == [] and not window.isVisible()


def test_keep_both_saves_as_before(window, ctx, tmp_path, monkeypatch):
    doc = held_before(ctx, a_file(tmp_path, "Pump curve.txt", "Design point 38 kW"))
    answering(monkeypatch, button="stay")
    window.add_paths([str(a_file(tmp_path, "Pump curve from Dana.txt", "Design point 38 kW"))], saved=True)
    window.save()
    m = Model(ctx.conn)
    c = max(m.captures.values(), key=lambda x: x.id)
    assert [d.document for d in c.documents] != [doc] and files_of(ctx, INSTALLATION) == ["2026-11-09 Pump curve from Dana.txt"]


def test_a_version_has_keep_both_on_enter(window, ctx, tmp_path, monkeypatch):
    """The review's ruling 4: a likely version is Keep both on Enter; Replace it is offered, and a click."""
    held_before(ctx, a_file(tmp_path, "Rigging plan.txt", "Lift 2: crane 3"))
    seen = answering(monkeypatch, key=Qt.Key.Key_Return)
    window.add_paths([str(a_file(tmp_path, "Rigging plan rev B.txt", "Lift 2: crane 4"))], saved=True)
    window.save()
    (box,) = seen
    assert box.title_label.text() == "Is Rigging plan rev B.txt a new version?"
    assert box.text_label.text().startswith("It looks like a version of Rigging plan.txt, on Rigging plan, saved 2 Nov.")
    assert box.stay.isDefault() and box.stay.objectName() == "primary" and box.other is not None and box.other.objectName() == ""
    assert files_of(ctx, RIGGING) == ["2026-11-02 Rigging plan.txt"] and files_of(ctx, INSTALLATION) == ["2026-11-09 Rigging plan rev B.txt"]


def test_replace_it_is_a_click(window, ctx, tmp_path, monkeypatch):
    doc = held_before(ctx, a_file(tmp_path, "Rigging plan.txt", "Lift 2: crane 3"))
    answering(monkeypatch, button="other")
    window.add_paths([str(a_file(tmp_path, "Rigging plan rev B.txt", "Lift 2: crane 4"))], saved=True)
    window.save()
    assert files_of(ctx, RIGGING) == ["2026-11-09 Rigging plan rev B.txt"]
    assert (ctx.data_root / "Tasks" / RIGGING / "Files" / "_old versions" / "2026-11-02 Rigging plan (replaced 2026-11-09).txt").exists()
    assert Model(ctx.conn).documents[doc].name == "Rigging plan rev B.txt"
    assert ctx.messages[-1][1].endswith("Rigging plan rev B.txt replaced Rigging plan.txt, which is kept in _old versions.")


def test_esc_stops_the_save_and_keeps_the_capture(window, ctx, tmp_path, monkeypatch):
    held_before(ctx, a_file(tmp_path, "Pump curve.txt", "Design point 38 kW"))
    before = set(Model(ctx.conn).captures)
    answering(monkeypatch, key=Qt.Key.Key_Escape)
    window.add_paths([str(a_file(tmp_path, "Pump curve copy.txt", "Design point 38 kW"))], saved=True)
    window.save()
    assert set(Model(ctx.conn).captures) == before and window.isVisible()
    assert [(e.row.name, e.row.answer, e.row.match) for e in window.files] == [("Pump curve copy.txt", "", None)]


def test_a_file_only_linked_there_has_no_replace_it(window, ctx, tmp_path, monkeypatch):
    held_before(ctx, a_file(tmp_path, "Pump curve.txt", "Design point 38 kW"), saved=False)
    seen = answering(monkeypatch, button="go")
    window.add_paths([str(a_file(tmp_path, "Pump curve (2).txt", "Design point 38 kW"))], saved=True)
    window.save()
    (box,) = seen
    assert box.other is None and box.stay.isDefault() and "Replace it" not in box.text_label.text()  # ruling 4: no saved file there
    assert "on Rigging plan, linked 2 Nov" in box.text_label.text()


def test_a_row_on_link_isnt_offered_replace_it(window, ctx, tmp_path, monkeypatch):
    """The review's ruling 4: Replace it is offered only for a row being saved."""
    held_before(ctx, a_file(tmp_path, "Rigging plan.txt", "Lift 2: crane 3"))
    seen = answering(monkeypatch, button="stay")
    window.add_paths([str(a_file(tmp_path, "Rigging plan rev B.txt", "Lift 2: crane 4"))], saved=False)
    window.save()
    (box,) = seen
    assert box.other is None and "Replace it" not in box.text_label.text()


def test_a_row_answered_use_keeps_its_own_description(window, ctx, tmp_path, monkeypatch):
    """The review's ruling 9: "Use the first file's description and choices" doesn't carry the first row's words onto a
    document that's there."""
    doc = held_before(ctx, a_file(tmp_path, "Pump curve.txt", "Design point 38 kW"))
    answering(monkeypatch, button="go")
    window.add_paths([str(a_file(tmp_path, "Lift study.txt", "Crane 2 at 80 percent")),
                      str(a_file(tmp_path, "Pump curve copy.txt", "Design point 38 kW"))], saved=True)
    first = next(e for e in window.files if e.row.name == "Lift study.txt")
    first.desc.setText("Fan deck lifts.")
    window.same_all.setChecked(True)
    window.save()
    m = Model(ctx.conn)
    assert m.documents[doc].description == "Lifts for the fan deck."
    assert any(d.description == "Fan deck lifts." and d.name == "Lift study.txt" for d in m.documents.values())


def test_the_pinned_window_asks_over_itself(window, ctx, tmp_path, monkeypatch):
    held_before(ctx, a_file(tmp_path, "Pump curve.txt", "Design point 38 kW"))
    seen = answering(monkeypatch, button="go")
    window.pin()
    window.add_paths([str(a_file(tmp_path, "Pump curve copy.txt", "Design point 38 kW"))], saved=True)
    window.save()
    assert seen[0].parentWidget() is window.pin_window


def test_a_carried_use_the_one_there_is_the_default_only_when_it_would_be_anyway(window, ctx, tmp_path, monkeypatch):
    """The review's ruling 3, and the second review's 3: Save's Undo brings the capture back as a draft with its rows'
    answers, and the next Save asks again. A carried Use the one there isn't Enter's for a likely version, where Use the
    one there would leave the new file unsaved: Keep both is."""
    doc = held_before(ctx, a_file(tmp_path, "Rigging plan.txt", "Lift 2: crane 3"))
    answering(monkeypatch, button="go")  # Use the one there, though Keep both was on Enter for a version
    results = []
    window.saved.connect(results.append)
    window.add_paths([str(a_file(tmp_path, "Rigging plan rev B.txt", "Lift 2: crane 4"))], saved=True)
    window.save()
    assert results[-1].undo is not None and results[-1].undo()
    assert [(e.row.answer, e.row.match) for e in window.files] == [(USE, doc)]
    seen = answering(monkeypatch, key=Qt.Key.Key_Return)
    window.save()
    (box,) = seen  # asked again
    assert box.stay.isDefault() and not box.go.isDefault()
    c = max(Model(ctx.conn).captures.values(), key=lambda x: x.id)
    assert [d.document for d in c.documents] != [doc] and not c.discarded


@pytest.mark.skipif(os.name != "nt", reason="Windows holds an open file where it is")
def test_a_carried_replace_it_is_the_next_questions_default(window, ctx, tmp_path, monkeypatch):
    """A refused save (the old file held open) keeps its rows' answers; the next Save asks again with Replace it on Enter."""
    held_before(ctx, a_file(tmp_path, "Rigging plan.txt", "Lift 2: crane 3"))
    old = ctx.data_root / "Tasks" / RIGGING / "Files" / "2026-11-02 Rigging plan.txt"
    answering(monkeypatch, button="other")
    window.add_paths([str(a_file(tmp_path, "Rigging plan rev B.txt", "Lift 2: crane 4"))], saved=True)
    with open(old, "rb"):
        window.save()
    assert window.isVisible() and [e.row.answer for e in window.files] == [REPLACE]
    seen = answering(monkeypatch, key=Qt.Key.Key_Return)
    window.save()
    (box,) = seen
    assert box.other.isDefault()
    assert files_of(ctx, RIGGING) == ["2026-11-09 Rigging plan rev B.txt"]


def test_two_rows_asked_in_turn_and_one_document_replaced_once(window, ctx, tmp_path, monkeypatch):
    held_before(ctx, a_file(tmp_path, "Rigging plan.txt", "Lift 2: crane 3"))
    seen: list[confirm.Confirm] = []

    def run(box: confirm.Confirm) -> bool:  # Replace it where it's offered, else Enter
        seen.append(box)
        box.show()
        (box.other.click() if box.other is not None else QTest.keyClick(box.focusWidget() or box, Qt.Key.Key_Return))
        box.close()
        return False

    monkeypatch.setattr(confirm, "run", run)
    window.add_paths([str(a_file(tmp_path, "Rigging plan rev B.txt", "Lift 2: crane 4")),
                      str(a_file(tmp_path, "Rigging plan rev C.txt", "Lift 2: crane 5"))], saved=True)
    rows = [e.row for e in window.files]
    window.save()
    assert [b.other is not None for b in seen] == [True, False]  # the second can't replace what the first replaces
    assert [r.answer for r in rows] == [REPLACE, BOTH]
    assert files_of(ctx, RIGGING) == ["2026-11-09 Rigging plan rev B.txt"] and "2026-11-09 Rigging plan rev C.txt" in files_of(ctx, INSTALLATION)


def test_a_save_with_no_window_never_asks(ctx, tmp_path, monkeypatch):
    path = a_file(tmp_path, "Pump curve.txt", "Design point 38 kW")
    held_before(ctx, path)
    never_asked(monkeypatch)
    held_before(ctx, path)  # Log progress's email, a T-mail's copy and filing save this way: both are kept
    assert files_of(ctx, RIGGING) == ["2026-11-02 Pump curve (2).txt", "2026-11-02 Pump curve.txt"]
