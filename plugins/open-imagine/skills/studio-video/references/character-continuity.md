# Keep a recurring face recognizable

## Give each reference one job

- **Identity.** Start with a sharp portrait from the original casting. Add an angle when the shot needs it. Check generated views against the master before reusing them. A reference sheet can confuse the number of actors.
- **Expression.** For a particular smile or reaction, try a second picture of that same actor making it. On H3, use the labels returned by the plan. Example prompt for two labelled pictures follows.

> Use <Picture 1> for Mara’s face and <Picture 2> for her restrained smile. Both show the same woman. In a locked close portrait, she starts in right profile, turns directly toward us once and settles into that smile.

- **Place and time.** A timed frame controls the pose and set at its index. A portrait alone leaves both free. For a person returning to a room, preserve a clean empty view and supply the actor separately. If an endpoint forces the face back, check the frames before it. For a moving join, share actual frames from the preceding shot.
- **Motion.** Add a guide when the timing, path or occlusion needs it. Compare with a simpler take at the same seed. Check what the mode accepts before combining inputs.
- **Count.** Name how many people share the frame. Say that each named actor appears once, unless the scene calls for a double or a crowd. Check every frame for an extra copy.
- **Skin.** For skin texture on a character sheet and in close shots, use the six-part formula in [studio-image prompt craft](../../studio-image/references/prompt-craft.md#skin-texture-on-a-character-sheet-and-in-video). Write pore detail only where the shot shows the face close.

## Hair, hats and other changes

Name the one intended change and preserve the rest. For a hat alone, keep the established cut, bangs and visible accessory placement. For tied or wet hair, explicitly allow the hairline and silhouette to change. Preserve facial proportions, apparent age, clothing and light. Drop instructions that conflict with the new look.

Make one fitting in the scene pose and light before spending a long take. A suitable existing frame can serve. For a new still, use [studio-image](../../studio-image/SKILL.md). Compare the eyes, cheek line and jaw to casting without relying on the hair, hat or coat. Check the brim shadow, wet strands or ponytail attachment. A profile with a hidden face can establish the silhouette only. If the next shot starts with a cap, use a bareheaded frame to match the pose and framing. Pin a matching view that already shows the cap. When the action is putting it on, a bareheaded start is correct.

Test the shortest turn that shows the profile, the reveal and the settled face. Check the first usable face and the movement between anchors at normal speed. Reject a reversed turn, an extra spin or a disappearing hat even if the last frame matches. If the expression picture changes framing, compare a timed fitting with the same action and seed. If likeness worsens, remove the conflicting reference. Keep the prior take for comparison.

In a ponytail test, a correct first profile and a later three-quarter key still allowed an extra turn away. Three closely spaced poses from the usable start of the original turn, placed at frames 0, 8 and 16 of the new 90-frame shot, established direction while leaving the smile free. Check the speed too. Spacing the poses differently changes timing. For synchronized footage, preserve the original timing.

## Recover a drifting continuation

Compare every continuation to casting and the last usable take. If the face or costume drifts, stop feeding that output forward. Test a fresh Generate from the last good section with the original portrait. Preserve a settled boundary with one frame. For motion, use [overlapping frames, guide and audio](source-recast.md) where supported. Check the join and the next clear face before extending again.

In one 24 fps Flash test, drift became visible on the third extension. A fresh take shared the last 17 frames of the previous good take, with keys at 0, 8 and 16. The cut retained the outgoing take through the middle key and resumed at incoming frame 9. Count the overlap once. Select the cut by [inspecting the motion](moving-edit.md). The example establishes no fixed reset interval.

## Changing the medium

A photo can overwhelm a cel drawing, and a drawing can overwhelm paper or print. If the old style persists, describe the stable character features in words for one test in the new medium. Compare its likeness and material separately. Reuse a verified drawing or puppet frame for the return angle within that style.

## Reading comparisons

In three matched Flash turns, a portrait plus the intended smile scored closest on the closing face, while shared frames preserved the room edges better. Blind still reviewers disagreed on the best face. Repeat consequential comparisons across seeds when the budget permits. Review the acting, action, clothing and location independently. A similarity score is a clue. A tiny, obscured or unmatched face gives insufficient evidence.
