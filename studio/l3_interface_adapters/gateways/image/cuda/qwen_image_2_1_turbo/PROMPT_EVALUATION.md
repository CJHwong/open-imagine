# Qwen-Image-2.1-Turbo on CUDA: prompt aids, marked regions and one picture per reference

This page records which prompt aids work on this engine, and the two edit features this
backend shares with the Mac backend. Everything here ran on the DGX Spark through the Studio API.

## The prompt aids

Sampled 2026-12-12 on the DGX Spark GB10, bf16, through the studio API. The nvfp4 build was
not sampled and takes the same record: eight steps, seed 7,
768 x 768, and the form's own guidance (cfg 1.0 on an edit). Each prompt went through the
page's own composition (`prepare_prompt`) against the Mac record, then ran as plain text, so
the engine read exactly what the page would send. Each option ran beside its bare control,
one contact sheet per row, and I looked at every image.

The generate fixture is "a cat wearing a suit". Realism and Portrait use "a woman in her
thirties reading at a cafe window" instead. The edit fixtures are a street with a man in a
yellow raincoat and the cafe woman. Retouch and "Mark a region" also send an orange ellipse
over the face as the mark.

### Generate: 30 of 31 options work

| Row | Option | Result |
|---|---|---|
| Medium | Watercolor | Works: soft washes on paper, the suit kept |
| Medium | Ink drawing | Works: black linework and hatching on white |
| Medium | Skeleton | Works: bones for the body, the suit still on |
| Film | Portra 400 | Works: warm film color, a lived-in room |
| Film | Black and white | Works: monochrome with contrast |
| Color | Warm | Works: amber light, a brown suit |
| Color | Muted | Works: desaturated grey tones |
| Light | Golden hour | Works: low warm sun across the floor |
| Light | Studio | Works: even light on a plain backdrop |
| Light | Night with neon | Works: neon signs and a wet street |
| Camera | Close-up 85mm | Works: a tighter frame, a soft background |
| Camera | Top-down | Works: the camera looks down on the cat |
| Camera | Wide 24mm | Works: more of the room in frame |
| Room for text | Left | Works: the subject moves right, plain space on the left |
| Room for text | Right | Works: the subject moves left, plain space on the right |
| Realism | Real person | Works: plainer clothes, natural skin |
| Portrait | Over the shoulder | Works: she looks back at the camera over her shoulder |
| Portrait | Candid glance | Works: she looks away from the camera |
| Medium | Documentary | Works: a real room, natural light and texture |
| Medium | Phone snapshot | Works: a casual room, a ceiling lamp, loose framing |
| Medium | 3D render | Works: a stylized 3D cat, rounded shapes, large eyes |
| Film | Fuji 400H | Works: cool pastel blues |
| Film | Ektachrome | Works: high contrast, a deep red backdrop |
| Color | Cool | Works: a blue and teal palette |
| Color | Vivid | Works: rich, deep browns and reds |
| Light | Soft window light | Works: a window on the left, soft shadows |
| Light | Overcast | Works: a grey sky, diffuse light |
| Camera | Low angle | Works: the camera looks up, buildings lean in |
| Camera | Telephoto | Works: the subject small and distant, the background compressed and soft |
| Camera | Deep focus | Does not work: the street behind the subject stays as soft as in the bare control |
| Room for text | Top | Works: the subject low in the frame, plain space above |

Step 5 of AGENTS.md samples two or three options per row. The first sample tested 18 of
the catalog's 31 options, and the record offered the other 13 as inferred from their rows. A
second run on 2026-12-12 tested those 13 with the same fixture and settings, beside a new bare
control. Twelve work. Deep focus showed nothing in front of the plain wall the cat fixture
puts behind the subject, so it ran once more on "a cat wearing a suit on a long street that
runs into the distance": the trees and the car behind the cat stayed as soft as in the bare
control. Generate offers the other 30 options.

The avoid part of Realism "Real person" ran against the neutral negative "low quality" at the
same guidance of 2.5, on seeds 7 and 11. It wins on both: the faces read less retouched, with
natural skin texture. The avoid part stays.

