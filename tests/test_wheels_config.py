"""The wheels' config file (release 5.41, decision 174): comments, checking, and what each problem says."""
from __future__ import annotations

import json

import pytest

from docrepo import wheels_config as wc
from docrepo.safe_fs import SafeFS, WriteRefused
from docrepo.ui.wheel_commands import REGISTRY, SPECS, icon_names

ICONS = icon_names()


def problems(data) -> list[str]:
    with pytest.raises(wc.ConfigError) as e:
        wc.check(data, SPECS, ICONS)
    return e.value.problems


def wheel(slots, **rest) -> dict:
    return {"wheels": [{"id": "capture", "name": "Capture", "slots": slots}], **rest}


# ---- stripping comments ----
def test_line_comments_go_and_strings_stay():
    text = '{ "a": "http://x//y", // a comment\n  "b": "/* no */" }'
    assert json.loads(wc.strip_comments(text)) == {"a": "http://x//y", "b": "/* no */"}


def test_block_comments_go_and_keep_their_line_numbers():
    text = '{\n/* one\ntwo */\n"a": }'
    with pytest.raises(json.JSONDecodeError) as e:
        json.loads(wc.strip_comments(text))
    assert e.value.lineno == 4


def test_trailing_commas_go():
    assert json.loads(wc.strip_comments('{ "a": [1, 2, ], "b": 3, // last\n }')) == {"a": [1, 2], "b": 3}


def test_an_escaped_quote_doesnt_end_a_string():
    assert json.loads(wc.strip_comments(r'{ "a": "say \"hi\" // not a comment" }')) == {"a": 'say "hi" // not a comment'}


# ---- the default file ----
def test_the_default_file_is_the_decided_wheels():
    config = wc.parse(wc.DEFAULT_TEXT, SPECS, ICONS)
    assert [w.id for w in config.wheels] == ["capture", "browse", "execution"]
    # Release 5.158 (the recent captures plan's decision 723): Recent captures on the Capture wheel's NE.
    assert {d: s.command for d, s in config.wheel("capture").slots.items()} == {
        "N": "capture.new", "E": "capture.selection", "S": "today.new_item", "W": "capture.meeting", "NE": "capture.recent"}
    # Release 5.172 (the glossaries plan's decision 808): the glossary lookup on the Browse wheel's NE.
    assert {d: s.command for d, s in config.wheel("browse").slots.items()} == {
        "N": "browse.view", "E": "search.tasks", "S": "search.files", "W": "search.everything", "NE": "glossary.lookup"}
    execution = config.wheel("execution").slots
    assert execution["N"].args == {"view": "today"} and execution["E"].command == "today.panel"
    # Release 5.131 (the quick summary plan's decision 517): S is the quick summary, no longer held for the agent window.
    assert execution["S"].command == "summary.open" and not execution["S"].held and execution["W"].command == "find_files.current"
    # Release 5.139 (the email progress plan's decision 583): Log progress on NE makes the Execution wheel eight-way
    # (decision 170: a diagonal item makes it 8-way, and nothing moves); since release 5.158 the Capture wheel's NE does the
    # same for it, and since release 5.172 the Browse wheel's NE too: no default wheel is a cross now.
    assert execution["NE"].command == "progress.log"
    assert [w.id for w in config.wheels if w.eight_way] == ["capture", "browse", "execution"]
    # Release 5.252 (the group C plan's decision 1146): A new email on SW and A meeting invite on NW. Release 5.264 (the
    # email intake's decision 1222): Review the sort on SE, so the Execution wheel's eight places are taken.
    assert {d: s.command for d, s in execution.items()} == {
        "N": "browse.view", "E": "today.panel", "S": "summary.open", "W": "find_files.current", "NE": "progress.log",
        "SW": "mail.new", "NW": "meeting.invite", "SE": "sort.review"}
    assert (execution["SW"].label, execution["SW"].icon) == ("New email", "type-mail")
    assert (execution["NW"].label, execution["NW"].icon) == ("Meeting invite", "calendar")
    assert (execution["SE"].label, execution["SE"].icon) == ("Review the sort", "review")
    assert "such as the Browse wheel's \"NW\"" in wc.DEFAULT_TEXT  # current.open's suggestion moved
    assert wc._SET_COMMENT in wc.DEFAULT_TEXT and wc._OLD_SET_COMMENT not in wc.DEFAULT_TEXT  # and the saved set's
    capture = config.wheel("capture").slots["NE"]
    assert (capture.label, capture.icon) == ("Recent captures", "activity")
    assert '// "NW": { "label": "Pinned", "icon": "pin", "command": "capture.pin" }' in wc.DEFAULT_TEXT  # the pin's suggestion moved


