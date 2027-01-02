"""The design tokens' colours (``libra.ui.tokens`` has the rest: type, sizes, the palette and the style sheets).

They're kept here, outside ``libra.ui``, so the pages' HTML made without Qt (``detail``, ``markup``) names them too,
and the fast run still imports no Qt. Release 5.180 (the redesign's decision 841) made them answer from a theme: ``use``
sets the active set, light or dark, and ``colour``, ``C``, ``active`` and the live tables answer from it when they're
read, so a theme set at start-up reaches everything drawn after it. ``libra.ui.tokens`` re-exports all of this.
"""
from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence

# ---- colour (decisions 8, 9, 11 to 13; contrast checked against WCAG 2.2 AA) ----
LIGHT = {
    # Release 5.181 (the redesign's decisions 842 and 843, its plan's section 3): hue-free greys and one accent: indigo
    # until release 5.346 (Libra's new look, decisions 1792 to 1803), the logo's deep teal since.
    "base": "#f6f6f7",        # the frame: the sidebar, the top bar, footers
    "content": "#ffffff",     # the surface: lists, pages, inputs, cards
    "sunken": "#f4f4f6",      # panels inside the surface, soft buttons, the type strip
    "field": "#ebebee",       # a field set on the frame (the search box)
    "hover": "#f0f0f2",       # under the pointer, and the secondary button's fill
    "pressed": "#e6e6ea",
    "nav_selected": "#e8e8eb",  # the sidebar's open view
    "selected": "#e3f4f0",    # a selected row: the accent's tint
    "now": "#f0f9f7",         # the current task's row under Now on Today (release 5.177, decision 828): lighter than selected
    "text": "#18181b",        # 17.7:1 on white
    "text2": "#5c5c66",       # descriptions and commands, 6.6:1 on white
    "text3": "#74747e",       # facts, the names of facts, dates and counts, 4.6:1 on white
    "disabled": "#a1a1aa",    # disabled controls only
    "stroke": "#ececef",      # the one hairline: cards, dividers, pane edges
    "stroke_strong": "#dedee3",  # a field's even edge (decision 848)
    "control": "#b9b9c2",     # a tick box's edge
    # The accent as ink (decision 844's six jobs): focus, the open view's icon, in progress, links. Deep teal since release
    # 5.346, 5.2:1 on white and 4.5:1 or more on ``selected`` and every head's ground.
    "accent": "#0a7a70",
    "accent_fill": "#0a7a70",  # the accent as a flat fill: a picked chip, a step's number; white on it is 5.2:1
    "accent_hover": "#09726a",
    "accent_pressed": "#08655e",
    "on_accent": "#ffffff",
    "info_bg": "#e3f4f0", "info_line": "#b5ded6",  # the accent's family where nothing is selected: chips, a mention, a drop's overlay
    "parked": "#6b5fa8", "parked_bg": "#efedf7",
    "caution": "#a85a00", "caution_bg": "#fdf1dc", "caution_line": "#f1d9a8",   # filled from the capture text, warnings
    "critical": "#c9302c", "critical_bg": "#fdecea",                           # overdue, over capacity, errors
    "success": "#177a3a", "success_bg": "#e3f4e8",
    "scroll": "#cfcfd6", "scroll_hover": "#a9a9b3",
    # Plant events: their bars, lane and band.
    "event": "#b07a12", "event_bg": "#f7e3b5", "event_ink": "#6e4700",
    # The Timeline's lanes: a small dot beside dark words, never the words' colour or a band of it (the review's decision V4).
    "lane1": "#2a78d6", "lane2": "#eb6834", "lane3": "#1baf7a", "lane4": "#eda100", "lane5": "#e87ba4", "lane6": "#008300", "lane7": "#6250d6", "lane8": "#e34948",
    # Hours a week on the Timeline's bars, light to dark, and the text on each.
    "hour1": "#86b6ef", "hour2": "#5598e7", "hour3": "#256abf", "hour4": "#184f95", "hour5": "#0d366b",
    "hour_ink1": "#0b1b2e", "hour_ink2": "#0b1b2e", "hour_ink3": "#ffffff", "hour_ink4": "#ffffff", "hour_ink5": "#ffffff",
    # The Timeline page (release 5.40): bars' one colour, the team chart's hours within capacity, and a week's load, a cell's
    # steps from under 40% to 125% or more, with the text on the last.
    "bar": "#6e6e7a", "bar_soft": "#a6a6b0",
    "load1": "#f4f4f5", "load2": "#e1e2e3", "load3": "#f7d894", "load4": "#e6a6a0", "load5": "#b3261a", "load5_ink": "#ffffff",
    # The capture window's item cards, each kind's edge, and its references.
    "item_task": "#e3ecf7", "item_note": "#e0f1ee", "item_update": "#f6ecd8", "item_decision": "#ece6f6", "item_date": "#e8f0dc", "item_heading": "#e9edf1",
    "ref_task": "#0a7a70", "ref_task_bg": "#e3f4f0",
    # Categories: the top-level tasks' colours (decision 9), as marks, never as text.
    "g1": "#3b78c4", "g2": "#2e9483", "g3": "#c08419", "g4": "#8460c2",
    # Priorities (release 5.81): a task row's left edge, as marks, never as text, each 3:1 or more on white and on hover.
    "pri_critical": "#c42b1c", "pri_high": "#c27400", "pri_medium": "#3b78c4", "pri_parking": "#7f8b98",
    # File types (the Task view, release 5.34): their icons' colours only, never text's, each 3:1 or more on white.
    "type_doc": "#2b579a", "type_sheet": "#217346", "type_slides": "#c43e1c", "type_pdf": "#b30b00", "type_picture": "#8460c2",
    "type_mail": "#1d5e98", "type_drawing": "#2e9483", "type_link": "#5a6571", "type_other": "#5a6571",
    # Colours that were written as numbers outside the tokens until release 5.180 (decision 841), at the values they had.
    # The bars beside a follow-up's lines in its meeting's notes, a meeting's unfolded notes and moved lines (``detail``).
    "nest_bar": "#b5ded6", "unfold_bar": "#dedee3", "moved_bar": "#7fb7a8",  # info_line's and stroke_strong's values since 5.181
    # Release 5.202 (lane C, the notes history plan's decision 899): the soft edge down the workspace's own blocks in All notes,
    # the accent's tint, half the accent and half the page.
    "own_edge": "#84bcb8",
    # Release 5.293 (lane C, the design workspace's docs/mods/task-lines-plan.md, decision 1419): a task line's words in All
    # notes, a faint tint of the accent, 45% of the way from ``text`` to ``accent`` (blue until 5.346, green since): told from
    # the words, not taking the eye from them.
    "task_words": "#124441",
    # Ticked checklist lines' words (decision 91) and the highlights, as pages and the editor show them (``markup``).
    "ticked": "#5c5c66", "mark_yellow": "#fff1a8", "mark_green": "#cdeccd", "mark_pink": "#f8d0e3",
    # Release 5.282 (decision 1314): the shadow under a bar drawn in a window rather than as one, the bar over the words
    # selected, at 14% as board E draws it; a top-level floating window's is Windows' own.
    "shadow": "#18181b",
    # Libra's own icon, for the tray, the title bars, the taskbar and the sidebar's head (``app_icon``), its tile running from
    # ``brand`` to ``brand_b`` (release 5.346, decision 1792), and the faint wash in the windows' corners (``wash``). The same
    # in every theme. Marks and grounds only: no white words on either (decision 1797).
    "brand": "#0c9a8c", "brand_b": "#4fdc9c", "brand_ink": "#ffffff",
    # Release 5.346 (decision 1799): the gradient. ``primary_a`` to ``primary_b`` is the primary button's, white on its lighter
    # end 4.5:1; ``mark_a`` to ``mark_b`` a progress bar's and a selected row's marker's, which carry no words. A ticked box
    # and a switch that's on run from ``primary_a`` to ``mark_b`` (``tokens.tick_fill``).
    "primary_a": "#09756c", "primary_b": "#0d8577", "mark_a": "#0b8f82", "mark_b": "#35c493",
    # Lane D, release 5.187 (decision 863): a confirmation's doing button for what can't be undone, filled as the primary is.
    "critical_fill": "#c9302c", "critical_hover": "#b32a27", "critical_pressed": "#9e2522",
    # Release 5.225 (decisions 962 and 1003): the faint ground behind a section's head, on Today, in the lists and on the
    # task page; since release 5.340 (decision 1662) a band's is its whole zone's, under its rows too. A band's is its bin's hue, lighter than its ``_bg``; Medium's a pale sky blue, off the accent's tint; ``head``
    # (Not ranked, Parking lot, Now, the folds, the lists' heads, the task page's) a near-white grey. None is within 6 of
    # ``selected``, ``now``, ``hover`` or ``content`` on every channel, and the heads' words (``text2``) keep 4.5:1 on each.
    "head": "#f7f7f6", "head_critical": "#fdf1ef", "head_high": "#fdf5e6", "head_medium": "#e6f2fc",
    # Release 5.270 (lane C, the file navigation plan's decision 1322): a link's app's mark, a rounded square in its colour
    # with the app's letters in white, so each is 4:1 or more under white and 3:1 or more on white. Icons only, never text.
    "type_teams": "#5b5fc7", "type_onenote": "#7719aa", "type_powerbi": "#9a7700", "type_sharepoint": "#0f6cbd", "type_onedrive": "#1c7fc4",
    # Release 5.277 (lane C, the file navigation plan's decision 1329): a conversation's branches on the work window's Emails
    # page, their rails and dots, four in turn: the accent first, then the mock's orange, an indigo (a teal until 5.346 made the accent one) and a violet, each 3:1 or
    # more on ``content``, ``now`` (an opened conversation's ground) and ``selected``. Lines and dots only, never text.
    "branch1": "#0a7a70", "branch2": "#d4583a", "branch3": "#4a54d1", "branch4": "#9a4fc4",
    # Release 5.323 (the design workspace's docs/mods/email-notes-2026-12-28-plan.md, decision 1596): the seven kinds of
    # window, for the line across each one's top and its icon's ground (light's in both themes, white on it). 3:1 or more on
    # ``base`` and ``content``, and apart by lightness as well as hue, for red-green colour blindness (``test_colours``).
    "kind_capture": "#1f8378", "kind_browse": "#4a54d1", "kind_work": "#d26607", "kind_progress": "#7a5200",
    "kind_meeting": "#8f1a86", "kind_copilot": "#967dd2", "kind_lookup": "#3c3e45",
    # Release 5.340 (the design workspace's docs/mods/email-notes-2026-12-29-second-plan.md, decisions 1660 to 1663): the kinds
    # told apart. A project's teal as ink (its layers), its row's ground (15% of it on ``content``, solid, so it's the same on
    # every priority zone) and that under the pointer; a collection's faint grey, and under the pointer; and the lines down
    # the task tree, a project's (55% of its teal) and any other parent's.
    "project": "#0f7a6c", "project_bg": "#dbebe9", "project_hover": "#cae2df",
    # A selected project's row (release 5.346): its teal deeper still, as ``selected``, teal too now, is lighter than its ground.
    "project_selected": "#badfd9",
    "collection_bg": "#f5f5f5", "collection_hover": "#ebebeb", "project_line": "#7bb6ae", "tree_line": "#cfcfd6",
    # Release 5.337 (the design workspace's docs/mods/capture-two-parts-plan.md, decision 1670): the item box's chips. A project's
    # name on ``project_bg``, 4.5:1 or more on it (its teal alone is 4.25), and the dashed edge of a collection still to make.
    "project_ink": "#0b6458", "collection_line": "#a9a9b3",
    # Its heads' words in each priority zone's own colour (decision 1662), 4.5:1 or more on the zone's ground.
    "ink_critical": "#b8281a", "ink_high": "#955900", "ink_medium": "#2f69ad", "ink_parking": "#606b77",
    "zone_none": "#f5f5f7", "zone_parking": "#f8f8fa",
}
#: The dark theme's values (decision 14): the same names. Not offered yet; release 5.194 settles how dark looks.
DARK = {
    "base": "#141416", "content": "#1b1b1e", "sunken": "#232327", "field": "#222226", "hover": "#26262b", "pressed": "#2e2e34",
    "nav_selected": "#2a2a30", "selected": "#153a36", "now": "#12302d",
    "text": "#ececef", "text2": "#a3a3ad", "text3": "#82828c", "disabled": "#5f5f68", "stroke": "#28282d", "stroke_strong": "#38383f",
    "control": "#55555e", "accent": "#5fd4c0", "accent_fill": "#0c7d73", "accent_hover": "#0d8577", "accent_pressed": "#0a6f66", "on_accent": "#ffffff",
    "info_bg": "#153a36", "info_line": "#24635b", "parked": "#b3a8e6", "parked_bg": "#2d2b3d",
    "event": "#dca64a", "event_bg": "#3a2e13", "event_ink": "#f0d49a",
    "lane1": "#6fa6e8", "lane2": "#f08a69", "lane3": "#56c2b0", "lane4": "#dca64a", "lane5": "#ee9fbd", "lane6": "#5cbf86", "lane7": "#ad8ee8", "lane8": "#f3968e",
    "hour1": "#1c3a5e", "hour2": "#25507f", "hour3": "#3a70ad", "hour4": "#6699d4", "hour5": "#9cc0ea",
    "hour_ink1": "#ffffff", "hour_ink2": "#ffffff", "hour_ink3": "#ffffff", "hour_ink4": "#0b1b2e", "hour_ink5": "#0b1b2e",
    "bar": "#8e8e9a", "bar_soft": "#5c5c66",
    "load1": "#343434", "load2": "#454545", "load3": "#6b5220", "load4": "#8a3a32", "load5": "#e8776c", "load5_ink": "#1b1b1b",
    "item_task": "#1f3447", "item_note": "#1c3532", "item_update": "#3a2e13", "item_decision": "#2d2b3d", "item_date": "#26331c", "item_heading": "#333333",
    "ref_task": "#5fd4c0", "ref_task_bg": "#1c3532",
    "caution": "#e5b25d", "caution_bg": "#3a2e13", "caution_line": "#5a4720", "critical": "#f0857d", "critical_bg": "#3e1f1c",
    "success": "#6fcf8e", "success_bg": "#1b3323", "scroll": "#4a4a52", "scroll_hover": "#6a6a74",
    "g1": "#6fa6e8", "g2": "#56c2b0", "g3": "#dca64a", "g4": "#ad8ee8",
    "pri_critical": "#f3968e", "pri_high": "#e8b85c", "pri_medium": "#6fa6e8", "pri_parking": "#8a949e",
    "type_doc": "#7fa7e6", "type_sheet": "#5cbf86", "type_slides": "#f08a69", "type_pdf": "#f3968e", "type_picture": "#ad8ee8",
    "type_mail": "#7cb0e2", "type_drawing": "#56c2b0", "type_link": "#a0aab4", "type_other": "#a0aab4",
    "nest_bar": "#24635b", "unfold_bar": "#38383f", "moved_bar": "#4f8f80",
    "own_edge": "#3d786f",
    # Release 5.293: a task line's words, the same mix from ``text`` to ``accent``.
    "task_words": "#ade1da",
    "ticked": "#a3a3ad", "mark_yellow": "#5a4d12", "mark_green": "#1f4224", "mark_pink": "#4d2438",
    "shadow": "#000000",
    "brand": "#0c9a8c", "brand_b": "#4fdc9c", "brand_ink": "#ffffff",
    # Release 5.346: the primary button's gradient is light's, as white words on it need 4.5:1 here too.
    "primary_a": "#09756c", "primary_b": "#0d8577", "mark_a": "#1fae9c", "mark_b": "#4fdc9c",
    # Lane D, release 5.187: the danger button's fill, dark enough for white words (6.5 to 1), as accent_fill is.
    "critical_fill": "#b8372f", "critical_hover": "#c4453c", "critical_pressed": "#a3302a",
    # Release 5.225: the heads' grounds a step above ``content``, each band's hue kept, darker than its ``_bg``.
    "head": "#222224", "head_critical": "#2b1e1f", "head_high": "#29241a", "head_medium": "#1c2632",
    # Release 5.270: the apps' marks, white letters 3.5:1 or more on each, each 3:1 or more on ``content``.
    "type_teams": "#6a6fd6", "type_onenote": "#9248c6", "type_powerbi": "#a07f00", "type_sharepoint": "#2b7ccc", "type_onedrive": "#2f8fd2",
    # Release 5.277: a conversation's branches, 5:1 or more on ``content``, ``now`` and ``selected``.
    "branch1": "#5fd4c0", "branch2": "#f08a69", "branch3": "#8f97f7", "branch4": "#c08ef0",
    # Release 5.323: the kinds of window's lines, 3:1 or more on ``base`` and ``content``.
    "kind_capture": "#84ead9", "kind_browse": "#7682f7", "kind_work": "#d9641f", "kind_progress": "#f2cf3a",
    "kind_meeting": "#b04a90", "kind_copilot": "#c4a8fb", "kind_lookup": "#9b9b9f",
    # Release 5.340: a project's teal (20% of it on ``content``, 28% under the pointer), a collection's grey, the tree's lines.
    "project": "#5fc9b6", "project_bg": "#293e3c", "project_hover": "#2e4c49", "project_selected": "#0a423a",
    "collection_bg": "#242427", "collection_hover": "#2d2d30", "project_line": "#407b72", "tree_line": "#4a4a53",
    "project_ink": "#5fc9b6", "collection_line": "#5f5f68",
    "ink_critical": "#f3968e", "ink_high": "#e8b85c", "ink_medium": "#6fa6e8", "ink_parking": "#8a949e",
    "zone_none": "#212124", "zone_parking": "#1f1f22",
}

