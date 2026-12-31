"""The key map (mods log round 2, M0036): one letter per topic everywhere. In the browse tool the letter alone acts on the
selected task, in the capture window it's Alt and the letter, and as a global hotkey it's Ctrl+Shift and the letter, once
set in Settings. F1 shows it in either window. Ported from the browse tool mockup's ``keys.js``."""
from __future__ import annotations

from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QDialog, QHBoxLayout, QPushButton, QTabWidget, QTextBrowser, QVBoxLayout, QWidget

from docrepo.detail import esc
from docrepo.ui.style import page_css, style_sheet

#: Each letter: its topic, then what it does as a global hotkey, in the browse tool and in the capture window.
KEY_MAP = (
    ("T", "New task", "Ctrl+Shift+T opens the capture window at the item box, to make one", "A new item under the selected task", "Alt+T goes to the item box"),
    ("N", "Note", "Ctrl+Shift+N opens the capture window", "A note on the selected task", "Alt+N goes to the notes"),
    ("U", "Update", "Ctrl+Shift+U, at the update line (the item box first)", "Update the selected task", "Alt+U goes to the update line"),
    ("A", "Agenda", "Ctrl+Shift+A, in the agenda picker", "Put the selected task on an agenda", "Alt+A goes to the agenda picker; "
     "cal and a space there searches Outlook's events"),
    ("D", "Today (do)", "Ctrl+Shift+D, a quick task on Today", "Add to Today: the selected task", "Alt+D puts it on Today, or takes it off"),
    ("E", "Edit", "", "Edit task", ""),
    ("F", "Find", "", "Ctrl+F finds in this view; Ctrl+Shift+F searches everything", ""),
    ("B", "Browse tool", "Ctrl+Shift+B shows it", "", ""),
    ("P", "Parse, Plan", "", "On the timeline: Plan mode, to drag dates (Ctrl+Z undoes a drop)", "Alt+P runs Parse and populate"),
    ("M", "Discussion or meeting", "", "Notes of a discussion or meeting for the selected task: its meeting, or a new one under it, "
                                       "named by today's date until you name it", "Alt+M turns it on or off; Alt+1, 2 and 3 its Notes, Summary and Transcript; "
                                                                                  "Alt+Down in its name picks the meeting from Outlook, another date's too"),
    ("O", "Open (Find files)", "", "Find files for the selected task: a window of its own for finding and opening its files", ""),
    ("G", "Agent action", "", "Agent action for the selected task: ask Copilot for an email, a document or an answer on it, in a "
                              "window of its own (release 5.318)", ""),
    ("W", "Work on it", "", "The selected task's work window, a window of its own: the chain of tasks above it, its notes and theirs, "
                            "its dates, and its pages of files, emails, meetings and decisions; it's put first on Now. Enter and a double-click open its work window or its page, "
                            "as Settings' Open a task in says, Shift the other way, and leave Now as it is; Esc closes it. Shift+W: Add "
                            "to Now, at its bottom, opening nothing", ""),
)
OTHER_KEYS = (
    ("Ctrl+Shift+Space", "Opens the capture window (the main hotkey)"),
    ("Ctrl+Enter", "Saves: the capture window, the mods log and every form"),
    ("Ctrl+Shift+Enter", "With Outlook in front, over the email you're writing: Log progress on it (release 5.332), unless you "
                         "chose other keys in Settings"),
    ("Esc", "Closes the capture window, anything unsaved to Drafts; closes a form (asking first if you changed something), or clears Find"),
    ("F11", "Expands the capture window's notes"),
    ("F12", "Pins the capture window at the bottom right, to drop files, emails and links on; the main hotkey brings it back"),
    ("Ctrl+B", "Hides the views on the left of the browse tool"),
    ("F5", "Reads docs.db again"),
    ("Ctrl+K", "The command palette: every action and view, narrowed as you type. In a box's text, with words selected or "
               "the caret on a link, it's the link's key instead (release 5.257)"),
    ("Alt, held", "Shows each control's letter key in the window"),
    ("Ctrl, held", "Shows the Ctrl shortcuts in the window, after half a second"),
    ("1 to 4, 0", "On the Priorities board: puts the selected card in Critical, High, Medium or Parking lot, or takes it out (0)"),
    ("Alt+Up, Alt+Down", "On the Priorities board: moves the selected card up or down in its bucket. The arrow keys move between cards; "
                         "Enter opens the task. In Templates: moves the selected row among those beside it. On Today: moves the selected "
                         "item up or down the list, which keeps that order (release 5.148), and a task under Now among Now's (release 5.219)"),
    ("Q", "On the Timeline: Quick edit for the selected row (release 5.91). Edit task is on its right-click menu; Enter and a "
          "double-click open the task, as everywhere (release 5.228)"),
    ("R", "In Review's Projects step: marks the selected project reviewed (release 5.128)"),
    ("Ctrl+Down, Ctrl+Up", "In the task tree: the next or the previous project shown, its page beside (release 5.221); in the "
                           "Agendas view's Coming up, the first event of the next or the previous day (release 5.232)"),
    ("Space", "In the task tree's Choose projects: ticks or unticks the current row, making it a project or taking the mark off "
              "(release 5.221)"),
    ("Alt+Right, Alt+Left", "In Review, from its list: the next step, or back, passing over empty ones. On a task page, Alt+Left "
                            "goes back to the All notes it left; in a work window, back to this task's notes"),
    ("F1", "This list, and the Syntax tab: every ** name, with examples"),
)
#: The capture window's item box and update line (releases 5.268 and 5.337, the design workspace's notes-tasks-plan.md,
#: decisions 1300 to 1305, and capture-two-parts-plan.md, decisions 1666 to 1682).
CAPTURE_TOP_KEYS = (
    ("Typing (in the item box)", "Finds an item, as the # list does, with + Make at the foot for one to make"),
    ("Up, Down (in the item box)", "Moves through its list; Right and Left go into an item's subtasks and back"),
    ("Left, Right (on the + Make row)", "Chooses what it makes: a task, a project or a collection"),
    ("Enter or Tab (in the item box)", "Picks the row and goes on to the notes. Under which item?, Enter with nothing typed: the top level"),
    ("A click on a + chip", "Changes what's made: a task, a project or a collection"),
    ("Ctrl+Tab, Ctrl+Shift+Tab (in the item box)", "Opens the bubble of an item to make, the lowest first, then the next above, then back to the box; "
                                                   "a double-click on its chip opens it too"),
    ("Tab, Shift+Tab (in an item's bubble)", "Kind, Who, Due, More, and round again; Left and Right change the kind; Backspace in an empty More takes its last pick off"),
    ("Enter, Esc (in an item's bubble)", "Enter keeps what's typed and goes back to the item box; Esc goes back without it"),
    ("Backspace (in the empty item box)", "Takes the chain's last link off: the item it ended on, then each item to make"),
    ("> (in the item box)", "Types a whole chain at once, top down: Reactor impeller upgrade > pump trials > order seals"),
    ("Esc (in the item box)", "Shuts its list; again, closes the window"),
    ("Tab, Enter (in the update line)", "Tab goes to State, then the notes; Enter straight to the notes"),
    ("Alt+Down (in a meeting's name)", "Lists Outlook's meetings of today and the next 6 days, by day (release 5.272): typing "
                                       "narrows it, a day's name too (thu); Up and Down, Ctrl+Up and Ctrl+Down by day; Enter "
                                       "names the meeting; Esc or Alt+Up closes it"),
    ("cal and a space (in the agenda box)", "Searches Outlook's events of today and the next 6 days instead, by day (release "
                                           "5.231), as the calendar button at the box's end does; an Outlook tag stands in the box. "
                                           "Typing narrows it, a day's name or next week too; Up and Down, Ctrl+Up and Ctrl+Down by "
                                           "day; Enter puts the event's agenda on. Esc shuts the list, then searches as usual "
                                           "again, as Backspace in the empty box does"),
    ("Shift+Tab (in the text)", "Back to the update line, then the item box; on a list item, or a selection with one in it, takes it out a level"),
)
#: Find files' keys (releases 5.34 and 5.35, as the Task view). Since release 5.98 the task's letters aren't there: its
#: commands are on its task page (the consolidation plan's decision 390), and typing in the list goes to the box. Since
#: release 5.279 (decision 1360) the Files tab is the work window's Files table, its keys the table's.
TASK_VIEW_KEYS = (
    ("Typing", "Searches the task's files, emails, notes and updates, and subtasks; the best match is chosen. On the Files "
               "tab the table lists what's found, best first"),
    ("Up, Down, Page Up, Page Down", "Choose a row (the cursor stays in the box); Ctrl+Up and Ctrl+Down go by group in the list"),
    ("Enter", "Opens the chosen file in its own program (an attachment is shown in File Explorer; a link opens in your browser)"),
    ("Ctrl+Enter", "Shows it in File Explorer"),
    ("Ctrl+Shift+C", "Copies its path, or a link's address (Ctrl+C in the list and the table)"),
    ("P, Alt+P", "Pins or unpins it; Alt+Shift+Up and Alt+Shift+Down move a pinned file"),
    ("Right, Left (on the Files tab)", "Show a file's older versions, or fold them again"),
    ("Space, Ctrl+Space", "Shows or hides the preview (Space in the list; on the Files tab's table, Space does nothing)"),
    ("Ctrl+1 to Ctrl+5", "All, Files, Emails, Notes and updates, Subtasks"),
    ("Ctrl+F, /", "Back to the search box"),
    ("Ctrl+O", "Another task's Find files"),
    ("Alt+Up", "The parent task's Find files"),
    ("F6", "The next pane: the outline, the box, the list (the table on the Files tab), the preview"),
    ("Esc", "Clears what's typed; again, the filters (and the Files tab's chip); it never closes the window"),
    ("Ctrl+W", "Closes Find files"),
)
#: The content text's keys, as OneNote's (mods log round 3, M0055).
EDITOR_KEYS = (
    ("Ctrl+B, Ctrl+I, Ctrl+U", "Bold, italic, underline"),
    ("Ctrl+-", "Strikethrough"),
    ("Ctrl+Alt+H", "Highlight"),
    ("Ctrl+.", "Bulleted list, or type “- ” or “* ” at a line's start"),
    ("Ctrl+/", "Numbered list, or type “1. ”"),
    ("Tab, Shift+Tab", "A list item in or out a level, or every one selected, together; also Alt+Shift+Right and Alt+Shift+Left"),
    ("Ctrl+Up, Ctrl+Down", "To the paragraph above or below; with Shift, selects as it goes"),
    ("Alt+Shift+Up, Alt+Shift+Down", "Moves the line up or down, with the list items under it"),
    ("Ctrl+Alt+1, 2", "Makes the line a heading, which folds what's under it: 1 a topic, 2 a subtopic under it; Ctrl+Alt+0 makes it "
                      "text again. Level 3 is retired (release 5.260): one already there is bold words leading its line, and "
                      "Ctrl+Alt+3 makes none"),
    ("Ctrl+Space", "In a heading: the headings already used at its level on the task and its project, then the stock headings; Tab or Down then Enter takes one. "
                   "On a project, a stock heading the page lacks is written in its place among the others (release 5.266)"),
    ("Alt+Shift+-, Alt+Shift++", "Folds or opens the heading the caret is under; or click the arrow beside it"),
    ("Alt+Shift+1, 2, 0 (notes page)", "Folds the page to a level, as OneNote: 1 its topics alone, 2 its topics and subtopics; "
                                       "Alt+Shift+0 unfolds it all (release 5.260)"),
    ("Ctrl+], Ctrl+[ (notes page)", "Zooms into the topic the caret is in, showing only its section, and back out where you "
                                    "were; Esc comes out too, after an open drawer. Zoom in is also on a heading's fold "
                                    "arrow's right-click, and the sticky line shows the way back (release 5.260)"),
    ("Ctrl+T", "Makes the line a tile, a task to make (its circle dashed): an empty line, a line's words, or each selected line; "
               "again on a tile to make, words again. In the capture window it's made at Save; on a notes page once the caret "
               "has left it (release 5.245)"),
    ("Enter, Tab, Shift+Tab (on a tile)", "Enter at a tile's end makes the next tile; Enter on an empty tile makes it a plain line. "
                                          "Tab and Shift+Tab nest it under the tile above, as its subtask, or bring it out; with several selected, together"),
    ("Backspace (on a made tile)", "On its empty name, takes the line off the page; the task stays, with Discard it on the message"),
    ("Ctrl+click (on a made tile)", "Opens its task; a click puts the caret in its name, and renaming it renames the task"),
    ("Ctrl+Tab, Ctrl+Shift+Tab (on a tile)", "From the tile's name to its Who, Due and ⋯ bubbles and back to the name; Ctrl+Shift+Tab "
                                             "goes the other way (release 5.248). Who takes people from the people list, Due a "
                                             "date in words, ⋯ Lead, Today, an agenda, Urgent, a label, a key date or Start"),
    ("Enter, Esc (in a tile's bubble)", "Keeps what's typed and puts the caret back at the end of the tile's name; Tab and "
                                        "Shift+Tab go on to the next bubble or back"),
    ("@, ** (in a tile's name)", "@ opens the Who bubble with its list, ** the ⋯ bubble; what's picked goes into the bubble, "
                                 "not the name"),
    ("Alt+Shift+T (notes page)", "Task details: each tile's people and due date in grey at its line's end, an overdue one "
                                 "in red; kept for each page, off at first (release 5.248)"),
    ("Alt+Down (on a made tile, notes page)", "Opens its Notes drawer under the line: its task's own page, read only, its first 12 "
                                              "lines; again, its Updates drawer, the newest three of its History's updates. A "
                                              "click on the Notes or Updates mark at the line's end does the same (release 5.259)"),
    ("Alt+Up, Esc (on a tile with a drawer open)", "Closes the drawer; so does a click on its lit mark"),
    ("Click, Ctrl+click (a project's Meetings heading)", "On a project's notes page the Meetings heading lists its meetings, "
                                                         "folded until its head is clicked; a click on a meeting opens its notes "
                                                         "under it, read only, and Alt+Up, Esc or a second click closes them; "
                                                         "Ctrl+click opens its page. The grey Add a heading line at the top "
                                                         "writes a missing stock heading in its place (release 5.266)"),
    ("Ctrl+Shift+V", "Pastes the words alone, with no picture: a drawing from PowerPoint or Visio pastes as a picture with Ctrl+V, "
                     "and as its words with this; also Paste words on the right-click menu (release 5.255)"),
    ("Ctrl+K", "With words selected: makes them a link, to a web address or a file's or folder's path (Browse… finds a file). "
               "With the caret on a link: changes its address, or Remove link. Anywhere else it's the window's command palette "
               "(release 5.257)"),
    ("Ctrl+click (on a link)", "Opens it: a web address in your browser, a file in its own program, a folder in File Explorer. "
                               "A link is drawn as its words, a file's with its kind's icon; its address is in its tooltip"),
    ("Double-click (on a picture)", "Opens it in the markup window, to draw on a copy of it, on a notes page or in the capture "
                                    "window's text; on a notes page Ctrl+click opens its file (release 5.256)"),
)
#: The markup window's keys (release 5.256), while it's open: a picture's double-click on a notes page or in the capture
#: window's text.
MARKUP_KEYS = (
    ("V, A, B, T, H, C", "Pick, Arrow, Box, Text, Highlight, Crop"),
    ("Delete", "Removes the marks picked; a picked mark moves with a drag, and a colour recolours it"),
    ("Ctrl+Z, Ctrl+Y", "Undoes and redoes each mark, move, colour, words and crop"),
    ("Esc (in a text box)", "Ends its words; a click elsewhere does too"),
    ("Ctrl+S, Ctrl+Enter", "Saves the marked-up copy in the picture's place, a new file of the task (in the capture window, "
                           "of the capture, with the original as a row); the original stays"),
    ("Esc", "Closes it, asking first when there are marks"),
)


