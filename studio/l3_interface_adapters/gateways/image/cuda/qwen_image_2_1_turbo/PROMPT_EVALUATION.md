# Qwen-Image-2.1-Turbo on CUDA: prompt aids, marked regions and one picture per reference

This page records which prompt aids work on this engine, and the two edit features this
backend shares with the Mac backend. The prompt tests ran through the Studio API. The noise comparison below also uses direct engine probes.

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

The seed 7 CUDA edits in this sample sharpen the picture and raise its saturation across prompts. Measured against the source at 256 x 256, each output moves by 21 to 30 of 255
on average. Between two options the outputs move by only 3 to 17, and the asked-for change
does not show at full size. All 15 edit options work through the MLX engine at the same cfg (the Mac's
PROMPT_EVALUATION.md), these 12 included.

The two engines draw different starting noise for the same seed. Measured 2026-12-12 at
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

#### Starting noise explains the seed 7 difference

On 2026-12-12 at revision `c81140b6`, the same street and unchanged prompt gave the
following sharpness and saturation ratios. Each column uses one starting noise tensor.
The diagonal uses each engine's own generator. The other cells swap only the noise.

| Engine | PyTorch CUDA noise, seed 7 | MLX noise, seed 7 |
|---|---|---|
| Spark bf16 | 3.26, 1.39 | 0.88, 0.96 |
| Office MLX 8-bit | 3.29, 1.38 | 0.89, 0.96 |

Spark ran the Studio child's load and run functions with compilation off. Its baseline
matched the previous uncompiled PNG byte for byte. Math attention gave 3.27, 1.39.
For the swap, capture the final 2,304 tokens of the first CUDA transformer input and
unpack to 1 × 64 × 1 × 48 × 48 for the MLX noise draw. In reverse, seed MLX on CPU,
draw a standard normal of that shape, cast to bf16, flatten spatial dimensions and
transpose to 1 × 2,304 × 64. Replace only the target noise returned by CUDA
`prepare_latents`. Keep each engine's own prompt encoding, reference and sampler.
The Brighter prompt on CUDA with MLX noise also tracked Office at 1.45, 0.99.

A separate first-step replay supplied identical prompt embeddings, reference latents,
noise and timestep. The target predictions had cosine similarity 0.99994. Sampling
every 64th token at the output of each of the 32 blocks gave a minimum cosine of
0.99873. This corrects the earlier attribution to the CUDA transformer.

| CUDA child, unchanged prompt | Seed 1 | Seed 42 | Seed 123 |
|---|---|---|---|
| Sharpness, saturation | 1.01, 1.04 | 0.99, 1.05 | 0.92, 0.78 |

A separate Studio API run on Spark with seed 1 gave 1.02, 1.05 for the unchanged
prompt and 1.77, 1.00 for Brighter. Mean grayscale rose from 98 to 132 out of 255
(source 100). This particular seed stayed closer to the source on the unchanged prompt
and responded to exposure. The brighter result still increased edge energy.

Compute sharpness from the four-neighbour Laplacian variance on a 512 × 512
grayscale BOX resize, excluding the border. Compute saturation from the mean HSV
S channel after a 256 × 256 RGB BOX resize. Divide each by its source value.
CPU remeasurement of the seven archived PNGs gave mean absolute RGB differences at
256 × 256 of 31.32/255 between native seed 7 outputs, 1.03 with CUDA noise on both
engines and 0.55 with MLX noise on both. Relative to the input, the unchanged CUDA
edit moved 24.86 with seed 7 and 3.92 with seed 1. The original PNG lacks a recorded
source seed. The swap isolates the noise draw, but cannot prove replay caused every
failure, or distinguish replay from an unlucky draw on this input.

These samples establish seed sensitivity for this fixture. They do not establish
how often it happens or whether other seeds recover each Look. Keep the original
seed 7 verdicts below pending a multi-seed evaluation.

#### Seed 7 edit results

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
