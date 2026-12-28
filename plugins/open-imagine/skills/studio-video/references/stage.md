# The 3D stage

One scene file holds one place. Everybody moves once on one clock.
Each camera records a view of that action. [Join compatible views](filming.md#longer-films) into one guide per generation.
Use the camera views to check the independently made photographs.

Start from [the example scene](../assets/example-film/umbrella.py): `film.py start` copies it. Change it, do not write from zero.
The scene file is Python that runs in Blender. Units are metres and seconds. x goes right, y goes away from the first camera, z goes up.
`from stage import *` brings everything on this page, and for shapes of your own also `bpy`, `math`, `Vector`, `noise`, `paint`, `tube`, `joined`, `Thing`, `THINGS` and `CAST`.
A path in a scene file starts at the folder of that file.

## Work in this order

1. Draw the floor plan in the file: walls, the furniture people touch, the door, the street. Leave out what no camera sees.
2. Place the people, then write what each one does, with times. Play it in your head: who sees what, who waits for whom.
3. Place one camera per shot. Run `film.py stage project.json --quick`: every first frame in seconds, on `work/stage/board.jpg`.
4. Look at the board and at `map-<scene>.png`. Fix cameras until every frame reads at once.
5. Dress the set for the wide shots: see below. Then run it without `--quick`.
6. Look at `guides-1.jpg`: six moments of every guide. Nobody walks through a table, nobody leaves the frame by accident, and everything
   that should move does move.
7. Ask for each shot: can this camera see the part that acts? Toes that curl in closed slippers looked right on the plan and on the board.
8. Run `film.py words project.json` and read the prompts. A wrong name or a hidden thing shows only there.

A photo costs 30 seconds and a take costs five minutes, so every fault you find here is cheap.

## Start from a ready place

These places are dressed, lit and tested. Copy the file from [assets/sets](../assets/sets/) into `work/stage/`, write `from stage import *` and then `from noodle_shop import *` in your scene,
and give it your own names, colours and things. The note at the top of each file says where people can stand. It holds people and two cameras to try, and the tested words for `places` in the plan.

| File | What it is |
|---|---|
| [noodle_shop.py](../assets/sets/noodle_shop.py) | A tiny shop and its wet street at night: counter, shelves, stools, a sign |
| [laundromat.py](../assets/sets/laundromat.py) | A coin laundry late at night, neon from the street, room for a dance |
| [market_street.py](../assets/sets/market_street.py) | A narrow street of closed shops in the rain, full of lit signs |
| [theatre.py](../assets/sets/theatre.py) | An empty theatre: one beam, a red curtain, rows of seats |
| [roof.py](../assets/sets/roof.py) | A flat roof at sunset with white sheets on the line |
| [living_room.py](../assets/sets/living_room.py) | A lived-in room in the evening: sofa, books, a window over the city |
| [kitchen.py](../assets/sets/kitchen.py) | A small old kitchen in the morning: tiles, a stove, a table for two |
| [train.py](../assets/sets/train.py) | An empty train at night, lamps fly past the windows |
| [stairwell.py](../assets/sets/stairwell.py) | The stairs of an old block of flats, with a door |

No place fits? Take the one with the nearest shape and change it, or write your own as below.

## The set

```python
sky("#26344a", 0.35, horizon="#c98a5a")                  # colour and strength of the light from everywhere, another colour near the ground
room((6, 5), 2.8, leave=("front",), walls={"tiles": 0.1}, floors={"boards": 0.12}, skirting="#4a3325")    # around (0, 0)
box("COUNTER", (0, 2.6), (1.9, 0.7, 0.92), "#96683f", boards=0.14, says="old wooden counter")      # middle of its base, size, colour
cylinder("lamp", (0, 2.4, 1.75), 0.2, 0.16, "#e9c27a", top=0.06, glow=2.5, says="hanging lamp")    # radius, height
sphere("ball", (1, 1), 0.2, "#c8372d")
glass("window", (0, -1), (2.1, 0.06, 2.5), says="shop window")                         # see-through, with a frame
table("desk", (1, 2), (1.2, 0.6, 0.74))                  # also stool(name, at) and chair(name, at, face=180)
sofa("SOFA", (0.9, 1.85), face=0, wide=2.1, color="#4f6a5e", says="old green sofa")
clutter("goods", (0, 3.9, 1.5), (2.0, 0.24), "jars bottles bowls", count=12, says="old jars and bottles")    # also cups boxes books plants
window("view", (-1.2, 2.48, 0.9), (1.4, 1.3), outside="night")    # hangs flat on a wall, with houses in it; also "day"
curtain("curtain", (-2.0, 2.4, 0.4), (0.5, 2.0))         # two of them make a window
picture("photo", (1.4, 2.48, 1.5), (0.4, 0.3), photo="reel/family.png")      # yaw=270 hangs it on the right wall, yaw=90 on the left wall
lights("city", (0, 14), (12, 4))                         # a city at night, far out of focus, for the end of a street
sign("SIGN", (0, -1.1, 2.5), (2.0, 0.1, 0.36), "阿河麵店")  # a lit panel with real letters: one word or a few characters
screen("tv", (-1, 2, 0.74), (0.8, 0.45), "reel/holiday.mp4", start=2, offset=0.5, says="old television")   # its second 0.5 plays at second 2
arc("rim", (1, 2, 0.98), 0.12, 0.04, sweep=180, toward=0)  # a curved plate; 0 faces the first camera
prop("radio", (1, 2, 0.74), [box("case", (0, 0), (0.36, 0.18, 0.23), "#c9a15a"), sphere("knob", (0.1, -0.1, 0.05), 0.016)])  # one thing of many shapes
lamp("area", (0, 1, 2.7), aim=(0, 1, 0), power=80, color="#ffd9a0", size=1.5)          # area, point, spot 30 to 300; sun 3
switch(lamp("point", (0.4, 1, 0.9), color="#dbe8ff", size=0.1), (0, 0), (5, 3), (9, 0))  # a phone that lights up from second 5 to 9
```

- **Dress what a wide shot sees.** The photo keeps the shapes it gets. In one test the same cameras with the same plan gave a doll's house from a set of plain
  boxes, and a real noodle shop from a set with tiles, two shelves of small things, stools with legs, paper menus and a sign with letters. More words on
  top of that changed nothing. Close shots looked real from both sets, so dress only the walls and corners that a wide camera shows.
- **Give the thing that many shots show the parts that make it that thing.** A washing machine made of a box and a flat disc came back as a loudspeaker.
  With a dark panel, one small orange light, a chrome ring, a bulging glass door, a handle and a foot it came back as a washing machine. Write it once as a function
  with `prop` and call it for every copy. Eight small shapes are enough.
- `says` is what a viewer would call the thing. The photo is told these words, but only for things this camera sees. Letters are always told. A tiny detail needs no `says`.
- Every surface takes a pattern with its size in metres (`tiles=0.1`, `bricks=0.22`, `boards=0.12`), `rough` (0.05 is a mirror, 0.8 is plaster), `metal` and `glow`.
  Wet ground and a polished floor (`rough` 0.1 to 0.25) mirror the signs, the windows and the lit rooms of the set, so a street at night looks wet.
- **Light the stage like the film.** The photo keeps the light of the 3D frame. One pool of light, one strong colour from the side and deep shadow
  look like cinema. Even light from everywhere looks like a shop catalogue. A dark frame is made lighter until its shapes can be read, so a scene without one clear lamp turns grey.
  The brightest place of the frame is where the viewer looks, so keep lit windows and signs away from the head that matters.
- **A film inside the film** keeps the style of what stands there: a sea of paper strips on a television stays paper in the photo. Film what it shows as a shot of its own first, then
  give that clip to `screen`. It plays in the photo and in the guide, and begins again after its end. `frame=None` is a film on a wall, `glow=0` a printed picture (a .png works too).
  A screen lights nobody: put an `area` lamp in its colours beside it.
- **Show the state before beside the state after.** A robot that cleans a beach is no joke until shells and footprints lie where it has not been.
- A prop can move: `THING.move(2, 3, to=(1, 0))`, `.move(2, 3, by=(0.5, 0), turn=90)`, `.held(3.7, 8.6, "LIN", "R")`, `.show(5, 9)`,
  `.grow(2, 4, before=(1, 0.02, 1))` (a cleaned lane, a heap of sand).
- **A place that comes back** goes into its own file, for example `shop_set.py`. A scene writes `from stage import *` first and `from shop_set import *` after it, so your names win.

## Outdoors

```python
DUNE = ground("dune", (0, 60), (16, 10), lambda x, y: 0.9 * min(1, abs(x) / 3) ** 2, "#d8bd8c", says="sandy path over a dune")
grass("grass", (5, 60), (5, 8), on=DUNE, says="high beach grass")        # tufts=80, high=0.45
heap("pile", (1, 58), 0.5, 0.18, "#d8bd8c", says="heap of loose sand")   # radius, height; also snow, leaves, rice
sea("sea", shore=70, high=0.8)                           # from y=70 to the horizon, waves that roll in; 0.1 makes a lake, wet=None a quay
hills("hills", (-60, 200), (130, 16), "#6d7d99")         # far, flat and upright: length, height; dark green makes a forest
sphere("sun", (30, 220, 14), 5, "#fff0c8", glow=6, says="the low sun")
lamp("sun", (30, 60, 9), aim=(0, 0, 0), power=3, color="#ffbd7c")       # low light from the side of the sun: long shadows
```

- `ground` knows its own height: a person who climbs the dune walks to `(0, 62, DUNE.high(0, 62))`, and a box stands at `DUNE.high(x, y)`.
- **What moves in the film has to move in the guide.** From these plain strips of water the video model made a real sea at the first try, with
  waves that break and run out on the sand. Water without waves stands still in the take.
- Loose things need a rough outline and single pieces beside them. A clean cone with the word "sand" came back as a paper triangle and as a round rug. `heap` has dents, a crooked edge and
  500 grains.
- Give a wide view three distances: something near (grass, a fence, a shoulder), the people, and something far (hills, the sun, a town).
- The camera sees the horizon, so put the sun, the hills and the brightest part of the sky where the viewer should look.

## People

```python
LIN = person("LIN", at=(-0.6, 2.0), face=180, height=1.58, top="#d8d0bd", bottom="#39404d", hair="#8f8d8a", apron="#7a5a3c",
             build=1.0, skirt=0.0, sleeves=True, long_hair=0.0, wears={"glasses": "#222222"})
LIN.walk(2, 4, (0.4, 0.9), face="BO")     # from second 2 to 4; face: degrees, a place or a name
LIN.slide(4, 5, (0.4, 1.2))               # goes there without a turn: a step back
LIN.look(1.6, ("BO", "head"))             # eyes and head; the body follows a little
LIN.reach(3, 3.6, "R", "UMBRELLA")        # right hand to a thing, a place, ("BO", "grip.L") or {"front": .3, "up": 1.0, "side": .1} from the feet
LIN.rest(8, 8.6, "R").lean(1, 2, 12).sit(5, 6, "bench").stand(9, 10).kneel(3, 4).turn(6, 7, 90).crouch(1, 2)
LIN.sit(5, 6, "SOFA", face=0, at=(1.3, 1.85))            # at: their place on a sofa or a long bench
LIN.appear(100, (0, 0), 90)               # stand somewhere else at once, for another part of the scene
LIN.recorded(110, "motion/05_06.bvh", take_from=0.3)     # a recorded dance or fight, from where they stand
MIMI = cat("MIMI", at=(1, 0), coat="#c9772b").sit(-1, -0.5).look(0, "LIN")      # also dog(); .walk .eat .paw; belly= colours the paws
```

- 0 degrees faces the first camera, 90 faces right, 180 faces away.
- Every place can have a height: `at=(1, 0, 0.4)` stands on a platform, and `walk(2, 5, (3, 0, 1.2))` climbs stairs or a hill.
- Start a pose before the clock starts (`sit(-1, -0.5, ...)`), or the first frame shows somebody halfway.
- **The picture model copies the outline.** A hoodie or a coat needs `build=1.3`. Headphones, glasses, cap, hat, hood, scarf and backpack go in `wears`.
  A thing of your own goes on with `LIN.body.wear(piece, "chest")`, or `"head"`: put it on her in the T pose at (0, 0), before she moves.
- **Give idle hands something to do**: a cloth, a cup, a pocket (`reach`). Arms that hang look like a doll in the take. Hands in the lap of somebody who
  sits: `{"front": -0.10, "up": 0.86, "side": 0.06}`, because the feet stand in front of the hips.
- What somebody wears or carries has to touch them. A bag beside a shoulder hangs in the air in the photo too.
- Give extras their own hair and clothes. An extra with the hair of the lead becomes the lead.
- A real pause reads as thought: look first, wait half a second, then move. Two people never start at the same moment.
- For a dance, a leap or a fight use a recording (`recorded`, any BVH file). The CMU motion database is free for
  research and commercial use. Find its strong steps, set the music to that tempo, and cut on them. One recording can be filmed in many worlds:
  play it at the same second in each scene file, and the body matches over every cut.

## An object that plays a part

A robot, a toy, a car or a product can be the lead. Build it from boxes, cylinders and spheres around (0, 0), its front toward the first camera.

```python
ROBO = hero("ROBO", at=(-0.8, 0.2), face=100, pieces=[
    cylinder("shell", (0, 0, 0.012), 0.175, 0.075, "#f2f0ea"), sphere("light", (0, -0.13, 0.08), 0.012, "#5cd0ff", glow=6)])
ROBO.turn(0.6, 1.4, "DOOR").tilt(1.6, 1.9, 6).tilt(2, 2.3, 0).walk(2.6, 5.2, (1.9, 1.7)).rise(6, 6.3, 0.2).held(8, 12, "LIN", "R")
```

- In the plan it is a member of the cast with `is`, `looks` and `likeness`, so it gets a portrait and stays the same in every shot.
- **Make its portrait first, then build it after the portrait**: the same proportions, bands, seams and colours. Where the two differ, the photos show two different robots.
- **Its sides and its back come from the 3D model.** `film.py stage` draws it alone from the side, and the next `film.py cast` makes a photo of that. With the front portrait
  alone a small robot in profile turned its light to the camera in 2 of 2 photos, with the side in none. You changed the model? Delete both `side-*.png`
  beside its portrait and run `film.py cast NAME`.
- **Close to it, leave the stage.** Where it fills more than a third of the frame, the photo stays a clean 3D render. Make that shot an insert from its portrait (`"stage": false`).
- **The photo made it larger or moved it, and you like the photo?** [Fit the stage to the photo](#fit-the-stage-to-a-photo), then film. A guide that says something else than the photo pulls the
  take apart.
- **Ask only for movements that its body can do.** A robot on wheels, a car or a pram cannot go sideways. The model then changed the robot until it could: it turned the front to the camera and rolled forward.
- Bend a bumper or a rim with `arc`. A row of small boxes around a curve comes back as patches.
- It has no face, so its movement is its acting. A stop is a thought, a small turn is a look, a tilt is a question, a fast start is joy.
- Film it from its own height. From above it is a thing, from the floor it is somebody. Give its back real parts too when a shot follows it.
- `tilt` turns it around the middle of its base, so a large tilt pushes the back edge into the floor. Lift it with `rise` by half its length times the sine of the angle.

## Cameras

```python
camera("A1", at=(0.9, -4.6, 1.3), aim=(0.1, 1.0, 1.15), lens=30, start=0.4, seconds=3.4, to=(0.7, -4.0, 1.3))   # a slow push in
camera("A2", at=(-0.3, 1.3, 1.35), aim=(0, 0, -0.08), lens=52, start=1.2, seconds=3, follow=("LIN", "head", 0.8))
```

- `start` is the stage clock. Two cameras with the same `start` see the same moment. Let the next shot start a little before the cut.
- `follow` keeps a joint in the frame; `aim` is then an offset from it. `without=("front wall", "chair*")` takes things away for this shot only, and a star takes a whole group.
- `lens` 18 to 24 is wide, 35 normal, 50 to 85 close. `shake=0.03` is a hand-held camera. `roll` tilts.
- **Cover each beat two or three times**: wide for where everybody is, medium for the action, close for the feeling. Change the size or the angle by
  30 degrees or more between neighbours, and keep all cameras on one side of the line between two people.
- A face carries the story when the head is larger than a quarter of the frame. A head under an eighth is a figure: hair, clothes and posture tell who it is.
- Leave space in front of a face, and keep a leap or a walk inside the frame for the whole shot.
- **Small fast movement is lost.** One move needs at least a third of a second, and what moves needs at least a tenth of the width of the frame. Ten hops of a robot in 1.7 seconds, five
  metres away, were a flicker. Five hops near the camera were a dance.

## Two people talk

```python
camera("BOTH", at=(0, -3.4, 1.3), aim=(0, 1.4, 1.15), lens=35, start=5, seconds=3)       # first: who sits where
camera("SHE", at=(0.35, 0.3, 1.3), aim=(-0.6, 2.0, 1.3), lens=60, start=5, seconds=3)    # she looks right
camera("HE", at=(-0.35, 0.3, 1.3), aim=(0.6, 2.0, 1.3), lens=60, start=8, seconds=3)     # the mirror image: same distance, height and lens
```

- Draw a line through both people. **All cameras stay on one side of it.** Then one always looks right and the other always looks left, and everybody sees that they look at each other.
- Film them in pairs, and go nearer with the feeling: both in one frame, then a pair at 50 mm, then a pair at 80 for the line that counts.
- **The face that listens tells more than the face that speaks.** Cut to it before the line ends and let the voice go on. No mouth moves there, so every take works. Give the lip sync to two or three lines.
- Film one insert (a hand with a cup, a phone, the end of a scarf). It hides a line that you take out and makes a pause longer.
- **Count the characters before you plan a length.** In 12 recordings Mandarin took 2.5 to 5 characters per second, 3 on average: a tired man 2.5, a lively mother 4. A line of 6 characters lasts about 2 seconds.
- An answer after 0.3 seconds is a chat. An answer after a full second is a wound. Put the second in the cut.

## Fit the stage to a photo

A good photo may differ from its 3D frame: somebody is nearer, the camera is higher. Keep the photo and move the stage. `work/photo/<SHOT>-beside.jpg` shows the outlines of the 3D frame on the photo.

1. **Size.** Somebody in the photo is 1.5 times as tall as their outline: bring them to two thirds of the distance from the camera, or take a lens 1.5 times as long if the whole place grew too.
2. **Height of the camera.** Take a thing whose size you know. A robot 0.35 m wide has 243 pixels in the photo, so one metre there has 694 pixels. Its wheels are 175 pixels below the horizon,
   so the camera is 175 / 694 = 0.25 m above the ground.
3. Run `film.py stage project.json SHOT --quick` after each change. It draws the new outlines on the photo.
4. Make the movement fit too: it starts from the pose in the photo.

A movement that has to end at a place (a touch, a stop at a mark, a hand on a handle) needs the 3D guide. Words alone give a direction and no end: a foot that should come to rest beside a shell slid on until it covered the robot.

## What does not work

**What the guide shows and the photo does not show will look like the guide.** A daughter stood in the photo from the neck down and was a real woman. Then she crossed the open door in full figure, and there the take had the
doll of the stage: a smooth ball for the hair, tubes for the arms. So let nobody important turn round, come in or show a new side without help: make a portrait of them (`film.py cast project.json NAME`), or cut to
a new photo. Legs that the upper edge of the frame cuts off never looked like dolls.

| You see | Reason | Do this |
|---|---|---|
| The photo shows more room than the 3D frame | The words name something the camera does not see. "A little blue light on the wet street" put a street where the wall of the shop was, in 2 photos of 2. Without these words: 0 of 2 | Name only what is in the frame, in `photo`, `place` and `light`. The tool measures every photo against its 3D frame and names one that stepped back |
| A wide shot looks like a model of a room | The set is made of plain boxes | Patterns, furniture with legs, small things in rows, a sign with letters |
| A simple 3D animal or object fills the frame | It is too plain to become a photo | Make the shot an insert: `"stage": false` |
| A window or a screen comes back as coloured paper | A flat glowing box is all the 3D frame shows there | `window` has houses in it, `screen` plays a real clip |
| Somebody small and far away comes back as a doll | A figure of a few pixels has nothing the picture model could make real | Take them out, or bring them nearer |
| A machine or a piece of furniture comes back as another thing | A box with one disc or one line can be many things | Add the five to eight parts that nothing else has |
| Somebody at a counter, a table or a window stands on the wrong side of it | They are seen from behind, far away, and half covered. In eight photos out of eight, with four different sentences, the man behind the counter came to the front | Turn them so that they face the camera |
| Somebody stands in front of the lens | A person of the scene stands there at that time | Move them, or put their name in `without` |
| People in a framed picture come back as bottles | Flat grey shapes can be anything | `picture(..., photo="file.png")` hangs a real picture |
| A lamp or a sign with `glow` is dark in the photo | The model draws the thing, not always its light. The words "it shines" did not help | `film.py photo project.json SHOT --mend "the sign is switched on"`: it worked in 2 of 2 photos |
| There are two of somebody, most often in a view from high above | The model puts one where the frame shows it and one where the words name it | `--mend "only one robot is left, ..."`, or an angle that is less steep |
| The leap leaves the frame | The recording travels | Start further away or turn the person, then check the last frame |
