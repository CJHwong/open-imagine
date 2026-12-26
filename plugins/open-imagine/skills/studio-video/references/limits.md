# Limits of the current stack

These limits come from two real productions and one maker audit, not from reading the engine. They hold for a film whose shots are made one by one from pictures and words.
**A film that is played in one 3D scene first ([Make a film](../SKILL.md#make-a-film)) has its places, positions and movement from there. The rules about one plate, five shots and many places do not bind it:** its
minute has 16 to 24 shots. The part about lip sync and [the memory gate](#the-servers-memory-gate) hold for every film.

## What failed

- A 49-shot, 253-second music video. The maker's personal audit of every selected still and every export join found six cut-level faults: a closed bay becomes an open arcade, broad steps become a different stairwell and reset the actor to the bottom, a reaction lands beside the wrong shop, tunnel speed resets to slow walking, a destination sits behind the actor's face and then appears in a rear view, and the camera approaches a door then jumps backwards. It also found repeated chest portraits and one enlarged soft still.
- A 29-second, 11-shot film. Four blind board rounds did not reduce the fault count. The open faults were missing lip sync in two shots, a wrong gaze, a phone held overhead, and a door that swings shut.
- A five-shot test on 2026-11-09. SH01 and SH05 shared camera C1, but each was generated from its own layout edit. SH05 came back with a flat ceiling disc instead of the pendant lamp, a street with a house instead of the facade, and the clerk's hair in a bun. The rule to derive the later frame from the same camera's anchor was not followed.
- A cast check on 2026-11-09. A Generate from the actor master for a back view returned the back of the head on a front-facing torso, and it changed the white crew-neck shirt to a collared button-up. A Generate for a three-quarter view turned the head but left the torso frontal. A head turn is not a body turn. Build a turnaround view by Edit of the master, then reject it if a garment or the body angle changes.
- In both, the blind reviewers read frame sheets. Each frame was plausible alone, so the verdicts missed the contradiction between frames. The maker found the faults later, watching the assembled cuts.

## Why it happens

Each still is generated from words. The staging map is text. The pixels never share a source, so every shot invents its own architecture, and the video model then animates that invention.

## What works

- One clip with one action and one location.
- A short scene of two to four shots in one location, made as [one H3 generation](h3-prompt-guide.md#several-shots-in-one-generation).
- A short scene of two to five separate shots in one location, all derived from one approved set plate.
- A music video built from performance cutaways and inserts, where a jump between places is expected.
- A storyboard or animatic, because the image stack holds a still frame well.

## Rules that follow

1. One location, one plate. Generate and approve one empty set plate, then derive every frame in that location from it by image edit. Do not generate a continuing place from a fresh text prompt.
2. Continuations start from pixels. Begin a following shot from the selected take's actual out-frame, or from a crop of the same plate. A new still is a new place.
3. Keep a scene to five shots or fewer. Every extra shot adds a join that no review sheet can verify.
4. Avoid multi-minute journeys across many locations. Split them into separate scenes, or tell the story with cutaways and inserts.
5. Lip sync needs a drive track. Attach the actual audio to one close single as `audio` with `"role": "drive"` on H3 Flash, and watch the result; see [the comparison](motion-control.md#lip-sync-comparison-2026-12-20). The older LTX-2.5 route: on CUDA, LTX-2.5 takes the track as frozen audio latents on the distilled pipeline and needs no dev transformer; the MLX route passed Mandarin, Cantonese and Japanese tests on 2026-11-04 with the dev transformer. A moving mouth is not proof; see [the measured routes](motion-control.md#prove-visible-singing-before-expansion).

## The server's memory gate

The Studio refuses a media request when the measured memory requirement exceeds current headroom. The refusal is a `503` that names the needed memory, the operating-system reserve and the available memory, with retry suggestions. It is not a model failure.

Measured on the office M5 Pro, 64 GiB, on 2026-11-09:

| Request | Result |
|---|---|
| Image generate, one reference, 1024x576 | completed; 5.1 GiB free at the lowest sample |
| Image edit, one reference, 1024x576 | completed; 5.1 GiB free at the lowest sample |
| Image edit, two references, 1024x576 | not safe at this size |
| Image edit, two references, 768x448 | completed with the 8 GiB reserve |
| Image edit, three references with a mask, 768x448 | completed |
| Video generate, one keyframe, 768x448, 121 frames | completed; 60% free at the lowest sample |

Rules that follow:

1. Above 0.4 MP, use one reference only. At 0.4 MP and below, two references, or three with a mask, fit.
2. Call `POST /api/v1/memory/release` between image jobs. A resident image model leaves the next reference request without headroom, and the gate refuses it.
3. A two-reference cast edit at 768x448 is the working size on a 64 GiB machine. Do not promise a 1024-class cast edit there.
4. A video keyframe at 768x448 with 121 frames needs one reference. The old 97-frame ceiling no longer applies to this shape.
5. If the gate refuses, reduce the size or the reference count. Do not retry the same request.

A test cut of five shots and 18.8 seconds at 768x448 passed `edit_check.py` and its drawn-text check on 2026-11-09. It used this envelope.

## What to tell the producer

Name the limit before the work starts, and offer the alternative you can deliver: one strong clip, a short scene, or an animatic. A finished animatic is an honest deliverable. A generated feature with unverified continuity is not.
