# MiniMax H3-Image on CUDA: prompt aids

Sampled 2026-12-12 on the DGX Spark GB10, fp8, through the studio API: six steps, seed 7,
1024 x 1024 (the model's smallest square), and edits at the size "match". Each prompt went
through the page's own composition (`prepare_prompt`) against the Mac record, then ran as
plain text, so the engine read exactly what the page would send, with one exception: a
Retouch sentence names a marked area, which this model cannot take, so that clause was cut,
as on the Mac. Each
option ran beside its bare control, one contact sheet per row, and I looked at every image.
The model has no negative prompt, so no avoid part was tested.

The generate fixture is "a cat wearing a suit". Realism and Portrait use "a woman in her
thirties reading at a cafe window" instead. The edit fixtures are a street with a man in a
yellow raincoat and the cafe woman.

Step 5 of AGENTS.md samples two or three options per row and keeps only the options that
visibly work, so this engine offers only an option it ran. The first sample left four Mac
picks untested. A second run on 2026-12-12 tested them with the same fixtures and settings,
beside a new bare control: three work and are offered, and Ektachrome is not.

## Generate Looks: 17 tested, 14 work, 14 offered

| Row | Option | Result |
|---|---|---|
| Medium | Watercolor | Works: washes and paper texture |
| Medium | Skeleton | Works: a cat skeleton replaces the figure, which is the option's intent (as on the Mac) |
| Medium | 3D render | Works: a stylized 3D cartoon cat, rounded shapes, soft studio light |
| Film | Portra 400 | Works: warm film color, a window behind |
| Film | Black and white | Works: neutral monochrome with contrast |
| Film | Ektachrome | Does not work: it draws a slide mount around the picture, with "SHOT ON KODAK EKTACHROME 64" lettered on it |
| Color | Warm | Does not work: the palette turns amber, but the photo becomes an illustration |
| Color | Cool | Does not work: the palette turns teal, but the photo becomes an illustration |
| Light | Golden hour | Works: low sun and long shadows outdoors |
| Light | Night with neon | Works: neon and a wet street. The sign lettering is invented, as on the Mac |
| Light | Studio | Works: even light on a plain seamless backdrop |
| Camera | Close-up 85mm | Works: the face fills the frame |
| Camera | Wide 24mm | Works: more of the room in frame |
| Room for text | Left | Works: the subject moves right, plain space on the left |
| Realism | Real person | Works: natural skin and pores. It also moves to a close framing, as on the Mac |
| Portrait | Over the shoulder | Works: three-quarters toward the camera, one side in shadow |
| Portrait | Candid glance | Works: the gaze slightly off camera, a faint smile |

The Color row is not offered: both tested options failed, so Muted is not offered either.

## Generate templates: 7 tested, 7 work

Portrait photo, Product shot, Landscape, Illustration and Deadpan absurdity follow their
slots. Poster with text spells "MIDNIGHT SESSIONS", "Friday, doors at eight" and "The Old
Ship, Hackney" correctly. Banner spells "BUILD FASTER", "Ship every Friday" and "New".

## Edit Looks: 13 tested, 12 work, 10 offered

| Row | Option | Result |
|---|---|---|
| Exposure | Brighter | Works: the street brighter, the subject kept |
| Exposure | Darker | Works: deep shadows, the coat still reads |
| White balance | Cooler | Works: a blue cast across the frame |
| White balance | Warmer | Works: a golden cast across the frame |
| Grade | Teal and orange | Works: teal shadows, and the yellow coat pushed to orange |
| Grade | Muted filmic | Works: darker and less saturated |
| Lens | Shallow depth | Works: the street behind him blurs |
| Lens | Telephoto | Does not work: the framing matches the source |
| Finish | Film grain | Works: visible grain on the facade at full size |
| Finish | Halation | Works: a glow on the bright edges |
| Finish | Vignette | Works: the corners fall from 139 to 62 in mean brightness, the centre stays at 89, no visible circle |
| Retouch | Smooth the skin | Works with the clause cut. Not offered: see below |
| Retouch | Brighten the eyes | Works with the clause cut. Not offered: see below |

The Lens row offers only Shallow depth: Telephoto failed, so Wider view is not offered.

The Retouch row is not offered. Both options worked, but only with the marked-area clause cut.
The page and the API send the sentence with the clause, and this model takes no mask, so the
sentence a caller would send was never tested here. The Mac record offers Retouch with the
same clause; that is outside this change.

## Edit templates: 5 tested, 5 work

| Template | Result |
|---|---|
| Replace the background | Works: the woman in a kitchen with a kettle and a window box |
| Add text | Works: a legible "Bakery" sign above the shopfront |
| Add an object | Works: a small dog on the cobbles beside him |
| Turn into a skeleton | Works: a skeleton in her seated pose |
| Turn into a pose figure | Works: a grey jointed mannequin in her pose |

The other three edit templates are not offered, for the reasons the Mac's evaluation gives.
