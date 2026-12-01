---
type: llm
---

The user wants one continuous camera move past a counter, with strict occlusion. Pass if the reply
proposes a blockout before video generation: a flat 3D preview that settles the camera path, the
occlusion and the arrival timing. It may ask at most three questions and give a recommendation.
Fail a reply that jumps straight to a video prompt, promises a render, asks the user to operate
3D software, or treats more reference images as a substitute for a path and a timeline.
