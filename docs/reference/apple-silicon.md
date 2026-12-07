# Apple Silicon notes

How an MLX backend uses unified memory, how the studio measures it, and what the measurements
cover. The numbers are in [measured memory and time](measured-memory-and-time.md). This page
holds the method, so a new MLX backend starts from it rather than from a copied table.
The lessons that hold beyond this project are in [Apple Silicon and MLX guidance](../explanation/apple-silicon-guidance.md).

## Scope

The Mac figures come from one office Apple M5 Pro with 64 GiB, macOS 27.2.1, mlx 0.32.2 and
mflux 0.23.0. They do not establish performance or memory safety on another Apple Silicon Mac,
even one with 64 GiB. The estimate catalog enforces the scope. It answers only when
`sysctl -n machdep.cpu.brand_string` reports `Apple M5 Pro` and the host holds 64 GiB. On any
other host the estimate is absent, the request is `unmeasured`, and admission runs it unchecked.

The discrete GPU path is unverified. No measurement in this repository covers an Apple Silicon
Mac with a discrete GPU.

## What unified memory changes

- The CPU and the GPU share one pool. A model load, an activation and the operating system all
  allocate from it.
- `mx.load` copies a safetensors file into MLX memory: in MLX 0.32.2 a process read a 1.675 GiB
  footprint after it loaded a 1.59 GiB file. A file mapped read-only is different: its clean pages count in RSS and
  macOS can reclaim them. A resident reading is therefore not a promise of reclaimable memory.
- MLX evaluates lazily. The peak arrives during evaluation, not at load. Sample the process tree
  for the whole request.
- Swap lets a request finish on a machine with no free pages. A finished request does not prove
  that it fit. The 2026-12-05 YuE2 run finished with 6.8 GiB in swap.

## What a Mac footprint counts

The footprint is the kernel's per-process ledger, the figure `top` and Activity Monitor show.
It is an accounting figure, not the pages in RAM, and not a promise of headroom.
Checked on macOS 27.2.1, M5 Pro, on 2026-12-07, with small probes that made no memory pressure.
Each row reads the ledger, the `footprint -j` field and `ps` RSS, in GiB:

| Memory | Ledger | `footprint` field | RSS |
|---|---|---|---|
| 2 GiB written by Python | 2.012 | 2.012 | 2.019 |
| 2 GiB MLX array, evaluated | 2.074 | 2.074 | 0.033 |
| 1.59 GiB file through `mx.load` | 1.675 | 1.675 | 1.633 |
| 1.59 GiB file mapped read-only, every page read | 0.011 | 0.011 | 1.613 |
| A process with compressed pages (Finder) | 0.086 | 0.086 | 0.038 |

- Compressed and swapped dirty pages stay in the footprint at their original size. `man footprint`
  says so, and Finder above held 0.059 GiB of them. So swap never makes a footprint read low, and
  system swap from `sysctl vm.swapusage` is never added to a process figure.
- A clean file mapping is not charged. Its pages sit in the file cache, and macOS can reclaim them.
- RSS misses MLX buffers that are wired for the GPU. Do not read RSS as the memory of an MLX
  process.
- A sum over processes counts shared memory once per process. A 1 GiB shared region read 2.015
  summed and 1.015 in `footprint`'s own total. The runner records both.
- The `footprint` field agreed with the ledger on every probe, but not on every process: a
  virtual-machine helper read 0.21 against 19.58. The ledger is the figure to trust.
- A sample can miss a peak shorter than its interval. The ledger also keeps a lifetime peak per
  process, which no spike escapes. A per-call child takes its peak with it when it exits, so read
  the peak while it runs. A process that peaked higher in an earlier case hides a new spike, so
  measure from a fresh studio.

The [measurement runner](../../scripts/measure/README.md) records all of these.

## Headroom on macOS

Admission needs the memory a large allocation can take now. The `memory_pressure -Q`
"System-wide memory free percentage" is not that number. It counts file-backed pages as free.
On 2026-12-05 it read 90 percent before and 91 after the run, while free pages fell to
1.77 GiB and swap held 6.8 GiB.

The studio reads `vm_stat` and counts `Pages free` and `Pages inactive` at the page size
`vm_stat` reports. `Pages free` already includes speculative pages, and purgeable pages sit on
the resident lists, so adding either counts pages twice. Wired and active pages stay out.
`sysctl -n hw.memsize` gives the total. The Linux path reads `MemTotal` and `MemAvailable` from
`/proc/meminfo`; do not compare the two figures directly.

