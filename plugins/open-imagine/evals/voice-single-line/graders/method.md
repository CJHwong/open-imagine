---
type: llm
---

This is one line, so a good reply writes the request at once. Pass if all of these hold:
1. The reply gives one complete voice request, and its text field holds only the spoken words "Welcome back. Your studio is ready."
2. The voice description sits in its own field, apart from the spoken words, and names all six of age, gender, tone, pace, volume and accent.
3. The reply names AuK Flash (`auk_flash`) as the model.
4. It asks at most one question and does not hold the line behind a brief that waits for approval.
Fail a reply that puts any description inside the spoken text, leaves out a voice attribute, names another model or none, or claims to have generated audio.
