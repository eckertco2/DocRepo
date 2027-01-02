"""The design tokens' colours and their themes (release 5.180, the redesign's decision 841), without Qt: ``libra.colours``
is read by the pages made outside ``libra.ui`` too, so it imports no Qt, and nor do they."""
from __future__ import annotations

import itertools
import math
import subprocess
import sys
from pathlib import Path

import pytest

from libra import colours, detail, markup

REPO = Path(__file__).resolve().parent.parent


@pytest.fixture
def keep_theme():
    """Each test leaves the theme as it found it, so no other test sees dark."""
    before = colours.theme()
    yield
    colours.use(before)


def test_the_two_themes_have_the_same_names():
    """Every name light has, dark has too, and no other (decision 14: a dark theme is a change of values, not of code)."""
    assert set(colours.DARK) == set(colours.LIGHT)
    assert set(colours.THEMES) == {"light", "dark"}


def test_use_sets_the_active_theme_and_refuses_any_other(keep_theme):
    assert colours.theme() == "light" and colours.colour("content") == colours.LIGHT["content"]
    colours.use("dark")
    assert colours.theme() == "dark" and colours.colour("content") == colours.DARK["content"] != colours.LIGHT["content"]
    assert colours.C.text == colours.DARK["text"] and colours.active() is colours.DARK
    colours.use("light")
    assert colours.colour("content") == colours.LIGHT["content"] and colours.C.text == colours.LIGHT["text"]
    for wrong in ("new", "classic", "system", "Dark", ""):
        with pytest.raises(ValueError, match="light and dark"):
            colours.use(wrong)
    assert colours.theme() == "light"
    with pytest.raises(AttributeError):
        colours.C.no_such_colour  # noqa: B018 - reading it is the test


def test_live_tables_answer_from_the_active_theme(keep_theme):
    """A table made when a module is imported follows a theme set after that."""
    table = colours.LiveMap({"plain": "content", "pair": ("text", "base")})
    row = colours.LiveList(["g1", "g2"])
    assert table["plain"] == colours.LIGHT["content"] and table["pair"] == (colours.LIGHT["text"], colours.LIGHT["base"])
    assert list(row) == [colours.LIGHT["g1"], colours.LIGHT["g2"]] and len(row) == 2 and row[0:1] == (colours.LIGHT["g1"],)
    assert "plain" in table and "other" not in table and table.get("other") is None
    colours.use("dark")
    assert table["plain"] == colours.DARK["content"] and row[1] == colours.DARK["g2"]


def test_the_pages_made_without_qt_follow_the_theme(keep_theme):
    """``markup``'s highlights and ticked lines, and ``detail``'s bars, are tokens read when a page is made."""
    ticked = markup.to_html("- [x] Rigging plan sent")
    assert colours.LIGHT["ticked"] in ticked
    assert markup.HIGHLIGHTS["yellow"] == colours.LIGHT["mark_yellow"]
    bar = detail.Pages._barred("words", detail.NEST_BAR, 0)
    assert f'bgcolor="{colours.LIGHT["nest_bar"]}"' in bar
    colours.use("dark")
    assert colours.DARK["ticked"] in markup.to_html("- [x] Rigging plan sent")
    assert markup.HIGHLIGHTS["yellow"] == colours.DARK["mark_yellow"]
    assert f'bgcolor="{colours.DARK["nest_bar"]}"' in detail.Pages._barred("words", detail.NEST_BAR, 0)


