# A made-up meeting: the equipment debrief

Made up for DocRepo's tests: no real meeting, person, plant or equipment. It's the start of the made-up meeting the
design workspace's `docs/mods/meeting-processing-plan.md` describes for its acceptance test (section 9). Later stages add
their files beside these.

| File | What it's for |
|---|---|
| `transcript.vtt` | A WebVTT transcript of a pump trip's debrief: 40 turns, five generic speakers ("Speaker 1" to "Speaker 5"). Two are named in the turns: Priya is thanked in T004 (Speaker 1), and Tom is asked by name in T010 (Speaker 3). A valve tag is heard three ways ("vee one ten", "V one ten", "valve one-ten"), a pressure is said in psig, and from T037 on every turn is under one label: the speakers can't be told apart there |
| `normalize-good.json` | A meeting-normalize file for it that DocRepo's check passes with no problems and no warnings (release 5.247): five speakers (two mapped to People, three unknown), three corrections (one keeping its digits, one with the basis `vocabulary` whose corrected words the test's vocabulary has, one found with other case and spacing), two questions, and `degraded_from` T037. Its meeting is T000123 and its transcript `transcript.md`: a test that packs it as a real meeting puts that meeting's ID in place |
