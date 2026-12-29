"""One person picked from everyone in People (release 5.321, the design workspace's
``docs/mods/email-notes-2026-12-28-plan.md``, decision 1581), offscreen: a few first and the rest under a line; found by any
part of a name or an alias; what's typed counting only when it says one person; two people of one name told apart; and a
wheel over the box changing nobody. The people are made up."""
from __future__ import annotations

import os
from dataclasses import fields

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from types import SimpleNamespace  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QWheelEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QLineEdit, QVBoxLayout, QWidget  # noqa: E402

from docrepo.model import Person  # noqa: E402
from docrepo.ui.person_pick import ID_ROLE, PersonPick  # noqa: E402

PEOPLE = {"P001": ("Priya Shah", ["PS"], None), "P002": ("Tom Becker", ["TB"], None), "P003": ("Dana Ruiz", [], "Maintenance"),
          "P004": ("Dana Ruiz", [], "Planning"), "P005": ("Mike Tomlin", [], None)}


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def made(qapp):
    people = {}
    for p, (name, aliases, group) in PEOPLE.items():
        person = Person.__new__(Person)
        for k, v in dict(id=p, name=name, aliases=aliases, group=group, email=None, status="active").items():
            object.__setattr__(person, k, v)
        people[p] = person
    model = SimpleNamespace(people=people, person_name=lambda p: people[p].name)
    host = QWidget()
    lay = QVBoxLayout(host)
    box = PersonPick(model, ["P002", "P001"], ["P003", "P004", "P005"], "P002")
    other = QLineEdit()
    lay.addWidget(box)
    lay.addWidget(other)
    heard: list[str] = []
    box.picked.connect(heard.append)
    host.show()
    host.activateWindow()
    QApplication.processEvents()
    yield SimpleNamespace(box=box, other=other, heard=heard)
    host.hide()
    host.deleteLater()


def type_in(box: PersonPick, words: str) -> None:
    box.setFocus()
    box.lineEdit().selectAll()
    QTest.keyClicks(box.lineEdit(), words)


def leave(made) -> None:
    """The keys gone elsewhere, as a click outside does: the list of names closes first."""
    made.box.completer().popup().hide()
    made.other.setFocus()


def test_a_few_first_then_a_line_then_everyone_else(made):
    texts = [made.box.itemText(i) for i in range(made.box.count())]
    assert texts == ["Tom Becker", "Priya Shah", "", "Dana Ruiz (Maintenance)", "Dana Ruiz (Planning)", "Mike Tomlin"]
    assert made.box.person() == "P002" and made.box.currentText() == "Tom Becker" and not made.heard


def test_typing_lists_who_has_it_and_enter_picks_the_one_person_it_says(made):
    type_in(made.box, "tom")
    found = made.box.completer()
    assert {found.completionModel().index(i, 0).data() for i in range(found.completionCount())} == {"Tom Becker", "Mike Tomlin"}
    QTest.keyClick(made.box.lineEdit(), Qt.Key.Key_Return)  # two people have it: nobody, and the words stay
    assert not made.heard and made.box.currentText() == "tom"
    type_in(made.box, "toml")
    QTest.keyClick(made.box.lineEdit(), Qt.Key.Key_Return)
    assert made.heard == ["P005"] and made.box.currentText() == "Mike Tomlin"


def test_a_row_of_the_typed_list_picks_that_very_person(made):
    type_in(made.box, "dana")
    popup = made.box.completer().popup()
    assert popup.isVisible()
    QTest.keyClick(popup, Qt.Key.Key_Down)
    QTest.keyClick(popup, Qt.Key.Key_Down)
    QTest.keyClick(popup, Qt.Key.Key_Return)
    assert made.heard == ["P004"] and made.box.currentText() == "Dana Ruiz (Planning)"


def test_an_alias_says_someone_and_a_whole_one_wins(made):
    type_in(made.box, "ps")
    leave(made)
    assert made.heard == ["P001"] and made.box.currentText() == "Priya Shah"


def test_leaving_on_words_that_say_nobody_or_two_picks_nobody(made):
    for words in ("zzz", "dana ruiz"):
        made.box.show_person("P002")
        made.heard.clear()
        type_in(made.box, words)
        assert made.box.person() == "P002" and made.box.typing()
        leave(made)
        assert made.heard == [""] and made.box.person() == "" and made.box.currentText() == ""


def test_emptied_is_nobody_and_its_own_name_changes_nothing(made):
    type_in(made.box, "Tom Becker")
    leave(made)
    assert not made.heard
    made.box.setFocus()
    made.box.lineEdit().clear()
    QTest.keyClick(made.box.lineEdit(), Qt.Key.Key_Return)
    assert made.heard == [""]


def test_the_list_itself_picks_and_a_wheel_doesnt(made):
    made.box.setCurrentIndex(1)
    made.box.activated.emit(1)
    assert made.heard == ["P001"]
    at = QPointF(5, 5)
    QApplication.sendEvent(made.box, QWheelEvent(at, at, QPoint(0, -120), QPoint(0, -120), Qt.MouseButton.NoButton,
                                                 Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False))
    assert made.heard == ["P001"] and made.box.person() == "P001"


def test_people_who_would_still_look_the_same_get_their_address_then_their_id(qapp):
    def person(p, name, group=None, email=None):
        return Person(**{**{f.name: None for f in fields(Person)}, "id": p, "name": name, "aliases": [], "group": group, "email": email, "status": "active"})

    people = {q.id: q for q in (person("P001", "Dana Ruiz", "Planning", "dana@example.com"), person("P002", "Dana Ruiz", "Planning", "d.ruiz@example.com"),
                                person("P003", "Dana Ruiz", "Stores"), person("P004", "Tom Becker", "Stores"), person("P005", "tom becker", "Stores"),
                                person("P006", "Priya Shah", "Planning"))}
    box = PersonPick(SimpleNamespace(people=people, person_name=lambda p: people[p].name), ["P001", "P004"], ["P002", "P003", "P005", "P006"])
    rows = {box.itemData(i, ID_ROLE): box.itemText(i) for i in range(box.count()) if box.itemData(i, ID_ROLE)}
    assert rows == {"P001": "Dana Ruiz (Planning, dana@example.com)", "P002": "Dana Ruiz (Planning, d.ruiz@example.com)", "P003": "Dana Ruiz (Stores)",
                    "P004": "Tom Becker (Stores, P004)", "P005": "tom becker (Stores, P005)", "P006": "Priya Shah"}
    for p, text in rows.items():
        box.show_person(p)
        assert box.currentText() == text and box.person() == p and box.itemData(box.found(text), ID_ROLE) == p
    box.deleteLater()