#: A navigation wheel's keys (release 5.41), while it's open.
WHEEL_KEYS = (
    ("An arrow; two held", "Lights that direction; let go to run it. Two at right angles are a diagonal, on a wheel with diagonals"),
    ("The numpad's 1 to 9", "The same directions, spatially; 5 cancels"),
    ("Enter", "Runs what's lit, and confirms a slot that asks"),
    ("Esc, or the hotkey again", "Cancels. So does a click somewhere else"),
    ("Ctrl+K", "Closes the wheel and opens the command palette"),
)


#: The Today side panel (release 5.43), once a click on a task's row (release 5.327) or its hotkey has given it the keyboard.
PANEL_KEYS = (
    ("Click", "Selects a task's row, under Now, on Today, in Overdue or Next 7 days, or in Done today, so the keys below act on it; "
              "nothing opens. Its circle and its links do what they did, and leave the keyboard where it was (release 5.327)"),
    ("Up, Down", "Selects the row above or below, through Now, Today, Overdue, Next 7 days and Done today"),
    ("Alt+Up, Alt+Down", "Moves the item itself up or down Today's list (release 5.148), or up or down Now"),
    ("Enter", "Shows the item's detail"),
    ("Space", "Done, for an item on Today: on an open task Log progress opens on Closed, and its Enter takes it off Today; a note goes off Today. "
              "On a project, Off Today opens, which says what will bring it back (release 5.342)"),
    ("Delete", "Removes it from Today; on a project, Off Today opens first (release 5.342)"),
    ("W", "Work on it: the task becomes the one you're working on, first under Now, and its work window opens (release 5.199)"),
    ("Shift+W", "Add to Now: the task at the bottom of Now, nothing opened (release 5.219)"),
    ("M", "Discussion or meeting: its notes, summary and transcript; on a task that isn't a meeting, a new discussion under it (release 5.241)"),
    ("G", "Agent action: ask Copilot for an email, a document or an answer on the task (release 5.318)"),
    ("N", "Note on the task selected (release 5.327); with none selected, a quick task, or a note, typed into Today (release 5.189)"),
    ("T, U, A, E, D, O", "As in the browse tool, on the task selected: New task, Update, Agenda, Edit task, Add to Today (on a row of "
                         "Done today, Back on Today) and Find files (release 5.327)"),
    ("Esc", "Back from the detail, to the task before after a task's link was followed there; then it contracts, unless it's "
            "docked to stay wide, and the keyboard goes back to the window you were in. While you type in the detail's notes, "
            "the first Esc saves them and gives these keys back (release 5.230)"),
)
#: A work window's keys (release 5.227, the design workspace's docs/mods/work-window-plan.md, decisions 967 and 968): its
#: letters act on its own task, or the subtask being edited in it, never on the browse window's selection.
WORK_WINDOW_KEYS = (
    ("N, T, U, A, E, D, M, O, G", "As in the browse tool, on this window's task, or the subtask whose notes are being edited here"),
    ("W", "Work on it: this task first on Now; on a subtask being edited here, that subtask's own work window"),
    ("Shift+W", "Add to Now: this task at the bottom of Now"),
    ("Ctrl+K", "The command palette, its Task commands on this window's task"),
    # Release 5.275 (the design workspace's docs/mods/file-navigation-plan.md, release B, decisions 1317 and 1318).
    ("Alt+1 to Alt+5", "Its pages: Notes, Files, Emails, Meetings and Decisions. Opened, it shows Notes; a page picked stays while "
                       "it's open"),
    ("Ctrl+F", "The page shown's filter box; on Notes, Files' filter"),
    ("Enter (Files)", "Opens the file in its own program, a link in your browser, a folder in File Explorer"),
    ("Ctrl+Enter (Files)", "Shows the file in File Explorer"),
    ("Ctrl+Shift+C (Files)", "Copies its path, or a link's address"),
    ("P (Files)", "Pins it on the task picked, or unpins it: pinned files come first in Files and in At hand"),
    ("V (Files)", "Shows or hides the picture beside the files: the file picked, when it's a picture"),
    ("Up, Down (the picture)", "The next picture, past any other file. Enter opens it; Esc goes back to the files"),
    ("Space (Files)", "Its card, at once; Space again takes it away"),
    ("Right and Left (Files)", "Shows a file's older versions under it, and folds them again; on a group's head, opens or folds it"),
    # Release 5.277 (the design workspace's docs/mods/file-navigation-plan.md, release C, decision 1332): the Emails page's tree.
    ("Up and Down (Emails)", "The email above or below in the conversation opened, never an email DocRepo doesn't hold; in the "
                             "list, the conversation above or below"),
    ("Enter or Right (Emails)", "On a conversation, opens it as a tree under its row, on the newest email where it's your turn"),
    ("Left (Emails)", "To the email it answers; on a conversation's first email, back to its row, closing it"),
    ("Right (Emails)", "To its first answer"),
    ("[ and ] (Emails)", "To the first email of the branch before or after"),
    ("Enter (Emails)", "On an email, Open in Outlook; on an email DocRepo doesn't hold, Find in Outlook, which opens the one that "
                       "answers it"),
    ("Ctrl+Shift+F", "The browse tool, in front, with Search everything"),
    ("F5", "Reads docs.db again"),
    # Release 5.269 (the design workspace's docs/mods/notes-tasks-plan.md, release M: CW9 to CW11, decisions 1308 to 1310).
    ("Click your task's lines, or Enter", "Write in its notes: a click on its own lines in All notes (under the soft edge) opens its "
                                          "page there, the caret where you clicked and the line where it was; Enter, or the write "
                                          "line under them, at the end of its page. Alt+Left goes back"),
    ("Alt+Left", "Back to the page and row a meeting was picked on (release 5.275), or the page a conversation was opened from "
                 "(release 5.277); else to this task's notes, from a parent, a subtask or a meeting picked, or to All notes after "
                 "writing in it"),
    ("Esc", "Closes it. In a page's filter box the first Esc clears it; in a day being typed, the first Esc leaves the day; in "
            "its notes, an open drawer closes first, then a zoomed topic comes back out (release 5.260)"),
    ("Ctrl+W", "Closes it, as the title bar does; its notes are saved and its size and place kept"),
)
#: The sort's review (release 5.264, the email intake's decisions 1222 and 1224): its keys act on the selected row, and only
#: while its window is in front.
SORT_REVIEW_KEYS = (
    ("Up, Down", "Moves to the row above or below"),
    ("Enter (an email)", "Does its proposal: files it on the task proposed; makes the new task proposed, under its project, and files it "
                         "there; or puts it aside as not work"),
    ("Type (an email)", "Opens the # list on the row, with what's typed: Enter files the email on the task picked. Its last line, "
                        "New task, makes one named the words, under a task or project picked next. Esc keeps the proposal"),
    ("F2 (an email)", "Retypes a proposed new task's title before Enter makes it"),
    ("Delete (an email)", "Leaves it unfiled, in the Unfiled view"),
    ("Space (an email)", "Opens the email's capture in the browse tool, as its row does"),
    ("Space (a decision or task)", "Ticks it, or unticks it; a wait with no Who can't be ticked"),
    ("F2 (a decision or task)", "Edits its words"),
    ("Type (a decision or task)", "Opens the # list, to put it on another task"),
    ("Delete (a decision or task)", "Leaves it, not made"),
    ("Ctrl+Enter", "Makes the ticked decisions, tasks and waits"),
    ("Ctrl+Z", "Undoes the last thing done in the review, back to the first, while the window is open"),
    ("Ctrl+Tab", "The other tab: Emails, or Decisions and tasks"),
    ("Esc", "Closes it; what waits still waits, until the next sort"),
)
#: The wheels' task search and file search (release 5.42), Recent captures (release 5.158) and the glossary lookup (release 5.172).
SEARCH_KEYS = (
    ("Enter (task search)", "Opens the task as Settings' Open a task in says (its work window, to start); Shift+Enter the other"),
    ("Ctrl+Enter (task search)", "Opens its Find files"),
    ("Enter (file search)", "Opens the file in its own program (an attachment is shown in File Explorer; a link is copied)"),
    ("Ctrl+Enter (file search)", "Shows it in File Explorer"),
    ("Ctrl+Shift+C (file search)", "Copies its path"),
    ("Tab (file search)", "Goes to its task's page"),
    ("Enter or Tab (recent captures)", "Opens the capture at its block on its notes page, to work on its words there; on no page, its capture page (release 5.158)"),
    ("Type (glossary lookup)", "Searches people and the glossaries searched by default; @ first: people only; a glossary's name and a colon "
                               "first (Plant tags: P-204): that glossary alone, even one searched only when named; Down then Enter: one "
                               "glossary, or People (release 5.239)"),
    ("Enter (glossary lookup)", "On a row, copies its tag, or a person's name, and closes, for pasting where you were; on the list, opens the one moved to"),
    ("Ctrl+E (glossary lookup)", "On a person, copies their email and closes"),
    ("Ctrl+Shift+C (glossary lookup)", "On a person, copies their name and email as Outlook's To box takes them, and closes"),
    ("Ctrl+C (glossary lookup)", "Copies the whole row, its cells separated by tabs, and closes"),
    ("Ctrl+Enter (glossary lookup)", "Opens the tag's tagged label page, or the person's page, in the browse tool"),
    ("Right-click (glossary lookup)", "Copy any one cell of the row; the Menu key or Shift+F10 opens it on the current row"),
    ("Page Down and Page Up (glossary lookup)", "Scroll the current row's columns and values, shown under the results"),
    ("Backspace (glossary lookup)", "In an empty box, goes back from one glossary to the whole search"),
    ("Esc", "Clears what's typed; again, closes it (recent captures and the glossary lookup: closes it)"),
    # A new email and a meeting invite (release 5.252, the group C plan's decisions 1147 and 1152): the task picker, Now first.
    ("Enter (a new email, a meeting invite)", "Takes the row that's current: the current task, first under Now, until you move "
                                              "or type. The email is a T-mail for it; the invite has its title as the subject"),
    ("No task (a new email, a meeting invite)", "Its row, then Enter: a plain email or invite, for no task"),
    ("Esc (a new email, a meeting invite)", "Closes it, opening nothing; the keyboard goes back to the window you were in"),
)


