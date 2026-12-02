# Qwen-Image-2.1-Turbo on CUDA: marked regions and one picture per reference

The CUDA backend offers no Looks or templates yet. This page records the two edit features it
shares with the Mac backend, measured on the DGX Spark through the Studio API.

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
