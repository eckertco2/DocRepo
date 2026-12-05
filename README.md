# DocRepo

Capture work notes, emails and documents in seconds, organize them as a tree of tasks, and keep track of people's capacity. DocRepo is a Windows desktop app written in Python with PySide6. It makes no network connections.

Status: in everyday use. `python -m docrepo --version`, or the Version row in Settings' Look card, says which release is running. `CHANGELOG.md` lists every release in a line, and `PROGRESS.md` has the details.

## Install on a computer

You need Windows and Python 3.12.

1. Get the code from GitHub. The repo is public, so no sign-in is needed. Download https://github.com/eckertco2/DocRepo/archive/refs/heads/main.zip (the same as **Code → Download ZIP** on the repo's page) and extract it. The files are inside a folder named `DocRepo-main`; rename it to `DocRepo` and keep it on the local drive, outside OneDrive, for example `C:\Users\<you>\DocRepo`. With git, `git clone https://github.com/eckertco2/DocRepo.git` does the same.
2. Open a terminal in that folder and make a virtual environment:
   ```
   py -3.12 -m venv .venv
   ```
3. Install the dependencies:
   ```
   .venv\Scripts\python.exe -m pip install -r requirements.txt
   ```
   pip gets each package from the package index that this computer's pip is set up to use. On the corporate computer, that's the company's JFrog repository. DocRepo itself knows nothing about it.
4. Choose where your data lives (the data root). It must be on the local drive, not in a OneDrive folder. Then create it:
   ```
   .venv\Scripts\python.exe -m docrepo set-data-root "C:\Users\<you>\DocRepoData"
   .venv\Scripts\python.exe -m docrepo init
   ```
   Later, the browse tool's Settings view can change the data root, and the other settings.

## Update

1. Quit DocRepo from its tray icon's menu.
2. With git, run `git pull`. With a ZIP, delete the old `docrepo` and `tests` folders, then unzip the new version over the old folder, keeping `.venv`.
3. If `requirements.txt` changed, run install step 3 again.

Your data root is outside the code folder, so updating never touches your data. If DocRepo's database needs changes for the new version, it makes them itself the next time it starts.

## Start DocRepo

```
.venv\Scripts\pythonw.exe -m docrepo app
```

DocRepo's icon appears in the tray (it may be under the ^ arrow). Press **Ctrl+Shift+Space**, or click the icon, to open the capture window; Esc hides it again. The first time, DocRepo asks for your name, to add you to its people list as "me". Quit it from the tray icon's menu.

To open the browse tool, choose **Open browse tool** in the tray icon's menu, or run:

```
.venv\Scripts\pythonw.exe -m docrepo browse
```

which starts DocRepo first if it isn't running. Closing the browse tool only hides it.

### Start it when you sign in

In the browse tool, open **Settings** and click **Make the Startup shortcut**. DocRepo makes `DocRepo.lnk` in its own folder and opens two File Explorer windows: one with the shortcut selected, and your Startup folder. Drag the shortcut into the Startup folder. DocRepo then starts each time you sign in, with no console window. (DocRepo writes only in its own places, so it leaves this step to you.)

