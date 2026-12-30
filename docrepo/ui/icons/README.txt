These icons were drawn for DocRepo in the style of Microsoft's Fluent UI System Icons, on a 20 px grid with a 1.4 px
stroke. They are DocRepo's own work, under its licence. Each uses currentColor, which docrepo/ui/icons.py replaces
with the colour for its state. The three files without currentColor (tick-white, arrow-down-grey, filled-marker) are
used by the style sheet as they are. The official Fluent set (MIT) can replace them later: give its files these names.
The task page (release 5.21) draws state-ns, state-ip, state-pk and state-cl beside its subtasks (Not started, In progress,
Parked and Closed; state-cl's tick stays white), and person for the owner in place of initials.
The sidebar (release 5.22) gives each view an icon: sun (Today), unfiled, tasks (the task tree), due, reminders, waiting,
person (Assigned to me), urgent, unplanned, agenda, timeline, capacity, people, labels, file (Documents), discarded and
settings, with chevron-down and chevron-right on the groups' headings (docrepo/ui/nav_pane.py, ICONS).
The Task view (release 5.34) marks each file's type: type-doc (Word and text), type-sheet (Excel and CSV), type-slides
(PowerPoint), type-pdf, type-picture, type-drawing (Visio and CAD), type-mail (emails), type-link and type-other, each
painted in its type's colour from the tokens (type_doc and so on); the type is also in the file's name and the preview.
Templates (release 5.44) adds templates, a small tree in dashed outlines, to the sidebar and to a task's More menu.
The state menu (release 5.76) draws tick, in the accent, after the current state.
The notes page's Jump to (release 5.86) is jump, an arrow down to a line, on the Notes header.
Tagged labels (release 5.79) adds tagged, an equipment tag's plate with its hole and two lines of text, to the sidebar and
to search's results.
The notes page's outline (release 5.113) is outline, a panel with a column at its left and indented lines beside it, on the Notes heading.
The weekly review (release 5.128) is review, a circling arrow around a tick, in the sidebar between Today and Unfiled.
The task tile (release 5.138) adds parents, two circles joining one, after a task's title when it's under more than one
parent; and draws sun, agenda and waiting as its marks, and urgent as its flag.
The workspace (release 5.152) is workspace, a panel in three columns: the chain, the work and the resources, on Work on it.
A project's mark (release 5.221) is kind-project, two stacked layers on a 1.6 px stroke as kind-parent and kind-routine are
(a parent's branches and a routine task's loop, release 5.168): drawn in currentColor and tinted, so none of the three
has a copy in dark/. It stands in a tile's kind slot, ahead of the parent's branches.
The markup window (release 5.256) gives each tool an icon, as the mock's board 9 draws them: mark-pick (a pointer),
mark-arrow, mark-box, mark-text (a T), highlight (the format bar's own) and crop (two corners crossing); and undo and redo,
a hooked arrow each way. All in currentColor, tinted, so none has a copy in dark/.
A link's app (release 5.270, the file navigation plan's decision 1322) marks a link whose address names no file:
type-teams (T), type-onenote (N), type-powerbi (BI), type-sharepoint (SP) and type-onedrive (OD), each a filled rounded
square in currentColor, tinted with its own colour token (type_teams and the rest, in both themes), its letters drawn in
white on it. Tinted, so none has a copy in dark/.
A row's icon buttons (release 5.340) are play, a triangle, on Work on it, and clock on Later, beside add, edit and workspace;
a project's kind-project stands in its circle's place since then, not in the kind slot. In currentColor, tinted, so neither
has a copy in dark/.
