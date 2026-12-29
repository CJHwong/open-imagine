# A large picture set in one hand

Read this for a game, an app or a book that needs dozens or hundreds of pictures that look drawn by one
person: faces with moods, icons, scenes, stamps. The method comes from one finished comic game with about 1,070
kept originals, all made with Qwen-Image-2.1-Turbo at 8 steps. For the accuracy of one real thing, read
[real objects](real-objects.md) as well.

## 1. Choose the look with one hard scene

Do not choose a style from a single portrait: every style can do one. Take the busiest scene of the project, with the
hero and four to six different people, and draw the same scene in four media: a flash photo, a painting, an ink
print, clay puppets. Change only the style sentences. Put the four side by side with letters and ask for one letter.

- The producer had turned down the first characters as "too AI-ish". In this test the producer took the ink print
  and asked for the whole game in it.
- **What made people look generic:** smooth faces, everybody the same age and build, everybody looking at the
  viewer, soft shading and a glow. **What helped:** one odd shape for each person (a long egg-shaped head, a very long thin
  nose), a different body and mood for each, tired or bored faces, and "nobody smiles at the viewer".

## 2. Write one style paragraph and never retype it

Write a small script that sends the requests and keeps the paragraph in one constant. It has five parts: who draws, the line, the colour,
the shapes, and what is absent. This one worked:

```text
Drawing style: a loose ink comic by an independent Taiwanese comic artist. Wobbly black dry-brush pen lines of very
uneven weight, some lines broken or overshooting. Flat grainy colour like a two-layer print that does not fill the
lines exactly. Only these inks: black, brick red, mustard yellow, deep teal, and pale cream paper. Lots of empty
paper. Simple, odd, slightly clumsy shapes, small dot pupils, deadpan mood. No gradients, no soft shading, no glow,
no glossy highlights, no clean even outlines. No lettering anywhere.
```

- **Write your own for another project.** Keep the five parts and change the words.
- **Name every ink**, two to five of them, and the paper. Give the hero one colour that nobody and nothing else has. A player then finds the
  hero in every picture.
- **Say what is absent.** The model pulls towards smooth, glossy and shaded. The last two sentences hold it back.
- **Night without mud:** "It is night: show the dark with big flat areas of solid black ink and leave the lit parts as
  empty cream paper."
- Skip Rewrite. It pulls a stylized prompt towards realism.

## 3. Give each kind of picture its own frame sentence

A request is **what it shows + the frame sentence of its kind + the style paragraph**. Change the colours below to your own inks.

| Kind | Frame sentence | Size |
|---|---|---|
| Master | `One person alone, the whole body from hat to shoes, front view, empty hands, centred, with an even margin, on plain pale cream paper.` | 768 |
| Face | `A close-up portrait: the head fills most of the frame, cut off just below the collar, front view. Behind the head only one flat mustard yellow colour from edge to edge, no border, no street, no other people, no objects.` | 512 |
| Icon | `The object is alone, centred and large, whole, with an even margin, on a plain pure white background, thick black lines that stay readable when the picture is very small, no shadow on the ground.` | 512 or 768 |
| Scene | `Draw a new scene. ... Keep the main action in the middle of the picture. Nobody else is in the picture.` | 768 |
| Place from a photo | `Redraw this place from scratch. Keep its shape, roofs, floors, doors, windows and position recognizable. No people, no cars. Every signboard is a plain blank board.` | 768 |
| One-ink stamp | `A hand-cut stamp print. Only solid black ink on pure white paper: wobbly outlines, a few big solid black areas, a few rough hatching strokes. No grey, no thin details that vanish when the picture is very small.` | 512 |

- Give each group of people one background colour, such as mustard for the hero and teal for the others.
- An icon stands on white although the style names cream paper. The frame sentence wins, and the white is cut away later.
- What the master holds comes back in later pictures. Give it empty hands, and say in a scene what is not there.

## 4. Grow the cast from one master

1. Make one full picture of the hero. That file is the master.
2. **Moods:** Edit from the master every time, never from the last mood. A new body, such as the hero after too much food,
   gets a master of its own. Describe the face in parts, not the feeling:
   "mouth wide open in a scream, eyebrows up, tiny pupils, sweat drops fly off his head". End with "Keep exactly the same
   man, his hat, mustache, coat and the drawing style of this picture."
