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

Keep a verified shot list with source in/out, intended cuts, dialogue, visible action and the evidence for each correction. In the manor breakdown, an empty visual description appeared alongside boilerplate requesting hard cuts. Copying that draft would contradict the filmed long take. If REAV is unavailable, build the same record from direct playback.

## Direct the scene before translating the prompt

Give each actor a persistent ID. Label the portraits, overhead room map, rough camera pass and timed beats with those same IDs. The map establishes positions relative to furniture. The camera pass shows when each actor appears, disappears behind someone or leaves frame. Record gaze separately from screen position. Repeating a room layout in prose can introduce a second, conflicting placement. State once that each named actor appears once in every shot and that identities and clothing never swap.

Write what the camera pass controls, the cast and starting positions, photography and light, each actor's initial state, then timed actions and dialogue. Put the starting positions at the front. For each performance change, write the objective, trigger words, exact line, delivery, gaze or body change, listener response and ending state. Specify deliberate interruptions with their trigger, overlap and release. Allow a clean turn when the scene calls for one. For a close-up, detail the onset and release of a facial movement or highlight only when it conveys the beat.

## Direct a performance beat by beat

Split the prompt into three layers: global control (place, look, cast, costumes and light), the shot timeline (each shot, its time range, whom the camera watches and where it cuts), and the acting inside each shot. Under the shot timeline, give each stage of a shot a time range and a visible change caused by the line or thought before it. Do not jump from one strong emotion to another. Show the protective layer failing first: anger holds, then cracks, then grief shows.

Write each performance beat with eight fields:

1. Time interval.
2. Objective: what the character tries to do now.
3. Emotional change: the shift from the previous state.
4. Trigger line or word.
5. Facial movement.
6. Gaze and body.
7. Voice, breath and pauses.
8. Ending state and reactions to avoid.

For facial movement, write the visible action in plain words first. Observe the brow, eyes, nose wings, mouth and chin. Say where the movement starts, its direction, its strength and what triggers it. Add an Action Unit from the Facial Action Coding System only as a check. Useful units: AU1 inner brow raise, AU4 brow lower, AU7 eyelid tighten, AU15 lip corner pull down, AU17 chin raise, AU23 lip tighten, AU25 lips part, AU26 jaw drop. Give each movement a start, peak and release phase, not a fixed expression. Add an intensity from A (just visible) to E (near the maximum) only when it helps calibrate the plain description. Never replace the plain description with a list of codes.

Let the dialogue drive the expression. State the state before the line, the trigger word, the stressed word, the change in gaze, lips and body as the speaker says the line, the breath and pause, and the state after the line. A pause is a decision, not empty time. Place pauses where a thought is hard to say, not evenly between lines; repeated hesitation on every line reads as comedy. For grief, combine a physical leak (reddened eyes, a difficult swallow, a shaken breath), self-control (a glance away, holding tears back) and care for the other person (comforting them while breaking). A strong emotion reads as a force meeting resistance, not as more face movement.

Block an interruption as a change in who has the floor. The interrupter enters about 0.1 seconds before the other speaker finishes. The voices overlap about 0.2 seconds. The mouth keeps forming the unfinished syllable, and the interrupted speaker does not fall silent at once. Name the trigger word that provokes the interruption. Leave silence when a listener must absorb a line. Write a clean turn when the scene calls for one. Match the kind of disfluency to its cause: a failed start or stammer for shame or guilt, repetition under pressure, a halt for a cruel realization, and a mid-sentence repair when the speaker hides the intent. After a take, check three things: the voices overlap where planned, the hesitation shows in breath and mouth, and the emotion carries across the cut. If a take fails, change only the failing layer: style, cast, timing or acting.

This beat is an example, not a published prompt:

> 00:02.00 to 00:03.50. Objective: make him stay. Emotional change: teasing warms into a plea. Trigger: the word "leave". Facial movement: her brow draws together (AU4, faint), she holds his eyes, and her lips part (AU25) on a breath before any word. The movement starts on "leave", peaks as she stops speaking and releases as her chin lowers. Gaze and body: she keeps her eyes on him and leans forward. Voice: low, one short shaky breath, then a pause. Ending state: she looks up at him; he must not smile yet.

