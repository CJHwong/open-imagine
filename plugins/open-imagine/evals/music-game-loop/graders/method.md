---
type: llm
---

Pass if all of these hold:
1. The reply gives one complete music request with `instrumental: true` and blank lyrics.
2. The style names a use or a mood, a tempo as a number, at least two instruments, and something that is absent or sparse.
3. The loop comes from a part inside the song, not from the whole file with its start and its end.
4. What follows the end of the loop is blended into its start.
5. The reply deals with the silence that an MP3 adds at its edges, or it delivers a format without it.
Fail a reply that only asks the model for a "seamless loop" and does no cut, or claims to have heard the result.
