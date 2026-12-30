# Showing DocRepo: ten minutes on the demo plant

A run of show for someone seeing DocRepo for the first time, on the made-up data that comes with it. Nothing of your own work is on screen. Everything in the demo plant is invented: the plant, its people, its equipment tags, its numbers.

**The story.** The plant makes polypropylene pellets. You're the process engineer for Line 2. Three things are going on: a compressor is being replaced in the spring turnaround, a new grade is being trialled next week, and customers are complaining about dust in the pellets, which the plant calls fines. Say that in two sentences before the first click. It's all anyone needs.

## Before you start

1. **Load it that morning.** Its dates count from the day it's loaded, so a fresh load opens on current work: a few things due this week, one overdue on purpose, a trial next week. Make a new, empty folder for the demo's Copilot files first, then, from DocRepo's folder:

   ```
   .venv\Scripts\python.exe -m docrepo --data-root "C:\Users\<you>\DocRepoDemo" load-demo --copilot-folder "C:\Users\<you>\DocRepoDemoCopilot"
   ```

   It only fills a folder that's new or empty and named on the command line, never your own data root. Give it a Copilot folder of its own, never your everyday one: the agents' files are named by a meeting's ID, and the demo's would mix with yours. The load prints three things you'll want: the **downloads folder** (files to drag in), the **answers folder** (for a computer with no Copilot), and the command that starts DocRepo on the demo.

2. **Quit your everyday DocRepo** from its tray icon (both would want the hotkeys), and start the demo with the command the load printed.

3. **Get the meeting ready.** A Copilot run of several minutes is dead air in front of people. Before the demo, open **Fines trial review** (its name starts with its date) under **Line 2 pellet fines reduction**, click **Process with Copilot…**, and take it as far as the meeting workspace opening on **Screen**. Two ways:
   - **With Copilot:** follow the window's steps. Send the first command it gives you, `/meeting-process T000201`, in a new chat in the VS Code window it opens on the demo's data root: that one chat writes the speaker map, the record and its proposals, and the window moves on as each lands. (Each step's own command is under it, "Or step by step:", if you'd rather run them one at a time.)
   - **With no Copilot:** click **Prepare**, then, where the window waits for Copilot, copy that step's file from the answers folder into the demo's Copilot folder: `T000201-normalize.json` first, then `T000201-record.md` and `T000201-proposals.json` together. The window notices each and goes on. This carries you through Make tasks; the drafted emails of the last beat need Copilot.

4. **Set the windows.** The browse tool on the task tree with **Spring turnaround 2027** open down to **Recycle gas compressor replacement**. File Explorer on the downloads folder.

5. **Your real Outlook stays out of it.** The demo's Settings start with everything that reads Outlook by itself turned off. A command you give still uses it (New T-mail, Add selected Outlook email, Open in Outlook, the Log progress hotkey), and its people's addresses are at example.com, so close any email it opens without sending.

## Run of show

| Time | Beat | Do | Say |
|---|---|---|---|
| 0:00 | **The problem** | No screen. | Your own version of: "Every meeting leaves follow-ups, most of them other people's, and I'm the one responsible that they happen. Unpacking them takes time I don't have, so some of them slip." Then ask: "How many of yesterday's follow-ups went out?" |
| 0:45 | **What it is** | The task tree: the turnaround, and the compressor replacement inside it. | "DocRepo is a librarian for my work. I hand it notes, files, emails and meetings; it files them under the right project; it hands them back to me, or to an AI, when they're needed. A project is just a task I've marked as the place its information rolls up to: the turnaround is one, and the compressor job inside it is another." |
| 1:30 | **Find** | The search box at the top (Ctrl+Shift+F): `E-214`. Open the exchanger datasheet from the results. | "The pellet water cooler. One tag, and here's every note, email, file and link that mentions it, whichever project it was filed under and however it was written. It works because of ten seconds I spent when each of these came in." |
| 2:30 | **Capture** | **Ctrl+Shift+Space**. Drag `Acids and alkalis training notes.docx` from the downloads folder onto **Save in DocRepo**; pick **Job aids**; type "Training notes on acids and alkalis"; **Ctrl+Enter**. Search `acids`. | "That file's in Downloads, where I'd never find it again. I keep a copy with the project, or just point at it where it lives on the shared drive. Ten seconds, and it's found from now on. Nothing leaves this computer." |
| 3:30 | **A finished meeting** | Under **Vendor drawing package**, open **Get revision B and the anchor bolt template from Corvane**: its From the meeting block, its wait. Then **Waiting on others**. | "Three weeks ago we had the vendor's kickoff. This task came out of it: who was asked, why, the words from the meeting, and the reply I'm still waiting on, which DocRepo is tracking. Getting from the meeting to this took five minutes. Here's how." |
| 4:15 | **A meeting goes in** | **Activity**, with **Meetings** ticked in What. Open **Fines trial review**: its notes, its transcript. | "This week three of us reviewed a trial. I typed a few lines of notes and pasted in the transcript. Those two go in. A list of proposed follow-ups comes out. The AI proposes, I decide, and every proposal shows the words it came from." |
| 5:00 | **Screen** | **Process with Copilot…**, the meeting workspace on **Screen**. Leave out the coffee and the silo alarm; approve the rest; open one proposal's turn to show the transcript's words. | "It cleaned up the transcript, pulled out what was asked, and checked it against my notes. The first pass is only yes or no. Coffee for the control room isn't work. This one, the transmitter check: here's Tyler being asked, word for word." |
| 6:15 | **Group** | Drag Tyler's three into one and Mike's two into one; give each an owner and a due date; **Make tasks**. | "Nine proposals, but really four pieces of work: three questions for Tyler are one email, two for Mike are another, and two are mine. This was a twenty-minute chat. A two-hour meeting gives thirty or forty." |
| 7:15 | **Execute** | Move Tyler's task into **Execute**; tick the transcript and **Let Copilot search it**; **Draft with Copilot**; show the draft that comes back. Point at the limit. | "Now the librarian earns its keep. In the meeting someone said the limit was 0.35. The project's emails say 0.30 on a 500 micron sieve, and the AI had both: the meeting, and everything filed under the project." |
| 8:30 | **Follow through** | **Open in Outlook**, then **Ctrl+Shift+Enter** over the email for Log progress: **Waiting on a reply**, a reminder date. Close the email unsent. Show the task's wait. | "One key sends it, logs it on the task, and starts the clock on the reply. Tomorrow my Waiting list tells me who hasn't answered." |
| 9:00 | **Trust** | The demo's data root in File Explorer, ten seconds. | "What it never does. It never connects to a network: the AI is the Copilot the company already allows, and it sees only the folder I hand it. It never changes an original. It sends only my own draft, on my own Enter. Nothing the AI writes becomes a task or an email without my yes. And it's plain folders and Markdown: if DocRepo vanished tomorrow, it's all still here." |
| 9:40 | **The ask** | Back on **Today**. | "It's public, and it comes with this made-up plant. Take ten minutes with it and tell me the one thing that would stop you using it." |