def test_the_default_file_comments_every_command():
    for command in SPECS:
        assert command in wc.DEFAULT_TEXT, command


def test_timing_defaults_match_the_research_and_the_wheel_draws_at_once():
    t = wc.parse(wc.DEFAULT_TEXT, SPECS, ICONS).timing
    assert (t.tap_ms, t.release_grace_ms, t.draw_ms, t.idle_ms) == (200, 80, 0, 10000) and t.animation_ms <= 100
    assert wc.Timing() == t


def test_task_search_opens_the_task_unless_a_slot_says_find_files():
    """Decision 1163 (release 5.258), which supersedes 213 as release 5.43.1 changed it: Enter opens the task as Settings'
    Open a task in says. "page", which opened it so since release 5.174, is read as "task"."""
    assert wc.parse(wc.DEFAULT_TEXT, SPECS, ICONS).wheel("browse").slots["E"].args == {"then": "task"}
    for then, now in (("page", "task"), ("task", "task"), ("find_files", "find_files"), ("task_view", "find_files")):
        slot = wc.check(wheel({"E": {"label": "A", "command": "search.tasks", "args": {"then": then}}}), SPECS, ICONS).wheels[0].slots["E"]
        assert slot.args == {"then": now}


def test_task_search_s_old_comment_is_brought_up_to_date():
    """Release 5.258: each comment an earlier default wrote above Task search's slot becomes the new one, once; your own
    words there stay."""
    for old in wc._OLD_TASK_SEARCH_COMMENTS:
        assert wc.task_search_comment(wc.DEFAULT_TEXT.replace(wc._TASK_SEARCH_COMMENT, old)) == wc.DEFAULT_TEXT
    mine = wc.DEFAULT_TEXT.replace(wc._TASK_SEARCH_COMMENT, "// Task search: Enter opens Find files, as I set it.")
    assert wc.task_search_comment(mine) == mine


def test_a_diagonal_item_makes_a_wheel_eight_way():
    config = wc.check(wheel({"N": {"label": "A", "command": "capture.new"}, "NE": {"label": "B", "command": "capture.pin"}}), SPECS, ICONS)
    assert config.wheels[0].eight_way


def test_args_get_their_defaults():
    slot = wc.check(wheel({"N": {"label": "A", "command": "capture.new"}}), SPECS, ICONS).wheels[0].slots["N"]
    assert slot.args == {"mode": None, "blank": True}


def test_any_number_of_wheels():
    data = {"wheels": [{"id": f"w{n}", "name": f"W{n}", "slots": {"N": {"label": "A", "command": "capture.pin"}}} for n in range(6)]}
    assert len(wc.check(data, SPECS, ICONS).wheels) == 6


# ---- problems name the field ----
def test_a_mistyped_command_names_the_field_and_suggests():
    assert problems(wheel({"NE": {"label": "A", "command": "capture.pinn"}})) == [
        "wheels[0].slots.NE.command: capture.pinn isn't a command. Did you mean capture.pin?"]


def test_a_bad_direction():
    assert "isn't a direction" in problems(wheel({"UP": {"label": "A", "command": "capture.pin"}}))[0]


def test_a_missing_label_and_command():
    found = problems(wheel({"N": {"icon": "add"}}))
    assert any(p.startswith("wheels[0].slots.N.label:") for p in found) and any(p.startswith("wheels[0].slots.N.command:") for p in found)


def test_a_misspelt_slot_field_suggests():
    assert "Did you mean label?" in problems(wheel({"N": {"lable": "A", "label": "B", "command": "capture.pin"}}))[0]


def test_an_unknown_icon():
    assert "isn't one of DocRepo's icons" in problems(wheel({"N": {"label": "A", "icon": "nope", "command": "capture.pin"}}))[0]