Every generate template works with its first fill-in: Portrait photo, Product shot,
Landscape, Illustration and Deadpan absurdity follow their slots. Poster with text and Banner
render their lettering exactly ("Midnight Sessions", "Friday, doors at eight", "The Old Ship,
Hackney"; "BUILD FASTER", "Ship every Friday", "New").

### Edit: no Look works, three templates do

Every edit on this engine sharpens the picture hard and raises its saturation, whatever the
prompt asks. Measured against the source at 256 x 256, each output moves by 21 to 30 of 255
on average. Between two options the outputs move by only 3 to 17, and the asked-for change
does not show at full size. All 15 edit options work through the MLX engine at the same cfg (the Mac's
PROMPT_EVALUATION.md), these 12 included.

The sharpening and the saturation come from this engine's path. Measured 2026-12-12 at
768, seed 7, cfg 1.0, eight steps, on the street fixture. The sharpness is the Laplacian
variance of the output over that of the source, and the saturation is the mean HSV saturation
over the source's:

| Run | "Keep the picture unchanged" | Brighter |
|---|---|---|
| This engine, through the studio | sharpness 3.27, saturation 1.39 | 3.70, 1.29 |
| The MLX engine on the M5 Pro, 8-bit, through the studio | 0.89, 0.96 | 1.46, 0.98 |
| VAE encode and decode only, bf16 and fp32 | 0.89, 0.98 | |
| The KV cache off | 3.27, 1.39 | 3.70, 1.28 |
| The VAE in fp32 | 3.26, 1.39 | 3.71, 1.29 |
| A fresh load with the transformer not compiled | 3.26, 1.39 | 3.69, 1.28 |

The variants ran in a script that loads the pipeline through the child's own functions. Its
unchanged run matched the studio's output byte for byte. The VAE, the KV cache, its precision
and the compile are not the cause. The schedule, the reference resize, the vision input and
the prompt template match the MLX engine in the code. What is left is the transformer's
forward on this engine: diffusers' QwenImage21 transformer or the kernels it runs. Whole
frames keep the source's framing and scale, so the edit does not zoom.

| Row | Option | Result |
|---|---|---|
| Exposure | Brighter | Does not work: no brighter than Darker |
| Exposure | Darker | Does not work: no darker than the source |
| White balance | Cooler | Does not work: no blue cast |
| White balance | Warmer | Does not work: no golden cast |
| Grade | Teal and orange | Does not work: no grade |
| Grade | Muted filmic | Does not work: more saturated, not less |
| Lens | Shallow depth | Does not work: the background stays sharp |
| Lens | Wider view | Does not work: the source framing |
| Finish | Film grain | Does not work: no grain |
| Finish | Vignette | Does not work: the corners stay bright |
| Retouch | Smooth the skin | Does not work: the skin gains texture |
| Retouch | Brighten the eyes | Does not work: no visible change to the eyes |

Telephoto, Halation and Clear a blemish were not tested. Every tested option failed, so no
edit Look is offered, and none is inferred.

| Template | Result |
|---|---|
| Change a color or material | Works: the raincoat turns red, the cut kept |
| Add text | Works: a legible "Bakery" sign above the shopfront |
| Add an object | Works: a small dog on the cobbles beside him |
| Replace the background | Does not work: the cafe stays |
| Alternate reality | Does not work: the same street, only sharpened |
| Turn into a skeleton | Does not work: the woman stays a woman |
| Turn into a pose figure | Does not work: the woman stays a woman |
| Mark a region | Does not work: the eyes do not change |

The backend offers no edit Look and the three templates that work. Region marking stays: the
measurement below proves it with a colour change, and a colour change is what works here.

## A marked region

Measured 2026-12-02, seed 7, the backend's default steps and size.

The fixture is one picture with a yellow circle and a grey square on a plain background. The
page's mark is the second picture: an orange (`#e2761e`) disc over the circle, on black, sent
with `mask: true`. The prompt is the sentence the page writes for a marked row:

> Turn it blue in the orange area of <image2>. Keep the background and everything else unchanged.

| Measure | Result | Pass at |
|---|---|---|
| Share of the circle that turned blue | 1.00 | at least 0.5 |
| Share of the circle still yellow | 0.00 | |
| Mean change inside the square | 5.89 | at most 10 |
| Mean change in the background | 4.28 | |
| Change inside the mark against change outside it | 30.8 times | at least 10 |
| Orange from the mark copied into the result | none | |

The run took 45.1 s, and free memory went no lower than 68.4 GiB. The edit stays inside the
mark, so the backend offers region marking.

## One picture per reference

With `each_reference`, the edit runs once per reference, and each output follows that
reference's shape: "match" keeps the shape at about the reference's area, on the pipeline's
32-pixel grid. Only one reference is in memory at a time, so the memory estimate charges one,
unless a mask is sent: a marked run edits every reference together.

Measured 2026-12-02 through the Studio API, seed 7, `count: 2`, references at 1024 × 1024 and
768 × 512: two outputs, at 1024 × 1024 and 736 × 512, in 50.3 s, with free memory no lower
than 72.1 GiB. With admission set to require an estimate and the other models released, a
marked edit was admitted and finished in 32.2 s.