def key_map_html(main_hotkey: str = "Ctrl+Shift+Space") -> str:
    """The key map as HTML: the letters, then the other keys."""
    def cell(text: str) -> str:
        return f"<td>{esc(text) or '–'}</td>"

    rows = "".join(f"<tr><td><b>{k}</b></td>{cell(topic)}{cell(g)}{cell(b)}{cell(c)}</tr>" for k, topic, g, b, c in KEY_MAP)
    other = "".join(f"<tr><td><b>{esc(main_hotkey if k == 'Ctrl+Shift+Space' else k)}</b></td><td>{esc(w)}</td></tr>" for k, w in OTHER_KEYS)
    editor = "".join(f"<tr><td><b>{esc(k)}</b></td><td>{esc(w)}</td></tr>" for k, w in EDITOR_KEYS)
    top = "".join(f"<tr><td><b>{esc(k)}</b></td><td>{esc(w)}</td></tr>" for k, w in CAPTURE_TOP_KEYS)
    task_view = "".join(f"<tr><td><b>{esc(k)}</b></td><td>{esc(w)}</td></tr>" for k, w in TASK_VIEW_KEYS)
    wheels = "".join(f"<tr><td><b>{esc(k)}</b></td><td>{esc(w)}</td></tr>" for k, w in (*WHEEL_KEYS, *SEARCH_KEYS))
    panel = "".join(f"<tr><td><b>{esc(k)}</b></td><td>{esc(w)}</td></tr>" for k, w in PANEL_KEYS)
    work = "".join(f"<tr><td><b>{esc(k)}</b></td><td>{esc(w)}</td></tr>" for k, w in WORK_WINDOW_KEYS)
    markup = "".join(f"<tr><td><b>{esc(k)}</b></td><td>{esc(w)}</td></tr>" for k, w in MARKUP_KEYS)
    sort = "".join(f"<tr><td><b>{esc(k)}</b></td><td>{esc(w)}</td></tr>" for k, w in SORT_REVIEW_KEYS)
    return ("<p class='note'>One letter per topic. In the browse tool the letter alone acts on the selected task (not while you type in "
            "a box); in the capture window it's Alt and the letter; anywhere in Windows it's Ctrl+Shift and the letter, once you set "
            "it in Settings. While DocRepo runs, a global hotkey is taken from other programs, such as Outlook's Ctrl+Shift+N for a new note.</p>"
            "<table cellspacing='0' cellpadding='4' width='100%'><tr><th align='left'>Key</th><th align='left'>Topic</th>"
            "<th align='left'>Global hotkey</th><th align='left'>Browse tool</th><th align='left'>Capture window</th></tr>"
            f"{rows}</table><p></p><table cellspacing='0' cellpadding='4'>{other}</table>"
            f"<p><b>On the capture window's top line</b>: the item box</p><table cellspacing='0' cellpadding='4'>{top}</table>"
            f"<p><b>In the content text</b>, as in OneNote</p><table cellspacing='0' cellpadding='4'>{editor}</table>"
            f"<p><b>In the markup window</b> (a picture's double-click)</p><table cellspacing='0' cellpadding='4'>{markup}</table>"
            f"<p><b>In a work window</b> (W)</p><table cellspacing='0' cellpadding='4'>{work}</table>"
            f"<p><b>In Find files</b> (O)</p><table cellspacing='0' cellpadding='4'>{task_view}</table>"
            f"<p><b>In a navigation wheel</b></p><table cellspacing='0' cellpadding='4'>{wheels}</table>"
            f"<p><b>In the Today side panel</b></p><table cellspacing='0' cellpadding='4'>{panel}</table>"
            f"<p><b>In the sort's review</b> (the Execution wheel's Review the sort)</p><table cellspacing='0' cellpadding='4'>{sort}</table>")