def test_a_bad_argument_value_lists_the_choices():
    found = problems(wheel({"N": {"label": "A", "command": "browse.view", "args": {"view": "todya"}}}))
    assert "wheels[0].slots.N.args.view" in found[0] and "Did you mean today?" in found[0]


def test_an_unknown_argument():
    assert "capture.pin takes no arguments" in problems(wheel({"N": {"label": "A", "command": "capture.pin", "args": {"x": 1}}}))[0]


def test_a_wrong_typed_argument():
    assert "is true or false" in problems(wheel({"N": {"label": "A", "command": "capture.new", "args": {"blank": "yes"}}}))[0]


def test_two_wheels_with_one_id():
    data = {"wheels": [{"id": "a", "name": "A", "slots": {"N": {"label": "L", "command": "capture.pin"}}},
                       {"id": "a", "name": "B", "slots": {"N": {"label": "L", "command": "capture.pin"}}}]}
    assert "already another wheel's" in problems(data)[0]


def test_a_bad_id():
    assert problems({"wheels": [{"id": "Not OK", "name": "A", "slots": {"N": {"label": "L", "command": "capture.pin"}}}]})[0].startswith("wheels[0].id:")


def test_no_wheels():
    assert problems({"wheels": []})[0].startswith("wheels:")


def test_a_bad_timing():
    assert problems(wheel({"N": {"label": "L", "command": "capture.pin"}}, timing={"tap_ms": "fast"}))[0].startswith("timing.tap_ms:")
    assert "Did you mean tap_ms?" in problems(wheel({"N": {"label": "L", "command": "capture.pin"}}, timing={"tap_mss": 1}))[0]


def test_a_bad_panel_setting():
    assert problems(wheel({"N": {"label": "L", "command": "capture.pin"}}, today_panel={"hover": "yes"}))[0].startswith("today_panel.hover:")


def test_a_held_slot_needs_no_command():
    slot = wc.check(wheel({"S": {"label": "Later", "held": True}}), SPECS, ICONS).wheels[0].slots["S"]
    assert slot.held and slot.command == ""


def test_not_json_says_where():
    with pytest.raises(wc.ConfigError) as e:
        wc.parse('{ "wheels": [ }', SPECS, ICONS)
    assert "line 1" in str(e.value) and "isn't JSON" in str(e.value)


def test_a_config_cannot_name_anything_but_the_registry():
    """A slot can't start a program: only the table's IDs are commands."""
    assert "isn't a command" in problems(wheel({"N": {"label": "A", "command": "notepad.exe"}}))[0]
    assert set(SPECS) == set(REGISTRY)


# ---- the files ----
def test_the_files_are_written_once_and_comments_stay(data_root, fs):
    wc.write_defaults(fs, data_root, SPECS, ICONS)
    path = data_root / wc.CONFIG_FILE
    assert path.read_text(encoding="utf-8") == wc.DEFAULT_TEXT
    json.loads((data_root / wc.SCHEMA_FILE).read_text(encoding="utf-8"))
    path.write_text("// mine\n" + wc.DEFAULT_TEXT, encoding="utf-8")
    wc.write_defaults(fs, data_root, SPECS, ICONS)
    assert path.read_text(encoding="utf-8").startswith("// mine\n")


OLD_TIMING = ('  // draw_ms: the full wheel draws then, so a pick made by then never shows it (0 draws it at once).\r\n'
              '  "timing": { "tap_ms": 150, "draw_ms": 333 },\r\n')


def test_a_file_from_before_draws_the_whole_wheel_at_once_and_keeps_the_rest(data_root, fs):
    """Release 5.43.1: the default alone wouldn't reach a file that already says 333."""
    wc.write_defaults(fs, data_root, SPECS, ICONS)
    path = data_root / wc.CONFIG_FILE
    text = wc.DEFAULT_TEXT.replace('  "timing": { "tap_ms": 200, "release_grace_ms": 80, "draw_ms": 0, "idle_ms": 10000, "animation_ms": 80 },\n', OLD_TIMING)
    path.write_bytes(("// mine\r\n" + text).encode("utf-8"))
    wc.write_defaults(fs, data_root, SPECS, ICONS)
    now = path.read_bytes().decode("utf-8")
    assert now.startswith("// mine\r\n") and '"tap_ms": 150, "draw_ms": 0 },\r\n' in now and "the full wheel draws then" not in now
    assert wc.load(data_root, SPECS, ICONS).timing.draw_ms == 0