**If it runs long:** drop Capture first, then the File Explorer look. Keep the problem and the finished meeting.

**With no Copilot:** stop the meeting at Make tasks, open one of the tasks it made, and go to Trust. Say what the last beat does instead of showing it.

## Two minutes

| Time | Do | Say |
|---|---|---|
| 0:00 | No screen. | The problem, in two sentences. |
| 0:20 | The task tree. | The librarian sentence. |
| 0:40 | Search `E-214`. | "One tag: every note, email, file and link." |
| 1:10 | The task made from the vendor kickoff, and its wait. | "This came out of a meeting, and it's tracking the reply." |
| 1:45 | Today. | "The AI proposes, I decide, and nothing leaves this computer." Then the ask. |

## What the meeting holds, so nothing surprises you

*Fines trial review* is about sixty turns between you, Tyler Nguyen (the lab) and Mike Ortiz (the shift). The trial ran the pellet water warmer for three days, and fines fell from 0.42 to 0.25 wt%.

| | What's proposed | Whose | In the demo |
|---|---|---|---|
| A1 | Send the lab sheet with the sieve results | Tyler | one request to Tyler |
| A2 | Confirm the sieve size and the limit | Tyler | |
| A3 | Check when E-214's outlet transmitter was last calibrated | Tyler | |
| A4 | Have the shift leads log every knife change for two weeks | Mike | one request to Mike |
| A5 | Find out whether D-220's screen was cleaned before the trial | Mike | |
| A6 | Add the trial's days to the fines trend | you | kept alone |
| A7 | Write the request for a second week | you | kept alone |
| A8 | Look at the silo level alarm | nobody | left out |
| A9 | Coffee for the control room | nobody | left out |

It also proposes three decisions (hold the water at 60 °C, run a second week with no knife change, leave the knives at ten days), a question for Priya Shah about the cooler, and two spellings: the transcript heard "E two fourteen" and "dee two twenty".

Two things are wrong on purpose. Your notes say 62 °C where the meeting says 60, which the record flags as a conflict. And the limit is said as 0.35 in the meeting, where the project's email conversation **Pellet water temperature and fines** has 0.30 wt% on a 500 micron sieve: that's what the Execute beat turns up. With real Copilot the proposals' wording and numbering will differ from this table; the content won't.

## Questions people ask

| They ask | Say |
|---|---|
| "Isn't that file already saved on my computer?" | "Saved, yes. Findable from the project, no. This is the ten seconds that makes it findable." |
| "Is my work going to GitHub?" | "Only the program is there. Your data stays in one folder on your computer." |
| "Which AI does it use?" | "Whichever one your company allows, through VS Code's Copilot. DocRepo itself never calls one: it hands over a folder and checks what comes back." |
| "Isn't this a lot of effort for one follow-up?" | "For one, yes: I'd just write the email. The task is made either way. It pays at ten." |
| "What's a capture?" | "Anything I hand it: a note, a file, an email, a meeting." |

## Extras, for a longer demo

- **Today** and **Now**: the day's list in your own order, and the task you're on.
- **Timeline**: the trial next week and the turnaround ten weeks out, on one chart.
- **A project's page**: Line 2 pellet fines reduction, its History of updates and its decisions.
- **Projects**: the compressor replacement as a project inside the turnaround.
- **Unfiled**: emails and notes waiting to be filed.
- **A progress report** from Activity, and a **handover folder** from a project's More.
- **Agent action** (G on a task): Copilot drafts an email or a document about any task from its own records, and the draft comes back beside the task. It needs VS Code and the demo's Copilot folder, so ask once before the demo and show the draft.

## Afterwards

Quit the demo from its tray icon and start your everyday DocRepo. To show it again, delete the demo's folder, empty its Copilot folder, and load it again.
