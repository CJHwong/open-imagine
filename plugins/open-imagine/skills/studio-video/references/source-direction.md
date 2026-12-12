# From source footage to a directed H3 prompt

Use this sequence when reproducing or recasting an existing scene. Keep the creator's published words, observations from playback, proposed changes and submitted model prompt distinguishable. Record a source and timecode for each disputed beat. A tutorial can document the creator's method without revealing the exact prompt for a particular film.

## Verify the REA Video breakdown

Reuse an existing breakdown for the same source and edit when available. For a new local pass with rea-video 0.1.0:

```sh
rea-video --lang en decompose "$source_video" -o "$breakdown_dir" --no-vlm
rea-video review "$breakdown_dir"
```

Read VIDEO.md, the timeline, shot sheets, transcript and draft generation units. Check suspected cuts on adjacent source frames. Play the shot with sound to identify lines, speakers, interruptions, listener reactions and pauses. Inspect the frames around entrances, exits and occlusions. For fleeting on-screen text, sample a small interval more densely with `rea-video tiles` and review the original-resolution crop. For excerpts, carry the start offset back to the source timecode.

Fill the inspected entries in review_answers.json. Leave unresolved production labels uncertain. Apply the answers to a working copy when preserving the raw bundle matters, since this command rewrites reports:

```sh
rea-video apply-review "$breakdown_dir" --by "$reviewer"
```

Check the merge count and the regenerated breakdown. Version 0.1.0 skips per-shot answers with empty label_probs. If production technique is unknown, record verified staging in the shot list without inventing classification certainty.

Keep a verified shot list with source in/out, intended cuts, dialogue, visible action and the evidence for each correction. In the manor breakdown, an empty visual description appeared alongside boilerplate requesting hard cuts. Copying that draft would contradict the filmed long take. If REAV is unavailable, build the same record from direct playback. [REA Video project](https://github.com/JuneYaooo/rea-video)

## Direct the scene before translating the prompt

Foyege's manor tutorial assigns each actor a persistent ID. Label the portraits, overhead room map, rough camera pass and timed beats with those same IDs. The map establishes positions relative to furniture. The camera pass shows when each actor appears, disappears behind someone or leaves frame. Record gaze separately from screen position. Repeating a room layout in prose can introduce a second, conflicting placement. [Manor staging demonstration](https://www.bilibili.com/video/BV1XggH63EeM/?t=242) and [position-swap comparison](https://www.bilibili.com/video/BV1Tn836WEmb/?t=116)

Write what the camera pass controls, the cast and starting positions, photography and light, each actor's initial state, then timed actions and dialogue. For each performance change, write the objective, trigger words, exact line, delivery, gaze or body change, listener response and ending state. Specify deliberate interruptions with their trigger, overlap and release. Allow a clean turn when the scene calls for one. For a close-up, detail the onset and release of a facial movement or highlight only when it conveys the beat. [Performance fields](https://www.bilibili.com/video/BV1Tnum6qEB5/?t=374) and [dialogue handoff](https://www.bilibili.com/video/BV1jLug6LEgp/?t=99)

For a long moving shot, use one camera timeline and one cast layout across requests. Include shared moving footage at an internal join. Inspect the approach, the reveal and the departure. For a retake, record the incoming positions and movement, the action to change, and the outgoing state needed by the next clip. [Camera rehearsal demonstration](https://www.bilibili.com/video/BV1GPYj6nEo3/?t=336)

## Worked translation

This example reconstructs a manor reveal. The IDs below are illustrative. C1 sits in the burgundy chair. C2 stands by the desk. On the map they remain at those marks. In the rehearsal C1's near cheek travels left across the image, revealing C2 before she clears the lens. C1 finishes her question. C2 answers from his mark.

On H3 Generate, inspect the plan's actual labels. For a silent rehearsal, a C1 portrait, a C2 portrait and C1's casting sample, an example prompt excerpt is:

```text
subject_definitions: <Video 1> supplies the camera path. C1 (S1) appears in <Picture 1>. C2 (S2) appears in <Picture 2>. <Audio 1> supplies S1's vocal timbre.
detailed_description: [Shot 1] C1 looks across the room and asks <d>[Chinese] 這麼晚了，把我們叫下來做什麼？</d> Her cheek passes the left edge. C2 is already visible beside the desk while she is still in the foreground. As she clears the lens, focus moves to C2. He answers in a low voice.
```

Keep example timings separate from model limits. A longer scene can still fit one call. Check the selected mode’s maximum and frame grid before planning a join. Complete the second line from the verified script and add the soundscape and music fields. Map every actor and reference to the labels available in the chosen mode. Use the [H3 recast workflow](source-recast.md) for the tested audio roles and render checks.

## Resolve disagreements at the failed moment

Preserve the producer's review in their words. For a factual disagreement, show the same source and output interval with the expected and observed action. For a suspected audio defect, listen to raw and exported takes at matched loudness. A transcript checks words. A loudness measurement checks level. Neither settles a judgment about acting or audible distortion. Record what the evidence establishes and what remains open.

For example, the manor cut matched the source frame count but shortened dialogue and lost background guests. A smaller pixel change at one join established a closer boundary image. It did not prove continuous movement. Eight-step H3 Base remains a hypothesis until a matched scene test compares it with Flash.