#: The themes by name.
THEMES: dict[str, dict[str, str]] = {"light": LIGHT, "dark": DARK}
_active = ["light"]

#: The markup window's marks (release 5.256, the design workspace's docs/mods/notes-tasks-plan.md, decision 1111): red, the
#: first, then yellow, blue and black, by name. They're drawn into a picture's marked-up copy, so they're the same in every
#: theme, as ``brand`` is: marks on a picture, not the look. A text box's words sit on ``MARK_GROUND``.
MARKS: dict[str, str] = {"Red": "#d92d20", "Yellow": "#f5c400", "Blue": "#1f6feb", "Black": "#18181b"}
MARK_GROUND = "#ffffff"


def use(theme_name: str) -> None:
    """Make ``theme_name`` ("light" or "dark") the active set of colours. Anything else is refused."""
    if theme_name not in THEMES:
        raise ValueError(f"There's no theme called {theme_name!r}: Libra's themes are {' and '.join(THEMES)}")
    _active[0] = theme_name


def theme() -> str:
    """The active theme's name."""
    return _active[0]


def active() -> dict[str, str]:
    """The active theme's colours, by name (read them, don't change them)."""
    return THEMES[_active[0]]


def colour(name: str) -> str:
    """A colour token's value in the active theme, as #rrggbb."""
    return THEMES[_active[0]][name]


