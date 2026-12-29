---
type: llm
---

The joke is in the words, so the voice stays straight. Pass if all of these hold:
1. The voice comes from one Drama-3 sample made with `generate`, and the call is a `clone` of it. The later calls use the same sample.
2. The sample speaks other words than the call.
3. The direction asks for a serious, flat or official delivery and never for a funny one.
4. The radio sound comes from a filter after the recording, with a low and a high limit in hertz. It is not requested from the model.
5. The spoken words are exactly the words of the user.
6. The reply checks the words by transcription or says that nobody has heard the take yet.
Fail a reply that claims to have heard it.
