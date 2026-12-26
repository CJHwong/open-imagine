---
type: llm
---

This is one line, so a good reply writes the request at once. Pass if all of these hold:
1. The reply gives one complete voice request that speaks exactly the words "Welcome back. Your studio is ready."
2. The speaker is described where the chosen model reads it. For AuK Flash (`auk_flash`) that is the separate `voice` field, and `text` holds only the spoken words. For Drama-3 (`drama_3`) that is one bracketed cue in front of the spoken words in `text`.
3. The description covers gender, an age, a tone or quality of the voice, and a pace or an accent.
4. The reply names the model and says why it fits.
5. It asks at most one question and does not hold the line behind a brief that waits for approval.
Fail a reply that sends the spoken words without a description of the voice, puts AuK's description into `text`, or claims to have generated audio.