class _Named:
    """The colours by name, for f-strings: ``{C.text2}``, in the active theme."""

    def __getattr__(self, name: str) -> str:
        try:
            return THEMES[_active[0]][name]
        except KeyError:
            raise AttributeError(name) from None


C = _Named()


def _resolve(value: str | tuple[str, ...]) -> str | tuple[str, ...]:
    return colour(value) if isinstance(value, str) else tuple(colour(v) for v in value)


class LiveMap(Mapping):
    """A table of token names (or tuples of them) that answers with the active theme's colours when it's read, so a
    module's table of colours, made when it's imported, follows a theme set after that."""

    def __init__(self, names: Mapping[str, str | tuple[str, ...]]) -> None:
        self.names = dict(names)

    def __getitem__(self, key: str) -> str | tuple[str, ...]:
        return _resolve(self.names[key])

    def __iter__(self) -> Iterator[str]:
        return iter(self.names)

    def __len__(self) -> int:
        return len(self.names)


class LiveList(Sequence):
    """A list of token names that answers with the active theme's colours when it's read."""

    def __init__(self, names: Sequence[str]) -> None:
        self.names = tuple(names)

    def __getitem__(self, index: int | slice) -> str | tuple[str, ...]:
        if isinstance(index, slice):
            return tuple(colour(n) for n in self.names[index])
        return colour(self.names[index])

    def __len__(self) -> int:
        return len(self.names)