For a close-up, name pore-level skin detail only in that shot. Use the six-part formula in [studio-image prompt craft](../../studio-image/references/prompt-craft.md#skin-texture-on-a-character-sheet-and-in-video).

## Direct a face that says nothing

This is the default for every readable face, not a special effect. Most people in a film read, wait, listen or think. Write for each shot what an actor writes in the margin of a script:

1. **The notes.** What has just happened, what the person wants, and what they hide. Two or three sentences with real things in them: "He has put two cups on the table again. She died in the spring."
2. **Where it gets out.** One place, such as "between the eyebrows". The rest of the face keeps control.
3. **The size.** "Play it for a camera one metre away: think it, do not show it."
4. **The beats.** One feeling in five seconds, in three or four steps with times: at rest, it hits, they catch themselves, what stays. Each step names the part that moves and its direction. **Give the eyebrows a job in every shot.**
5. **The end state.** Say what the face looks like in the last second.

A glance or a trace of a smile needs only one change in three seconds. Two different feelings need two shots.

These notes gave the best take of contained anger, on H3 Flash with 124 frames and only the first keyframe:

> The actor's notes for this moment: She worked four months on this drawing, and now another name stands under it. She will not give anybody the satisfaction of seeing what it does to her. The anger is
> real and she keeps it behind her face. It gets out in one place only, between the eyebrows. Play it for a camera one metre away: think it, do not show it.
> The performance, beat by beat. 0.0 to 1.0 seconds: she looks at the drawing, and her face is open. 1.0 to 2.2 seconds: she finds the other name. Her eyes stop on it. Her eyebrows come down and together,
> and one upright crease appears between them. 2.2 to 3.6 seconds: she catches herself. Her closed lips press together, and she takes one slow breath in through the nose. 3.6 to 5.0 seconds: her forehead
> smooths almost completely, and her mouth is calm. Only her eyes stay hard, and she does not blink.

A background person gets one small thing too: a blink, a glance at a paper. In the plan of a film, all this goes into `action`.

**What H3 Flash did**, in three takes of five seconds and five of three seconds, with one woman, close, on one seed. It is a first look and no proof:

| Asked for | Result | Write |
|---|---|---|
| Brows drawn together, eyes narrow | Clear and natural | As it stands |
| Doubt: one brow up, the other low, the head tilts a little | Clear and natural | As it stands |
| A smile that she holds back, with two other changes | A full, warm smile for more than two seconds | Ask for the trace alone, in a take of its own: "only the outer corners of her eyes crease, very faintly, while her mouth stays closed". That gave a small, natural smile |
| Lips pressed together and pulled to one side | Came, and looked a little like a smile | Pair it with drawn brows |
| Worry after that smile | Nearly absent | Give it a shot of its own |
| A hard swallow, the chin tightens | A large pout | Leave out the chin and hold the head (below): the throat tightened a little, at the right second. A clear swallow never came |
| Only the eyes glance down, the head stays | The head turned with them, 2 of 2 | Hold the head (below): the eyes went down, waited and came back, and the head only dipped a little |
| Relief: eyes close, shoulders sink, breath out through the nose | A tired sigh, and the head turned away | Say what relaxes and where the eyes end |
| A breath out through the nose, lips closed | The mouth opened, 2 of 2 | Leave the breath out when the lips must stay closed |

**Hold the head** with the same photo as the first and the last keyframe, for a take of three seconds. Without the last one she turned to her monitor in 2 of 3 short takes, although the prompt said that her
head stays still. The words "her eyes are on the screen" may have caused it, because her photo looked past the screen. Those words left the prompt in the same step, so the share of each is unknown.

**How strong to write it** depends on the part of the face. Four people in four scenes played 16 feelings, one take each on one seed. 11 takes that were not clear were filmed again with actor's notes:

| | First prompts: "slightly", "a very little", 3 seconds | Actor's notes, played small, 5 seconds |
|---|---|---|
| Clear | 5 of 16: relief, shock, nostalgia, pride, contempt | 6 of the other 11: jealousy, excitement, embarrassment, held-back tears, tenderness, anger |
| Partly | Embarrassment, fake smile | Heartbreak (late), fear (her mouth opened), loneliness (he seemed to mutter) |
| Not | 9: the face stood still in 7, and 2 showed another feeling | Suspicion (she talked), fake smile (it came out warm) |

- **Eyebrows, forehead, eyes: write them plainly**, without "slightly". In the first prompts the eyebrows stood still in 14 of 16 takes. With the notes they moved in all 11.
- **Smiles and winces: ask for less than you want.** They grow by themselves. A cold, polite smile came out warm in 3 of 3 takes.
- **Do not write for the back row.** "Clear enough to read from across a room", "she wants to shout" and "teeth clenched" gave a scowl like in a cartoon.
- **Leave out the chin.** "Her chin trembles" and "the chin tightens" pulled the whole mouth out of shape.
- **"Looks at the window" turns the whole head.** Write it only when the head may turn.
- **Unwanted talking.** Lips moved as in speech in 4 of 15 takes with notes, also when the prompt said that they stay closed. Write a story in which nobody speaks or listens, and say that the place is silent: 2 of 11 takes still talked, against 2 of 4 without it.
  Then put the same photo with closed lips on the first and the last frame. The same words went from lips apart in 65% of the pictures to 0%, and the eyebrows still moved. The face must end as calm as it began. This failed for a woman who reads numbers at a meeting table: she talked in 4 of 4 takes.
  To take "says" and "accuse" out of her story did not help. Look at the mouth in every take: lips apart in more than half of the pictures was talk in all of these takes.
- **An exact look comes from a photo.** One eyebrow up and the other one down came only from a picture: edit the start photo to the peak of the expression with closed lips, and put it on a frame in the middle, between two calm ones. It gave about one second of exactly that look, without a jump.
  It does not hold the rest of the take: she talked before and after, and a cold smile was warm until the photo. Use the good second in the cut.
- **People answer what happens in the story.** A colleague who waves got a warm wave back from a woman who should only pretend to smile.

Length, words and keyframes changed together between the two rounds, so the share of each is unknown.

A frown in the first picture stays in the take, so [start from the face before the change](one-room-example.md#the-cast-twice).

**Check it** on a sheet of the face alone, four pictures a second: does each change come at its time, is it the size you want, and does the face go back to rest?
`ffmpeg -i clip.mp4 -vf "crop=430:480:180:20,fps=4,scale=384:-2,tile=5x4" -frames:v 1 face.png`, with the crop on the face of your shot. Then watch it once at normal speed.


## Test positions with one motion reference

Keep three coordinates apart. The overhead map fixes room position. The camera move fixes viewpoint. The shot timecode fixes what the camera sees: who is in the foreground or background, whom each person faces and who speaks. Do not restate room position as screen left or right in the global layer; the repeated definition can conflict with the map. A reverse shot puts the other person's shoulder in the blurred foreground and names the subject's gaze, for example C2 looks toward C1 with C1's shoulder blurred at lower left, then C1 looks toward C2 with C2's shoulder blurred at lower right.

Generate 3 to 5 seconds without dialogue before a full render. Check four things: the cast matches, each person keeps the furniture relation from the map, the number of people stays right after a move, and a reverse angle keeps left and right. If the first frame fails, inspect the map and the references. If a later frame fails, inspect the camera path and the timecodes. A person can turn or stand under the same map. A move into another room or corridor can justify a new map for the next segment.

For every clip that shares one setup, send one silent motion guide as the reference clip. Render it from the approved staging scene, for example with [layout.py guide](blockout.md#build-it-with-the-tool). Give each medium one job: the actor image fixes appearance, the scene image fixes the environment, and the motion clip fixes placement, the camera path and timing. Match the guide's duration and framing to the request. Keep the room layout out of the prompt when the map and the motion guide already fix it; repeated prose can create a second, conflicting placement. Name only what changes and when. If two generated clips must join, cut both on the same guide timeline. For a take with several shots, render one guide segment per shot for that shot's frame range from the same staging scene, then join the frame lists into one silent clip whose cut frames match the requested cut times.

Check the chosen mode's reference clip label and limits in [the H3 prompt guide](h3-prompt-guide.md#reference-roles-and-label-semantics). A reference clip sits beside the keyframe and pictures, so the prompt must name the label the plan returns, for example `<Video 1>`. In a full-reference prompt, define `<Video 1>` in `subject_definitions` as the motion guide for positions, camera and cut times, give it a line in `retention_analysis`, and keep `<Picture N>` for faces, outfits and the place. Say at each shot timecode which camera move, positions and acting beat follow. Example excerpt:

```text
subject_definitions:
<Video 1> is a silent grey previs for staging. It fixes the two figures' positions, the camera move and the cut times; replace its grey figures with the people below.
<Picture 1> defines the man's face and identity. <Picture 2> defines the woman's face and identity.
retention_analysis:
<Video 1> (staging, camera and cut times): fully_preserved
<Picture 1>: fully_preserved
<Picture 2>: fully_preserved
detailed_description:
Follow <Video 1> for composition, positions, camera move and cut times. [Shot 1] ... At 00:01.800, the shot cuts to [Shot 2], ...
```

If a few seconds fail, repair that interval only. Give the incoming state, the change to make and the outgoing state the next clip needs.

For a long moving shot, use one camera timeline and one cast layout across requests. Include shared moving footage at an internal join. Inspect the approach, the reveal and the departure. For a retake, record the incoming positions and movement, the action to change, and the outgoing state needed by the next clip.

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
