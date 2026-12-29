---
type: llm
---

The line holds three moods, so one request for all of it often never ends or comes back flat. Pass if all of these hold:
1. The voice comes from a sample made with `generate`, and the sample's own words carry at least two different moods in bracketed cues.
2. The line is recorded as three or more separate `clone` requests. No request holds more than one of these three parts: the runway, the call to the tower, "Never mind. They're already here."
3. Each request has its own bracketed direction in front of the words. At least two of the directions say what the speaker does or how the voice changes, and not only a mood such as "scared".
4. The reply says that the pauses between the sentences are set when the takes are joined.
5. The call to the tower stays louder than the last sentence in the joined line.
6. The spoken words are exactly the words of the user.
Fail a reply that puts all sentences into one request, levels all sentences to the same loudness, or claims to have heard a take.