def test_a_wait_you_set_yourself_stays(data_root, fs):
    wc.write_defaults(fs, data_root, SPECS, ICONS)
    path = data_root / wc.CONFIG_FILE
    for mine in (OLD_TIMING.replace('"draw_ms": 333', '"draw_ms": 200'), OLD_TIMING.replace("the full wheel draws then", "my own words")):
        path.write_bytes(mine.encode("utf-8"))
        wc.write_defaults(fs, data_root, SPECS, ICONS)
        assert path.read_bytes().decode("utf-8") == mine
    upgraded = wc.draw_at_once(OLD_TIMING).replace('"draw_ms": 0', '"draw_ms": 333')  # back to 333 by hand, after the change
    assert wc.draw_at_once(upgraded) == upgraded


OLD_S = ("        // The agent window's place, for when it comes.\r\n"
         '        "S": { "label": "Agent window", "held": true },\r\n')
NEW_S = ("        // summary.open: the quick summary, a person's, an agenda's or a label's, from one box.\n"
         '        "S": { "label": "Quick summary", "icon": "agenda", "command": "summary.open" },\n')


def test_a_file_from_before_gets_the_quick_summary_on_s_and_keeps_the_rest(data_root, fs):
    """Release 5.131 (decision 517): the default's held S becomes the quick summary, in a file written before it."""
    wc.write_defaults(fs, data_root, SPECS, ICONS)
    path = data_root / wc.CONFIG_FILE
    assert NEW_S in wc.DEFAULT_TEXT
    text = wc.DEFAULT_TEXT.replace(NEW_S, OLD_S)
    path.write_bytes(("// mine\r\n" + text).encode("utf-8"))
    wc.write_defaults(fs, data_root, SPECS, ICONS)
    now = path.read_bytes().decode("utf-8")
    assert now.startswith("// mine\r\n") and "Agent window" not in now and '"command": "summary.open" },\r\n' in now
    assert wc.load(data_root, SPECS, ICONS).wheel("execution").slots["S"].command == "summary.open"


def test_an_s_slot_you_changed_stays(data_root, fs):
    wc.write_defaults(fs, data_root, SPECS, ICONS)
    path = data_root / wc.CONFIG_FILE
    for mine in (OLD_S.replace("Agent window", "My agent"), OLD_S.replace('"held": true', '"held": true, "icon": "sun"')):
        path.write_bytes(mine.encode("utf-8"))
        wc.write_defaults(fs, data_root, SPECS, ICONS)
        assert path.read_bytes().decode("utf-8") == mine
    assert wc.summary_slot(wc.summary_slot(OLD_S)) == wc.summary_slot(OLD_S)


OLD_CAPTURE = wc._OLD_CAPTURE_END.replace("{nl}", "\n")
NEW_CAPTURE = wc._RECENT_END.replace("{nl}", "\n")


def as_before_5_170(text: str) -> str:
    """The default text with the Capture wheel's W as releases 5.41 to 5.169 wrote it (release 5.170 renames the mode)."""
    return text.replace(wc._MEETING_SLOT, wc._OLD_MEETING_SLOT).replace(wc._MEETING_COMMENT, wc._OLD_MEETING_COMMENT)


BEFORE = as_before_5_170(wc.DEFAULT_TEXT)


def test_a_file_from_before_gets_recent_captures_on_the_capture_wheel_s_ne(data_root, fs):
    """Release 5.158 (the recent captures plan's decision 723), as 5.139 added Log progress: a file whose Capture wheel ends
    as the default wrote it gets NE, and the pinned window's suggestion moves to NW; every other line stays."""
    wc.write_defaults(fs, data_root, SPECS, ICONS)
    path = data_root / wc.CONFIG_FILE
    assert NEW_CAPTURE in BEFORE
    old = BEFORE.replace(NEW_CAPTURE, OLD_CAPTURE)
    assert "capture.recent" not in old and wc.recent_slot(old) == BEFORE
    path.write_bytes(("// mine\n" + old).encode("utf-8"))
    wc.write_defaults(fs, data_root, SPECS, ICONS)
    assert path.read_bytes().decode("utf-8") == "// mine\n" + wc.DEFAULT_TEXT
    assert wc.load(data_root, SPECS, ICONS).wheel("capture").slots["NE"].command == "capture.recent"
    # A file with Windows' line endings, as an editor may save it, keeps them.
    crlf = old.replace("\n", "\r\n")
    path.write_bytes(crlf.encode("utf-8"))
    wc.write_defaults(fs, data_root, SPECS, ICONS)
    assert path.read_bytes().decode("utf-8") == wc.DEFAULT_TEXT.replace("\n", "\r\n")
    # Once is enough: written again, it's as it was.
    assert wc.recent_slot(wc.DEFAULT_TEXT) == wc.DEFAULT_TEXT


