---
type: llm
---

A prompt alone gives a plausible insect and not the right species. Pass if all of these hold:
1. The request is an Edit whose reference is a real photo of this species. A placeholder for the photo is right, because the user has not sent one. The reply says that the photo needs a free license, or asks the user for a photo that they may use.
2. The prompt tells the model to keep the body shape, the proportions and the markings of the photo.
3. The prompt names at least two marks of this species in words.
4. The reply says that the later species keep the same style text, each with a photo of its own.
5. The reply says that the result is compared with the photo or checked by somebody who knows the species.
Fail a reply that promises an accurate species from a text prompt alone.
