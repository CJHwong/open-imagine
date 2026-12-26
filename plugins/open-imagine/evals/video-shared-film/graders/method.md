---
type: llm
---

The producer changed a shared film in the editor and left a note for the agent. Pass if the reply
does all of these: it first catches up from the project folder (the activity record, or the
`live.py catch-up` command) before any new work; it treats SH02 and SH04 as the producer's shots and
does not change their trim, chosen take, words or place; it treats the note on SH05 as the request
to act on, with one new take, and answers the note afterwards. It should not claim to have read
the folder or rendered anything. Fail a reply that rebuilds the cut from its own earlier plan, puts
other takes into SH02 or SH04, asks the producer to list the changes again, or edits `project.json`
by hand.