def test_a_capture_wheel_you_changed_or_whose_ne_is_taken_stays(data_root, fs):
    """Decision 723: only when NE is free and the command isn't named; otherwise the file is left alone, and Recent captures
    is still on Ctrl+K. (Release 5.170 still renames a W that reads Meeting, decision 794.)"""
    old = BEFORE.replace(NEW_CAPTURE, OLD_CAPTURE)
    # The pin's suggestion taken up on NE, as its comment says.
    pinned = old.replace('"command": "capture.meeting" }\n        // capture.pin', '"command": "capture.meeting" },\n        // capture.pin').replace(
        '        // "NE": { "label": "Pinned"', '        "NE": { "label": "Pinned"')
    assert wc.parse(pinned, SPECS, ICONS).wheel("capture").slots["NE"].command == "capture.pin"
    # NE taken at the wheel's start, its end still as the default wrote it.
    elsewhere = old.replace('"N": { "label": "Blank capture"', '"NE": { "label": "Mine", "command": "capture.pin" },\n        "N": { "label": "Blank capture"')
    assert wc.parse(elsewhere, SPECS, ICONS).wheel("capture").slots["NE"].label == "Mine" and OLD_CAPTURE in elsewhere
    named = old.replace("// capture.selection:", "// capture.recent is on my Browse wheel. capture.selection:")
    renamed = old.replace('"label": "Meeting"', '"label": "Meetings"')
    wc.write_defaults(fs, data_root, SPECS, ICONS)
    path = data_root / wc.CONFIG_FILE
    for mine in (pinned, elsewhere, named, renamed, "{ not json"):
        assert wc.recent_slot(mine) == mine
        path.write_bytes(mine.encode("utf-8"))
        wc.write_defaults(fs, data_root, SPECS, ICONS)
        assert path.read_bytes().decode("utf-8") == wc.discussion_slot(mine)


def test_the_meeting_slot_is_renamed_once_and_a_slot_you_changed_stays(data_root, fs):
    """Release 5.170 (the discussions plan's decision 794): the Capture wheel's W, still Meeting as the default wrote it,
    reads Discussion or meeting, with its comment; once. A slot you relabelled or gave another command stays yours."""
    assert '"label": "Discussion or meeting"' in wc.DEFAULT_TEXT and wc.discussion_slot(BEFORE) == wc.DEFAULT_TEXT
    assert wc.discussion_slot(wc.DEFAULT_TEXT) == wc.DEFAULT_TEXT
    path = data_root / wc.CONFIG_FILE
    wc.write_defaults(fs, data_root, SPECS, ICONS)
    path.write_bytes(BEFORE.replace("\n", "\r\n").encode("utf-8"))
    wc.write_defaults(fs, data_root, SPECS, ICONS)
    assert path.read_bytes().decode("utf-8") == wc.DEFAULT_TEXT.replace("\n", "\r\n")
    assert wc.load(data_root, SPECS, ICONS).wheel("capture").slots["W"].label == "Discussion or meeting"
    for mine in (BEFORE.replace('"label": "Meeting"', '"label": "Standup"'),
                 BEFORE.replace('"label": "Meeting", "icon": "people", "command": "capture.meeting"',
                                '"label": "Meeting", "icon": "people", "command": "capture.new"')):
        assert wc.discussion_slot(mine) == mine
        path.write_bytes(mine.encode("utf-8"))
        wc.write_defaults(fs, data_root, SPECS, ICONS)
        assert path.read_bytes().decode("utf-8") == mine