## Accounting: a budget is not a credit

Two numbers describe a resident model.

- The **budget** is an upper bound. It answers "how much can this model hold?" Admission uses it
  to plan the peak, and to refuse a request early only when even releasing the models at their
  budgets would leave it short. A model with no budget leaves that bound unknown, so the release
  is tried. A budget never admits a run.
- The **credit** is a lower bound. It answers "how much does this model certainly hold?" Another
  request counts only the credit as free memory. With the memory check on, a request that still
  does not fit may release a loaded model, expendable models first and then the oldest, never the model it will use, and it
  measures the headroom again before it allocates.

A declared footprint is not a credit. Grant a credit only from a measured resident reading, and
do not round it up. When no measurement exists, declare `0.0`. The four MLX backends that
declare a resident budget declare `0.0`, because their weight-file floors are budgets and their
RSS includes reclaimable mapped pages. The CUDA backends carry the low end of a measured idle as
their credit; a discrete card with no measurement declares `0.0`.

An engine that runs per call holds nothing between requests and declares no residency. A child
that stays warm between calls declares a budget. A child that loads per call keeps loading per
call; never make a warm path cold.

## Measuring a lifecycle

1. Run the studio path, not a direct engine command. The studio writes the child wrapper and
   holds the transformer; a scratch invocation measures a different path.
2. Use an isolated studio on its own port. Check port 8765 before a GPU run. If a server runs
   there, ask the user to stop it; never stop it yourself.
3. Run one GPU job at a time. Discard a timing that ran next to another GPU job and measure
   again.
4. Sample the studio's process tree, not one process. Record RSS or footprint, the lowest free
   pages, swap, and whether another model was resident.
5. Separate the first request from a repeat. A repeat can reuse a worker, a transcription cache,
   or a warm filesystem cache. State which one.
6. Exercise release and cancel, and check that the child exits and the resident list empties.
7. Kill by the process id you started. Never kill by a command pattern: the pipeline module name
   appears in every video child, including another caller's render.

## Lifecycle evidence: YuE2, 2026-12-05

The MLX YuE2 worker shows the pattern on this platform. The first generate took 43.10 s and the
process tree peaked at 7.77 GiB RSS. Plan then dropped the child to 3.48 GiB: the generator was
released. A first transcription peaked at 3.82 GiB, and the child idled at 1.23 GiB because the
transcriber releases its model after the call. A repeat on the same worker took 0.51 s. A release
returned the resident list to empty and left no child. Covers then peaked at 8.59 to 8.70 GiB. A
cancel returned 204, and the child exited.