3. **A new person in the same hand:** Edit from a finished face: "Replace the person in picture 1 with a completely different person: ...
   Keep exactly the drawing style, the framing and the head size of picture 1." Give age, face shape, nose, brows, hair
   and one thing that belongs only to this person. Name what must go: "No hat, no vest, no cigarette".
4. **Scenes:** send the master as picture 1 and also describe the hero in full, with the same words each time: "the thin tall man of
   picture 1: long egg-shaped head, very long thin nose, ...".

**A reference gives more than its style.** One scene copied the vehicle out of its style reference. Use a reference that has only
the person on white, or say what to leave out: "Picture 2 shows only the drawing style. Do not copy the door."

## 5. Get the object right

- **Describe how it is built, not its name.** A local dish came back as a flower or a dumpling from its name. What helped was the
  shape, the count and the inside: "Each has a long oval body and one raised wavy pinched seam that runs along the whole top".
- Look at a real photo before you write. If you have no photo that you may use, tell the producer to show the result to
  somebody who knows the thing.
- **Letters:** ask for blank boards, then check. Some places still came back with writing. Paint over it with the
  colour of the board, and add real text in the app.
- **Four tries, then another way.** Change the words after each miss, not only the seed. One sandal failed four times and
  was drawn with a short script. One roof was cropped.

## 6. Finish every picture with the same script

The finish makes one set out of many takes. It also makes the files small. Put the command in a script that loops over all originals of one kind, and
change `icon.png` and `icon.webp` to the name of each picture:

```bash
magick icon.png -statistic Median 5x5 +dither -colors 14 -shave 3x3 -alpha set \
  -bordercolor white -border 2 -fuzz 7% -fill none -draw 'alpha 0,0 floodfill' \
  -trim +repage -resize 134x134 -background none -gravity center -extent 152x152 \
  \( +clone -alpha extract -morphology Dilate Disk:5 -background '#fff6dc' -alpha shape \) \
  +swap -background none -layers merge +repage -gravity center -extent 152x152 -quality 84 icon.webp
```

- **Few colours, no dither.** `Median` and 14 colours take the leftover soft shading out. Use `Median 3x3` and 16 for faces, and 24
  to 40 for figures and wide scenes.
- **The cream edge** (`Dilate`) makes an icon readable on a busy map. Leave that part out for an icon on plain paper.
- A gap that the body closes, such as under an arm, or a handle, stays white. Add a fill point for it inside the quotes of `-draw`:
  `alpha 0,0 floodfill alpha 515,821 floodfill`. Keep the points in the script, one row for each picture that needs them.
- **Crop faces so that every head is equally large.** The model does not keep the size. Store one crop box for each face.
- Bake shadows into the file. Live shadow filters are slow on weak phones.

## 7. Look at it the way the player sees it

Make a contact sheet at the real size (60 to 160 pixels) on the real background, with older pictures beside the new ones. A
picture that is good alone can still fall out of the set. Turn it down when:

- it has smooth or realistic faces, a gradient or an even computer line
- it carries letters, a flag or a brand
- the thing cannot be named at the size of a phone
- it has the wrong number of people, fingers or objects
- a face has the mood of the words but not the face of the person

## 8. Change the whole set later

A producer changes a detail when 50 pictures exist. Do not draw them again. Send each finished picture through one Edit with
`resolution: "match"` and the same words: "Change only the clothes of the man who wears purple. He now wears a short purple suit
jacket ... Keep his face, body shape, pose, hands, the things he holds, every other person, the background and the drawing style
exactly the same." Compare each result with its source, because an edit is not a mask.

## 9. Keep the order beside the picture

Save `NAME.png` and `NAME.request.json` together: prompt, seed, size, model, the names of the references, and a note for each repair
by hand. Keep the references too. In the finished game 184 orders were missing and had to be rebuilt from logs, and some inputs
were lost. A test that fails for a picture without its order costs a few lines and stops this on the first day.

Name the license of the image model to the producer before the first picture of a public game.

## Tried on another game

An agent that had only this skill made a second set: a lighthouse keeper in a children's print of black, red and blue. One master, two moods, another
person, two icons and a night scene took ten generations for seven pictures, and they read as one set. Three things needed a second try: the
master (an envelope stuck to the coat), a mood that hardly differed from the master, and the scene (a colour outside the inks).