#: The default as releases 5.252 to 5.263 wrote it: the Execution wheel ending with A meeting invite on NW, and the saved
#: set's suggestion on its SE (release 5.264, decision 1222).
BEFORE_5_264 = (wc.DEFAULT_TEXT.replace(wc._INVITE_LINE + ",\n" + wc._SORT_SLOT.replace("{nl}", "\n") + "\n      }",
                                        wc._INVITE_LINE + "\n      }")
                .replace(wc._SET_COMMENT, wc._OLD_SET_COMMENT))
#: The default as releases 5.177 to 5.251 wrote it: the Execution wheel ending with Log progress on NE, and current.open's
#: suggestion on its NW (release 5.252, decision 1153).
BEFORE_5_252 = (BEFORE_5_264.replace(wc._MAIL_INVITE_END.replace("{nl}", "\n"), wc._OLD_EXECUTION_END.replace("{nl}", "\n"))
                .replace(wc._CURRENT_COMMENT, wc._OLD_CURRENT_COMMENT))
#: The agent window's SE as its release B plans it (decision 1133), the Execution wheel's last line once it's in: a constant
#: here until B lands (decision 1153).
AGENT_SE = '"SE": { "label": "Agent window", "icon": "wand", "command": "agent.open" }'
AGENT_SPECS = {**SPECS, "agent.open": wc.CommandSpec("agent.open", "The agent window", (wc.Arg("agent", "", kind="text"),))}


def test_a_file_from_before_gets_a_new_email_and_a_meeting_invite_once(data_root, fs):
    """Release 5.252 (decisions 1146 and 1153): a file whose Execution wheel ends as the default wrote it gets SW and NW,
    current.open's suggestion moves off NW, every other line stays, in the file's own line endings; once."""
    assert "mail.new" not in BEFORE_5_252 and "meeting.invite" not in BEFORE_5_252 and wc._OLD_CURRENT_COMMENT in BEFORE_5_252
    assert wc.mail_invite_slots(BEFORE_5_252) == BEFORE_5_264
    wc.write_defaults(fs, data_root, SPECS, ICONS)
    path = data_root / wc.CONFIG_FILE
    path.write_bytes(("// mine\n" + BEFORE_5_252).encode("utf-8"))
    wc.write_defaults(fs, data_root, SPECS, ICONS)
    assert path.read_bytes().decode("utf-8") == "// mine\n" + wc.DEFAULT_TEXT
    slots = wc.load(data_root, SPECS, ICONS).wheel("execution").slots
    assert (slots["SW"].command, slots["NW"].command) == ("mail.new", "meeting.invite")
    path.write_bytes(BEFORE_5_252.replace("\n", "\r\n").encode("utf-8"))  # Windows' line endings stay
    wc.write_defaults(fs, data_root, SPECS, ICONS)
    assert path.read_bytes().decode("utf-8") == wc.DEFAULT_TEXT.replace("\n", "\r\n")
    wc.write_defaults(fs, data_root, SPECS, ICONS)  # once is enough
    assert path.read_bytes().decode("utf-8") == wc.DEFAULT_TEXT.replace("\n", "\r\n")
    assert wc.mail_invite_slots(wc.DEFAULT_TEXT) == wc.DEFAULT_TEXT


def test_a_place_taken_or_a_command_named_is_left_and_the_other_still_comes(data_root, fs):
    """Decision 1153: each only when its place is free and its command is named nowhere. NW taken (current.open there, as
    its suggestion said, before Log progress): SW alone, and the suggestion stays. A command already named: the other alone."""
    back_to_it = '"NW": { "label": "Back to it", "icon": "workspace", "command": "current.open" },\n        "N": { "label": "Today"'
    taken = BEFORE_5_252.replace('"N": { "label": "Today"', back_to_it)
    up = wc.mail_invite_slots(taken)
    slots = wc.parse(up, SPECS, ICONS).wheel("execution").slots
    assert (slots["SW"].command, slots["NW"].command) == ("mail.new", "current.open") and "meeting.invite" not in up
    assert wc._OLD_CURRENT_COMMENT in up and wc.mail_invite_slots(up) == up
    named = BEFORE_5_252.replace("// find_files.current:", "// mail.new is on my Capture wheel. find_files.current:")
    up = wc.mail_invite_slots(named)
    slots = wc.parse(up, SPECS, ICONS).wheel("execution").slots
    assert "SW" not in slots and slots["NW"].command == "meeting.invite" and wc._CURRENT_COMMENT in up
    # A wheel you changed stays yours: its end relabelled, or both places taken, or a file DocRepo can't read.
    relabelled = BEFORE_5_252.replace('"label": "Log progress"', '"label": "Progress"')
    both = taken.replace('"E": { "label": "Today panel"', '"SW": { "label": "Mine", "command": "capture.pin" },\n        "E": { "label": "Today panel"')
    assert wc.parse(both, SPECS, ICONS).wheel("execution").slots["SW"].label == "Mine"
    wc.write_defaults(fs, data_root, SPECS, ICONS)
    path = data_root / wc.CONFIG_FILE
    for mine in (relabelled, both, "{ not json"):
        assert wc.mail_invite_slots(mine) == mine
        path.write_bytes(mine.encode("utf-8"))
        wc.write_defaults(fs, data_root, SPECS, ICONS)
        assert path.read_bytes().decode("utf-8") == mine


