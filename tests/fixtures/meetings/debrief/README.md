# A made-up meeting: the equipment debrief

Made up for DocRepo's tests: no real meeting, person, plant or equipment. It's the start of the made-up meeting the
design workspace's `docs/mods/meeting-processing-plan.md` describes for its acceptance test (section 9). Later stages add
their files beside these.

| File | What it's for |
|---|---|
| `transcript.vtt` | A WebVTT transcript of a pump trip's debrief: 40 turns, five generic speakers ("Speaker 1" to "Speaker 5"). Two are named in the turns: Priya is thanked in T004 (Speaker 1), and Tom is asked by name in T010 (Speaker 3). A valve tag is heard three ways ("vee one ten", "V one ten", "valve one-ten"), a pressure is said in psig, and from T037 on every turn is under one label: the speakers can't be told apart there |
| `normalize-good.json` | A meeting-normalize file for it that DocRepo's check passes with no problems and no warnings (release 5.247): five speakers (two mapped to People, three unknown), three corrections (one keeping its digits, one with the basis `vocabulary` whose corrected words the test's vocabulary has, one found with other case and spacing), two questions, and `degraded_from` T037. Its meeting is T000123 and its transcript `transcript.md`: a test that packs it as a real meeting puts that meeting's ID in place |
| `notes.md` | The made-up debrief's notes as typed (release 5.267): an Attendees line (three in People and Dana, who isn't), the seal, strainer and valve as found, the pressure before the trip written in barg where the transcript says psig, the valve tag written two ways (V-110 and V110), and eight actions |
| `record-good.md` | A meeting record for it, format `docrepo-meeting-record-1` (release 5.267), that DocRepo's check passes with no problems and no warnings, against the transcript, `normalize-good.json` confirmed as proposed and those notes: tier full, every section, 25 items (merged to the bar of release 5.280: the seal's history a Background paragraph, B1, and the seal as found one finding, F1), one quote found only in the clean transcript (H2, "gland packing"), a follow-up only the transcript has (A9), the psig against barg as a conflict (C1), and P-204A known only as a vocabulary addition (V2). Its meeting is T000123: a test puts the real meeting's ID in place |
| `proposals-good.json` | The proposals beside it, format `docrepo-meeting-proposals-1` (release 5.267), all fourteen offered with no warnings: nine follow-ups (A9's owner a name People has once), two decisions, a question for Mike Ortiz and two spellings |