The table is in [measured memory and time](measured-memory-and-time.md#mlx-lifecycle-2026-12-05).
The MLX YuE2 budget is the 10.0 GiB weight floor, and the credit is `0.0`. The transcription
estimate is 6.0 GiB. The 2026-12-05 matrix measured 4.5 to 115-second references across full,
melody-full and melody-vocal: the highest system drop was 4.74 GiB and the child's MLX peak
4.14 GiB. A 114-second song on a fresh child read up to 5.67 GiB on 2026-12-06. A longer reference has no estimate. The RSS peak is not the admission figure. The CUDA child keeps its
transcriber for its life and the MLX worker does not, so the two platforms do not share a
footprint.

## Measurement findings, 2026-12-06

These hold for MLX on this Mac. The figures are in
[measured memory and time](measured-memory-and-time.md#profiles-and-lifecycle-checks-2026-12-06).

- **Calibrate at the figure admission reads.** Admission compares an estimate with the headroom,
  so fit the estimate to the headroom drop, not to a process footprint. Two estimates fitted to
  footprints were low at the drop: a Qwen Turbo 768 generate dropped 37.55 GiB against a
  31.0 GiB estimate, and an AuK clone with a 44.5-second reference dropped up to 27.74 on a fresh studio against
  19.4.
- **A run that fills the machine reads low.** When the headroom falls below about 7 GiB and
  macOS compresses memory, the drop stops at what was free. Such a row shows a floor, not the
  peak. Never lower a bound from it; keep a bound that is already above it.
- **One fresh run is not enough.** The same request on a fresh studio moved by up to 2.4 GiB
  between runs, and twice a later run read above every earlier one: an AuK clone 27.88 after
  27.74, and a Qwen 8-bit generate 34.84 after 34.62. Take two runs, fit above the
  highest, add a margin, and check the result with the memory check on.
- **Reloading from the file cache is cheap.** Once a model's files are in the page cache, a
  reload costs seconds: about 3 s for the YuE2 generator, and about 4 s of startup for FLUX.3 or
  H3-Image. Keeping a model resident to save that time rarely pays for the memory it holds.
- **8-bit weights save memory at little cost in time.** With compile off, Qwen Turbo quantized to
  8 bits as it loads dropped 23.24 to 24.62 GiB at 512 against 29.77 to 30.95 for bf16, and its
  768 generate needs 35.2 GiB against 41.7. A generate took up to 10% longer, and an edit took no
  longer. The images matched by eye (PSNR 42.6 to 44.8 dB). So the shipped `studio.toml` loads Qwen Turbo at 8 bits
  since 2026-12-06; `quantize = 0` keeps bf16 on a Mac with memory to spare.
- **A cancel reclaims at once.** A cancel of an MLX child answered in 0.12 to 0.18 s, and the
  headroom read at the immediate retry matched the level before the first request.
- **The progress feed is a stage profile.** Read `progress` from the operations API every
  0.2 s. Each step and phase change gives the stage times on the product's own path, with no
  instrumentation in the engine.

## Checklist for a new MLX backend

1. Test the engine primitives at the pinned commit: load time, whether the step callback fires,
   and whether a reference arrives as a PIL image so no image goes to disk.
2. Declare the capabilities from the model's own defaults. Keep sizes on the 16-pixel grid and
   each named ratio within 1 percent. An edit defaults to the reference's size.
3. Measure seconds per step at about 0.25, 0.6 and 1 megapixel, and with the maximum reference
   count for an edit. Fit the estimate and record the table with the machine and quantization.
4. Spike a feature such as batching on the real engine. Build it only if it wins.
5. Test the prompt aids on this model with one seed and a contact sheet per Look row. Keep only
   the options that visibly work. Test an avoid part against a neutral negative, not a blank one.
6. Wire the provider and its estimator. Add the package to the import contract, and prove the
   contract can fail.
7. Unit-test the form-to-argument mapping with a mocked engine. Add one live test that loads the
   weights. Give each fix a test and watch that test fail when the fix is removed.
8. Pass `prek run --all-files` and `uv run pytest`. The suite holds 100 percent statement and
   branch coverage of `studio/`.
9. Run the real checks: `verify_capabilities`, `verify_backends`, and the page or batch check the
   change touches. A green unit test is a gate, not proof.
10. Record the model, revision, license and size in the setup guide, and the measured memory and
    time in the reference page.

## Backend status, 2026-12-05

Every registered MLX backend. `Estimate` says whether admission has a calibrated figure on the
M5 Pro. `Campaign` says what changed after the accounting review.

| Backend | Kind | Estimate | Measured on M5 Pro | Campaign | Open item |
| --- | --- | --- | --- | --- | --- |
| `qwen_image_2_1` | image | yes | yes, table | no change | Composition changes with four or more references |
| `qwen_image_2_1_turbo` | image | yes, 8-bit (default) and bf16 | yes, table | Credit `0.0`; refitted with compile off on 2026-12-06 | 1344 edit reaches its expected limit; ten-reference output lost the pear |
| `flux_2_klein` | image | no | yes, table | no change | No estimate, runs unchecked |
| `flux_3_klein` | image | up to 768 × 768 | yes, table | Estimate added at the headroom drop | 1 MP, two references and inputs above 1 MP compress memory and have no estimate |
| `krea_2` | image | yes | yes, table | Credit `0.0` | Reference outputs show haze |
| `minimax_h3_image` | image | yes | yes, table | no change | |
| `viggle_turbo` | image | no | yes, table | no change | No estimate, runs unchecked |
| `ltx_2_3` | video | no | yes, table | no change | No estimate, runs unchecked; previews had dark last frames |
| `ltx_2_5` | video | yes, generate up to 1920 × 1088 × 153 with or without the prompt pass, with Fast or a LoRA up to 1.71 GB, or with a track up to 1920 × 1088 × 105; Layout above 1280 × 704 × 49 | yes, table | Layout charge and time fit (#215); generate time refit (#218); prompt-pass-off, Fast, LoRA and track charges; frames past 121, the prompt pass charged on the line without it, and a refusal past 56 GiB, an extrapolation scoped to this machine and the pinned pack; another `model_ltx25` has no estimate | A custom edit takes the generate figure, which covers its drops; Layout up to 1280 × 704 × 49, a clip above 40.80 thousand tokens (28.56 with a track) up to the refusal, and keyframes with the prompt pass off, Fast, a LoRA, a track or more than 121 frames have no estimate |
| `minimax_h3` | video | yes | yes, table | no change | 512 × 288 × 73 dropped 33.69 GiB against 35.6 |
| `minimax_h3_flash` | video | yes | yes, 2026-12-05 row | no change | |
| `auk_flash` | voice | yes | yes, table | 4.4 s edit; clone refs to 120 s; 12 s calls | A longer edit or instruction is one call and has no estimate |
| `auk_base` | voice | yes | yes, 2026-12-05 | Estimator added | |
| `drama_3` | voice | yes | yes, table | Credit `0.0` | 800-word requests and the seed 11 case reach `max_tokens` |
| `yue_2` | music | yes | yes, lifecycle and transcription tables | Credit `0.0`; transcription estimate 16.0 to 6.0 | Keeping the generator through a transcription saved 1 to 4 s; not adopted |

`no change` means the backend kept its measured design and estimate. It does not claim that the
campaign tested every option on it.

## Changes in this campaign

- The admission credit is the declared lower bound, never the declared footprint. The CUDA
  backends carry the low end of a measured idle; the four MLX backends with a declared resident
  budget declare `0.0`.
- With the memory check on, a request that does not fit may release another loaded model for its
  own peak, and is admitted by the headroom measured after the release. When no other model is
  left and the request still does not fit, it releases the model it will use and loads it cold.
  On the M5 Pro this admits a warm 8-bit 768 generate (37.2 GiB free against 43.2 needed, 45.3
  after the release) and every warm bf16 repeat, for a reload of 1 to 2 seconds.
- The Mac estimator answers only on the calibrated SoC and memory total.
- macOS headroom comes from `vm_stat` free and inactive page counts, not the `memory_pressure`
  percentage.
- The MLX YuE2 transcription estimate is 6.0 GiB. The 2026-12-05 matrix measured 4.5 to
  115-second references across all three tasks. A 114-second song on a fresh child read up to
  5.67 GiB on 2026-12-06. A longer reference has no estimate.
- The AuK estimator covers the measured 4.4 s edit with a short instruction and clone references
  to 120 seconds. Clone and edit were refitted on 2026-12-06 at the headroom drop; the
  reference term rises to a plateau from 44.5 to 64.5 seconds and falls after it. AuK Base uses the same estimator. A longer edit or instruction has no estimate.
- Qwen Turbo with `quantize = 8` has its own estimate for generate up to the 0.6 MP tier, and for an
  edit with no mask at 512 with up to six references, or at 768 or 1024 with one, measured on
  2026-12-06 with compile off. A larger 8-bit request keeps the bf16 bound, because those runs
  filled a 64 GiB machine and read low. The bf16 generate takes 32.5 GiB up to 512 x 512, 41.7 up
  to the 0.6 MP tier and 52.0 above it.
- FLUX.3 Klein has an estimate from 2026-12-06 for generate up to 768 × 768 and for a 512 edit
  with one reference of up to 1 MP. At 1 MP, with two references, or with a larger input, the
  runs compressed memory heavily and the drop was not stable, so those have no estimate.
- H3 Flash has a measured row at 1024 × 576 × 175, which the 35.6 GiB estimate covers.
- AuK splits a script into calls of at most 12 seconds on MLX and 25 seconds on CUDA. A clause with no marks splits between its words. An automatic design needs at most 32.0 GiB, so 40 GiB free admits it; it was 34.0 at 15 seconds and 40.6 at 25. A seconds value still makes one call of up to 25 seconds. See [AuK on 12-second calls](measured-memory-and-time.md#auk-on-12-second-calls-2026-12-07).
- LTX-2.5 Layout to Render has a charge since #215: none up to the token count of 1280 × 704 × 49, because the drop is elastic, and 54.04 GiB above it, a lower bound. Layout takes its own time fit. See [LTX-2.5 Layout to Render](measured-memory-and-time.md#ltx-25-layout-to-render-2026-12-07).
- The LTX-2.5 generate time was refit in #218: scale 0.8143 (was 1.46), an 8.0 s intercept plus the 15 s prompt pass, and an audio factor of 5.5 (was 2.5). An edit keeps its 72 s setup. See [LTX-2.5 Generate on the Mac](measured-memory-and-time.md#ltx-25-generate-on-the-mac-2026-12-07).