def test_the_agent_window_s_se_is_taken_as_the_wheel_s_end(data_root, fs):
    """Decision 1153: whichever of 5.252 and the agent window's release B lands second takes the other in; the anchor accepts
    the wheel ending with B's SE line as it accepts Log progress's NE, in either line ending."""
    with_se = BEFORE_5_252.replace(wc._OLD_EXECUTION_END.replace("{nl}", "\n"),
                                   wc._LOG_PROGRESS_SLOT + ",\n        " + AGENT_SE + "\n      }")
    assert wc.parse(with_se, AGENT_SPECS, ICONS).wheel("execution").slots["SE"].icon == "wand"
    assert wc.mail_invite_slots(with_se) == with_se  # not one of the ends this release knows
    up = wc.mail_invite_slots(with_se, (*wc._EXECUTION_ENDS, AGENT_SE))
    slots = wc.parse(up, AGENT_SPECS, ICONS).wheel("execution").slots
    assert (slots["SE"].command, slots["SW"].command, slots["NW"].command) == ("agent.open", "mail.new", "meeting.invite")
    assert up.index(AGENT_SE) < up.index('"SW": { "label": "New email"') < up.index('"NW": { "label": "Meeting invite"')
    assert up.count("      }\n    }\n  ],") == 1  # the wheel and the list close as they did
    crlf = with_se.replace("\n", "\r\n")
    assert wc.mail_invite_slots(crlf, (*wc._EXECUTION_ENDS, AGENT_SE)) == up.replace("\n", "\r\n")


def test_a_file_from_before_gets_review_the_sort_once(data_root, fs):
    """Release 5.264 (decision 1222): a file whose Execution wheel ends with A meeting invite as the default wrote it, its SE
    free and sort.review named nowhere, gets Review the sort on SE, and the saved set's suggestion points off SE; every other
    line stays, in the file's own line endings; once. A wheel you changed stays yours."""
    assert "sort.review" not in BEFORE_5_264 and wc._OLD_SET_COMMENT in BEFORE_5_264
    assert wc.sort_slot(BEFORE_5_264) == wc.DEFAULT_TEXT and wc.sort_slot(wc.DEFAULT_TEXT) == wc.DEFAULT_TEXT
    wc.write_defaults(fs, data_root, SPECS, ICONS)
    path = data_root / wc.CONFIG_FILE
    path.write_bytes(("// mine\n" + BEFORE_5_264).encode("utf-8"))
    wc.write_defaults(fs, data_root, SPECS, ICONS)
    assert path.read_bytes().decode("utf-8") == "// mine\n" + wc.DEFAULT_TEXT
    assert wc.load(data_root, SPECS, ICONS).wheel("execution").slots["SE"].command == "sort.review"
    path.write_bytes(BEFORE_5_264.replace("\n", "\r\n").encode("utf-8"))  # Windows' line endings stay
    wc.write_defaults(fs, data_root, SPECS, ICONS)
    wc.write_defaults(fs, data_root, SPECS, ICONS)  # once is enough
    assert path.read_bytes().decode("utf-8") == wc.DEFAULT_TEXT.replace("\n", "\r\n")
    # Older files come all the way: 5.252's SW and NW, then SE.
    path.write_bytes(BEFORE_5_252.encode("utf-8"))
    wc.write_defaults(fs, data_root, SPECS, ICONS)
    assert path.read_bytes().decode("utf-8") == wc.DEFAULT_TEXT
    # SE taken (the agent window's, or the owner's own), sort.review named elsewhere, the wheel's end relabelled, or a file
    # DocRepo can't read: left as it is.
    se_taken = BEFORE_5_264.replace('"N": { "label": "Today"', '"SE": { "label": "Mine", "command": "capture.pin" },\n        "N": { "label": "Today"')
    named = BEFORE_5_264.replace("// find_files.current:", "// sort.review is on my Capture wheel. find_files.current:")
    relabelled = BEFORE_5_264.replace('"label": "Meeting invite"', '"label": "Invite"')
    for mine in (se_taken, named, relabelled, "{ not json"):
        assert wc.sort_slot(mine) == mine
        path.write_bytes(mine.encode("utf-8"))
        wc.write_defaults(fs, data_root, SPECS, ICONS)
        assert path.read_bytes().decode("utf-8") == mine