#: The Syntax tab's six worked lines (release 5.92): what you type, and what Save makes of it.
WORKED = (
    ("@Tom to book the crane by Fri", "A task for Tom, due Friday, under the capture's task"),
    ("**decision, We hire the bigger crane", "A decision, kept on the task's notes page"),
    ("**closed, The seals are fitted", "An update that closes the task"),
    ("#Installation Crane booked for Tuesday", "A note on Installation, whatever task the capture is on"),
    ("#Installation\nCrane booked\n#Rigging plan\nSlings ordered", "A note split in two: each part on its own task"),
    ("**due, 5 Nov", "Fills the task's Due, when it has none yet"),
)


def syntax_html(rows: list[tuple[str, str, str, str]] | None = None) -> str:
    """The Syntax tab (release 5.92, the review's F6): the worked lines, then every ** name from ``items.OPERATORS`` (with
    the reference fields when ``rows`` has them), then what Parse and populate reads with no **."""
    from docrepo import items, parse

    rows = rows if rows is not None else items.syntax_rows()
    worked = "".join(f"<tr><td><code>{esc(line).replace(chr(10), '<br>')}</code></td><td>{esc(what)}</td></tr>" for line, what in WORKED)
    names = "".join(f"<tr><td><b><code>{esc(n)}</code></b></td><td>{esc(also) or '–'}</td><td>{esc(what)}</td><td><code>{esc(ex)}</code></td></tr>"
                    for n, also, what, ex in rows)
    states = esc(", ".join(n for op in items.OPERATORS if op.state for n in op.names))
    return ("<p class='note'>In any capture: <b>@</b> a person, <b>@L.</b> a lead, <b>@__</b> no one yet, <b>#</b> a task, and <b>**</b> a "
            "name with its comma, which says what a line is or fills a field (<b>**today</b> needs no comma). Type @, # or ** for a list. A ** line that reads as nothing "
            "gets an Unread line card; a new name after @ gets an Add … to people card, ticked.</p>"
            f"<table cellspacing='0' cellpadding='4' width='100%'>{worked}</table>"
            "<p><b>Every ** name</b> (the comma makes it one; **today needs none)</p>"
            "<table cellspacing='0' cellpadding='4' width='100%'><tr><th align='left'>Name</th><th align='left'>Also</th>"
            f"<th align='left'>Makes or fills</th><th align='left'>Example</th></tr>{names}</table>"
            "<p><b>Read with no **</b>, by Parse and populate (Alt+P) and on a line with @ or #: dates in words (by Fri, 5 Nov, next week), "
            f"people's names, hours (8 h, 2 h a day), and these states: {states}. These words mark a plant event: "
            f"{esc(', '.join(parse.EVENT_WORDS))}.</p>")


class KeyMapDialog(QDialog):
    """Every key, in one list (F1), and the content text's syntax in a tab of its own (release 5.92)."""

    def __init__(self, parent: QWidget | None, main_hotkey: str = "Ctrl+Shift+Space", syntax_rows: list | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Keys")
        self.setObjectName("capture")
        self.setStyleSheet(style_sheet())
        self.resize(760, 520)
        lay = QVBoxLayout(self)
        self.tabs = QTabWidget()
        page = QTextBrowser()
        page.document().setDefaultStyleSheet(page_css())
        page.setHtml(key_map_html(main_hotkey))
        self.tabs.addTab(page, "Keys")
        self.syntax = QTextBrowser()
        self.syntax.document().setDefaultStyleSheet(page_css())
        self.syntax.setHtml(syntax_html(syntax_rows))
        self.tabs.addTab(self.syntax, "Syntax")
        lay.addWidget(self.tabs, 1)
        row = QHBoxLayout()
        row.addStretch()
        close = QPushButton("Close", objectName="primary")
        close.clicked.connect(self.accept)
        row.addWidget(close)
        lay.addLayout(row)
        QShortcut(QKeySequence("F1"), self, self.accept)