def test_the_colours_and_the_pages_import_no_qt():
    """The fast run imports no Qt (release 5.88), so the colours' home can't."""
    done = subprocess.run([sys.executable, "-c", "import sys, libra.colours, libra.markup, libra.detail\n"  # noqa: S603 - this repo's own Python, with a fixed script
                           "print(sorted(m for m in sys.modules if m.startswith(('PySide6', 'libra.ui'))))"],
                          cwd=REPO, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "[]"


# ---- release 5.225 (sections told apart, the design workspace's docs/mods/views-standard-plan.md, decision 1003) ----
#: The heads' own grounds: Today's bands (Critical, High, Medium), and the rest's.
HEAD_GROUNDS = ("head", "head_critical", "head_high", "head_medium")
#: Each band's ground beside its bin's tint, which it was in the trial.
BAND_TINTS = {"head_critical": "critical_bg", "head_high": "caution_bg", "head_medium": "info_bg"}


def _rgb(value: str) -> tuple[int, int, int]:
    return int(value[1:3], 16), int(value[3:5], 16), int(value[5:7], 16)


def _luminance(value: str) -> float:
    r, g, b = (x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in (c / 255 for c in _rgb(value)))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(a: str, b: str) -> float:
    hi, lo = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_a_heads_ground_is_its_own_and_its_words_keep_their_contrast(theme):
    """A section's head's faint ground is never a row's colour (the trial's three faults: Medium's head was the selected row's
    ``info_bg``, Not ranked's the pointer's ``hover``, Now's heading the current task's ``now``): none is within 6 of
    ``selected``, ``now``, ``hover`` or ``content`` on every one of R, G and B. The heads' words, ``text2`` (the third grey
    keeps no 4.5:1 on any ground that shows), ``text`` on the task page and the accent (Now's heading, a lit head's drop
    words), keep 4.5:1 on each."""
    t = colours.THEMES[theme]
    for name in HEAD_GROUNDS:
        for row in ("selected", "now", "hover", "content"):
            near = max(abs(a - b) for a, b in zip(_rgb(t[name]), _rgb(t[row]), strict=True))
            assert near > 6, (theme, name, row, t[name], t[row])
        for ink in ("text2", "text", "accent"):
            assert _contrast(t[ink], t[name]) >= 4.5, (theme, name, ink)
    assert _contrast(t["text3"], t["head"]) < 4.5  # why the heads' words went to the second grey


def test_the_bands_grounds_keep_their_hue_faint():
    """In light each band's ground is lighter than its bin's tint, in dark darker, and a step above ``content``; Medium's is off
    the accent's tint (``info_bg`` is ``selected``)."""
    for ground, tint in BAND_TINTS.items():
        assert _luminance(colours.LIGHT[ground]) > _luminance(colours.LIGHT[tint]), ground
        assert _luminance(colours.DARK[ground]) < _luminance(colours.DARK[tint]), ground
    for name in HEAD_GROUNDS:
        assert _luminance(colours.LIGHT[name]) < _luminance(colours.LIGHT["content"])
        assert _luminance(colours.DARK[name]) > _luminance(colours.DARK["content"])
    for theme in (colours.LIGHT, colours.DARK):
        assert theme["info_bg"] == theme["selected"] != theme["head_medium"]
        r, g, b = _rgb(theme["head_medium"])
        _sr, sg, sb = _rgb(theme["selected"])
        assert b > g and g - r >= 8 and sg > sb  # a sky blue; the accent's teal tint has more green than blue (5.346)


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_a_task_lines_words_are_a_faint_accent_that_reads(theme):
    """Release 5.293 (the design workspace's task lines plan, decision 1419): a task line's words in All notes are
    ``task_words``, a faint tint of the accent between ``text`` and ``accent`` (blue until 5.346), keeping 4.5:1 on ``content``; the pages draw them as
    ``.tw``."""
    t = colours.THEMES[theme]
    assert _contrast(t["task_words"], t["content"]) >= 4.5, (theme, t["task_words"])
    assert t["task_words"] not in (t["text"], t["accent"])
    r, g, b = _rgb(t["task_words"])
    assert min(g, b) - r >= 40  # the accent's teal, not a grey


# ---- release 5.346 (Libra's new look, the design workspace's docs/mods/libra-release-plan.md, decisions 1796 to 1799) ----
@pytest.mark.parametrize("theme", ["light", "dark"])
def test_white_words_read_on_the_primary_buttons_whole_gradient(theme):
    """White is 4.5:1 on both ends of the primary button's gradient, and on each flat accent a label sits on."""
    t = colours.THEMES[theme]
    for name in ("primary_a", "primary_b", "accent_fill", "accent_hover", "accent_pressed"):
        assert _contrast(t["on_accent"], t[name]) >= 4.5, (theme, name)


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_the_accent_reads_wherever_its_words_sit(theme):
    """In progress's and Medium's chips write the accent on its own tint; links sit on the page, the frame and a row's ground."""
    t = colours.THEMES[theme]
    for ground in ("content", "base", "selected", "info_bg", "now", "sunken", *HEAD_GROUNDS):
        assert _contrast(t["accent"], t[ground]) >= 4.5, (theme, ground)
    for name in ("mark_a", "branch1", "branch3"):  # marks with no words: 3:1
        assert _contrast(t[name], t["content"]) >= 3, (theme, name)


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_a_selected_projects_row_stands_out_from_the_projects_beside_it(theme):
    """``selected`` is a teal too since 5.346, so a selected project's row has one of its own: deeper than the others' in
    light, a fuller teal in dark, its words and its days still 4.5:1."""
    t = colours.THEMES[theme]
    assert math.dist(_oklab(t["project_bg"], "full colour"), _oklab(t["project_selected"], "full colour")) >= 0.029
    assert _contrast(t["text"], t["project_selected"]) >= 4.5 and _contrast(t["text2"], t["project_selected"]) >= 4.5


def test_no_white_words_sit_on_the_logos_colours_or_the_mint():
    """Decision 1797: white isn't readable on ``brand``, ``brand_b`` or ``mark_b``, so no style sheet makes one a ground
    behind words: they're in the icon, the wash and the marks only, which are painted."""
    from libra.ui import tokens

    for name in ("brand", "brand_b", "mark_b"):
        assert _contrast("#ffffff", colours.LIGHT[name]) < 4.5
    for template in (tokens._QSS.template, tokens._CSS.template):
        for name in ("brand", "brand_b", "mark_a", "mark_b"):
            assert f"${name}" not in template and f"${{{name}}}" not in template, name


# ---- release 5.323 (windows told apart, the design workspace's docs/mods/email-notes-2026-12-28-plan.md, decision 1596) ----
KIND_COLOURS = [n for n in colours.LIGHT if n.startswith("kind_")]
#: How red-green colour blindness sees a colour, on linear light (Machado, Oliveira and Fernandes, 2009, at full strength).
SEEN_AS = {
    "full colour": ((1, 0, 0), (0, 1, 0), (0, 0, 1)),
    "protanopia": ((0.152286, 1.052583, -0.204868), (0.114503, 0.786281, 0.099216), (-0.003882, -0.048116, 1.051998)),
    "deuteranopia": ((0.367322, 0.860646, -0.227968), (0.280085, 0.672501, 0.047413), (-0.011820, 0.042940, 0.968881)),
}


def _oklab(value: str, seen: str) -> tuple[float, float, float]:
    """A colour as an eye of that kind sees it, in OKLab, where equal steps look about equally far apart."""
    light = [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in (c / 255 for c in _rgb(value))]
    r, g, b = (min(1.0, max(0.0, sum(m * x for m, x in zip(row, light, strict=True)))) for row in SEEN_AS[seen])
    long, medium, short = ((x * r + y * g + z * b) ** (1 / 3) for x, y, z in (
        (0.4122214708, 0.5363325363, 0.0514459929), (0.2119034982, 0.6806995451, 0.1073969566), (0.0883024619, 0.2817188376, 0.6299787005)))
    return (0.2104542553 * long + 0.7936177850 * medium - 0.0040720468 * short,
            1.9779984951 * long - 2.4285922050 * medium + 0.4505937099 * short,
            0.0259040371 * long + 0.7827717662 * medium - 0.8086757660 * short)


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_the_kinds_of_window_are_seen_on_a_window_and_told_apart(theme):
    """Seven colours, each 3:1 or more on the frame and on the surface, and every two of them well apart (0.1 in OKLab,
    where 0.02 is about the least that shows), as red-green colour blindness sees them too."""
    t = colours.THEMES[theme]
    assert len(KIND_COLOURS) == 7
    for name in KIND_COLOURS:
        for ground in ("base", "content"):
            assert _contrast(t[name], t[ground]) >= 3, (theme, name, ground)
    for seen in SEEN_AS:
        for a, b in itertools.combinations(KIND_COLOURS, 2):
            assert math.dist(_oklab(t[a], seen), _oklab(t[b], seen)) >= 0.1, (theme, seen, a, b)


def test_white_shows_on_each_kinds_icon():
    """The icons' grounds are light's in both themes, with the glyph in ``brand_ink``."""
    assert all(_contrast(colours.LIGHT[n], colours.LIGHT["brand_ink"]) >= 3 for n in KIND_COLOURS)