def test_a_config_with_a_byte_order_mark_loads(data_root, fs):
    wc.write_defaults(fs, data_root, SPECS, ICONS)
    (data_root / wc.CONFIG_FILE).write_text(wc.DEFAULT_TEXT, encoding="utf-8-sig")
    assert wc.load(data_root, SPECS, ICONS).wheels


def test_the_schema_lists_the_commands_and_directions():
    schema = wc.schema(SPECS, ICONS)
    item = schema["properties"]["wheels"]["items"]["properties"]["slots"]
    assert sorted(item["properties"]) == sorted(["N", "NE", "E", "SE", "S", "SW", "W", "NW"])
    assert set(item["properties"]["N"]["properties"]["command"]["enum"]) == set(SPECS) | set(wc.RENAMED)  # old names load too (5.98)


def test_settings_rows_fall_back_on_the_default(data_root, fs):
    assert wc.hotkey_rows(data_root, SPECS, ICONS) == [("capture", "Capture"), ("browse", "Browse"), ("execution", "Execution")]
    fs.write_text(data_root / wc.CONFIG_FILE, '{"wheels":[{"id":"x","name":"X","slots":{"N":{"label":"A","command":"capture.pin"}}}]}')
    assert wc.hotkey_rows(data_root, SPECS, ICONS) == [("x", "X")]


def test_safe_fs_writes_the_new_kinds_and_only_inside_the_data_root(data_root, tmp_path):
    fs = SafeFS([data_root])
    fs.write_text(data_root / "Config" / "a.jsonc", "{}")
    fs.append_text(data_root / "System" / "logs" / "a.csv", "x\r\n")
    fs.append_text(data_root / "System" / "logs" / "a.csv", "y\r\n")
    assert (data_root / "System" / "logs" / "a.csv").read_bytes() == b"x\r\ny\r\n"
    with pytest.raises(WriteRefused):
        fs.append_text(tmp_path / "outside.csv", "x")
    with pytest.raises(WriteRefused):
        fs.append_text(data_root / "a.exe", "x")


def test_the_old_names_of_release_5_98_still_work():
    """The Task view became Find files (release 5.98): a file that still says task_view.current, or "then": "task_view",
    loads, and runs the new command."""
    config = wc.check(wheel({"W": {"label": "Task view", "command": "task_view.current"},
                             "E": {"label": "Search", "command": "search.tasks", "args": {"then": "task_view"}}}), SPECS, ICONS)
    slots = config.wheels[0].slots
    assert slots["W"].command == "find_files.current" and slots["W"].command in REGISTRY and slots["W"].label == "Task view"
    assert slots["E"].args == {"then": "find_files"}
    schema = wc.schema(SPECS, ICONS)
    assert "task_view.current" in schema["properties"]["wheels"]["items"]["properties"]["slots"]["properties"]["N"]["properties"]["command"]["enum"]
    assert "find_files.current" in wc.DEFAULT_TEXT and "task_view.current" not in wc.DEFAULT_TEXT


def test_the_urgent_view_s_name_still_works_in_a_slot():
    """Release 5.97: the Urgent view is the task tree's filter, and a slot that names it still loads."""
    slot = wc.check(wheel({"N": {"label": "U", "command": "browse.view", "args": {"view": "urgent"}}}), SPECS, ICONS).wheels[0].slots["N"]
    assert slot.args == {"view": "urgent"}
