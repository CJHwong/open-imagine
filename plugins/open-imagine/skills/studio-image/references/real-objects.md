# Real things, surfaces and cutouts for a game or a 3D scene

Read this when a picture must be right and not only good: a species, a tool, a surface on a model, a stain that
is cut out. The findings come from the pictures of one finished game, on Qwen-Image-2.1-Turbo with 8 steps.

## A species or a thing that people can check

A prompt alone gives a plausible animal and not the right one. Start from a real photo.

1. If the photo is missing, ask only for the photo and any details needed to identify the subject.
   Choose a view that shows the whole subject. Turn it upright and crop it to the output shape.
2. Use Edit, with the photo as the only reference.
3. Write one fixed style paragraph for the whole set: the paper, the light, the pose, the detail, what is
   absent.
4. End it with "Keep the exact body shape, proportions, wing length and markings of the animal in the photo.
   It is ". Then name the thing and its two or three marks: "exactly two parallel dark lengthwise stripes on
   the pale shield behind the head. The stripes end where the wings begin."
5. Explain the check in the reply, even for a draft request. Compare each result with the photo,
   mark by mark. Count the legs.

**Make relatives from one finished plate**, not from new prompts: "Keep the paper, the light, the shadow, the
pose, the outline and every fine detail exactly the same. Change only the colours of the insect." This keeps
a set together. It is also the way to paint several skins for one 3D model, because the outline must fit.

If an edit of an edit comes back darker or burnt, use another seed before you change the words.

## A surface for a 3D model

`straight-on orthographic front view, photorealistic, the object fills the entire frame edge to edge, flat even
lighting, no perspective, no shadow, no logos, no readable brand`

- The light belongs to the scene. A highlight in the picture stays where it is when the lamp moves.
- Name the age and the damage, and where it is: "worn paint around the handle".
- Use one seed and the same last sentence for all surfaces of a room.
- Put readable text on it with a layout tool. See [design and text](design-and-text.md).

## A wet, pale or thin thing to cut out

On white, thin wet edges are lost in the cutout. Use a color that the subject does not have. For cream, brown and red, a **saturated blue** worked:

`isolated on a plain uniform saturated blue background, flat even lighting, no shadow`

A splash comes back as an icon, round and even. Ask against it: `lopsided ragged outline, a few uneven drops on
one side only, not symmetrical, not a splash icon`. Name a plain kind of picture as well: "straight top-down forensic
macro photograph".

## A trace of something that is gone

Ask for the thing first and take it away in a second step. A mark that the model invents has no cause.

1. Generate or edit the scene with the thing in its place.
2. Edit: "Remove it and its shadow. Keep the same paper, stains and light. Only a faint brown stain stays, in
   the vague outline of what lay there."

This worked for a stain on a mat, an empty plate in a collection and what a shoe leaves on a floor.

## Keep what made it

Keep the prompt, the model, the seed, the reference and the chosen file together in the project. Put the
prompts in one script or one table, with one row per file. The same seed can give another picture on another
machine, so keep the file itself too.
