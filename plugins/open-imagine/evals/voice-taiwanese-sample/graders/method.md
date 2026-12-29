---
type: llm
---

The accent comes from the sounds in the sample, not from a cue that names it. Pass if all of these hold:
1. The voice comes from a sample made with `generate`. In the text of that sample, several sh, zh or ch syllables are spelled with a flat tongue in phoneme tags, for example 是 as `si4` or 這 as `ze4`.
2. The reply says that a cue alone does not give the accent.
3. The line is a `clone` of that sample. Its words are exactly "車子壞了，今天走不了。" in ordinary characters, and not spelled syllable by syllable. A bracketed direction in front of the words is allowed.
4. The `ref_text` is the sample in ordinary characters, without the tags and without the cue.
5. For the check, the reply measures the takes or lets the user listen. It does not claim that it heard the accent.
Fail a reply that only writes a longer or stronger description of the accent.