`.venv\Scripts\python.exe -m docrepo make-shortcut` makes the same shortcut from the terminal. To stop DocRepo starting when you sign in, delete `DocRepo.lnk` from your Startup folder (type `shell:startup` in File Explorer's address bar to open it). If you move the DocRepo folder, make the shortcut again and replace the old one; Settings tells you when it points to another folder.

## Everyday use

- **Capture:** press the hotkey, pick a task (or none, to file it later), type or paste, drop files or Outlook emails on the window, and press **Ctrl+Enter**. Files dragged from File Explorer meet two zones: drop them on **Save in DocRepo** (left) to keep them as files of DocRepo's own, in the task's Files folder, or on **Link** (right) to have DocRepo read them where they are; each row's **Saved · Linked** switch shows which, and a click changes it until you save. An email's attachments are always saved. At Save, a file DocRepo already holds under the same project, or likely a newer version of one ("rev B", "v2"), is asked about first: **Use the one there**, **Replace it** (the old one is kept in its folder's `_old versions`, never deleted) or **Keep both**. Check **New task** to make a task, or **Update** to change one. **Alt+P** (Parse and populate) fills the fields from what you typed, tints the words it understood in the text, and shows each field's value as a chip under it, which opens the field. **Attach** saves or links files (**Save files…**, **Link files…**), or adds a link or the email selected in Outlook. **Today** and the agenda picker sit beside the capture types. **Expand** (F11) makes the content text fill the window, for meeting notes. The content text keeps **formatting**, with OneNote's keys: Ctrl+B, Ctrl+I and Ctrl+U, Ctrl+- for strikethrough, Ctrl+Alt+H to highlight, Ctrl+. and Ctrl+/ for lists (or start a line with “- ”, “* ” or “1. ”; Tab indents an item), Ctrl+Up and Ctrl+Down by paragraph, and Alt+Shift+Up and Alt+Shift+Down to move a line. Ctrl+Alt+1, 2 and 3 make a heading (Ctrl+Alt+0 text again), and the arrow beside a heading folds what's under it while you type. Pasting from OneNote, Word or Outlook keeps it too.
- **Pin:** while you look for files in Outlook or File Explorer, **Pin** (F12, or the pin button beside Expand) shrinks the capture to a small window at the bottom right, on top of the others. Pick the task and the capture type at its top, drop files (on its Save or Link half), emails and web links on it, paste a path or link, add the email selected in Outlook with its mail button, and describe each file there; the capture hotkey brings the full window back. A **Pin hotkey** in Settings opens it from anywhere.
- **Links you don't want from emails:** when you add an email, each link in it gets a row. Settings → Outlook's **Never keep** lists the sites whose links never get one (it starts with Zoom, Teams, Google Meet, Webex and GoTo meeting links), and **Always keep** the sites whose links always do: add your SharePoint's and intranet's. Right-click a link's row to put its site on either list. **Other links** says what happens to the rest: kept, shown unticked, or left out.
- **Outlook emails without their text:** Outlook's security guard can refuse DocRepo an email's text, sender and recipients. When Outlook asks, choose Allow; otherwise copy the email's text into the content text. Settings → Troubleshooting report shows why.
- **Items:** in any capture, `@Tom` makes a line a task for Tom (`@L.Tom` his lead, `@__` no one yet), `#Rigging plan` files it to that task, and a `**` name with its comma says what a line is or fills a field: `**closed, The seals are fitted`, `**decision, We hire the bigger crane`, `**event, Spring outage 3 to 14 Nov`, `**due, 5 Nov`. Type `@`, `#` or `**` for a list (the `**` list has every name, with an example), and after `**label,` or `**agenda,` the list of labels or agendas: Today, meetings, people and any task. `**today` puts the line's task on Today, as `**agenda, today` does, with no comma: `- @Mike book the crane **today`. A card for each item shows beside the text: untick one to skip it, or change its title or due date. A `**` line that reads as nothing gets an **Unread line** card, and a new name after `@` a ticked **Add … to people** card. Every `**` name is in the table below, and in the **Syntax** tab of the keys (F1).
- **Discussions and meetings** (Meeting notes until release 5.170): Alt+M in the capture window, M on a task, or **Discussion or meeting** on a meeting's page. Pick the meeting at the top: a regular meeting gets today's meeting under it. **Start from the agenda** puts its open items in the notes as headings to write under; the ones you write under close as Discussed when you save. From a Today meeting's row, a one-to-one brings the person's agenda, and a meeting linked to a task brings that task's. Three tabs, Alt+1, 2 and 3: **Notes**, the only one read for `@`, `#` and `**`; **Summary**, pasted from the call's own summary; **Transcript**, kept whole as `transcript.md` in the meeting's files, searched, and never put on the notes page. On the meeting's page its **Summary** section shows them, with **Add summary…** and **Add transcript…** for the ones that arrive later. The draft saves itself every 30 seconds. Alt+N, Alt+T and Alt+U tick Note, New task and Update; Alt+A goes to the agenda picker and Alt+D to Today. With **Show hints** (in **More**), the **i** buttons explain each field; **F1** lists every key. A file's description is optional: left empty, it's the task's name, "Attached document" and the file's name.
- **Browse:** the task tree, the lists (overdue, reminders, waiting on others and so on), agendas, capacity, people, labels and documents. With a task selected, **N** adds a note, **T** a new task under it, **U** an update, **A** puts it on an agenda, **E** edits it, **D** puts it on Today and **O** opens **Find files**, a window for searching, previewing and opening its files, emails and notes, which its page's Files group opens too (one letter per topic; F1 lists them). A task row's right-click menu has the page's **Add to** and **Edit**. A file's right-click has **Remove from this task…** and, for a saved file, **Move to another task…**, each with Undo. Double-clicking a row opens its edit form (Edit task, or a capture's, person's or label's Edit); the arrow, or Right and Left, open and close its subtasks; **Open folder** on its page shows its folder. **Ctrl+F** narrows the view you're in as you type; the search box at the top (Ctrl+Shift+F) searches everything. The task tree filters by several labels and people at once, and **Urgent only** keeps the urgent tasks (there's no Urgent view since release 5.97); the tree and lists can be sorted by due date, title, state or last update. The views button at the top left (Ctrl+B) hides the views on the left, and each group of views folds.
- **Opening a task:** a double-click or Enter on a task opens its **workspace**, everywhere. Hold **Shift** for its page instead, or use the second line of its right-click menu; Settings' **Open a task in** swaps the two.
- **Projects** (release 5.220): a **project** is a task you mark as the hub for the work under it: right-click it and choose **Make it a project** (or **Not a project**), tick **Project** in Edit task's More options, or write `**project,` in a capture. A task's project is the nearest project above it, and every view names that one: Today's grey context, the card, the workspace's Project notes, the weekly review, Agendas, Activity and the quick summary (with **Not in a project** for the rest). A routine task, a meeting or a collection can't be one; a plant event can. On upgrading, every top-level task the weekly review counted as a project is marked. Since release 5.221 a project has its own mark, two stacked layers, where a task's kind mark goes, and in trees its title is Semibold. In the task tree's Display, **Choose projects** puts a tick box on every task that is or could be a project: Up and Down move, **Space** (or a click) marks or unmarks it at once, a quiet "looks like a project" stands beside a likely one (its tooltip says why), and **Done** leaves. **Projects only** shows just the projects, each under the project it's in. **Ctrl+Down** and **Ctrl+Up** go to the next and the previous project in the tree. Before you type, the task picker and `#` list the open projects first, then the other top-level tasks.
- **The project as a hub** (release 5.222): a project inside another gathers its own work, so the outer one's page, All notes and workspace stop there. The outer page's **Projects inside** (after Subtasks) lists each one with its latest update; in All notes and the workspace's project notes each is one folded entry (its name, how many notes, its latest update), and a click on its chevron shows its notes in place. **Include inner projects** gathers everything as before: a tick in the menu of which tasks to show (or **Include their work** on Projects inside), and beside the workspace's notes switch, kept for each task. A project's **History** shows its own updates, then **In its work**: its tasks' updates grouped by task, the newest group first, and each project inside with its latest update. The fold says "3 updates · 12 in its work".
- **Collections:** a tree for job aids, references or anything else that isn't work can be a **collection**: right-click a task and choose **Make it a collection** (or **with everything under it**). It keeps its notes, files and place in the tree, shows a folder where a task has its state, and is left out of Today, the lists, the Priorities board, the Timeline and the weekly review; the tasks under it aren't. Its folder's menu archives it, and **Make it a task** brings everything back. A task is a single task, a parent task or a routine task by what it holds, and its Task.md says which.
- **Today:** your list for the day, at the top of the views. Add a task with **D** or **Add to → Today** on its page, or from the capture window's Today button. The view's box makes a **quick task** from one line ("Call the vendor about seals by Fri" is due Friday), which waits under **Quick tasks** until **Put under…** in its row's right-click menu puts it under its real task; **Ctrl+Shift+D** makes one from anywhere (a wheel's Today item does the same), while New task with Today ticked in the capture window makes an ordinary task on Today; switch the box to **Note** for a note, which has **Edit** and **Make it a task**. Items stay until you mark them **Done**, carrying over to the next day ("since Mon"). They're in priority order, **Critical**, **High**, **Medium**, **Not ranked** and **Parking lot**, and in your order within each: drag one to a new place in its band, or press **Alt+Up** and **Alt+Down**, or use **Move to top** and **Move to bottom** on its right-click menu; a new one goes at the bottom of its band. **Drag a task and bins open on the list's left, one per priority:** drop it on one to give it that priority. Dropping a file, a link or an email on a task's row opens an Update on it. Done on a task opens an Update on it too. Below your items, **Due in the next 7 days** lists the tasks due soon that aren't on Today yet, urgent ones first, each with **Add to Today**; **Mine only** keeps the ones you lead or are assigned to.
- **Timeline:** under Plan, every project on one chart, a row each, folded, then one **Not in a project** row for the other top-level tasks (since release 5.221; a project inside another is a row in its fold); its arrow (or Right and Left) shows its subtasks, and a thin bar spans them. **Order by** sorts and colours the rows by label, person or group; **Colour bars by** shows the top-level task, hours a week or priority, and each bar says its hours (Total or A week). Plant events have a lane of their own under the dates. **Plan** (P) lets you drag a bar, or its ends, to change its dates, and drag a task with no dates onto the chart for its own Duration, or a working week; a bar with a Duration keeps its workdays as it's dragged, what's tied to it is shown moving with it, and each drop says what it changed. Ctrl+Z undoes. A selected bar shows thin lines to what it's tied to and what's tied to it. Select a bar and press **Q** for **Quick edit**, where dates are typed in words: type "3 hours a week, Tom leads, Mike assists, due 20 Nov" and it fills the fields; Ctrl+Enter saves. Its **More options…** opens Edit task's More options, the one form for a task's Duration, ties and key dates.
- **Edit a task:** **Edit task…** (E) in its Edit menu shows every field on one page. Each change goes into its history; use Update in the capture window for a change that comes with a note. In this and the browse tool's other forms, **Ctrl+Enter** saves and closes, and **Esc** closes, asking first if you changed something.
- **Change several tasks:** tick **Select** on the task tree or a list, tick the tasks, then **Edit selected…**. Set only what should change: labels, state, people, dates or a parent. The preview shows each task's changes before you apply them.
- **People, labels and task fields:** a person can have an email address, a group and a role (**Edit…** on their page). DocRepo never sends email: **Copy email** on a person's page, or **Copy** on a task's page, puts addresses on the clipboard for Outlook's To box. **Import people…** on the People view (or in the command palette) adds and updates people from a `.csv` or an `.xlsx` list whose first row names its columns, Name, and Email, Role, Group and Aliases when it has them: a preview shows each row as New, Update (with what changes), Same or a Problem, and Import adds and updates the ticked ones. Someone already there is found by email, then by name; nobody is removed or retired, and no field is cleared. The People filter lists the groups first, and ticking one ticks its people. A label can go under a parent label (**Under** in its Edit form), such as Line 1 under Production line; pickers show “Production line › Line 1”, ticking the parent in a filter ticks its sublabels, and the lists, timeline and capacity view can group by it. **Reference fields**, named in Settings, give every task a box for a number from another system, such as a change record's; Parse and populate fills one from the field's name followed by a number. Tick **Plant event** on an outage or turnaround task: the timeline shades it down the whole chart, the capacity view names its weeks, and a line under the dates says when they fall inside it.
- **A new label's tasks:** after you add a label or change its keywords, DocRepo lists the open tasks that mention them; tick the ones to label. **Find matching tasks…** on a label's page does the same.
- **Made by mistake:** **Discard…** (a task's Edit menu, or a capture's page) hides it, with a reason, in the **Discarded** view. Nothing is deleted, and **Bring back** restores it as it was.
- **The tasks you're working on:** **Work on it** on a task puts it first on Today under **Now**, with Log progress and Workspace under it: it's your current task, and **Back to the task you're working on** (a command for a wheel slot, or a hotkey in Settings) returns to it from anywhere. The task first before moves down to second, so Now is a short list in your order: **Add to Now** (Shift+W, or a task's right-click menu) lines a task up at the bottom without opening it, and in the side panel, widened, you drag Now's tasks into order, drag a Today task onto Now to add it, or drag one off Now back into its band; in the Today view, Alt+Up and Alt+Down move them. **Stop working on it**, Log progress with Done for today or Closed, or closing the task takes that task off Now, and the next becomes first.
- **More hotkeys:** in **Settings**, set a hotkey for the browse tool, for a note, a new task or an update, for Add to agenda, and for a quick task on Today. Each is off until you set it; **Use the suggested keys** fills the empty ones with Ctrl+Shift and the topic's letter. While DocRepo runs, those keys are taken from other programs, such as Outlook's Ctrl+Shift+N.
- **Tree files:** describing a whole workflow is quicker than building it by hand. **Import…** in the Templates view has **Copy prompt**: paste that into an LLM with your notes or a transcript, and bring its reply back by **Paste** or **Choose file…**. DocRepo checks it and shows it for review, each row with the words it rests on and what the LLM assumed, then **Import as template** makes a template, and nothing reaches your lists until **Make tasks**. **Export** on a template, or **Export tree…** in a task's More menu, gives the same format with IDs and **Copy edit prompt**: tell the LLM what changes, and bring its reply back to Import to review each change before it's made. DocRepo never calls an LLM.
- **Unfiled captures** wait in the Unfiled view: file each one to a task, or make it a task.
- **Keys and the look:** **Ctrl+K**, in either window, lists every action and view and narrows as you type. Hold **Alt** to see each button's letter key, or **Ctrl** for the Ctrl shortcuts; each button's tooltip names its key too. **Show hints** (More, or Settings) brings back the help text. Settings' **Theme** picks Light, Dark or As Windows is set, from DocRepo's next start (release 5.194).
- **Changes to DocRepo itself:** note them in the mods log, the last button at the top right of the capture window. **Edit** on an open entry puts it back in the box, to add to it rather than start another.

## Every `**` name

The comma after the name is what makes it one: `**due, 5 Nov`, not `**due. 5 Nov`. A reference field named in Settings is one too, such as `**change record, 4471`. This table is made from DocRepo's own list (`items.readme_table`), and a test fails when they differ.

| Name | Also | Makes or fills | Example |
|---|---|---|---|
| `**task,` | `**t,` | Task | `**task, Book the crane for Tuesday` |
| `**note,` | `**n,` | Note | `**note, The crane vendor called back` |
| `**update,` | `**u,` | Update | `**update, Crane booked for Tuesday` |
| `**decision,` |  | Decision | `**decision, We hire the bigger crane` |
| `**event,` |  | Task, a plant event | `**event, Turnaround from 3 to 21 Nov` |
| `**collection,` |  | A collection: a place for notes, files and tasks that isn't work | `**collection, Job aids` |
| `**task-routine,` |  | A routine task: Recurrence Weekly, unless **recurrence, says another | `**task-routine, Check the seals` |
| `**project,` |  | A project: the hub for the work under it, which every view names as their project | `**project, Fan gearbox replacement` |
| `**closed,` | `**done,` `**complete,` `**completed,` `**finished,` | Update, Closed | `**closed, The seals are fitted` |
| `**in progress,` | `**started,` `**under way,` `**underway,` `**reopened,` `**re-opened,` | Update, In progress | `**in progress, Drawings started` |
| `**parked,` | `**on hold,` | Update, Parked | `**parked, Waiting for the vendor` |
| `**not started,` |  | Update, Not started | `**not started, Back to the start` |
| `**start,` | `**start date,` | Start | `**start, 2 Nov` |
| `**due,` | `**due date,` | Due | `**due, 5 Nov` |
| `**deadline,` |  | Deadline | `**deadline, 20 Nov` |
| `**deadline description,` |  | Deadline description | `**deadline description, The audit` |
| `**reminder,` | `**remind,` | Reminder | `**reminder, 4 Nov` |
| `**repeat until,` |  | Repeat until | `**repeat until, 31 Dec` |
| `**key date,` | `**keydate,` | Key date (adds to the list) | `**key date, trial run 1 to 5 Dec, plant activity` |
| `**lead,` | `**leads,` | Lead (adds to the list) | `**lead, @Tom` |
| `**assignee,` | `**assignees,` | Assignees (adds to the list) | `**assignee, @Mike` |
| `**lead hours,` |  | Lead hours | `**lead hours, 8` |
| `**assignee hours,` | `**hours,` | Assignee hours | `**assignee hours, 2 h a day` |
| `**duration,` |  | Duration | `**duration, 10 days` |
| `**weekends,` | `**runs through weekends,` | Runs through weekends | `**weekends, yes` |
| `**involvement,` |  | Involvement (adds to the list) | `**involvement, Mike 50%` |
| `**title,` |  | Title | `**title, Crane booking` |
| `**description,` |  | Description | `**description, The crane for the impeller lift` |
| `**latest update,` | `**status,` `**current status,` | Latest update | `**latest update, Waiting on the vendor's quote` |
| `**state,` |  | State | `**state, parked` |
| `**priority,` |  | Priority | `**priority, high` |
| `**recurrence,` | `**repeat,` | Recurrence | `**recurrence, weekly` |
| `**urgent,` |  | Urgent | `**urgent, yes` |
| `**plant event,` |  | Plant event | `**plant event, yes` |
| `**meeting,` |  | Meeting | `**meeting, yes` |
| `**label,` | `**labels,` | Labels (adds to the list) | `**label, Safety` |
| `**parent,` | `**parents,` | Parents (adds to the list) | `**parent, #Installation` |
| `**agenda,` | `**agendas,` | Puts the task on each agenda named: a person's, a meeting's, a task's or Today | `**agenda, @Tom and #Business team meeting` |
| `**today` |  | Puts the task on Today, with no comma or sentence | `@Mike book the crane **today` |

## Navigation wheels and the Today side panel

A wheel is a small ring of actions on a hotkey: press the hotkey, press an arrow, and it's done. There's nothing to install. **No wheel has a hotkey until you set one,** in **Settings → More hotkeys**: one box per wheel, and one for the Today side panel. `Ctrl+Shift+1` to `4` are the suggestions, and while DocRepo runs a hotkey is taken from every other program.

| Wheel | ↑ | → | ↓ | ← |
|---|---|---|---|---|
| **Capture** | Blank capture | Email or file | Today item | Meeting |
| **Browse** | Task tree | Task search | File search | Search everything |
| **Execution** | Today | Today panel | Quick summary | Find files |

- **Tap or hold:** tap the hotkey and the wheel stays until you pick; hold it and the wheel lasts while you hold. Either way, press an arrow and let go. Two arrows at right angles are a diagonal, on a wheel that has diagonals. The whole wheel shows at once. The numpad works too, with 5 to cancel. **Esc**, the hotkey again or a click elsewhere cancels, and **Ctrl+K** goes to the command palette.
- **Blank capture:** a capture you have going goes to **Drafts** first (release 5.77), and the window starts empty.
- **Email or file:** the pinned window, with what's selected in the window you were in: files in File Explorer or on the desktop, or the email in classic Outlook. With anything else it opens empty, ready for a drop.
- **Task search:** Enter opens the task's Find files, Ctrl+Enter its page in the browse tool. **File search:** every task's files and saved emails, and the files and links of unfiled captures (marked Unfiled), searched as you type. It opens clean each time, with no filter; a filter typed (`type:pdf`) shows as a chip under the box, its cross taking it off. Enter opens one, Ctrl+Enter shows it in File Explorer, Tab goes to its task, or an unfiled one's capture. Search everything, from the wheel, Ctrl+Shift+F or Ctrl+K, opens with its box cleared too (release 5.165).
- **Recent captures** (release 5.158, the Capture wheel's up and right, or Ctrl+K): the last 10 captures you saved, newest first, each with the task whose notes page it opens on (or Unfiled) and when; type to find older ones by title. Enter opens the browse tool at the capture's block on that notes page, where you fix or add to its words: a saved capture isn't opened in the capture window again, so nothing it did runs twice. Meeting notes open on the meeting's page; a capture on no notes page opens its own page. A meeting's follow-ups and decisions aren't listed: their notes are.
- **The heading list** (release 5.156): make a line a heading (Ctrl+Alt+1, 2 or 3) and start typing: a list opens of the headings you've already used at that level on this task and what's under it, then elsewhere in its project, each saying how often and when last ("Vendor · 3 times · last Tue 10 Nov"). Down then Enter, Tab, or a click takes one, so this week's notes go under the same heading as last week's; Enter alone keeps what you typed; Esc closes it; Ctrl+Space opens it at once. It works on a task's notes page and in the capture window (in Meeting notes, for the project the meeting is for).
- **Stock headings** (release 5.169): headings you define once, in Settings' Stock headings, for every task's notes, each with what belongs under it (four ship: Background, Path forward, Decisions, Open questions). They come last in the heading list on every task, even one with no notes yet, so Ctrl+Space on an empty heading always has something to offer; under one with nothing written yet, the empty line shows what belongs there in grey, which goes as you type and is never saved. `Views\Stock headings.md` in the data root lists them for an agent reading your notes.
- **Move to task** (release 5.143): on a notes page, pick some lines and press **Alt+Shift+M** (or right-click, Move to task…), then pick a task: the lines go to that task's page, under their day, and a pointer line stays where they were, "↪ Fill media order · 2 lines moved there", a click away from them. Undo sets it back; later, the pointer's right-click menu brings them back. In Meeting notes, what you write under a `#` task is kept on that task's page, with a pointer line on the meeting's.
- **Notes without the operators** (release 5.150): once saved, a line whose operators did their work reads as its words and, in grey, what it did: `#Rigging plan **due, 30 Nov **lead, Tom` shows as "Rigging plan · Due Mon 30 Nov · Lead Tom Becker", a click on it opens Rigging plan. A task the notes made is a line drawn as its tile (a click on its circle changes its state; right-click for its menu), and on its own page the line it came from shows without its operators, with "Set from Pump trial's notes · Due Fri 23 Oct · Rigging" under it. A line whose operator wasn't read or wasn't used stays as you typed it, and the capture always keeps your words as typed. For pages from before, **Tidy the notes…** on the task page's More menu (or the command palette, for every page) lists each line it would rewrite, with Undo.
- **Follow-ups under the work** (release 5.142): a task you make in Meeting notes goes under the task you named with `#`, else under the task the meeting is for (the project, say), not under the meeting, so a project's Subtasks are its work. A meeting's page lists what it made as Follow-ups. **Move follow-ups out of meetings…** on the More menu moves those older meetings still hold, after showing you each one, with Undo.
- **All notes and Meetings** (release 5.140): on a task page, **All notes** beside the Notes heading reads the task's page and the pages of every task and meeting under it as one page, by day: each meeting's notes as they were said, with each follow-up's bullets in place, and a line naming where each block lives; double-click a line to write on its own page, and Alt+Left to come back. The **Meetings** section lists the meetings that made or talked about the task, or a task under it, each saying what it did; click one to read its notes with the lines about this task marked.
- **All notes grouped** (release 5.157): with All notes on, **Group** picks **By day** (as before, now with a page's name once per run of its blocks and each run of files as one line), **By meeting** or **By topic**, kept for each task. By meeting and By topic read every day of the task and each task under it, a band per task: By meeting lists each one's meetings and days, oldest first; By topic lists each one's topics (your topic headings, matched case and spacing aside), each with its lines from every meeting and day, saying where each was said, then the lines under no topic heading. The outline follows: click a topic to go there, a task to fold its band. Double-click a line, or the pencil, to write on its own page.
- **Only the notes** (release 5.201): a notes page shows your notes, not DocRepo's record of them: no day labels, captions or updates (an update's words are the task's History), a change line's words without what it did, and each run of files a paperclip beside the line above it: point at it to see the files and their descriptions, click it to open one or take them off the page. **Notes ⋯ → Show what DocRepo added** shows everything again, on every page at once. All notes opens **By topic**, and while the switch is off it draws no grey tags, counts, emails or updates either. Nothing on the page changes: what's kept, searched and printed in Task.md is as it was.
- **A History of updates** (release 5.203): a task's History (its update card's "3 updates", on its page and in the workspace) lists how it began and the updates you wrote, each with its state when it changed one, not a change of state alone (Work started, Parked, Closed…) or what DocRepo did to it along the way; **Show every change** at its foot lists the rest, until you open another task. An update that came with an email, files or links has an envelope or a paperclip beside it: point at it to see what came, click it to open the capture.
- **The workspace** (release 5.152): to do a task's work, open its workspace: **Work on it** (W) on a selected task, on a task's right-click menu or on its page, or double-click (or Enter) a task on Today. On the left, the chain from the project down to the task and its subtasks: click a parent to read its notes in the middle, a subtask to write in its notes there; Alt+Left comes back. In the middle, the status with a line to type in (**Enter** keeps it as an update, **Shift+Enter** as a note under today), its state, and **Later…** or **Add to Today**; the notes, with an outline: since release 5.202 the project's notes first (the top task of the chain and everything under it, read only, this task's own lines marked by a thin edge: double-click one to write there, Alt+Left back), with **Project · All notes · This page** over them, kept per task; and **Dates**, every date of the task, its parents and its subtasks, soonest first: click a day and type a new one in words (tomorrow, fri, 24 nov, +3), or **Add a date**: a key date or a plant event typed as a `**key date` line is (Vendor visit by fri, Turnaround from 7 dec to 18 dec), its Due in Quick edit, or its Reminder in Edit task. On the right, a box to drop a file, a link or an email on (it opens the pinned window, the small capture window, as a note on the task, with it in; files go by the Save or Link half they land on, and an email is the one selected in Outlook), then the links, files, emails, meetings and decisions of the task, its parents and its subtasks, each saying whose, with a search box over them. **Done for today** takes it off Today and keeps you there; **Esc** goes back.
- **Glossaries** (release 5.171): import any table you keep in Excel or CSV (an equipment list with its line, tag number, description and whatever else it has; an instrument list; your acronyms) in the browse tool's **Glossaries** view, beside Tagged labels. Every column is kept, in docs.db, so it's backed up with everything else. Pick one to read its rows and type in **Find in rows** to narrow them; **Import again…** brings it up to date from a newer file, saying what's added, gone and changed. When it has a column of tags, **Add these to the tag list too** makes them tagged labels, found in every text, and a tag's page shows its row. Each glossary has a page in `Views\Glossaries` in the data root, so an agent can look a tag or a word up there. What the Tagged labels view knew as the glossary is the **tag list** now.
- **The glossary lookup** (release 5.172, the Browse wheel's up and right, its own hotkey in Settings, or Ctrl+K): find a row of a glossary while you write somewhere else. Type straight away: since release 5.215 the rows of every glossary holding every word, in any column, are listed as one, each with its glossary's name, and a tag is found however you type it ("p204a" finds P-204A). Each row shows its tag in bold and, when the tag is on the tag list, how many places mention it. Enter copies the tag and puts you back where you were, to paste it; Ctrl+C copies the whole row; Ctrl+Enter opens the tag's page. To search one glossary alone, press Down with the box empty, then Enter on it (the last one you used comes first); Backspace in its empty box goes back to every glossary.
- **The tagged labels page** (release 5.153): import your equipment list in the browse tool's **Tagged labels** view (Import…, an `.xlsx` or `.csv` with a tag column and a name column such as Tag Number and Equipment Name), and DocRepo keeps `Views\Tagged labels.md` in the data root: every tag, its name and the other ways it's written, so an agent reading your data root can look up what P-204A is. Each task's `Task.md` gives its tags' names too, and `Contents.md` points to the page.
- **Quick summary** (release 5.131): one box for a person, an agenda or a label, then its summary on one page: what's on their agenda first, the tasks that need a word (late, urgent or Critical first, then by date), the newest email conversations, and what's changed since you last talked. Tick an agenda item when it's been discussed and type the answer: it's kept as a note on its task. The box at the agenda's foot adds an item (`#` picks a task). Copy puts it on the clipboard for Teams or an email. Your pinned and recent ones are numbered in the empty box, so a pinned agenda is the hotkey, ↓ and 1. A tagged label (P-204B) is a subject too. **Ctrl+Enter** (or a `+` before the words) adds what you pick to what's showing: Mike + Tom shows both agendas and the tasks either is on; Mike + Vulnerabilities shows Mike's vulnerability tasks; Vulnerabilities + Safety shows both labels' tasks. Backspace takes the last one off. It's on Ctrl+K and on a person's, a label's and an agenda's page too.
- **Saved sets** (release 5.149): with two or more showing in the quick summary (your morning meeting's tag, the people who are there every week and its agenda), **Save as…** (Ctrl+S) gives them a name, "Morning meeting", and pins them. The box lists it by its name, numbered, with what's in it in grey; Ctrl+K's palette has "Summary: Morning meeting"; and a wheel slot can open it: `"args": { "set": "Morning meeting" }` on `summary.open`. Right-click it in the box to rename or unpin it. To change one, add or take off a part and Save as… under the same name.
- **The Today side panel** is the Today view as a strip that floats on top of other windows. Rest the pointer on it and it widens; click an item to read its task, or point at a task and click **Work on it** to make it the task you're working on and open its workspace. Widened, rest the pointer on a task, on Now or on one due in the next 7 days, and a card beside the panel says its project, its parent, its latest update, whether it's waiting and its next two dates; a task due in the next 7 days opens on a click too, with **Add to Today**. The same card shows when the pointer rests on a task in the browse tool: a task's row in any list, a card on the Priorities board, or one in a workspace's chain (release 5.218). Settings → Today, **Show a task's card when the pointer rests on it**, turns every card off and brings the tooltips back. Clicks there don't take the keyboard from what you're typing in, unless you click in its box. Its hotkey brings the keyboard to it (Up, Down, Enter, Space for Done, Delete, W for Work on it, Shift+W for Add to Now, Esc, and Alt+Up and Alt+Down to move an item); Done and Remove are on an item's right-click menu too. While it's widened, drag an item to put it in a new place in its priority band, or onto a bin to change its priority, and drag its inner edge to set how wide it opens (at rest, the same edge sets its narrow width). Drag its top line to move it to either side of any monitor.

**Changing the wheels.** **Open wheels config**, in the tray menu, opens `Config\wheels.jsonc` in your data root, with a comment on every command; VS Code checks it as you type. Save it and DocRepo reloads it at once. If something's wrong, a notification names the field and your last good wheels stay in use. You can add wheels, and each gets a hotkey box in Settings.

| In the file | What it is |
|---|---|
| `wheels[].id`, `name` | The wheel's key in Settings, and the name at its centre |
| `wheels[].slots.N` to `NW` | Its slots. Only N, E, S and W keeps it a cross; a diagonal makes it 8-way, and nothing moves |
| `label`, `icon` | What the slot shows; an icon is one of DocRepo's own |
| `command`, `args` | What it does: `capture.new`, `capture.pin`, `capture.selection`, `capture.meeting`, `capture.recent`, `today.new_item`, `today.panel`, `browse.view`, `search.tasks`, `search.files`, `search.everything` or `find_files.current` (`task_view.current`, its name until release 5.98, still works). It can name nothing else, so a wheel can't start a program |
| `confirm`, `held` | `confirm`: it only lights up, and asks for Enter. `held`: keeps the place, greyed |
| `timing` | In ms: `tap_ms` 200, `release_grace_ms` 80, `draw_ms` 0 (the whole wheel at once; above 0, only its centre shows until then, so a pick made by then never shows the rest), `idle_ms` 10000, `animation_ms` 80 |
| `today_panel` | `rest_width`, `hover_width`, `detail_width`, `hover`, `hover_ms`, `inner_edge_hover_ms`, `contract_ms`, `hide_on_full_screen`, `exclude_from_capture` |

`System\logs\wheel-usage.csv` records each pick (which slot, how, and how quickly, with no content), so you can reorganize them from real use.

## Import your project list from Excel

Do this once, when you start using DocRepo: each row of your project list becomes a top-level task, marked a project.

1. In the browse tool, open **Settings** and click **Import projects from Excel…**.
2. **Choose…** the workbook. DocRepo only reads it, never changes it, and no macros run. If it's open in Excel and can't be read, close it or save a copy and import that.
3. Check the sheet and the row the headers are in.
4. For each column, check what it fills. DocRepo proposes this from the headers: the project's name is the **Title**, an owner is the **Lead**, team members are **Assignees**, a category column gives **Labels**, and a column of yes, no or x is **A label (yes or no)**, named in the Label box. Columns you don't map can **Add to the description**, so nothing is lost, or be **left out**.
5. If a column holds each project's state, set it to **State** and check what each value becomes. Otherwise choose the state every task starts in.
6. Read the preview: the tasks, the new people and labels, the values to check (such as a due date that isn't a date) and the rows skipped. Then click **Import**.

Running the import again skips every row whose title is already an imported task, so it never makes doubles. After the import, DocRepo is your project list; you can stop updating the workbook.

## Backups

In **Settings**, choose a **Backup folder** outside the data root and save. DocRepo then backs up every 7 days, at its first start of the day, and when you click **Back up now** (or run `.venv\Scripts\python.exe -m docrepo backup`). A notification says when it's done. You can change how often, and how many database copies to keep (8), in Settings.

In the backup folder:
- `Database\docs-1.db` and so on: copies of DocRepo's database. Each backup overwrites the oldest copy.
- `Files\`: a copy of every file in your data root (captures, emails, saved files, extracted text, pages, settings and the mods log). New and changed files are copied; nothing is ever removed from it.
- `backup-log.md`: when each backup was made, and which database copy it wrote.

A backup folder on the same drive as the data root doesn't protect you from that drive failing. A folder on another drive, or on a network share you may write to, does.

**To restore:** quit DocRepo. Make a new, empty folder for the data root. Copy everything in the backup's `Files` folder into it, make a `System` folder there, and copy the newest database copy (see `backup-log.md`) into `System` as `docs.db`. Then:

```
.venv\Scripts\python.exe -m docrepo set-data-root "C:\Users\<you>\DocRepoRestored"
.venv\Scripts\python.exe -m docrepo rebuild
```

and start DocRepo.

**To read the database outside DocRepo,** run `.venv\Scripts\python.exe -m docrepo dump`. It writes every table of `docs.db` as a JSON file (its columns, then each row) into `System\export\<date>` in your data root, with `_dump.json` saying when and how many rows each table had. It reads `docs.db` without changing it, even while DocRepo runs; a second dump on one day replaces the first. Templates, ties, pins and the notes pages' versions live only in the database, so this is their plain-file way out.

**To see how quick DocRepo is on your data,** run `.venv\Scripts\python.exe -m docrepo timings`. It times loading, the view counts, a search, the busiest task's page, a save, a drop on a Today bin and a move on the Priorities board (release 5.159), a state change (release 5.163), the task tree, the Timeline, the daily work and a rebuild against their budgets, in a few minutes, and changes nothing: what writes is timed on a copy of `docs.db` in memory. It prints counts and times only, never a title, a name or a word of what you captured, and keeps them in `System\diagnostics`.

**To see how quickly Outlook gives DocRepo your calendar ahead** (release 5.224), with classic Outlook open, run `.venv\Scripts\python.exe -m docrepo calendar-try`. It reads the next 14 days of your calendar (`--days N` for another number, 1 to 60) a day at a time and then all at once, each way twice, and prints how many appointments each read saw and how long it took: counts and times only, never a subject, a place or a name. It writes nothing to Outlook and never starts it (with Outlook closed it says so), and keeps its report in `System\diagnostics`.

## Try it with the sample data

DocRepo comes with made-up sample data: a few projects, people, captures and agendas, as of 8 October 2026. Load it into a separate, empty data root, never your real one:

```
.venv\Scripts\python.exe -m docrepo --data-root "C:\Users\<you>\DocRepoSample" init
.venv\Scripts\python.exe -m docrepo --data-root "C:\Users\<you>\DocRepoSample" load-sample
.venv\Scripts\python.exe -m docrepo --data-root "C:\Users\<you>\DocRepoSample" browse
```

Quit any other running copy first, since both would want the hotkey. You can also open the sample data root's `Contents.md` in VS Code and press Ctrl+Shift+V to follow its links, or print what DocRepo works out with `report --as-of 2026-10-08`. Delete the folder when you're done.

## Troubleshooting

- **A troubleshooting report to bring to the personal computer.** In **Settings**, click **Troubleshooting report…** (select an email in Outlook first if the problem is with Outlook). It checks each step of reading the selected email, lists recent drags and pastes in the capture window and recent warnings in the log, and leaves out email text, names and addresses. Read it through, then **Copy report**; it's also saved in `System\diagnostics` in your data root. From a console, `.venv\Scripts\python.exe -m docrepo troubleshoot` makes the same report without the drags and pastes.
- **Adding an Outlook email doesn't work.** The capture window says what Outlook refused, with an error code. Make a troubleshooting report with the email still selected.
- **Nothing seems to happen when DocRepo starts.** `pythonw` has no console, so errors go to the log: the end of `System\logs\docrepo.log` in your data root. Or start it once with `python.exe` instead of `pythonw.exe` to see the message.
- **"DocRepo is already running".** Another copy has the data root open; its tray icon may be under the ^ arrow. If none is running, the lock file named in the message is left from a crash: delete it and start again.
- **The hotkey does nothing.** Another program may use it; DocRepo says so when it starts. Choose another in Settings. **Pause hotkeys** in the tray menu turns them all off for a while.
- **A wheel's hotkey clashes with a shortcut inside another program.** Windows gives a hotkey to whoever registered it first and can't tell DocRepo about a program's own shortcuts, so DocRepo only reports keys another program has registered. While DocRepo runs it takes its keys from every program; choose others if you miss one.
- **A wheel doesn't come to the front, or its arrows go to the other program.** Security software or a program running as administrator can stop a window taking the keyboard. DocRepo uses only Windows' own hotkey call and no keyboard hook, so there's nothing for it to allow; if it happens, say which program was in front. The log (`System\logs\docrepo.log`) has a line for how long each wheel took to reach the front.
- **Wheels config says something's wrong.** The notification names the field, such as `wheels[0].slots.NE.command`. Your last good wheels stay in use until it's fixed. **Reload wheels** in the tray menu says it again.
- **Open wheels config shows the file in File Explorer instead.** Windows has no program for `.jsonc` files. Open it in VS Code or Notepad from there.
- **The Today side panel has gone.** It hides while something full screen covers its monitor. If its monitor was unplugged, it's on the main one. Its hotkey or the tray menu opens and closes it.
- **The data root is refused.** It must be a full path on the local drive, outside OneDrive and outside DocRepo's own folder.
- **A backup couldn't be made.** The notification says why: often the backup folder's drive isn't there. The next backup tries again; **Back up now** tries at once.
- **Something seems to be missing from the data root.** In **Settings**, Troubleshooting, click **Check the data root** (or run `.venv\Scripts\python.exe -m docrepo check`). It lists captures whose `capture.md` isn't there, documents and saved files that aren't there, the search index, and SQLite's own check of `docs.db`, each with what you can do. It changes nothing, and keeps its list as `System\check-<date>.md`.
- **Settings says the last backup's database copy wasn't kept.** The new copy of `docs.db` failed SQLite's check, so the last good copies stay. Run **Check the data root**; if its quick check isn't "ok", restore `docs.db` from the backup folder as `backup-log.md` there says.
- **A page in the data root looks out of date.** `Contents.md` and each `Task.md` are rebuilt from the database. **Rebuild pages, calendar and search** in Settings (or the `rebuild` command) rebuilds them all.

## Where things are

- The code is in this folder.
- Your data is in the data root you chose. Its location is recorded in `%LOCALAPPDATA%\DocRepo\location.json`, next to the Startup shortcut DocRepo makes.
- DocRepo writes nowhere else, except the backup folder you choose in its settings.

## Development

See `CLAUDE.md` and `.github/copilot-instructions.md`. Run the tests with `.venv\Scripts\python.exe -m pytest`. `tests\sample_workbook.py` makes a made-up project list for trying the Excel import.
