# The prompts of one real-looking office

Read this beside [one real room](one-room.md), when you write the prompts for a cast, a room or a shot. These are the requests behind the final shots of one approved
film, on Qwen-Image-2.1-Turbo and H3 Flash, on a DGX Spark. Change the subject and keep the order: each request changes one thing and names what stays.

## The cast: twice

**1. An ordinary person in the real place.** Mode `generate`, 1152x864:

> A Taiwanese-American man of 36 with short straight black hair that is slightly messy, thin wire glasses, a round face and faint acne scars, in a washed slate-blue crew-neck
> sweater with light pilling. Unposed documentary photograph in a real working office, available light from a window at the left mixed with ceiling fluorescents, full-frame
> camera, 50mm lens. Ordinary person, not a model: uneven skin with visible pores, slight redness, small blemishes, stray hairs, tired eyes, creased everyday clothes. No
> retouching, slightly imperfect exposure, natural muted colour, fine sensor noise. Head and chest, facing the camera, relaxed neutral face, lips closed. Background: an
> out-of-focus cluttered freight office.

**2. The same photo again, with more surface.** Mode `edit` with that picture, `resolution` `1344`, and **another seed**. With the seed of the first picture
it comes back rough and fake ([test](../../studio-image/references/editing.md#never-reuse-a-seed-of-the-picture)). **Do not skip this step.** A film made from the first picture alone had a smooth face
that the producer called fake. Name the marks of this person once more, such as a mole, a crooked nose or red cheeks, because the first picture often drops them:

> Keep the same person: the same face shape, eyes, nose, mouth, hairline, age and expression, the same pose, framing and background. Photograph it again with a sharper 85mm lens
> in the same light, so that real surface detail shows. Skin: fine pores on the nose and cheeks, faint uneven redness, small moles, fine lines under the eyes, a slight natural
> shine on the forehead, tiny flyaway hairs. The person does not get older and the skin is not rough or leathery. Clothes: the slate-blue sweater is a real wool knit with visible
> stitches, ribbed collar, light pilling and soft folds at the shoulders.

**3. A close photo in the room, with an expression.** Mode `edit`, `1344`, a new seed. Inputs: the head cut out of picture 2, and the photo of this wall. Cut the head out first: with the whole
portrait, its background came along and the room was wrong. This photo is the first keyframe of the take, and the head is its reference picture.

> The room, wall, cork board, filing cabinet and black monitor of \<image 2>, photographed from the same side with a longer 85mm lens, so that the woman's head and shoulders fill the left half
> of the picture. The woman is the woman of \<image 1>, exactly: [face shape, glasses, hair, mole, redness, lines]. Her head is upright and turned half to the right, to the monitor, and her eyes look
> down at its screen, not at the camera. She reads bad news. The brows are drawn hard together with a deep crease between them, the eyes are narrowed, the lips are pressed together and pulled to
> one side. The knuckles of one hand rest against her chin. Soft cool daylight comes from the left, from behind the camera, on her forehead, cheek and knuckles. The other side of her face
> lies in soft shadow. Unposed documentary photograph of an ordinary person at work. Skin with pores, redness and small marks, not retouched. Muted colour, fine sensor noise, no added sharpness.

In the take, [give the face something to do at a time](source-direction.md#direct-a-face-that-says-nothing): "at two seconds she presses her lips together and pulls them to one side". The mole, the redness and the lines stayed through the five
seconds. A face that is small and does nothing looks fake sooner, so film at least one close shot of each main person. This comes from one person and one take.

## The room: layout, then look, then light

The first real-looking picture of the office was a frame of an early filmed take. It had the look and the wrong layout. The 3D frame had the layout and looked like plastic.
Three edits brought them together, and each one repaired what the one before left over.

**1. The real picture takes the layout of the 3D frame.** Inputs: the real picture, the 3D frame.

> Edit \<image 1>, a real photograph of an office. Keep its photographic look, its light, its clutter, its ceiling and its view of the port. Move the furniture and the camera so that
> the layout is exactly the layout of \<image 2>. In the middle of the picture, alone in the open floor, stands one desk with two black monitors side by side, seen from behind the
> empty black chair that belongs to it. This desk faces the window wall. [every row of desks and what hangs on each wall] There are no people. It must look like a real documentary
> photograph of a used port office, not like a 3D render: worn birch desks full of paper stacks, folders, black desk phones, cables and mugs, black office chairs with coats over
> them, scuffed navy carpet, cream walls with marks, a suspended tile ceiling. Overcast daylight from the windows is the main light and falls off towards the camera; the ceiling
> panels are weak.

**2. The lead's desk comes in.** Inputs: the 3D frame, the approved close photo of the desk, the real picture. The words are the same, with "the desk in the middle is the desk
of \<image 2>, seen from further back: the same two monitors, phone, notes, keyboard, mug and papers".

**3. Only the windows and the light.** Inputs: result 2, result 1.

> Edit \<image 1>, a photograph of an empty office. Keep the camera, every desk, chair, monitor, wall and the middle desk exactly as they are. Replace only the view through all the
> windows and the light. Outside is the real container port of \<image 2>: overexposed white overcast sky, distant blue cranes in haze, stacked containers far away, a wet yard. No flat
> colour panels outside. The window glass has faint streaks and reflections, the window frames glow at their edges. Daylight spills over the desks and the carpet near the windows
> and falls off towards the camera.

**Other times of day** are one edit of that room each:

> Edit \<image 1>, a photograph of an office. Keep the camera, the walls, the windows, every desk, chair and monitor and everything on the desks exactly where they are. Change only the
> light: it is dawn before work. All ceiling panels are off and dark. All monitors are off. The sky outside is pale orange near the horizon and grey-blue above, small port lights
> still burn. Cool dim window light lies on the desks and the carpet. The room is empty. Real documentary photograph, natural muted colour, readable shadows with visible detail,
> slight grain.

**To take one thing out**, say what stands there instead:

> Edit \<image 1>. Remove the woman with the high curly bun and the cream hoodie at the left, behind the left monitor. Show her empty black office chair, the desks and the windows
> there. Keep everything else exactly as it is: the camera, the two monitors with dark screens, the desk phone, the notes, the pen, the keyboard, the hand, the mug, the papers, the
> other people, the desks and the windows.

## The shots

Each prompt starts with the same sentence: "Live-action, unscripted observational documentary footage, natural muted colour." All were filmed without sound:
`"include_audio": false` in the request.

An edit does not return the size of the video. Ask for `1344` and cut it to the size of the take: `ffmpeg -i photo.png -vf "scale=1280:704:force_original_aspect_ratio=increase,crop=1280:704" first.png`.

**A face at the desk.** Pictures: the portrait and the photo of the wall behind. No keyframe.

> [Shot 1] ... A nearly still medium shot straight from the front of the desk at seated eye height. The man from \<Picture 1>, the operator, a man of 34 with short black hair, thin
> metal glasses, light stubble and a pilled blue wool sweater, sits in the left half of the frame behind the dark back edges of two monitors, works and reads. His lips stay closed.
> [what the second person does, with the second of the entrance and of the exit] Only these two men are in the picture. The room behind him is the back wall of the office in
> \<Picture 3>: cream paint, cork boards with papers, a round clock, a row of grey metal cabinets with blue binders on top. There is no window in the picture. The windows are behind
> the camera. Their soft overcast daylight falls on the faces from the front and one side, and the wall is a little darker. The exposure is set for the faces.

**A place that stands still.** The photo at frame 0, no other picture:

> [Shot 1] ... A first-person view from the chair of an office worker at a desk with two black monitors. A locked tripod camera that never moves. [the light, who sits where] The
> monitors, the desk and the camera stay perfectly still.

**From the desk into a monitor.** The photo at frame 0, a crop of the same photo at the last frame, 73 frames:

> [Shot 1] ... One continuous take. A first-person view from the chair of an office worker. The camera moves forward smoothly in a straight line from the desk to the left one of the two
> monitors, slowly at first and then faster, and stops when the left screen fills the whole picture. Both screens are switched on and show only plain even blank white the whole time.
> The desk, the monitors and everything on the desk stay still. No cut, no fade.

**A slow push through the room**, 243 frames: "moves slowly and evenly straight forward on a dolly ... at one constant speed from the first second to the last, and arrives close in
front of it at the end. There is no cut and no zoom jump." Then the list of every object that stays in its place.

## What it cost

H3 Flash at 1280x704 without sound, on the DGX Spark: 73 frames took 125 to 145 seconds in most runs, 124 frames 240 to 325, 158 frames 355 to 430 and 243 frames about 700.
After the first tests, 30 shots took 43 takes and 3 hours and 42 minutes. An edit of a picture took under a minute. So repair the picture, not the take.
