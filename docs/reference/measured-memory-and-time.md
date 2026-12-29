# Measured memory and time

The 16 November 2026 measurements follow the gateway performance changes. The 17 November
2026 run repeated every case on both machines with the harness in the tree, which samples free
memory during the run and separates the phases: all 46 cases, across image, video, voice and
music. The 17 November figures are in [the 17 November comparison](#the-17-november-comparison).

They use the Studio API and public fixtures. Each row is one request unless it says otherwise.

The primary platforms are the M5 Pro with 64 GB and the DGX Spark GB10 with 128 GB. An M1 Pro
row is historical compatibility evidence; it does not set a default, a memory budget, a cache
policy or a capability limit. See [hardware targets](hardware-targets.md).

- [Apple M5 Pro](#apple-m5-pro)
- [DGX Spark](#dgx-spark)
- [The 17 November comparison](#the-17-november-comparison)
- [Mac and Spark comparison](#mac-and-spark-comparison)
- [Component measurements](#current-component-measurements)

## How to read the tables

GiB means gibibytes.

- **Time** runs from submission to terminal status. It excludes queue wait and weight downloads.
  An empty queue makes the two definitions the same figure. The 17 November rows print the
  operation's own span, from the studio accepting the request to its terminal status, and the
  runner recorded the submit, the fetch and the end-to-end total beside it.
- **Free drop** is the change from baseline to the lowest sampled available memory. A negative value means available memory rose during the run. Background activity affects this value.
  The 17 November runner samples five times a second, from before the submit to the terminal
  status. A model that stays resident between cases shows a small drop on every case after the
  one that loaded it.
- **Peak footprint** is the sampled peak across the process tree. On the Mac it sums physical footprints. Shared pages can be counted more than once. On Spark it sums resident memory and can omit GPU allocations. Do not compare the two directly. The 17 November run did not measure it.
- A Mac footprint is an accounting figure, not the pages in RAM. It charges dirty memory that macOS compressed or swapped at its original size. So swap does not make a footprint read low, and system swap is never added to it. It does not charge a clean file mapped read-only. See "What a Mac footprint counts" in the Apple Silicon reference.
- Measurements use one-second samples. fps means frames per second. Mac footprint values from 2026-12-05 (#184) on are the per-process `footprint` field of `footprint -j`, in bytes; older ones are the rounded `footprint` output. A missing peak is shown as `not sampled`.
- A decoded result confirms the output can be read. It does not prove prompt fidelity or equal quality.

Admission reads each figure in one of three categories, and the operation's `memory_check` names it:

- **Measured.** Rows of this model, build and machine cover the request.
- **Bounded.** A figure no row covers, inferred from other setups: a variant never run in that
  combination, a shape past the rows carried by policy, or a build that borrows another's figure.
  Today these are:
  - Qwen-Image-2.1 Turbo on the Mac at 8 bits, where it takes the bf16 figure, and any edit above
    1.2 MP;
  - an AuK Base CUDA edit on a reference past 24.5 s, on a device that shares the host's memory;
  - a Drama-3 CUDA clone on a reference past 12 s, or an unreadable one;
  - an AuK clone on the Mac on a reference past the rows;
  - LTX-2.5 with Fast or a LoRA and the prompt pass off or a track, and keyframes past 97
    frames; Layout to Render on the Mac above 1280 x 704 x 49. The Spark ran
    1280 x 704 x 65 at 74.89 s warm, below;
  - YuE2 CUDA with a token budget past the default (9000, or 4096 for a plan), a guidance other
    than 1 on a generate or a cover, or an nvfp4 plan. These charge the engine's attention cache
    at 0.0001068 GiB a token, twice when the guidance is not 1.
- **Unknown.** No figure. The request runs unchecked. A Linux host whose GPU has its own memory
  takes no DGX Spark peak estimate, because those figures count the GPU's work in the host's
  memory, so every request there is unknown. The resident budgets below still apply.

Residency on the DGX Spark, 2026-12-08, through the studio, as the MemAvailable drop from the
studio baseline. These rows replace budgets that borrowed a larger build's figure:

| Build | Cold peak | Largest job | Idle after it | Budget, credit |
| --- | --- | --- | --- | --- |
| H3-Image CUDA nvfp4 | 41.23 GiB at 1024 | 47.10, four-reference edit at 2048 | 36.36 before, 36.94 after | 38.5, 36.3 |
| Qwen-Image-2.1 Turbo CUDA nvfp4 | 35.82 at 512 | 57.49, four-reference edit at 1328 | 23.90 to 24.22 | 24.3, 23.9 |
| YuE2 CUDA fp8 | 19.47 | 19.39, a long song | 11.07 to 11.78 before the transcriber, 15.16 to 17.57 after | 17.6, 11.0 |

A Mac `model_dir` is not checked against the pack the figures were measured on, except LTX-2.5's
folder: FLUX.3 Klein, Krea 2, Qwen-Image-2.1 Turbo, H3-Image and H3 on the Mac check at most the bit width. A
finetune with the same layout and bit width takes the measured figures.

Source identifies the frozen code used for each measurement. Sources 1 and 2 precede the final H3 prompt-encoder fix. Sources 4 and 5 hold the native-size H3 studies. Source 6 is the 17 November campaign. Later page and validation changes do not change the measured model path.

| Source | Snapshot SHA-256 |
| --- | --- |
| 1 | `cf52268b6a1c4694102b44606c2c0f749b2f01d6c8e44742b087b3ff24515871` |
| 2 | `b441a062014a6a4f52e769215f1faf1fe5404dd709b97a0cfb303b9b97e6575b` |
| 3 | `aac6350dd097528822befd61c7fec45bfbe0118ac806bcabcb5c5e8e3e795a53` |
| 4 | `e97c6075aa44a376118109e9829892f2e2f78e5cf5887bff4ea525533b15cbeb` (SHA-256 of the 1,018-file source manifest) |
| 5 | `a922b0a3a95448944e7c742789726f73e3821457cb16a5f70b99a0e7e56ff82a` (SHA-256 of the 1,018-file source manifest) |
| 6 | `18c45f92f60e8c312396cf5119ddc6fb5c78ffb5` (the tree the runner recorded; the case payloads changed in `b9e0f87` before this campaign ran, and no measured engine changed) |

The [model setup guide](../how-to/set-up-models.md) lists weights and licenses. The [measurement scripts](../../scripts/measure/README.md) hold the harness, and the 17 November run used them.

## The 17 November comparison

One campaign ran on both machines from the same case list, the same asset bytes and the same
seed. It covers all 46 cases that `parity_matrix.py` writes, across image, video, voice and
music. Source 6 records it. The records, the media and the CSV sit outside this repository.

The campaign changed its prompt before it ran. An earlier pass used a harbour scene that both
image engines rendered badly: the painted sign came out garbled, the hands were mush, and a
backlit subject against open haze left a flat frame with no separation. The payload now asks for
a still life of two red enamel pots on a stone sill, and it names the light direction, the lens
and the depth of field. A row-for-row comparison with that earlier 19-case pass does not hold,
because the text changed: the 1328 generation reads 52.8 s here against 45.3 s there.

`active` is the operation's own span, from the studio accepting the request to its terminal
status. The Mac reports no free-memory figure, because it has no `/proc/meminfo`.

The first case of a workspace pays that workspace's model load. Each of those five cases ran
twice, and the second figure is the one below.

| Case | Mac active (s) | Spark active (s) | Spark peak free drop (GiB) |
| --- | ---: | ---: | ---: |
| `drama3/clone/ref12s` | 5.0 | 8.1 | 0.42 |
| `drama3/clone/ref5s` | 14.1 | 8.1 | 0.38 |
| `drama3/generate/paragraph700` | 21.2 | 45.1 | 1.14 |
| `drama3/generate/sentence50` | 2.0 | 8.1 | 0.4 |
| `drama3/generate/text1000` | 47.3 | 105.3 | 1.92 |
| `drama3/generate/text4000` | failed | 434.2 | 3.46 |
| `drama3/generate/text50-seed11` | 3.0 | 6.0 | 0.29 |
| `ltx25/generate/1-keyframes/768x768x97` | 112.8 | 85.5 | 0.61 |
| `ltx25/generate/2-keyframes/768x768x97` | 119.9 | 81.3 | 0.62 |
| `ltx25/generate/4-keyframes/768x768x97` | 135.0 | 85.5 | 0.62 |
| `ltx25/generate/8-keyframes/768x768x97` | 172.3 | 88.5 | 0.62 |
| `ltx25/generate/fast/768x768x121` | 108.8 | rejected | rejected |
| `ltx25/generate/frames/121` | 139.0 | 128.7 | 0.37 |
| `ltx25/generate/frames/25` | 44.3 | 31.2 | 0.34 |
| `ltx25/generate/frames/49` | 64.4 | 51.2 | 0.36 |
| `ltx25/generate/no-enhance/768x768x97` | 105.8 | 85.7 | 0.62 |
| `ltx25/generate/text/1280x704x97` | 197.5 | 120.5 | 9.06 |
| `ltx25/generate/text/1920x1088x97` | 550.1 | 413.9 | 20.19 |
| `ltx25/generate/text/384x384x25` | 26.2 | 19.1 | 0.26 |
| `ltx25/generate/text/768x768x97` | 114.9 | 78.3 | 0.63 |
| `minimax_h3_image/edit/one-ref-2048` | 152.2 | 90.4 | 0.39 |
| `minimax_h3_image/generate/1024` | 20.1 | 41.2 | 0.02 |
| `minimax_h3_image/generate/2048` | 56.5 | 57.4 | 0.07 |
| `qwen21_turbo/edit/10-refs/out1024` | 192.6 | 52.2 | 9.1 |
| `qwen21_turbo/edit/2-refs/out1024` | 52.4 | 18.1 | 0.12 |
| `qwen21_turbo/edit/4-refs/out1024` | 76.6 | 25.1 | 0.18 |
| `qwen21_turbo/edit/8-refs/out1024` | 136.1 | 41.1 | 8.76 |
| `qwen21_turbo/edit/one-ref/in1600x900` | 44.3 | 15.1 | 0.1 |
| `qwen21_turbo/edit/one-ref/in2048` | 43.3 | 16.1 | 0.13 |
| `qwen21_turbo/edit/one-ref/in4032x3024` | 45.3 | 17.1 | 0.32 |
| `qwen21_turbo/edit/one-ref/in512` | 42.4 | 15.0 | 0.03 |
| `qwen21_turbo/edit/one-ref/out1024` | 41.3 | 15.0 | 0.06 |
| `qwen21_turbo/edit/one-ref/out1344` | 86.7 | 27.1 | 4.43 |
| `qwen21_turbo/edit/one-ref/out512` | 12.3 | 4.0 | 0.28 |
| `qwen21_turbo/edit/one-ref/out768` | 21.3 | 9.1 | 0.06 |
| `qwen21_turbo/generate/text/1024` | 28.3 | 12.1 | 0.02 |
| `qwen21_turbo/generate/text/1328` | 52.8 | 20.1 | 6.5 |
| `qwen21_turbo/generate/text/512` | 5.0 | 3.0 | 0.02 |
| `qwen21_turbo/generate/text/768` | 14.1 | 7.1 | 0.02 |
| `yue2/cover/speech10s` | 64.5 | 199.4 | 6.43 |
| `yue2/generate/instrumental` | 138.0 | 193.5 | 7.54 |
| `yue2/generate/long` | 140.0 | 188.5 | 7.03 |
| `yue2/generate/short` | 118.9 | 115.3 | 6.44 |
| `yue2/plan/short` | 14.1 | 16.0 | 1.77 |
| `yue2/transcribe/speech10s` | 7.1 | 27.1 | 5.8 |
| `yue2/transcribe/speech15s` | 5.1 | 21.1 | 5.51 |

The Qwen columns are both bf16. Spark is faster on every row, from 1.7 times at 512 text
generation (5.0 s against 3.0 s) to 3.7 times at ten references (192.6 s against 52.2 s). The
gap grows with the output size and with the reference count.

The H3 columns are not one weight format: the Mac runs the int8 pack and the Spark runs fp8.
The Mac is twice as fast at 1024 (20.1 s against 41.2 s), the two are level at 2048 (56.5 s
against 57.4 s), and the Spark is faster on the edit of a 2048 reference (90.4 s against
152.2 s).

Spark is faster on all twelve video rows it ran. A 768 square clip is 78.3 s against 114.9 s,
and a 1920 by 1088 clip is 413.9 s against 550.1 s. The Spark also holds its figure as keyframes
are added, 85.5 s at one and 88.5 s at eight, where the Mac grows from 112.8 s to 172.3 s.

The Fast mode row reads `rejected` on Spark because `ltx_2_5` declares no Fast mode, and the
gateway refuses the request with that reason. The Mac ran 121 frames in 108.8 s; the same 121
frames without Fast mode took 139.0 s.

Drama-3 generation is faster on the Mac: 50 words in 2.0 s against 8.1 s, and 1000 words in
47.3 s against 105.3 s. The 800-word request reached the token limit on the Mac and failed,
where the Spark completed it in 434.2 s. That is the `max_tokens` limit recorded in the earlier
Drama rows, not a machine fault.

YuE2 is mixed. The Mac is three times faster on a ten-second cover (64.5 s against 199.4 s) and
faster on a long song and on an instrumental, and the two are level on the short song (118.9 s
against 115.3 s).

The Spark memory column is the transient pressure of one job, not a model footprint. Most rows
read near zero because the model stays resident between cases. The large ones follow the work
size: 20.19 GiB at 1920 by 1088, 9.06 GiB at 1280 by 704, 9.1 GiB for ten references, and
8.76 GiB for eight.

This campaign did not repeat the out-of-memory failures recorded in the earlier image pass. The
H3 cases ran in the same studio after the Qwen cases, and both succeeded. The studio still
leaves its engine children alive after it exits; that fault was observed here and is not fixed.

The Mac completes the 1344 edit in 86.7 s. Source 1 recorded that request as a failure at the
expected memory limit. The engine code changed between the two sources; this run changed neither
the engine nor the page.

## Apple M5 Pro

The Mac has 64 GiB of memory. Image requests use seed 7. Other requests use the seed stated in their fixture.
FLUX.3 and H3-Image load their image engines per call. A warm filesystem cache does not mean their weights stay resident.
Mac Qwen Turbo at 1344 edit resolution hit its expected memory limit. The ten-reference Turbo output lost the pear; base Qwen changed composition with four, eight, and ten references.
The LTX-2.3 previews had dark last frames. Krea reference outputs showed haze. FLUX.2 generation with a reference did not show a distinct pear.

The figures below come from one office Apple M5 Pro with 64 GiB. The Mac estimate catalog answers only when the host reports `Apple M5 Pro` and 64 GiB. The catalog reads the SoC with `sysctl -n machdep.cpu.brand_string`. On another Apple Silicon Mac the estimate is absent, and admission marks the request `unmeasured` and runs it unchecked. The catalog does not apply the M5 Pro figures to different hardware.

Admission headroom on macOS comes from `vm_stat`: free and inactive pages at the page size `vm_stat` reports. `Pages free` already includes speculative pages, and purgeable pages sit on the resident lists, so the probe adds neither. The former probe read the `memory_pressure -Q` free percentage. That percentage counts file-backed pages as free. On 2026-12-05 it read 90 percent before and 91 after the run, while free pages fell to 1.77 GiB and swap held 6.8 GiB. The method and the backend checklist are in [Apple Silicon notes](apple-silicon.md).

### Image

Qwen uses BF16; FLUX.3 uses q8; H3-Image uses int8; Krea uses packed 8-bit weights. The shipped `studio.toml` loads Qwen Turbo at 8 bits since #209; its rows are under [Qwen Turbo with compile off](#qwen-turbo-with-compile-off-2026-12-06).
FLUX.2 uses BF16 transformer weights and an F16 text encoder. Viggle uses BF16 LoRA weights and a BF16/F32 base.

#### FLUX.3 Klein (`flux_3_klein`)

| Request | Free drop (GiB) | Peak footprint (GiB) | Time (s) | Result | Source |
| --- | --- | --- | --- | --- | --- |
| generate, size 512 × 512, reported steps 16 | 7.68 | 48.01 | 28.7 | Decoded | 1 |
| generate, size 768 × 768, reported steps 16 | 16.64 | 46.03 | 25.2 | Decoded | 1 |
| generate, size 1024 × 1024, reported steps 16 | 26.88 | 58.03 | 45.4 | Decoded | 1 |
| edit, one reference, output 1024, 16 steps | 23.04 | 62.03 | 104.9 | Decoded | 1 |
| edit, two references, output 1024, 16 steps | 40.32 | 67.03 | 204.7 | Decoded | 1 |

##### FLUX.3 Klein at the headroom drop, 2026-12-06

Office M5 Pro, 64 GiB, main 11f5a11a, eight-bit weights, a fresh studio per run, the memory check
off, 16 steps. The drop is the fall in `vm_stat` free plus inactive pages. "Compressed" is the
growth of the compressor during the run. A reference is 1024 × 1024 unless the row says otherwise.

| Request | Drop (GiB) | Lowest headroom (GiB) | Compressed (GiB) | Time (s) | Estimate (GiB) |
| --- | --- | --- | --- | --- | --- |
| generate 512 | 21.44, 21.89 | 25.1 | 0.0 | 10.8 | 23.5 |
| generate 512, 50 steps | 21.02 | 28.1 | 0.0 | 24.4 | 23.5 |
| generate 768 | 27.04, 28.59 | 19.8 | 0.1 | 19.3 | 30.2 |
| generate 1024 | 34.99, 37.63 | 11.9 | 27.4, 0.6 | 36.6 | none |
| generate 1024, memory check on | 37.66 | 14.5 | 23.1 | 34.5 | none |
| edit 512, one reference | 26.63, 26.45 | 22.4 | 0.4 | 45.2 | 28.3 |
| edit 1024, one reference | 33.61, 33.60 | 14.8 | 0.1 | 83.5 | none |
| edit 1024, one reference, memory check on | 38.40 | 10.2 | 29.8 | 86.0 | none |
| edit 512, two references | 28.72, 30.65 | 19.8 | 11.7, 5.2 | 94.2 | none |
| edit 1024, two references | 42.51, 42.35 | 8.3 | 35.4 | 148.3 | none |
| edit 1024, one 4032 × 3024 reference | 46.46, 46.68 | 7.4 | 36.6, 36.9 | 293.0 | none |

A generate takes the stair of its output area: 23.5 GiB up to 512 × 512 and 30.2 up to
768 × 768. One reference takes 28.3 GiB up to 512 × 512. A reference in Generate takes the same
figure, because the engine then runs its edit variant. At 1 MP three of five runs compressed
memory heavily, and an edit with the memory check on dropped 38.40 GiB, above its two clean
33.6 GiB runs. That drop is not stable enough for a bound, so a larger output has no estimate
and runs unmeasured, as before. The rows with two references or the large input also
compressed heavily and read low, so those requests have no estimate. The steps did not move the
peak.

#### Qwen-Image-2.1 (`qwen_image_2_1`)

| Request | Free drop (GiB) | Peak footprint (GiB) | Time (s) | Result | Source |
| --- | --- | --- | --- | --- | --- |
| edit, size 1024, 10 refs, reported steps 40 | 32.64 | 72.01 | 651.4 | Succeeded (decoded; composition changed) | 1 |
| edit, size 1024, 2 refs, reported steps 40 | 2.35 | 61.01 | 258.2 | Decoded | 1 |
| edit, size 1024, 4 refs, reported steps 40 | 8.32 | 59.01 | 339.7 | Succeeded (decoded; composition changed) | 1 |
| edit, size 1024, 8 refs, reported steps 40 | 36.48 | 68.01 | 550.2 | Succeeded (decoded; composition changed) | 1 |
| edit, size 1024, 4 refs, reported steps 40, total=1, first reference only | 10.88 | 55.01 | 216.7 | Decoded | 1 |
| edit, size 1024, 1 ref, mask, reported steps 40 | 10.88 | 55.01 | 249.1 | Decoded | 1 |
| edit, size 1024, 1 ref, input 1600 × 900, reported steps 40 | 12.16 | 53.01 | 224.9 | Decoded | 1 |
| edit, size 1024, 1 ref, input 2048 × 2048, reported steps 40 | 13.44 | 60.01 | 216.9 | Decoded | 1 |
| edit, size 1024, 1 ref, input 4032 × 3024, reported steps 40 | 17.92 | 59.01 | 226.0 | Decoded | 1 |
| edit, size 1024, 1 ref, input 512 × 512, reported steps 40 | 4.48 | 60.01 | 223.9 | Decoded | 1 |
| edit, size 1024, 1 ref, reported steps 40 | 10.88 | 58.01 | 219.0 | Decoded | 1 |
| edit, size 1344, 1 ref, reported steps 40 | 16.64 | 69.01 | 460.7 | Decoded | 1 |
| edit, size 512, 1 ref, reported steps 40 | 34.56 | 51.01 | 48.5 | Decoded | 1 |
| edit, size 768, 1 ref, reported steps 40 | 30.08 | 56.01 | 104.4 | Decoded | 1 |
| generate, size 1024 × 1024, reported steps 40 | 21.76 | 50.01 | 158.4 | Decoded | 1 |
| generate, size 1328 × 1328, reported steps 40 | 23.04 | 48.01 | 295.5 | Decoded | 1 |
| generate, size 512 × 512, reported steps 40 | 26.24 | 44.01 | 33.5 | Decoded | 1 |
| generate, size 768 × 768, reported steps 40 | 24.96 | 47.01 | 79.8 | Decoded | 1 |

#### Qwen-Image-2.1 Turbo (`qwen_image_2_1_turbo`)

| Request | Free drop (GiB) | Peak footprint (GiB) | Time (s) | Result | Source |
| --- | --- | --- | --- | --- | --- |
| edit, size 1024, 10 refs, reported steps 8 | 42.45 | 68.01 | 460.8 | Succeeded (decoded; pear missing) | 1 |
| edit, size 1024, 2 refs, reported steps 8 | 42.03 | 50.01 | 55.5 | Decoded | 1 |
| edit, size 1024, 4 refs, reported steps 8 | 39.68 | 54.01 | 75.8 | Decoded | 1 |
| edit, size 1024, 8 refs, reported steps 8 | 41.17 | 62.01 | 337.2 | Decoded | 1 |
| edit, size 1024, 4 refs, reported steps 8, total=1, first reference only | 36.05 | 50.01 | 47.4 | Decoded | 1 |
| edit, size 1024, 1 ref, mask, reported steps 8 | 37.33 | 50.01 | 62.6 | Decoded | 1 |
| edit, size 1024, 1 ref, input 1600 × 900, reported steps 8 | 35.84 | 50.01 | 56.5 | Decoded | 1 |
| edit, size 1024, 1 ref, input 2048 × 2048, reported steps 8 | 36.05 | 50.01 | 49.4 | Decoded | 1 |
| edit, size 1024, 1 ref, input 4032 × 3024, reported steps 8 | 36.69 | 50.01 | 55.6 | Decoded | 1 |
| edit, size 1024, 1 ref, input 512 × 512, reported steps 8 | 36.05 | 50.01 | 44.4 | Decoded | 1 |
| edit, size 1024, 1 ref, reported steps 8 | 36.05 | 50.01 | 35.3 | Decoded | 1 |
| edit, size 1344, 1 ref | 39.89 | 53.01 | 78.6 | Failed (expected limit) | 1 |
| edit, size 512, 1 ref, reported steps 8 | 45.23 | 50.01 | 12.1 | Decoded | 1 |
| edit, size 768, 1 ref, reported steps 8 | 36.05 | 50.01 | 18.1 | Decoded | 1 |
| generate, size 1024 × 1024, reported steps 8 | 46.51 | 50.01 | 23.3 | Decoded | 1 |
| generate, size 1328 × 1328, reported steps 8 | 45.87 | 50.01 | 45.5 | Decoded | 1 |
| generate, size 512 × 512, reported steps 8 | 26.03 | 31.01 | 5.2 | Decoded | 1 |
| generate, size 768 × 768, reported steps 8 | 33.49 | 40.01 | 12.2 | Decoded | 1 |

##### Qwen Turbo at the headroom drop, 2026-12-06

`quantize = 8` quantizes the bf16 card as it loads; the bf16 rows are marked. Office M5 Pro, 64 GiB, main 40af6a05, a fresh
studio per case, the memory check off. The drop is the fall in `vm_stat` free plus inactive pages,
the figure admission reads. Two runs per case.

| Request | Drop (GiB) | Lowest headroom (GiB) | Time (s) | Estimate (GiB) |
| --- | --- | --- | --- | --- |
| generate 512 | 21.81, 24.17 | 21.5 | 10.3 | 25.9 |
| generate 768 | 29.84, 32.40 | 13.4 | 16.3 | 36.5 |
| generate 960 x 640 | 34.46, 34.62, 34.84 (check on) | 11.7 | 17.0 | 36.5 |
| bf16 generate 512 | 29.60, 29.63 | 18.3 | 9.8 | 31.2 (was 31.0) |
| bf16 generate 768 | 37.06, 37.55 | 10.2 | 15.3 | 41.7 |
| bf16 generate 960 x 640 | 38.83, 40.11 | 8.5 | 16.8 | 41.7 |
| generate 1024 | 37.26, 45.50 | 5.5 | 28.0 | 52.0 (bf16) |
| generate 1328 | 47.37, 48.55 | 1.6 | 50.6 | 52.0 (bf16) |
| edit 512, 1 reference | 36.58, 36.15 | 16.0 | 12.3 | 38.3 |
| edit 512, 3 references | 40.21, 39.60 | 12.2 | 15.5 | 41.94 |
| edit 512, 6 references | 43.24, 43.79 | 7.1 | 20.3 | 47.4 |
| edit 768, 1 reference | 47.15, 46.81 | 3.8 | 22.4 | 51.72 (bf16) |
| edit 1024, 1 reference | 48.63, 49.25 | 1.8 | 41.1 | 52.02 (bf16) |
| edit 1024, 3 references | 50.72, 50.64 | 2.0 | 62.9 | 55.86 (bf16) |
| edit 1024, 6 references | 50.56, 51.05 | 2.1 | 98.0 | 61.62 (bf16) |
| edit match, one 2048 x 1536 reference | 50.86, 49.92 | 2.4 | 75.6 | 56.0 (bf16) |

From 1024 generate and 768 edit the run filled the machine and memory was compressed, so those
drops read low. Those requests keep the bf16 bound, and so does a 512 edit with more than six
references or a mask. A generate above the 0.6 MP tier, whose largest size is 960 x 640, takes
the bf16 large step, 52.0 GiB. The bf16 generate used to take 31.0 GiB up to 1 MP; its 768 and
960 x 640 rows read up to 40.11, so the 0.6 MP tier now takes 41.7 and the sizes above it 52.0.
The 512 step rises to 31.2 GiB, so it stays more than 1.5 GiB above its 29.63 row.
A LoRA or another quantization still has no estimate. At 512 the 8-bit images matched bf16 by eye: PSNR 44.75 dB for generate and 42.57 dB
for an edit.

##### Qwen Turbo edit without its text encoder, 2026-12-06

The edit used to keep its Qwen3-VL text encoder, about 15 GB, through the loop and the decode. It
now drops it before the loop, as the generate does, and loads it again for a new instruction or
reference. A 512 edit with one reference, in process: peak MLX memory 31.92 GB before, 17.19 GB
after, the same image bytes, 11.6 s both. Through the studio, check off, the same four edits on
main and on the change gave the same image bytes and the same times (12.2 s cold, 7.1 to 8.2 s
warm); a new instruction or reference costs no measurable time to load the encoder again.

bf16, office M5 Pro, 64 GiB, a fresh studio per case. Two runs with the check off, then one with
it on:

| Request | Drop (GiB) | Lowest headroom (GiB) | Time (s) | Estimate (GiB) |
| --- | --- | --- | --- | --- |
| edit 512, 1 reference | 25.79, 27.12, 26.34 | 22.8 | 12.3 | 28.7 (was 51.51) |
| edit 512, 3 references | 27.50, 27.07, 26.94 | 21.3 | 14.4 | 29.42 (was 55.35) |
| edit 512, 6 references | 28.15, 28.75, 28.98 | 19.4 | 19.8 | 30.5 (was 61.11) |
| edit 768, 1 reference | 33.65, 34.02, 33.63 | 14.6 | 22.4 | 35.6 (was 51.72) |
| edit 1024, 1 reference | 44.57 | 3.96 | 40.6 | 52.02, unchanged |
| edit 1024, 3 references | 49.05 | 2.80 | 61.0 | 55.86, unchanged |

With the check on, the four smaller edits were admitted and the 1024 edit was refused before it
loaded. A 512 edit now needs 28.7 + 8 GiB and fits beside the about 46 GiB an idle 64 GiB Mac has
free; before, it needed 59.5 and never fitted. The 1024 rows filled the machine, with memory
compressed and under 4 GiB left, so they read low; the grid stopped after the 2.80 GiB row, and
the larger edits keep the earlier line. The 8-bit edit figures above predate the change; the
next section replaces them.

##### Qwen Turbo with compile off, 2026-12-06

The generate loop now runs with MLX compile off. The compiled transformer kept MLX memory that a
release never freed. On main, a release after each 512 generate or edit left 1.47 GiB of MLX
memory active. With compile off it left under 1 KB. Earlier runs had kept up to 9.87 GiB, enough
to refuse the next edit. The generated pixels change by a PSNR of 46 to 48 dB, and the edit's
are unchanged. Office M5 Pro, 64 GiB, a fresh studio per case, the check off, two runs per case.
The drop reads about 1 GiB higher with more memory free at the submit, which was 47 to 54 GiB
here, so each estimate covers its higher row.

| Request | Drop (GiB) | Lowest headroom (GiB) | Time (s) | Estimate (GiB) |
| --- | --- | --- | --- | --- |
| generate 512 | 23.24, 24.62 | 21.7 | 9.2, 11.2 | 26.3 (was 25.9) |
| generate 768 | 31.63, 32.03 | 13.8 | 16.3, 17.4 | 35.2 (was 36.5) |
| generate 960 x 640 | 33.09, 33.55 | 12.45 | 17.3, 18.3 | 35.2 (was 36.5) |
| generate 1024 | 38.86, 41.16 | 6.6 | 29.5, 29.4 | 52.0 (bf16), unchanged |
| edit 512, 1 reference | 22.44, 20.19 | 27.75 | 12.3, 12.3 | 24.5 (was 38.3) |
| edit 512, 3 references | 21.09, 21.37 | 26.56 | 14.4, 14.4 | 24.5 (was 41.94) |
| edit 512, 6 references | 22.79, 22.85 | 24.84 | 19.8, 19.8 | 24.5 (was 47.4) |
| edit 768, 1 reference | 27.40, 27.11, 27.49 | 20.3 | 22.4 to 23.6 | 29.1 (was 51.72) |
| edit 1024, 1 reference | 43.18, 42.32 | 10.2 | 40.6, 39.6 | 44.8 (was 52.02) |
| edit 768, 3 references | 47.31 | 0.36 | 33.7 | 31.2 from 2026-12-08, see below |
| bf16 generate 512 | 29.77, 30.95 | 20.5 | 10.2, 10.3 | 32.5 (was 31.2) |
| bf16 generate 768 | 38.13, 38.26 | 12.1 | 15.3, 15.3 | 41.7 |
| bf16 generate 960 x 640 | 40.04, 40.13 | 10.2 | 17.4, 17.4 | 41.7 |
| bf16 generate 1024 | 45.52, 46.35 | 4.0 | 27.3, 27.4 | 52.0 |
| bf16 edit 512, 1 reference | 28.06, 25.94 | 25.0 | 12.3, 12.4 | 29.6 (was 28.7) |
| bf16 edit 512, 3 references | 27.11, 28.04 | 22.9 | 14.4, 14.4 | 30.06 (was 29.42) |
| bf16 edit 512, 6 references | 28.77, 29.24 | 20.8 | 19.8, 19.6 | 30.75 (was 30.5) |
| bf16 edit 768, 1 reference | 33.63, 33.87 | 16.7 | 21.4, 22.4 | 35.6 |

The 8-bit edit estimates fell by 14 to 23 GiB: the edit drops its text encoder before the loop, as
the bf16 edit does. The 1024 generate left 6.6 GiB, under the 7 GiB of a clean row, and an earlier
run read 45.50, so it keeps the bf16 step. The 768 edit with three references filled the machine, so the grid stopped there, and it
and every larger edit keep the bf16 line. The times stay within 7% of the rows above.

Remeasured on 2026-12-08, main 71b3bbab, the same way. Each edit ran cold after a release, with
43 to 48 GiB free at the submit:

| Request | Drop (GiB) | Lowest headroom (GiB) | Time (s) | Estimate (GiB) |
| --- | --- | --- | --- | --- |
| edit 768, 2 references | 27.76, 28.41 | 14.76 | 23.0, 23.9 | 31.2 (was 53.64, bf16 line) |
| edit 768, 3 references | 29.62, 28.77 | 15.23 | 29.1, 28.8 | 31.2 (was 55.56, bf16 line) |
| edit 1024, 1 reference | 36.03 | 7.02 | 40.2 | 44.8, unchanged |
| generate 1024 | 41.16, 42.99 | 5.41 | 29.6, 27.8 | 52.0 (bf16), unchanged |

The 768 edit with up to three references now has a tier from its two clean rows. The 47.31 of
2026-12-06 does not match the studio's own memory. Its MLX high-water mark was 14.18 GB, against 15.04 and
15.30 here, and its process footprint peaked at 20.13 GiB. During that 34 s run the machine's
compressed memory rose by 31.5 GiB and swap by 13.2 GB, so another process took the rest. The
inputs match except the references: 1024 square then, as in its sibling cases, and 512 now. The
engine resizes each to the output first. Generate 1024 again left under the 7 GiB of a clean row, so it keeps the bf16
step. A 768 edit with more than three references keeps the line.

A mask edit was measured on 2026-12-09, main 06fef5d8, the same way: a fresh studio per run, the
check off, 8 steps, seed 7, a square picture and a mask of its size, with 47.5 to 48.0 GiB free at
the submit. Before this, every 8-bit mask edit took the bf16 line, 53.4 GiB at 512, so a 64 GiB Mac
with the check on refused it.

| Request | Drop (GiB) | Lowest headroom (GiB) | Time (s) | Estimate (GiB) |
| --- | --- | --- | --- | --- |
| mask edit 512, picture and mask | 20.03, 20.59, 20.80 | 27.04 | 13.8, 12.7, 12.8 | 24.5 (was 53.43, bf16 line) |
| mask edit 768, picture and mask | 28.91, 28.58, 28.64 | 19.07 | 27.0, 24.8, 25.4 | 31.2 (was 53.64, bf16 line) |

Each sits under the tier of an edit without a mask at its size, so the two take those tiers. A mask
edit above 768 or with more than one picture keeps the line.

#### Krea 2 Turbo (`krea_2`)

| Request | Free drop (GiB) | Peak footprint (GiB) | Time (s) | Result | Source |
| --- | --- | --- | --- | --- | --- |
| generate, text, requested 512, output 512 × 512, 8 steps | 18.56 | 33.01 | 19.195 | Decoded | 3 |
| generate, text, requested 768, output 768 × 768, 8 steps | 24.96 | 50.01 | 41.384 | Decoded | 3 |
| generate, text, requested 1024, output 1024 × 1024, 8 steps | 12.80 | 50.01 | 89.722 | Decoded | 3 |
| generate, one reference, input 512 × 512, output 1024 × 1024, 8 steps | 31.36 | 50.01 | 64.549 | Succeeded (decoded; haze) | 3 |
| generate, one reference, input 1024 × 1024, output 1024 × 1024, 8 steps | 30.72 | 50.01 | 60.550 | Succeeded (decoded; haze) | 3 |
| generate, one reference, input 2048 × 2048, output 1024 × 1024, 8 steps | 30.72 | 50.01 | 56.513 | Succeeded (decoded; haze) | 3 |
| generate, one reference, input 1600 × 900, output 1360 × 768, 8 steps | 31.36 | 50.01 | 56.482 | Succeeded (decoded; haze) | 3 |
| generate, one reference, input 4032 × 3024, output 1184 × 880, 8 steps | 30.72 | 50.01 | 56.587 | Succeeded (decoded; haze) | 3 |

#### FLUX.2 Klein (`flux_2_klein`)

| Request | Free drop (GiB) | Peak footprint (GiB) | Time (s) | Result | Source |
| --- | --- | --- | --- | --- | --- |
| generate, text, requested 512, output 512 × 512, 25 steps | 19.20 | 32.01 | 68.502 | Decoded | 3 |
| generate, text, requested 768, output 768 × 768, 25 steps | 26.88 | 41.01 | 136.441 | Decoded | 3 |
| generate, text, requested 1024, output 1024 × 1024, 25 steps | 42.24 | 49.01 | 243.688 | Decoded | 3 |
| generate, match, input 1600 × 900, output 1360 × 768, 25 steps | 29.44 | 50.01 | 243.306 | Succeeded (decoded; no distinct pear) | 3 |
| edit, one reference, requested 1024, output 1024 × 1024, 25 steps | 34.56 | 50.01 | 545.355 | Decoded | 3 |
| edit, four references, requested 1024, output 1024 × 1024, 25 steps | 35.84 | 50.01 | 1955.587 | Decoded | 3 |
| edit, one reference, input 512 × 512, output 1024 × 1024, 25 steps | 39.04 | 50.01 | 321.420 | Decoded | 3 |
| edit, one reference, input 2048 × 2048, output 1024 × 1024, 25 steps | 32.64 | 49.01 | 547.812 | Decoded | 3 |
| edit, one reference, input 4032 × 3024, output 1184 × 880, 25 steps | 32.00 | 50.01 | 547.747 | Decoded | 3 |

#### Viggle Turbo (`viggle_turbo`)

The studio no longer includes this model. Its measurements stay as a record.

| Request | Free drop (GiB) | Peak footprint (GiB) | Time (s) | Result | Source |
| --- | --- | --- | --- | --- | --- |
| generate, text, requested 512, output 512 × 512, 6 steps | 27.09 | 34.01 | 6.214 | Decoded | 3 |
| generate, text, requested 1024, output 1024 × 1024, 6 steps | 30.08 | 50.01 | 27.445 | Decoded | 3 |
| edit, one reference, match, output 1024 × 1024, 6 steps | 37.12 | 50.01 | 50.608 | Decoded | 3 |
| edit, one reference, requested 1024, output 1024 × 1024, 6 steps | 5.76 | 50.01 | 44.374 | Decoded | 3 |

#### MiniMax H3-Image (`minimax_h3_image`)

The native-size study uses seed 7 and six steps. The 1024-square generate and edit rows are medians of three runs; other rows use one request. Peak RSS is the largest sampled process-tree resident memory.

| Request | Peak RSS (GiB) | Time (s) | Result | Source |
| --- | ---: | ---: | --- | --- |
| generate 1024x576 | 18.87 | 17.13 | Decoded 1024 × 576 | 4 |
| generate 1024x1024 | 18.89 | 16.75 | Decoded 1024 × 1024 (3 runs) | 5 |
| generate 2048x2048 | 18.89 | 48.37 | Decoded 2048 × 2048 | 4 |
| edit 1024x576 | 18.99 | 36.33 | Decoded 1024 × 576 | 4 |
| edit 1024x1024 | 18.94 | 40.00 | Decoded 1024 × 1024 (3 runs) | 5 |
| edit 2048x2048 | 18.95 | 81.69 | Decoded 2048 × 2048 | 4 |
| edit Match 1600x900 | 18.98 | 67.52 | Decoded 1600 × 900 | 4 |
| edit 4 references 1024x1024 | 1.40 | 136.17 | Decoded 1024 × 1024 | 4 |

### Video

LTX-2.5 and H3 use q8 packs. The LTX-2.3 pack uses 8-bit transformer blocks.
The LTX-2.5 audio-conditioned request uses 33 native steps. Text-only requests use 11.

#### LTX-2.5 (`ltx_2_5`)

| Request | Free drop (GiB) | Peak footprint (GiB) | Time (s) | Result | Source |
| --- | --- | --- | --- | --- | --- |
| generate, 768 × 768, 97 frames, 1 keyframe, no enhance | 15.36 | 28.08 | 155.3 | Decoded | 3 |
| generate, 768 × 768, 97 frames, 2 keyframes, no enhance | 16.64 | 29.07 | 168.4 | Decoded | 3 |
| generate, 768 × 768, 97 frames, 4 keyframes, no enhance | 15.36 | 29.07 | 192.6 | Decoded | 3 |
| generate, 768 × 768, 97 frames, 8 keyframes, no enhance | 16.00 | 32.07 | 247.1 | Decoded | 3 |
| generate, 768 × 768, 97 frames, no enhance, audio track | 16.00 | 37.07 | 866.6 | Decoded | 3 |
| generate, 768 × 768, 121 frames, fast mode | 19.20 | 24.06 | 142.2 | Decoded | 3 |
| generate, 768 × 768, 121 frames | 15.36 | 24.07 | 192.6 | Decoded | 3 |
| generate, 768 × 768, 25 frames | 16.00 | 23.07 | 53.4 | Decoded | 3 |
| generate, 768 × 768, 49 frames | 15.36 | 24.07 | 82.7 | Decoded | 3 |
| generate, 768 × 768, 97 frames, no enhance | 14.08 | 24.07 | 153.2 | Decoded | 3 |
| generate, 1280 × 704, 97 frames | 17.07 | 26.06 | 200.7 | Decoded | 3 |
| generate, 1920 × 1088, 97 frames | 12.37 | 32.06 | 723.4 | Decoded | 3 |
| generate, 384 × 384, 25 frames | 21.97 | 23.09 | 28.2 | Decoded | 3 |
| generate, 768 × 768, 97 frames | 17.28 | 24.06 | 115.0 | Decoded | 3 |

Measured again on 2026-12-03 at `21db45c8`, through the studio API on port 8765, each case from
released models. The peak is the process tree's `phys_footprint` less the 13 GiB the idle
studio process held before it.

| Request | Peak above idle (GiB) | Time (s) | Swap-outs |
| --- | --- | --- | --- |
| generate, 768 × 448, 121 frames | 24.0 | 95.7 | 0 |
| generate, 768 × 448, 97 frames, 1 keyframe | 26.0 | 87.8 | 1,104 |

The estimate covered up to 121 frames then; it now covers 361 (see "LTX-2.5 Generate past 121
frames" below). Keyframes add 8 GiB, the largest rise in the table above, and only up to
768 × 768 × 97.

#### MiniMax H3 video (`minimax_h3`)

| Request | Free drop (GiB) | Peak footprint (GiB) | Time (s) | Result | Source |
| --- | --- | --- | --- | --- | --- |
| generate, 512 × 288, 73 frames, 24 fps | 33.28 | 33.11 | 106.9 | Decoded | 3 |
| generate, 1024 × 576, 175 frames, 24 fps | 32.00 | 33.05 | 1653.8 | Decoded | 3 |

The Base time estimate is fitted to eight of these text runs; 768 × 448 at 175 frames stayed
out as a check. They ran through the Studio API at `bc695b7f`, seed 42, one run each with the GPU to
itself: 1024 × 576 at 175 frames on 2026-12-08, the rest on 2026-12-07. The first run started
with 38.1 GiB free, against 41.4 to 48.1 GiB for the rest, so its free drop reads smaller:

| Request | Free drop (GiB) | Peak footprint (GiB) | Time (s) | Result |
| --- | --- | --- | --- | --- |
| generate, 512 × 288, 73 frames | 27.52 | 33.08 | 78.0 | Decoded |
| generate, 512 × 512, 124 frames | 31.92 | 33.06 | 239.6 | Decoded |
| generate, 768 × 448, 124 frames | 28.37 | 33.06 | 323.4 | Decoded |
| generate, 768 × 448, 175 frames | 30.38 | 33.06 | 517.0 | Decoded |
| generate, 1024 × 576, 124 frames | 29.79 | 33.06 | 699.8 | Decoded |
| generate, 1024 × 576, 175 frames | 35.54 | 33.06 | 1172.5 | Decoded |
| generate, 512 × 288, 73 frames, Fast mode | 31.19 | 33.06 | 51.8 | Decoded |
| generate, 768 × 448, 124 frames, Fast mode | 31.35 | 33.06 | 177.1 | Decoded |
| generate, 1024 × 576, 124 frames, Fast mode | 28.53 | 33.06 | 369.6 | Decoded |

HyperFlow H3 Flash (`minimax_h3_flash`) ran on the clean host on 2026-12-05: generate 1024 × 576,
175 frames, 24 fps, seed 7. Free drop 31.0 GiB, peak RSS 25.9 GiB, 823.4 s, and a decoded 7.29 s
clip at 1024 × 576. The 35.6 GiB estimate covers it.

Pictures were measured on 2026-11-24 through the Studio operations API, from commit `6a9f2a0`, warm:
512 × 288, 73 frames, seed 7. Peak memory was not sampled on this path. A scratch copy of the worker
on the same day read 33.1 GiB with two pictures, against 33.0 GiB for text.

| Request | Time (s) | Result |
| --- | --- | --- |
| generate, two pictures | 103.5 | Decoded |
| generate, a first frame and one picture | 99.3 | Decoded |

Extend and video to audio were measured on 2026-12-08 through the worker's own protocol, not the
Studio API, because no gateway took a source clip yet: one request on stdin, the MP4 on stdout,
seed 42, one run at a time with the GPU to itself. The engine ran one window of 73 frames, or two
where the clip needed them. The peak is the worker's `phys_footprint`, sampled once a second.

| Request | Peak footprint (GiB) | Time (s) | Result |
| --- | --- | --- | --- |
| extend a 73-frame 512 × 288 source by 72 frames | 39.62 | 105.8 | Decoded |
| extend the same source by 72 frames, Flash | 39.62 | 80.7 | Decoded |
| extend a 91-frame 30 fps 512 × 288 source by 72 frames | 39.61 | 104.5 | Decoded |
| extend by 72 frames with an ending frame | 39.61 | 116.9 | Decoded |
| extend by 144 frames, two windows | 39.74 | 208.9 | Decoded |
| extend a 145-frame source by 72 frames | 39.65 | 101.9 | Decoded |
| video to audio, 73-frame 512 × 288 source | 40.12 | 109.8 | Decoded |
| video to audio, the same source, Flash | 40.12 | 88.1 | Decoded |
| video to audio, 124-frame 768 × 448 source, two windows | 41.48 | 487.9 | Decoded |
| a source that ffprobe cannot read | 0.03 | 1.1 | Refused |

The same modes ran through the Studio API on 2026-12-08 at `62032efc`, Base, seed 42, 73-frame
sources, one run at a time with the GPU to itself. The memory check was off. The peak is the
`phys_footprint` of the studio's process tree. The estimate charges each mode its 1280 × 704 peak
plus 1 GiB, because a request names no size: 41.5 GiB for an extend and 44.6 GiB for video to audio.

| Request | Free drop (GiB) | Peak footprint (GiB) | Time (s) | Result |
| --- | --- | --- | --- | --- |
| extend a 512 × 288 source by 73 frames, private key | 31.17 | 38.48 | 148.6 | Decoded, 148 frames |
| extend a 768 × 448 source by 73 frames | 38.52 | 39.82 | 336.8 | Decoded, 148 frames |
| extend a 1280 × 704 source by 73 frames | 27.07 | 40.44 | 1272.7 | Decoded, 148 frames |
| video to audio, 512 × 288 source | 33.31 | 40.12 | 116.5 | Decoded, 73 frames |
| video to audio, 1280 × 704 source | 37.16 | 43.52 | 894.2 | Decoded, 73 frames |
| video to audio, 512 × 288, cancelled at step 2 | 37.56 | 40.12 | 63.0 | Stopped 1.08 s after the cancel |

The source clip held 73 packets but decoded to 75 frames, so an extend by 73 delivered 148. The
1280 × 704 extend started with 33.5 GiB free, so its free drop reads smaller than its need.

Reference clips and sounds ran through the Studio API on 2026-12-11 at `8273a307`, Base, seed 42,
512 × 288, one run at a time, every run cold: the worker starts for each run. The peak is the
`phys_footprint` of the studio's process tree. Free before and the floor are free plus inactive
pages, the measure admission reads. OrbStack held about 15 GB throughout. A clip is 512 × 288; one
of 3.04 s goes with 73 frames, one of 5.04 s with 124. A picture is 832 × 480, except 910 × 512 in
the first row. A sound is 8.0 s, and the run reads it up to the clip's length.

| Request | Peak footprint (GiB) | Floor (GiB) | Free before (GiB) | Time (s) | Result |
| --- | --- | --- | --- | --- | --- |
| generate, 73 frames, text only | 33.06 | 19.16 | 46.89 | 78.6 | Decoded |
| generate, 124 frames, one picture | 33.04 | 17.41 | 46.65 | 156.7 | Decoded |
| generate, 73 frames, one clip | 40.26 | 6.96 | 45.27 | 193.4 | Decoded |
| generate, 73 frames, two clips | 40.35 | 6.52 | 47.04 | 327.2 | Decoded |
| generate, 73 frames, three clips | 40.47 | 6.45 | 45.75 | 484.8 | Decoded |
| generate, 73 frames, two keyframes and a clip | 40.17 | 7.14 | 45.80 | 208.9 | Decoded |
| generate, 73 frames, a clip and a drive track | 40.26 | 6.89 | 45.58 | 188.4 | Decoded |
| generate, 124 frames, one clip with its sound | 40.56 | 6.88 | 45.90 | 330.1 | Decoded |
| generate, 124 frames, a clip and a sound | 40.56 | 6.78 | 46.16 | 330.1 | Decoded |
| generate, 124 frames, a picture and a sound | 28.07 | 19.74 | 48.39 | 162.1 | Decoded |
| generate, 124 frames, a picture and two sounds | 28.10 | 17.34 | 45.51 | 172.2 | Decoded |
| generate, 124 frames, a picture and three sounds | 28.04 | 15.92 | 43.28 | 182.5 | Decoded |
| generate, 73 frames, a picture and a clip | 45.66 | 3.50 | 44.81 | 215.0 | Decoded |
| generate, 124 frames, a picture and a clip | 45.96 | 3.35 | 46.63 | 344.1 | Decoded |
| generate, 124 frames, a picture, a clip and a sound | 45.96 | 3.46 | 47.12 | 358.1 | Decoded |
| generate, 124 frames, two keyframes, a picture, a clip and a sound | 45.98 | 3.08 | 45.03 | 381.4 | Decoded |
| generate, 124 frames, 6 pictures, 3 clips and 3 sounds | 46.57 | 2.94 | 41.62 | 1002.0 | Decoded |
| generate, 124 frames, 4 pictures, 2 clips and 2 sounds | 46.37 | 3.39 | 44.41 | 654.9 | Decoded |
| edit a 5.17 s source, 124 frames, a picture, a clip and a sound | 46.64 | 3.04 | 43.87 | 657.8 | Decoded |

HyperFlow H3 Flash (`minimax_h3_flash`) ran the same requests on the same day and tree. With a
clip its footprint matches Base's within 0.1 GiB, and so does a picture with sounds. Text alone
peaks 7.1 GiB under Base, and one picture alone 5.0 GiB under.

| Request | Peak footprint (GiB) | Floor (GiB) | Free before (GiB) | Time (s) | Result |
| --- | --- | --- | --- | --- | --- |
| generate, 73 frames, text only | 25.95 | 20.49 | 46.53 | 56.9 | Decoded |
| generate, 124 frames, one picture | 28.06 | 17.22 | 45.66 | 118.6 | Decoded |
| generate, 73 frames, one clip | 40.26 | 6.81 | 46.59 | 150.8 | Decoded |
| generate, 73 frames, two clips | 40.35 | 7.02 | 48.48 | 260.2 | Decoded |
| generate, 73 frames, three clips | 40.47 | 7.17 | 47.25 | 382.4 | Decoded |
| generate, 73 frames, two keyframes and a clip | 40.17 | 7.22 | 47.07 | 167.7 | Decoded |
| generate, 73 frames, a clip and a drive track | 40.26 | 7.27 | 47.26 | 153.0 | Decoded |
| generate, 124 frames, one clip with its sound | 40.56 | 6.41 | 45.96 | 259.1 | Decoded |
| generate, 124 frames, a clip and a sound | 40.56 | 6.26 | 45.37 | 266.1 | Decoded |
| generate, 124 frames, a picture and a sound | 28.07 | 18.83 | 47.93 | 124.9 | Decoded |
| generate, 124 frames, a picture and two sounds | 28.09 | 19.06 | 47.21 | 132.5 | Decoded |
| generate, 124 frames, a picture and three sounds | 28.05 | 16.35 | 44.20 | 141.1 | Decoded |
| generate, 73 frames, a picture and a clip | 45.66 | 3.61 | 45.69 | 172.7 | Decoded |
| generate, 124 frames, a picture and a clip | 45.96 | 3.27 | 48.97 | 274.8 | Decoded |
| generate, 124 frames, a picture, a clip and a sound | 45.96 | 3.05 | 46.10 | 284.4 | Decoded |
| generate, 124 frames, two keyframes, a picture, a clip and a sound | 45.98 | 3.44 | 46.92 | 301.4 | Decoded |
| generate, 124 frames, 4 pictures, 2 clips and 2 sounds | 46.38 | 3.59 | 49.16 | 513.3 | Decoded |
| edit a 5.17 s source, 124 frames, a picture, a clip and a sound | 46.55 | 3.75 | 44.48 | 517.1 | Decoded |

Flash with 6 pictures, 3 clips and 3 sounds has no row: the calibration's watchdog stops a run when
free memory falls under 3 GiB, and it stopped this one twice before the first step, at 38 s and at
about 115 s.

A Generate with a clip or a sound on the Mac names no memory figure yet, so admission does not
check it. Several of these runs took more than the free memory admission reads before the run
(46.57 GiB against 41.62 free, and 45.66 against 44.81), and finished. Any honest figure plus the
8 GiB reserve would refuse them on this machine, until admission reads the memory macOS can give
a run.

Extend, video to audio and edit ran again through the Studio API on 2026-12-10 from main
`269f72e1`, Base, Q8, seed 42, one run at a time, in one studio in the order below. The H3 child
starts and exits inside each run, so every row includes a model load. The peak is the `phys_footprint` of the studio's process
tree, sampled once a second; the floor is the lowest free memory, with OrbStack holding 15 GB.

| Request | Peak footprint (GiB) | Floor (GiB) | Time (s) | Result |
| --- | --- | --- | --- | --- |
| extend a 73-frame 512 × 288 source by 73 frames | 39.61 | 5.29 | 133.32 | Decoded |
| extend a 145-frame 512 × 288 source by 73 frames | 39.65 | 6.33 | 125.20 | Decoded |
| extend a 73-frame 1280 × 704 source by 73 frames | 40.40 | 6.53 | 1195.33 | Decoded |
| extend a 145-frame 1280 × 704 source by 73 frames | 40.59 | 6.21 | 1164.81 | Decoded |
| extend a 73-frame 704 × 1280 source by 73 frames | 40.40 | 6.42 | 1148.74 | Decoded |
| video to audio, 73-frame 512 × 288 source | 40.12 | 6.54 | 108.43 | Decoded |
| video to audio, 124-frame 512 × 288 source | 40.57 | 6.45 | 172.91 | Decoded |
| video to audio, 73-frame 1280 × 704 source | 43.53 | 5.53 | 763.79 | Decoded |
| video to audio, 124-frame 1280 × 704 source | 46.20 | 4.36 | 1737.33 | Decoded |
| edit a 73-frame 512 × 288 source | 40.15 | 6.15 | 206.76 | Decoded |
| edit a 73-frame 512 × 288 source, one picture | 45.34 | 3.17 | 214.09 | Decoded |
| edit a 73-frame 512 × 288 source, nine pictures | 45.85 | 3.07 | 494.49 | Decoded |

The first picture of an edit costs 5.2 GiB, and the next eight 0.5 GiB together.

The second block ran through the Studio API on 2026-12-11 from main `75d27bc2`, Q8, one run at a
time, every run cold. The peak, the floor and free before are read as in the table above. An
edit makes 73 frames from its source. The plan is the time estimate main `c02734dc` gives for the
request, and its difference from the run.

| Request | Model | Peak footprint (GiB) | Floor (GiB) | Free before (GiB) | Time (s) | Plan (s) | Result |
| --- | --- | --- | --- | --- | --- | --- | --- |
| video to audio, 73-frame 704 × 1280 source | Base | 43.54 | 6.20 | 45.70 | 785.8 | 990, +26.0% | Decoded |
| extend a 145-frame 1280 × 704 source by 73 frames | Flash | 40.62 | 7.24 | 48.80 | 840.5 | 850, +1.1% | Decoded |
| video to audio, 124-frame 1280 × 704 source | Flash | 46.25 | 5.31 | 45.31 | 1201.4 | 1480, +23.2% | Decoded |
| edit a 73-frame 1280 × 704 source | Flash | 43.94 | 6.59 | 46.25 | 1557.0 | 1560, +0.2% | Decoded |
| edit a 73-frame 1280 × 704 source, nine pictures | Flash | 47.16 | 3.54 | 46.49 | 2065.9 | 2070, +0.2% | Decoded |
| edit a 73-frame 1280 × 704 source | Base | 43.93 | 6.19 | 44.26 | 2062.2 | 2200, +6.7% | Decoded |
| edit a 73-frame 1280 × 704 source, nine pictures | Base | 47.15 | 3.21 | 46.48 | 2747.3 | 2760, +0.5% | Decoded |

A Base edit of a 175-frame 1280 × 704 source with nine pictures does not fit on that machine. Free
memory fell under the 3 GiB safety stop 429 s into the run, before the first step, and the run
stopped. No footprint was measured, so this doc gives none.

The Mac names no memory figure for an edit past 15,464 rows, so admission does not check these
1280 × 704 edits. The 175-frame edit is one of them: admission lets it start.

#### LTX-2.3 (`ltx_2_3`)

The studio no longer includes this model. Its measurements stay as a record.

| Request | Free drop (GiB) | Peak footprint (GiB) | Time (s) | Result | Source |
| --- | --- | --- | --- | --- | --- |
| generate, text, 768 × 768x97, 24 fps | 15.36 | 24.06 | 159.4 | Decoded (dark last-frame preview) | 3 |
| generate, one keyframe, 768 × 768x97, 24 fps | 14.72 | 34.06 | 922.6 | Decoded (dark last-frame preview) | 3 |

### Voice

Drama uses an 8-bit pack. The seed 11 request unexpectedly reached `max_tokens`. A repeat with the same input and seed failed at the same limit after 65.46 seconds. The original row retains its memory measurements. The longer requests marked as expected limits also reached that limit.

#### Drama-3 (`drama_3`)

| Request | Free drop (GiB) | Peak footprint (GiB) | Time (s) | Result | Source |
| --- | --- | --- | --- | --- | --- |
| clone, 7 words, ref 15s | 28.80 | 41.09 | 4.1 | Decoded | 3 |
| clone, 7 words, ref 5s | 28.16 | 41.06 | 4.1 | Decoded | 3 |
| generate, 83 words | 28.80 | 41.08 | 39.3 | Decoded | 3 |
| generate, 7 words | 28.16 | 41.09 | 4.0 | Decoded | 3 |
| generate, 200 words | 28.16 | 41.05 | 67.5 | Failed (expected limit) | 3 |
| generate, 800 words | 28.16 | 41.05 | 67.5 | Failed (expected limit) | 3 |
| generate, 10 words, seed 11 | 28.16 | 42.07 | 95.93 | Failed (max_tokens, unexpected) | 3 |

Drama clone takes the generate peak for references up to 15 seconds, the longest measured.

Remeasured on 2026-12-08, main 71b3bbab, a fresh studio per case, the check off, two runs each.
Every run had 27 to 37 GiB of its own memory compressed or swapped, so the drop reads low. The
footprint ledger counts those pages at full size. Swap rose in four runs, while OrbStack grew
from 19G to 32G.

| Request | Drop (GiB) | Ledger peak (GiB) | Time (s) |
| --- | --- | --- | --- |
| generate, 50 characters | 40.85, 40.66 | 40.69, 41.28 | 14.3, 14.6 |
| generate, 700 characters | 40.68, 40.59 | 41.35, 41.28 | 45.3, 45.4 |
| generate, 2,000 characters | 40.28, 35.66 | 41.52, 41.37 | 107.0, 132.7 |
| clone, 5 s reference | 41.17, 40.50 | 41.17, 41.42 | 14.0, 15.7 |
| clone, 15 s reference | 37.24, 38.12 | 42.02, 42.11 | 24.9, 29.6 |

Every row with a method, these and the 2026-11-12 drops, reads 42.24 GiB or lower. The figure
is 42.24 plus 1.5, 43.8 GiB (was 47.0), so admission needs 51.8 GiB free. The old 47.0 rested
on a coarse 44.8 GiB drop that has no rows. With 48 to 51 GiB free, a normal load on the office
Mac, a Drama-3 run is still refused with the check on.

#### AuK Flash (`auk_flash`)

Measured on 2026-12-03 at `21db45c8`, 8-bit pack, through the studio API on port 8765, one job at
a time. Each case started with every model released. The peak is the summed `phys_footprint`
of the studio's process tree, sampled once a second, less the 13 GiB the idle studio process
held before each case. Rows that swapped still count the swapped pages; a peak shorter than one
sample can be missed.

AuK split a script into calls of at most 25 seconds when these rows were taken. The Mac now splits
at 12 seconds (see "AuK on 12-second calls, 2026-12-07" below), and CUDA keeps 25 seconds (#208). The longest call and the reference
length set the peak; the number of calls does not.

| Request | Longest call (s) | Reference (s) | Peak above idle (GiB) | Swap-outs |
| --- | --- | --- | --- | --- |
| clone | 4.4 | 4.5 | 13, 15, 13 | 0 |
| clone | 4.4 | 24.5 | 16 | 0 |
| clone | 4.4 | 104.5 | 19 | 0 |
| clone | 24.4 | 4.5 | 41 | 48,036 |
| clone | 24.4 | 24.5 | 44 | 60,419 |
| clone | 24.4 | 104.5 | 48 | 173,884 |
| clone, five calls | 23.3 | 104.5 | 47 | 25,584 |
| design | 4.4 | | 24, 24, 20, 19 | up to 10,169 |
| design | 24.4 | | 41, 39, 39 | up to 515,388 |
| design, five calls | 23.3 | | 39 | 0 |

The estimate in `gateways/voice/auk_runtime/memory_estimate.py` stays above every row. Clone and
design split a script into calls of at most 12 seconds on the Mac. A seconds value makes one call
of up to 25 seconds, and the adapter refuses it for a longer script. A clone reference runs to the adapter's 120 seconds. AuK Base
uses the same estimator for clone, design and the measured 4.4-second edit.

Edit is not split. The engine runs one call, with the requested seconds or the reference length.
The 4.4-second edit with a 4.5-second reference and a short instruction measured 15.6 GiB, and
a 4-second edit 16.68 to 16.95 at the headroom drop (below). A longer edit or instruction has no
estimate until it is measured.

##### AuK Flash at an automatic length, 2026-12-12

Measured on the office M5 Pro, 64 GiB, 8-bit, through the Studio API of a studio on port 18790
at `6440d90e`, warm, seed 7, `seconds: 0`, with 8765 idle. Each script mixes English sentences
and their Chinese translations. A first design ran to warm the child; it is left out, and its
6.18 s clip is the clone reference. Each row is one run. "Speech calls" counts the calls that
speak the script; a design also makes one voice-sample call before them.

| Request | Script (characters) | Predicted length (s) | Audio (s) | Speech calls | Time (s) |
| --- | ---: | ---: | ---: | ---: | ---: |
| design | 71 | 6.16 | 6.18 | 1 | 3.60 |
| design | 328 | 29.11 | 29.54 | 3 | 10.04 |
| design | 698 | 61.03 | 62.08 | 6 | 19.28 |
| clone | 71 | 6.16 | 6.18 | 1 | 2.07 |
| clone | 328 | 29.11 | 29.54 | 3 | 8.74 |
| clone | 698 | 61.03 | 62.08 | 6 | 18.24 |

The predicted length is `chunks.estimate_seconds` over the whole script, the figure the
capability record's `speech_rate` gives the page. In these three scripts the clips ran up to
1.7% longer, by the 0.2 s gaps between calls and each call's own rounding. That is not a bound:
a last call of one or two characters still takes the 1.5 s floor, so the clip of such a script
runs up to about 1.5 s longer than the predicted length. A line through the short and the long rows
gives design 1.87 s plus 0.281 s per audio second, and clone 0.28 s plus 0.289; the middle
rows read within 0.13 s of it. Design and Clone now use these M5 Pro rates for both fixed and automatic lengths. An M1 Pro can take about four times the displayed time. Edit keeps the M1 Pro estimate.

##### AuK clone and edit refit, 2026-12-06

At `295438ba` on port 18766, with the memory check off, every model released before each case.
The figure is the drop in headroom, `vm_stat` free plus inactive pages, which is what admission
reads. The script is "The next train leaves from platform three. Please keep your ticket ready."
for the 4.4-second call; the references are cuts of one real AuK speech recording.

| Call | Reference (s) | Drops (GiB) | Compression growth (GiB) |
| --- | ---: | --- | ---: |
| 4.4 s | 4.5 | 17.51, 17.62 | 0 |
| 4.4 s | 24.5 | 23.78, 22.51 | 0 |
| 4.4 s | 44.5 | 27.48, 27.13, 27.74, 27.88 | 0 |
| 4.4 s | 64.5 | 25.12, 23.67 | 0 |
| 4.4 s | 84.5 | 22.2, 21.75 | 0 |
| 4.4 s | 104.5 | 22.81, 21.98, 22.52, 21.49 | 0 |
| 24.4 s | 4.5 | 30.65, 39.28 | 6.6, 2.4 |
| 24.4 s | 24.5 | 32.19, 39.32 | 15.6, 8.9 |
| 24.4 s | 104.5 | 29.99, 30.94 | 10.7, 9.9 |
| five calls | 104.5 | 34.23, 33.57 | 0, 0.3 |

The 24-second rows compressed memory, so their drops read low; the bound also covers their
2026-12-03 footprint peaks above. A 4-second edit dropped 16.68 to 16.95 GiB and a 4-second
clone reference with a 13-word script 17.92 to 19.01, both above the old bound. The reference
term is now a knot table that rises to 9.4 GiB at 44.5 seconds, holds to 64.5 and falls to 4.3
at 84.5; the base is 18.5 GiB and the call slope stays 1.45 GiB per second. Without its margin
the bound stays above every clean row, and it keeps the 24-second estimates it had. (On
2026-12-07 the term stopped falling: see "AuK on 12-second calls" below.)

##### AuK on 12-second calls, 2026-12-07

The Mac splits a script at 12 seconds instead of 15. A clause with no marks that is still too long
splits between its words, and Han text between its characters; before, such a sentence made one
call past 25 seconds with no estimate. The changed tree on port 18767, AuK Flash, memory check
off, one fresh studio per case, seed 7, one run each. The drop is the headroom drop, as below; the
footprint is the peak of the process tree's `phys_footprint`.

| Request | Longest call (s) | Reference (s) | Drop (GiB) | Footprint (GiB) | Free at submit (GiB) | Estimate (GiB) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| design, 224 words, eight calls | 11.85 | | 25.39 | 27.08 | 43.2 | 31.8 |
| design, 111 words, no clause marks | 11.85 | | 25.99 | 28.46 | 43.0 | 31.8 |
| clone | 11.85 | 4.5 | 22.20 | 22.95 | 41.2 | 31.6 |
| clone | 11.85 | 24.5 | 24.30 | 32.09 | 41.4 | 33.7 |
| clone | 11.85 | 44.5 | 27.29 | 33.65 | 42.5 | 37.6 |
| clone | 11.85 | 104.5 | 22.28 | 35.83 | 43.5 | 37.6 |

No run failed. The estimate column is the bound after this change. The drop falls past a
64.5-second reference, but the footprint rises with the reference, so the clone bound now covers
the footprint plus the 1.5 GiB margin at every reference, the same figure LTX-2.5 uses. Its
reference term no longer falls: it rises to 5.5 GiB at 24.5 seconds (was 5.2) and 9.4 at 44.5,
and holds 9.4 to 120 (was 4.3 past 84.5). So a clone at 84.5 to 120 seconds reads 37.6 GiB, up
from 32.5, and at 24.5 seconds 33.7, up from 33.4.

An automatic design now needs at most 32.0 GiB, so a Mac with 40 GiB free admits every one. A
clone with a reference up to about 18.5 seconds is admitted there too; a longer reference needs
more free memory, as it did before this change. A requested call of 12 to 15 seconds keeps the
flat part of the bound it had at 15-second chunks.

##### AuK on 15-second calls, 2026-12-06

The Mac splits a script at 15 seconds instead of 25. A copy of the tree on port 18768, AuK Flash,
memory check off, one fresh studio per case, seed 7, the headroom drop as above. Two runs per
case; the run with more free memory read higher in every pair, so the free memory at submit is
given.

| Request | Longest call (s) | Reference (s) | Drops (GiB) | Free at submit (GiB) | Estimate (GiB) |
| --- | ---: | ---: | --- | --- | ---: |
| design, 224 words, 84.2 s of speech | 15.0 | | 25.14, 29.09 | 41.9, 48.4 | 34.0 |
| design, one call | 14.82 | | 26.75, 30.45 | 44.5, 48.3 | 34.4 |
| clone | 9.63 | 4.5 | 26.25, 26.60 | 51.8, 51.2 | 28.2 |
| clone | 9.63 | 24.5 | 30.29, 31.69 | 51.3, 51.0 | 33.4 |
| clone | 9.63 | 44.5 | 31.97, 33.78 | 51.1, 51.0 | 37.6 |
| clone | 9.63 | 104.5 | 30.81, 28.67 | 51.3, 50.5 | 32.5 |
| clone | 14.82 | 4.5 | 27.92, 29.91 | 45.2, 48.3 | 36.3 |
| clone | 14.82 | 44.5 | 26.30, 30.23 | 45.1, 48.3 | 37.6 |
| clone | 14.82 | 104.5 | 26.72, 28.47 | 47.2, 47.8 | 36.3 |

No run swapped. The 224-word design also ran with the check on and was admitted (29.19 GiB).
The design line holds unchanged. The clone line did not: at a 9.63-second call it read below the
drop at three references, so the call slope rose from 1.45 to 1.56 GiB per second. At 14.82
seconds the reference barely adds memory, so a call above 9.63 seconds and up to the Mac chunk
pays the larger of the 9.63-second bound at its reference and the call slope alone. The clone at
a 44.5-second reference with a 14.82-second call now reads 37.6 GiB instead of 44.5.

The refit was then checked with the usual background load running, one run each. With the check
off, the 14.82-second clone dropped 33.04 GiB at a 24.5-second reference (estimate 36.2) and 29.74
at 64.5 seconds (37.6), the first rows at those references above a 4.4-second call. With the check
on, the clone at 44.5 seconds was admitted at 47.5 GiB free, 45.6 needed, and dropped 29.98.

##### AuK confirmation, 2026-12-05

The isolated studio on port 18765 served `auk_base` and `auk_flash` on the clean host, one request
at a time, with every model released before each case. The free drop is the `available` figure
before the case less its lowest `available`, where available is free plus inactive pages. Peak
RSS sums the studio's tree. Each case ran one call unless it says otherwise.

| Request | Free drop (GiB) | Peak RSS (GiB) | Time (s) | Result |
| --- | ---: | ---: | ---: | --- |
| `auk_base` design, 4.4 s | 18.4 | 7.43 | 22.8 | Decoded, 4.42 s |
| `auk_base` design, 71-word text, two calls | 24.0 | 7.19 | 41.1 | Decoded, 26.52 s |
| `auk_base` clone, 4.4 s, 4.5 s reference | 15.2 | 7.30 | 9.6 | Decoded, 4.42 s |
| `auk_flash` edit, 4.4 s, 4.5 s reference | 15.6 | 7.30 | 4.6 | Decoded, 4.42 s |
| `auk_flash` clone, 4.4 s, 115 s reference | 17.2 | 7.83 | 15.7 | Decoded, 4.42 s |
| `auk_flash` design, 97-word text, two calls | 32.9 | 7.21 | 17.2 | Decoded, 36.16 s |

The estimates are 25.5 GiB for the 4.4-second design, 40.0 for a two-call design, 16.5 for the
clone and edit at the measured 4.4-second call and 4.5-second reference, and 24.3 for the
115-second reference. An edit with no seconds, a longer instruction, or a longer reference has no
estimate. Each bound stays above its free drop. The two-call cases pushed free pages to 0.16 and 0.07 GiB; the system reclaimed
inactive pages, and swap stayed at 6.8 GiB. Base runs 32 steps and shares Flash's memory bound.

### Music

YuE2 uses a Q8 generator, BF16 acoustic weights, and an FP32 decoder. The 10-second Cover and transcription requests use replacement speech fixtures. The 10-second transcription is a cache hit; the 15-second transcription is a cache miss.

#### YuE2 (`yue_2`)

| Request | Free drop (GiB) | Peak footprint (GiB) | Time (s) | Result | Source |
| --- | --- | --- | --- | --- | --- |
| generate, style, instrumental | 3.84 | 11.15 | 264.0 | Decoded | 3 |
| generate, long lyrics | 3.84 | 10.12 | 213.6 | Decoded | 3 |
| generate, short lyrics | 5.12 | 11.08 | 123.9 | Decoded | 3 |
| plan, style, lyrics | 3.20 | 4.63 | 9.1 | Succeeded (structured result) | 3 |
| cover, 10-second speech | 6.19 | 9.35 | 66.68 | Succeeded | 3 |
| transcribe, 10-second speech, cache hit | 0.00 | 8.53 | 1.04 | Succeeded | 3 |
| transcribe, 15-second speech, cache miss | 1.28 | 4.69 | 5.11 | Succeeded | 3 |

#### MLX lifecycle, 2026-12-05

The isolated studio on port 18765 served `yue_2` at build `dca30634`, one request at a time. The studio on port 8765 was stopped, so the baseline held no resident model. Peak and idle RSS sum the studio's process tree. Available is `Pages free` plus `Pages inactive`, the headroom probe's figure. The prompts were synthetic, and the reference audio came from the first generate. The run began with 6.83 GiB of swap in use and ended with 6.83 GiB.

| Step | Wall (s) | Peak RSS (GiB) | Idle RSS (GiB) | Lowest available (GiB) | Result |
| --- | ---: | ---: | ---: | ---: | --- |
| generate, first | 43.10 | 7.77 | 7.77 | 30.83 | Decoded, 43.6 s at 48000 Hz |
| plan | 24.88 | 7.77 | 3.48 | 34.12 | Structured result, 2893 characters |
| transcribe, first | 8.61 | 3.82 | 1.23 | 35.44 | Succeeded |
| transcribe, repeat | 0.51 | 1.26 | 1.28 | 38.93 | Cache hit |
| release | | | 0.28 | | 204, no child |
| cover, reference A | 39.50 | 8.62 | 8.61 | 28.51 | Decoded, 43.4 s at 48000 Hz |
| cover, reference B | 38.52 | 8.70 | 8.62 | 28.25 | Decoded, 43.0 s at 48000 Hz |
| generate, warm | 29.37 | 8.62 | 8.52 | 30.40 | Decoded, 38.9 s at 48000 Hz |
| release | | | 0.26 | | 204, no child |
| transcribe, after release | 5.58 | 3.89 | 1.21 | 34.74 | Succeeded |
| cover, reference A again | 34.48 | 8.59 | 8.53 | 28.09 | Decoded, 43.4 s at 48000 Hz |
| cancel during generate | | | 0.26 | | 204, cancelled, no child |
| release | | | 0.26 | | 204, resident list empty |

Reference B is the WAV from the first cover. A release exits the child, so reference A is transcribed again in the rows after a release.

The worker releases the generator before a transcription. The child fell from 7.77 GiB after the first generate to 3.48 GiB after plan. The first transcribe peaked at 3.82 GiB, and then the child idled at 1.23 GiB. The transcriber releases its model after the call, so a repeat on the same worker took 0.51 s and the worker held only the transcription cache.

The MLX budget is 10.0 GiB, the weight floor, and it stays above the largest measured peak of 8.70 GiB. The estimate charges 6.0 GiB for a transcription, above the highest measured system drop of 5.67 GiB (a 114-second song on a fresh child). The RSS peaks in this run were 3.82 and 3.89 GiB. Admission grants no credit for a resident MLX YuE2 worker. RSS includes mapped weight files, so the idle figure is not a guaranteed reclaimable amount. The CUDA child keeps its transcriber for its life; the MLX worker releases it, so the two platforms do not share a footprint.

##### Transcription matrix, 2026-12-05

The isolated studio on port 18765 served `yue_2` at build `797b0f7`. The references were synthetic
speech at 4.5, 24.5, 60 and 115 seconds. Each reference ran the three transcription tasks, and
every pair was a cache miss. The first case includes the load. The system drop is `available`
before the case less its lowest sample; the child MLX peak is `mx.get_peak_memory` in the
transcriber child; the RSS peak is the studio process tree.

| Reference (s) | Task | System drop (GiB) | Child MLX peak (GiB) | Peak RSS (GiB) | Time (s) |
| ---: | --- | ---: | ---: | ---: | ---: |
| 4.5 | full | 4.74 | 4.14 | 5.40 | 9.1 |
| 4.5 | melody-full | 3.37 | 4.14 | 5.45 | 5.2 |
| 4.5 | melody-vocal | 3.23 | 4.14 | 5.28 | 5.1 |
| 24.5 | full | 3.13 | 4.14 | 4.97 | 5.1 |
| 24.5 | melody-full | 3.17 | 4.14 | 4.59 | 5.1 |
| 24.5 | melody-vocal | 3.26 | 4.14 | 4.97 | 5.1 |
| 60 | full | 3.49 | 4.14 | 4.10 | 5.2 |
| 60 | melody-full | 3.30 | 4.14 | 4.14 | 5.1 |
| 60 | melody-vocal | 3.30 | 4.14 | 3.76 | 5.2 |
| 115 | full | 3.85 | 4.14 | 3.74 | 6.3 |
| 115 | melody-full | 3.87 | 4.14 | 3.76 | 6.2 |
| 115 | melody-vocal | 3.79 | 4.14 | 5.63 | 6.2 |

The first case with the load read 4.74 GiB. On 2026-12-06 a real song of 114 seconds (48 kHz
stereo) read more on a fresh child. The first five fresh rows and the warm rows ran at
`2869ada5`. The 5.66 row ran under a 5.5 bound, and the last three under the 6.0 bound of this
change; the bound does not change the drop.

| Child | Task | System drop (GiB) |
| --- | --- | ---: |
| Fresh | full | 5.14, 4.98, 5.24, 5.22, 5.66, 5.62, 5.67, 5.64 |
| Warm | full | 3.80 |
| Warm | melody-full | 4.02, 4.14 |
| Warm | melody-vocal | 3.88, 3.85 |

The transcription estimate is 6.0 GiB, above every row; it was 4.8. In the 2026-12-05 matrix the
child's MLX peak did not grow with the reference length. The 2026-12-06 rise also changes the
content and the format, so it is not credited to length; no fresh 115-second run is measured.
The estimate returns no bound above 115 seconds, the longest measured reference. A cover
uses the same bound: a cache miss runs the same transcriber, so a cover whose reference is
longer than 115 seconds, or cannot be decoded, has no estimate. The RSS peak is not the
admission figure.

### Profiles and lifecycle checks, 2026-12-06

Office M5 Pro, 64 GiB, main 40af6a05, the memory check off, a fresh studio per row set. The drop
is the fall in `vm_stat` free plus inactive pages from the submit to the end of the request, the
figure admission reads. "Again" is the same request next on the same studio.

| Request | First (s) | Again (s) | Drop first, again (GiB) | Estimate (GiB) |
| --- | ---: | ---: | --- | --- |
| FLUX.3 Klein generate 1024, 16 steps | 43.6 | 39.5 | 34.98, 35.95 | none |
| H3-Image generate 1024 | 21.4 | 17.3 | 19.26, 19.96 | 22.0 |
| H3 Flash generate 512 × 288, 73 frames | 57.6 | 56.6 | 26.00, 25.88 | 35.6 |
| H3 video generate 512 × 288, 73 frames | 76.8 | 77.8 | 33.69, 30.71 | 35.6 |
| Qwen Turbo prompt rewrite | 16.5 | 14.2 | 8.03, 7.57 | none |
| H3-Image prompt enhancement | 13.3 | 11.2 | 7.42, 7.51 | none |
| LTX-2.5 prompt enhancement | 10.4 | 7.2 | 8.46, 8.28 | none |

FLUX.3 starts a process per image and H3-Image one per stage, so "again" only reuses the file
cache. Under the
`immediate` policy each rewrite loads its model again, so its drop repeats.

LTX-2.5 at 768 × 448 × 97 frames from released models, with the progress read every 0.2 s
through the operations API:

| Request | Setup to first step (s) | Stage 1, 8 steps (s) | Stage 2, 3 steps (s) | Decode and export (s) | Total (s) | Drop (GiB) | Estimate (GiB) |
| --- | ---: | ---: | ---: | ---: | ---: | --- | ---: |
| generate | 12.1 | 20.6 | 29.3 | 7.1 | 69.6 | 22.18 | 29.24 |
| custom edit of that clip | 15.1 | 20.7 | 29.4 | 6.7 | 72.4 | 23.34 | 29.24 |

A custom edit has no `mode`, so it takes the generate formula. Its drops were 22.88 at
384 × 384 × 49 (estimate 25.48), 23.34 at 768 × 448 × 97 and 22.91 at 768 × 768 × 97 (estimate
32.73). Layout to Render has its own estimate since 2026-12-07; see [LTX-2.5 Layout to Render](#ltx-25-layout-to-render-2026-12-07).

The YuE2 required sequence (Generate, Plan, Transcribe, cached Cover, new-reference Cover,
Generate, Release) ran once as shipped and once with the worker keeping the generator through a
transcription miss:

| Step | Shipped (s) | Generator kept (s) |
| --- | ---: | ---: |
| first generate | 86.0 | 84.9 |
| generate again | 82.9 | 80.9 |
| plan | 11.2 | 11.2 |
| transcribe, 60 s reference | 7.2 | 6.2 |
| cover, cached transcription | 49.6 | 46.6 |
| cover, new 45 s reference | 82.9 | 78.9 |
| generate | 81.9 | 81.9 |

Keeping the generator saved 1 to 4 s a step, the size of the 2 s spread between the two plain
generates, and raised the transcription drop from 1.46 to 4.04 GiB. The songs and covers were
identical. The shipped lifecycle stays.

### LTX-2.5 Layout to Render, 2026-12-07

Office M5 Pro, 64 GiB, the q8 pack, main 65d0e497 with the #211 change applied before its merge as bd105ed7, the memory check off, a fresh studio per run,
each request sent with `mode: edit`. The source clips are synthetic layout animations with no
audio. The drop is the fall in `vm_stat` free plus inactive pages from the submit, the figure
admission reads. The footprint is the process tree's peak, recorded only. C and I were held out
of both fits before any fit was made.

| Output | Source | Look | Free at submit (GiB) | Drop (GiB) | Footprint (GiB) | Time (s) |
| --- | --- | --- | --- | --- | --- | --- |
| 512 × 320 × 49 | 768 × 448, 2 s | 768 × 448 | 45.55, 49.85, 52.87 | 31.59, 34.56, 36.65 | n/a, 37.05, 37.07 | 42.8, 41.5, 40.3 |
| 768 × 448 × 49 | 768 × 448, 2 s | 768 × 448 | 50.05, 49.84 | 42.07, 38.42 | 48.08, 49.33 | 79.9, 76.5 |
| 768 × 448 × 49 | 384 × 384, 2 s | 384 × 384 | 54.16 | 38.36 | 47.85 | 71.8 |
| 768 × 448 × 49 | 1920 × 1088, 2 s | 1920 × 1088 | 54.28 | 36.74 | 50.30 | 72.0 |
| 768 × 448 × 49 | 768 × 448, 8 s | 768 × 448 | 53.89 | 36.17 | 50.18 | 77.1 |
| 768 × 448 × 49 (I) | 768 × 448, 2 s | 1920 × 1088 | 53.54, 53.87 | 36.91, 36.09 | 48.01, 46.08 | 71.6, 70.0 |
| 768 × 448 × 97 (C) | 768 × 448, 4 s | 768 × 448 | 54.07, 53.89 | 40.14, 37.91 | 50.09, 50.15 | 136.8, 130.9 |
| 1280 × 704 × 49 | 768 × 448, 2 s | 768 × 448 | 53.20, 54.32 | 44.58, 43.73 | 50.64, 50.39 | 202.2, 200.5 |
| 1920 × 1088 × 49 | 768 × 448, 2 s | 768 × 448 | 53.90 | 52.54 at the cancel | 55.12 at the cancel | cancelled at 184.5 |

The source and look sizes and the source length gave drops at or below the plain 768 × 448 × 49
repeats. The drop is elastic: macOS compresses and swaps to give the run what is free. The
smallest canvas dropped 31.59 GiB at 45.55 GiB free and 36.65 at 52.87, and every run that
finished kept at least 7.98 GiB free. Admission adds an 8 GiB reserve to a charge. Two charges were
tried and rejected:

- The highest drop per canvas plus 1.5 GiB (38.15, 43.57 and 46.08 GiB). It refused 4 of the 14
  runs that finished: 768 × 448 × 49 needs 51.57 GiB free and finished from 50.05 and 49.84.
- The drop at the lowest free that finished, plus 1.5 GiB (33.09, 39.92 and 46.08 GiB). It
  admits those runs, but a run that starts with more free memory drops more than it is charged.

So the canvases up to 1280 × 704 × 49 tokens have no figure, as before. That leaves unchecked
some clips that were never run: frames above 97 at those canvases, up to 137 frames at
768 × 448 and 297 at 512 × 320. 1920 × 1088 × 49 never finished: a watchdog cancelled it when free
memory fell under 3 GiB, and the probe's lowest sample was 1.36 GiB. Every canvas above
1280 × 704 × 49 takes, by policy, that run's drop at the cancel plus the margin, 54.04 GiB, with
or without a LoRA or Fast mode; neither was measured. For 1920 × 1088 × 49 this is a lower
bound, because the run would have needed more. The canvases between, such as 1344 × 704 × 49,
were not run. With the reserve, the check refuses them at the 50 to 54 GiB a 64 GiB M5 Pro has
free. The estimate covers only that machine; on any other Mac every LTX run is unchecked. 1920 × 1088 × 97 was not run.

The time fit is 18.08 + 20.458 × (thousands of output tokens)^1.206 s, on 10 runs over three
sizes. It reads the held-out rows as 75.5 s (I, measured 70.0 and 71.6) and 139.1 s (C, 130.9 and
136.8); the page rounds them to 80 s and 140 s. Three sizes hold the exponent loosely. A
least-squares line on the same 10 runs missed both held-out rows by more. The fit's overhead,
18 s, is the fixed part the API reports, so the child's cold load sits in the generation part,
not in a 72 s load as for the other effects. Only the LTX-2.5 MLX backend takes this fit.

The Mac Layout result now carries the source clip's own audio track instead of a newly generated
one. The child skips the engine's audio decode and mux, and the runner copies the source's track,
cut to the clip's length. Checked on 2026-12-07, office M5 Pro, a fresh studio per case, seed 7:
768 × 448 × 49 from the same source decoded to the same video bytes with the generated track
(main 964e6630) and without it, and a voice track on the source came back cut to 2.042 s
(correlation 0.9991). Without the generated track the times were 42.3 s (512 × 320 × 49),
81.4 and 77.6 s (768 × 448 × 49), 139.0 s (768 × 448 × 97) and 222.7 s (1280 × 704 × 49). The
fit reads them -0.1% to +10.8% low, and main took the same 81.4 s with the track, so the fit
stays. The drops were 34.86 to 46.80 GiB, under the 54.04 GiB charge.

The CUDA Layout result carries the source clip's first audio track too. The child reads the track
before the render, then pads or cuts it to the frames the render returns. The engine still makes
its own track, and the child drops it. Checked on 2026-12-07 on the DGX Spark, a fresh studio per
tree, 768 × 448 × 49, seed 7: main 5f70704f and the change decoded to the same video frames with a
voiced and a silent source. The voiced source's track came back at 2.042 s (correlation 0.9994;
main's generated track: -0.0003), and the silent source gave no audio stream. The runs took 88.3 s
cold and 29.0 s warm, against 100.2 and 26.7 on main, and dropped 83.77 to 84.18 GiB, under the
94.1 GiB charge.

Before this change a Layout request had no memory estimate at any size, because an edit had
none. An earlier campaign on the same day sent Layout's fields without `mode`. The studio then
ran a Generate with the look image as a keyframe, and dropped the clip and the effect without an
error. Its rows measure that Generate, not Layout, and are not used here.

### LTX-2.5 Generate on the Mac, 2026-12-07

Office M5 Pro, 64 GiB, the q8 pack, main 7c7ecfff, the memory check off, a fresh studio per case, the prompt pass off, seed 11. Time is the operation's active time, from its start to its end, so it includes the preparing stage (5.6 to 6.6 s on every row). The drop is the fall in `vm_stat` free + inactive from submit. fit3 and fit6 were named as held out before the fit.

| Output | Time (s) | Free at submit (GiB) | Drop (GiB) | Use |
| --- | --- | --- | --- | --- |
| 384x384x25 | 17.5, 17.9 (second run in the same studio) | 44.39, 44.64 | 22.26, 22.45 | fit |
| 768x448x49 | 38.1 | 44.70 | 22.86 | fit |
| 768x768x49 | 58.9 | 44.70 | 22.70 | held out |
| 768x768x97 | 105.4 | 46.64 | 22.94 | fit |
| 768x768x121 | 132.3 | 44.35 | 22.12 | fit |
| 1280x704x97 | 184.0, 187.6 (second run in the same studio) | 42.92, 42.86 | 20.26, 20.00 | fit |
| 1920x1088x49 | 244.4 | 44.06 | 21.42 | held out |
| 768x768x97, 4 s audio track | 579.3 | 48.14 | 27.06 | guided factor |

The fit keeps the shape terms of the shared fit, and a least-squares fit over the seven fit rows gives a scale of 0.8143 (was 1.46) and an intercept of 8.0 s. The page adds the 15 s prompt pass, which was not measured again. It reads the held-out rows as 56.9 s (-3.4%) and 234.1 s (-4.2%). The audio row took 5.5 times the plain clip on the same request; 5.5 times the fit gives 611.5 s (+5.6%).

- One intercept, no separate cold load: the runner starts a pipeline per clip, so a second run in the same studio was no faster.
- The old tree 78be854e ran the 768x768x97 request in 109.9 s the same day, against 105.4 s here, one run each. The speedup from the 2026-11-12 sweep is not in this repo's code; it lies in the environment: the pack on disk, macOS or the machine load.
- The drop stays at 20 to 23 GiB from 384x384x25 to 1920x1088x49, while the Mac generate charge is 25 to 54 GiB. The drop is elastic, and the charge was not refit. These rows had no figure then. They now set the charge without the prompt pass: see the next section.
- Only the LTX-2.5 MLX backend takes this fit. No Edit was run, so an Edit keeps its old floor and setup of 72 s. LTX-2.3, the checkpoint packs and CUDA keep their figures. A LoRA and Fast mode were not measured again.

### LTX-2.5 Generate without the prompt pass, and its variants, on the Mac, 2026-12-07

Office M5 Pro, 64 GiB, the q8 pack, main 964e6630 (enhance-off rows: 7c7ecfff), the memory check off, each case from released models, seed 11. The figure is the peak of the studio process tree's `phys_footprint`, sampled once a second. The tree held under 0.1 GiB before each case. Unlike the drop, the footprint does not follow free memory, so a charge can be fit from it. The variant rows ran with the prompt pass on.

| Request | Peak (GiB) | Free at submit (GiB) | Drop (GiB) | Time (s) |
| --- | --- | --- | --- | --- |
| 384x384x25, prompt pass off | 22.00 | 44.39 | 22.26 | 17.5 |
| 768x448x49, prompt pass off | 22.65 | 44.70 | 22.86 | 38.1 |
| 768x768x49, prompt pass off | 23.66 | 44.70 | 22.70 | 58.9 |
| 768x768x121, prompt pass off | 24.15 | 44.35 | 22.12 | 132.3 |
| 1280x704x97, prompt pass off | 25.81 | 42.92 | 20.26 | 184.0 |
| 1920x1088x49, prompt pass off | 26.76 | 44.06 | 21.42 | 244.4 |
| 384x384x25, Fast | 22.11 | 41.18 | 24.17 | 29.4 |
| 1280x704x97, Fast | 24.75 | 38.11 | 20.00 | 152.0 |
| 384x384x25, LoRA 1.71 GB | 23.97 | 44.87 | 28.96 | 30.3 |
| 1280x704x97, LoRA 1.71 GB | 27.72 | 39.22 | 21.86 | 199.5 |
| 384x384x25, 4.5 s track | 27.47 | 40.12 | 24.51 | 126.9 |
| 768x448x49, 4.5 s track | 28.64 | 40.70 | 23.15 | 275.2 |
| 1024x576x97, 4.5 s track | 33.52 | 41.26 | 28.71 | 686.8 |

The charges (`gateways/video/mlx/ltx_2_5/memory_estimate.py`). Each new line adds a 1.5 GiB margin; the older line with the prompt pass on has none:

- Prompt pass off: 22.1 GiB plus 0.46 GiB per thousand tokens above 384x384x25, the upper hull of the six rows. Since the later sections it runs to 1920x1088x153 (2026-12-08), and a larger clip has no figure.
- Prompt pass on: the older line, 25 to 54 GiB, unchanged then. Fast and the LoRA ran with the pass on and peaked at most 1.87 GiB above the prompt-pass-off line, so the pass does not raise the peak by itself. (Since the next section, a clip with the pass on pays the prompt-pass-off line.)
- Fast mode adds 0.1 GiB to either line. Neither Fast nor the LoRA ran with the pass off.
- A LoRA adds 2.0 GiB to either line. The rows used the largest LTX-2.5 file on hand, `ltx-2.5-22b-ic-lora-restore-1.0.safetensors` (1.71 GB), as a LoRA table. The 2.0 GiB holds for a LoRA file up to that size; a larger file is charged the same and was not measured.
- An audio track grows with the clip, so it has a line of its own: 27.5 GiB plus 0.88 per thousand tokens, up to 1024x576x97 (since the later sections, 0.96 up to 1920x1088x105, 2026-12-08). Fast and a LoRA add their shares to it; no run had a track and a LoRA together, and the page refuses that pair today. A larger clip with a track, or a track with keyframes, has no figure and runs unchecked.
- Keyframes keep their charge only with the prompt pass on and no Fast, LoRA or track, as measured. With any of those they have no figure and run unchecked, as before.

At 40 GiB free, with the 8 GiB reserve, a charge above 32 GiB is refused. These requests ran unchecked before and were refused then; the next section lowers most of these charges (a portrait size behaves as its landscape twin):

- Prompt pass off, with or without Fast or a LoRA: 1920x1088x97.
- Prompt pass on with a LoRA: every size the plain request already refuses, and also 768x448x121, 768x512x121, 1152x768x49 and 1280x704x49.
- Prompt pass on with Fast: the sizes the plain request already refuses.
- A track: 512x512x121, 768x448x97 and 121, 768x512x97 and 121, 768x768x49 and 97, 960x640x49, 1024x576x49 and 97, 1152x768x49 and 1280x704x49.

### LTX-2.5 Generate past 121 frames, larger clips, and a track past 1024x576x97, on the Mac, 2026-12-07

Office M5 Pro, 64 GiB, the q8 pack, main bd4b5446 plus the change that uses these rows, the memory check off, one fresh studio per case from released models, seed 11. The peak is the studio process tree's `phys_footprint`, as above. The track is the 4.5 s voice track of the rows above, padded to the clip. No case met the watchdog, which stops a run under 3 GiB free.

| Request | Thousand tokens | Peak (GiB) | Drop (GiB) | Free at submit (GiB) | Time (s) | Swap used, start and end (GB) |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| 768x448x241, prompt pass off | 10.42 | 25.66 | 23.00 | 39.37 | 188.5 | 4.66, 4.61 |
| 768x448x241, prompt pass on | 10.42 | 25.25 | 22.84 | 39.56 | 198.2 | 4.61, 4.58 |
| 768x448x361, prompt pass off | 15.46 | 27.29 | 22.30 | 38.92 | 292.1 | 4.58, 4.36 |
| 768x448x361, prompt pass on | 15.46 | 27.31 | 24.43 | 40.62 | 299.9 | 4.35, 4.34 |
| 1024x576x361, prompt pass off | 26.50 | 31.74 | 30.40 | 40.04 | 595.6 | 4.34, 4.27 |
| 1024x576x361, prompt pass on | 26.50 | 31.58 | 29.51 | 39.21 | 608.0 | 4.27, 3.83 |
| 768x768x121, track | 9.22 | 33.20 | 31.03 | 39.42 | 813.7 | 3.78, 4.87 |
| 768x448x241, track | 10.42 | 33.19 | 32.17 | 45.22 | 936.9 | 4.87, 1.68 |
| 1280x704x97, track | 11.44 | 37.90 | 31.98 | 44.36 | 962.1 | 1.68, 1.68 |
| 1280x704x241, prompt pass on | 27.28 | 32.28 | 24.17 | 41.77 | 566.0 | 1.67, 1.67 |
| 1920x1088x121, prompt pass on | 32.64 | 33.99 | 23.02 | 42.55 | 680.2 | 1.67, 1.67 |
| 1280x704x361, prompt pass on | 40.48 | 37.21 | 25.40 | 43.46 | 965.1 | 1.67, 1.63 |
| 1920x1088x241, prompt pass on | 63.24 | 46.35 | 35.52 | 41.87 | 2102.2 | 1.63, 7.89 (10.61 at most) |
| 1024x576x153, track | 11.52 | 37.82 | 30.12 | 50.78 | 909.2 | 7.89, 7.59 |
| 1024x576x241, track | 17.86 | 39.96 | 40.79 | 49.35 | 1532.2 | 7.59, 3.80 |
| 1280x704x193, track | 22.00 | 38.24 | 35.86 | 45.23 | 2107.2 | 3.78, 3.33 |

- The peak follows the tokens, not the frames, and the prompt pass adds nothing at these clips. Every row with the pass on, on the same footing, sits under the prompt-pass-off line plus the margin: 768x448x121 at 24.0 (line 25.65; the 2026-12-03 figure above the idle studio, not the tree's whole footprint), Fast 22.11 and 24.75, the LoRA 23.97 and 27.72 with their shares, and the three rows above. So a clip with or without the pass pays the prompt-pass-off line, then up to 1280x704x361 (1920x1088x153 since 2026-12-08), which covers every row in the table above with 2.4 GiB or more to spare. The older line with the pass on (25 to 54 GiB) is no longer used, so 1920x1088x97 reads 35.5 GiB instead of 54.0. 1920x1088x241 also ran under the line (46.35 against 52.43), and the footprint counts swapped pages, so the figure is valid. But the run left 6.3 GiB available and compressed 35 GiB, so it did not set the top. On 2026-12-08 it repeated under heavy memory compression and was ruled not an acceptable workload (below).
- The older line overcharged the prompt pass, so these requests, refused at 40 GiB free before (charge above 32), are admitted now (frames, old charge to new charge; a portrait size behaves as its landscape twin):
  - 512x512: 241 (33.2 to 27.0), 361 (37.5 to 28.8)
  - 640x384: 241 (32.7 to 26.8), 361 (36.7 to 28.4)
  - 768x448: 241 (36.0 to 28.1), 361 (41.6 to 30.4)
  - 768x512: 241 (37.7 to 28.8), 361 (44.1 to 31.5)
  - 768x768: 97 (32.7 to 26.8), 121 (34.7 to 27.6), 241 (44.3 to 31.6)
  - 960x640: 97 (33.1 to 26.9), 121 (35.1 to 27.8), 241 (45.1 to 31.9)
  - 1024x576: 97 (32.7 to 26.8), 121 (34.7 to 27.6), 241 (44.3 to 31.6)
  - 1152x768: 97 (36.9 to 28.5), 121 (39.8 to 29.7)
  - 1280x704: 97 (37.1 to 28.6), 121 (40.1 to 29.8)
  - 1920x1088: 49 (40.3 to 29.9)
  The 241 and 361 frame rows had no figure before this change; their old charge is the older line's value.
- The track line read 37.06 GiB at 1280x704x97, under that row's 37.90. It is now the upper hull of the six track rows to that clip, 27.5 GiB plus 0.96 per thousand tokens, plus the margin, and the three larger track rows sit under it, so it ran to 1280x704x193 (1920x1088x105 since 2026-12-08). The closest row is 1024x576x153, 0.19 GiB under the line before the margin.
- Measured up to the new tops: the prompt pass on, and a bare track. The other variants take the same line, extended past their own measured rows, because each had no figure before and none is admitted at 40 GiB free: the prompt pass off past 1024x576x361 (within 0.4 GiB of the pass on up to there), Fast and the LoRA with their fixed shares past 1280x704x97, and a track with Fast or a LoRA past 1280x704x97.
- Keyframes keep their figure only up to 121 frames, the clips they were measured on.

The largest clips, measured on 2026-12-08: the same machine, pack and settings, a fresh studio per case, OrbStack's virtual machine stopped. Peak is the footprint's kernel ledger, the sampled peak and then each process's own peak (see the [measurement runner](../../scripts/measure/README.md)). Own compressed is the part of the studio tree's memory that macOS had compressed or swapped at its highest. Free low is the lowest free plus inactive memory. The line includes the 1.5 GiB margin.

| Request | Thousand tokens | Peak (GiB) | Line (GiB) | Own compressed (GiB) | Free at submit, low (GiB) | Swap used, start and highest (GB) | Time (s) |
| --- | ---: | ---: | ---: | ---: | ---: | --- | ---: |
| 1920x1088x153 | 40.80 | 37.29, 38.21 | 42.10 | 7.08 | 42.79, 17.52 | 1.25, 1.25 | 982 |
| 1920x1088x193 | 51.00 | 41.43, 42.38 | 46.80 | 24.86 | 44.28, 7.57 | 1.25, 3.55 | 1456 |
| 1920x1088x241 | 63.24 | 46.35, 47.30 | 52.43 | 23.21 | 47.73, 7.15 | 3.52, 7.40 | 2048 |
| 1280x704x209, track | 23.76 | 40.84, 40.86 | 51.26 | 0.00 | 52.98, 20.53 | 7.34, 7.34 | 2204 |
| 1024x576x361, track | 26.50 | 42.90, 42.90 | 53.88 | 0.04 | 50.31, 19.60 | 7.25, 7.25 | 2329 |
| 1920x1088x97, track | 26.52 | 37.89, 38.75 | 53.91 | 0.00 | 51.08, 21.73 | 7.10, 7.10 | 2498 |
| 1920x1088x105, track | 28.56 | 38.35, 39.27 | 55.86 | 17.79 | 48.27, 15.01 | 7.09, 7.09 | 2755 |

- Every peak sits under its line. 1920x1088x193 and 1024x576x361 were held out of the choice of the top and sit 4.4 and 11.0 GiB under it.
- 1920x1088x241 read 46.35 GiB on 2026-12-07 too, and its denoising steps took 480 to 487 s against 486 to 507, so the figure repeats.
- 1920x1088x153 finished with 17.5 GiB free and no swap. 1920x1088x193 and 241 finished under heavy memory compression: about 7 GiB free at the lowest, 23 to 25 GiB of the studio's own memory compressed or swapped, and swap grown by 2.3 and 3.9 GB. A run that finishes that way is not an acceptable workload, so neither row sets the top. Their denoising steps scaled with the tokens as the smaller clips did, so the paging did not visibly slow them.
- The line without a track now runs to 1920x1088x153, and the track's line to 1920x1088x105. Neither slope changed.
- The two track rows at 26.5 thousand tokens differ by 4.2 GiB. The 361-frame clip carries a 15-second track and the 97-frame clip a 4-second one, so the track's length also moves its peak. The line charges by tokens only and covers both.

On this machine and pack only, the 64 GiB M5 Pro with the pinned q8 pack in a folder whose download records name the pinned revision (a hub id has no figure), a request it cannot hold is refused before it runs, with the memory check on or off. The line carried past its last row is an extrapolation, not a measured peak. The Mac keeps 8 GiB for the system, so a generate whose extrapolated line passes 56 GiB is refused with the figure. Another Mac, SoC or pack is not refused on these figures: it runs unmeasured. The line without the prompt pass is used for a clip without a track, since the pass does not raise the peak, and the track line for a clip with one. Fast, a LoRA and keyframes add their shares (keyframes 8 GiB). An edit keeps its own figures and is not refused this way. Refused:

- Without a track: above 71.0 thousand tokens, so 1920x1088 from 273 frames.
- With a track: above 28.7 thousand tokens, so 1920x1088 from 113 frames and 1280x704 from 257.

Between the last measured row and the refusal, a request has no figure and runs unchecked, because no run measured it on this machine and its line stays under what the Mac holds:

- Without a track: above 40.80 thousand tokens. Among the page's sizes, 1920x1088 from 161 to 265 frames. 193 and 241 ran and finished under heavy memory compression (above), which is not an acceptable workload; 265 was not run.
- With a track: above 28.56 and up to 28.7 thousand tokens. None of the page's sizes sits there: the next, 1280x704x257 at 29.04, is refused. Through the API, 23 sizes do, such as 1600x704x201 (28.60).
- Keyframes past 121 frames or past 768x768x97, as before.

### Qwen Turbo warm admission, 2026-12-06

Office M5 Pro, 64 GiB, main 65d0e497, the memory check off, a fresh studio per repeat, two
repeats, no release between steps. "Held" is the baseline free memory less the free memory at
the step's submit: what the loaded model kept from the step before. The drop is measured from the
submit, as above.

| Step | 8-bit held (GiB) | 8-bit drop (GiB) | bf16 held (GiB) | bf16 drop (GiB) |
| --- | --- | --- | --- | --- |
| generate 512, cold | 0 | 22.65, 22.92 | 0 | 28.65, 28.93 |
| generate 512, same prompt | 8.01, 7.34 | 16.87, 16.98 | 12.87, 13.19 | 16.71, 17.13 |
| generate, new prompt (8-bit 768, bf16 512) | 8.06, 6.10 | 22.04, 23.94 | 12.47, 13.75 | 16.56, 16.82 |
| edit 512, one reference | 3.03, 5.77 | 15.61, 13.12 | 12.91, 13.69 | 12.28, 11.46 |
| edit 512, two new references | 7.76, 7.60 | 13.50, 12.99 | 10.56, 14.02 | 21.68, 20.40 |
| generate 512 after the edits | 7.86, 7.27 | 14.27, 15.06 | 11.50, 13.55 | 15.20, 14.71 |
| release returns | 7.60, 7.57 | | 11.06, 13.45 | |

The model holds at most 8.06 GiB at 8-bit and 14.02 at bf16, under its 27.94 GiB budget. With no
credit, the warm 8-bit 768 generate and every warm bf16 step need more than is free. A static
credit cannot fix that: after the 768 generate the model held only 3.03 GiB, and a credit at the
bf16 edit's bound, 8.15 GiB, still leaves the repeated bf16 generate short.

With the check on, admission releases the loaded model in those cases and loads it cold:

| Request | Needed with reserve (GiB) | Free at submit (GiB) | Free after the release (GiB) | Time, warm reference (s) |
| --- | ---: | --- | --- | --- |
| 8-bit generate 768 after a 512 | 43.2 | 37.19, 37.18 | 45.25, 45.73 | 15.3, 15.3 (14.2) |
| bf16 generate 512 again | 40.5 | 31.43 | 45.81 | 8.2 (6.1) |

The reload costs 1 to 2 s, because the weights stay in the file cache. A warm 8-bit 512 generate
after the 768 fit without a release (37.5 free against 34.3).

#### The 8-bit budget, 2026-12-08

The check-on window on main 6171fb9a showed the cost of the 27.94 GiB budget at 8-bit. A run that
could not fit even cold passed `check()`, released the model, and was then refused on the
measured headroom:

| Request after a warm 8-bit run | Free at submit (GiB) | Free after the release (GiB) | Result |
| --- | --- | --- | --- |
| edit 1024, 1 reference (needs 52.8) | 34.33 | 42.55 | released in 3.3 s, then refused |
| generate 1024 (needs 60.0) | 35.50 | 42.64 | released in 3.2 s, then refused |

The repeat of each was refused at once, because the model was no longer loaded. The next 512
generate reloaded cold in 7.4 to 8.8 s against 5.8 s warm. The warm model held 7.11 to 8.35 GiB:
8.35 and 8.31 after an edit with six references.

The 8-bit build is now budgeted at 8.5 GiB, the 8.35 plus 0.15, and every other build keeps the
27.94. The same requests on that change alone, before the 768 edit had an 8-bit tier, with the check on:

| Request after a warm 8-bit run | Free at submit (GiB) | Result | Qwen loaded after |
| --- | --- | --- | --- |
| edit 1024, 1 reference | 38.58 | refused by `check()` at once | yes |
| generate 1024 | 38.59 | refused by `check()` at once | yes |
| edit 768, 3 references | 38.53 | refused by `check()` at once | yes |

MLX held 9.00 GB active through the three refusals, and the next 512 generate ran on the same
weights. A budget below what a release returns refuses at once a run that a release could just
have fit; at 8.5 against a largest measured return of 8.22, that margin is small.

### Mandarin

| Request | Time (s) | Audio | Result | Source |
| --- | --- | --- | --- | --- |
| `drama_3`: generate, Traditional Chinese | 4.0 | 5.1 s at 44100 Hz | Decoded | 3 |
| `drama_3`: generate, Simplified Chinese | 4.0 | 4.4 s at 44100 Hz | Decoded | 3 |
| `drama_3`: generate, Traditional Chinese | 67.5 | none | Failed (expected limit) | 3 |
| `yue_2`: generate, Mandarin lyric | 42.4 | 42.2 s at 48000 Hz | Decoded | 3 |

## DGX Spark

The Spark uses an NVIDIA GB10 with 121.7 GiB of unified memory. Requests use seed 7 unless a case says otherwise.
A resident request does not load a new model. A fresh child can still read cached weights.
MP means megapixels. H3-Image CUDA uses the selected working canvas. A non-grid Match uses the nearest 32-pixel canvas and returns the reference dimensions.
Qwen CUDA requests at 1328 × 1328 decode to 1312 × 1312.
The current CUDA LTX backend rejects Fast mode. The CUDA YuE2 backend rejects lyrics above 2,500 characters, or 800 in Chinese, Japanese or Korean.

### Compute profile, 2026-12-05

Measured on the DGX Spark with no other GPU job. The GPU clock rose from 208 MHz idle to
2249 to 2346 MHz under a 32 s bf16 GEMM burn, at 93 to 95 W and 40 to 71 °C. No throttle
reason was sampled. Kernel times use CUDA events and a median of 5 to 30 runs, except the
profiler rows, which are separated from the uninstrumented timings.

| Item | Value |
| --- | --- |
| Device | NVIDIA GB10, compute capability 12.1, 48 SMs, 121.7 GiB unified memory, integrated |
| Limits | 24 MiB L2, 1536 threads per SM, 65,536 registers per SM, 101,376 B shared memory per block |
| Driver and toolkit | driver 580.196.07, CUDA driver API 13.0, toolkit 13.0.88, cuBLAS 13.4.1 in the torch 2.15 stack |
| Profilers | Nsight Systems 2025.3.2, Nsight Compute 2025.3.1 |
| Counter access | Nsight Compute knows the chip as GB20B, but the user cannot read GPU performance counters: `ERR_NVGPUCTRPERM`. No permission was changed. Use Nsight Systems timelines, kernel names and CUDA-event timings. |
| torch 2.15.0+cu132 | Qwen Turbo and its rewriter, H3-Image and its enhancer, LTX-2.5, H3 and H3 Flash, YuE2. CUDA 13.2, cuDNN 9.26.0, Triton 3.9.0, torchao 0.18.0 |
| torch 2.8.0+cu129 | Drama-3. Triton 3.4.0, no torchao. The wheel warns that 12.0 is its maximum capability. |
| torch 2.7.1+cu128 | AuK Base and Flash. Triton 3.3.1, no torchao. The wheel warns that 12.0 is its maximum capability. The child loads cuBLAS 12.9.1.4 from `nvidia-cublas-cu12` before torch, in place of the bundled 12.8.3 (#202). |
| Compiled targets | `arch_list` is sm_80, sm_90, sm_100, sm_110, sm_120. The wheel has no sm_121 target. An sm_120 binary runs here. |

Practical ceilings, not marketing peaks:

| Test | Result | Kernel |
| --- | ---: | --- |
| Copy 4 GiB, read and write | 228 GB/s | |
| Read 4 GiB, fp32 sum | 243 GB/s | |
| bf16 GEMM 8192³ | 93 to 96 TFLOP/s | `nvjet_sm121_tst_mma_...` |
| bf16 GEMM 4096 × 12288 × 3072 | 96 to 97 TFLOP/s | `nvjet_sm121_tst_mma_...` |
| bf16 GEMM sustained 32 s | 95 TFLOP/s | `nvjet_sm121_tst_mma_...` |
| FP8 tensorwise, operands already FP8, 8192³ | 199 to 210 TFLOP/s | |
| NVFP4 W4A4, activation quantization included, 8192³ | 163 TFLOP/s | `cutlass3x_sm120_bstensorop_s16864gemm_block_scaled_ue4m3xe2m1_ue4m3xe2m1_f32` plus separate activation kernels |
| NVFP4 W4A4, activation quantization included, 4096 × 12288 × 3072 | 122 TFLOP/s | same |
| bf16 GEMM 16 × 4096 × 4096 | 3.6 TFLOP/s | `cutlass_80_wmma_tensorop_bf16_s161616gemm` |
| NVFP4 W4A4 16 × 4096 × 4096 | 4.2 TFLOP/s | same CUTLASS FP4 kernel |

The 273 GB/s memory specification is not reached. A copy reaches 83% and a read 89% of it.
The two GEMM figures at 16 rows are at the bandwidth roof for bf16. The weight is 32 MiB,
so 16 FLOP per byte at 228 GB/s gives 3.6 TFLOP/s. The kernel is not the fault. At 16 rows,
NVFP4 should reach about four times bf16 from its quarter weight traffic, but the separate
activation quantization and launch latency hold it to 1.14 times. Autoregressive decode is
therefore limited by weight traffic and launch latency, not by the GEMM tile.

Quantized dispatch, from the checkpoint to the kernel:

| Backend | Stored | Computes | Kernel | Status |
| --- | --- | --- | --- | --- |
| Qwen Turbo bf16 | bf16 | bf16 | `nvjet_sm121_tst_mma_...` for GEMM, `pytorch_flash::flash_fwd_kernel` for attention | Already optimized |
| Qwen Turbo NVFP4 | NVFP4 W4A4 | NVFP4 | `cutlass3x_sm120_bstensorop_..._ue4m3xe2m1` plus activation kernels | Measured, not implemented; dropped for grain |
| H3-Image fp8 | FP8 W8A8 per row | FP8 | CUTLASS 3.x FP8 device kernel; the activation quantization was separate eager kernels, and since #206 it is one Triton row kernel | Implemented; used for memory |
| H3-Image NVFP4 | encoder NVFP4 weight only, transformer NVFP4 W4A4 | encoder bf16, transformer NVFP4 | encoder `nvjet_sm121_tst_mma_...`, transformer `cutlass3x_sm120_...` | Dropped for grain |
| H3 video | encoder and transformers NVFP4 W4A4 | NVFP4 | `cutlass3x_sm120_...` | Implemented |
| LTX-2.5 enhancer | NVFP4 W4A4 with a static cache | NVFP4 | `cutlass3x_sm120_...` | Implemented |
| Drama-3 experts | block FP8 W8A8, 128 block | FP8 | fused Triton `fused_moe_kernel`, block M 16, 32 or 64 by pair count | Already optimized |
| YuE2 NVFP4 | NVFP4 W4A4 | NVFP4 | `cutlass3x_sm120_...` | Implemented |
| AuK Base and Flash | f32 or bf16 weights | bf16 autocast | `cutlass_80_tensorop_bf16_s16816gemm` through cuBLAS 12.9; the bundled cuBLAS 12.8 ran `magma_sgemmEx` (SIMT) | Implemented, 2026-12-06 |

A stored quantized weight is not proof of quantized compute. The H3-Image NVFP4 encoder is
the counter-example: its pack is NVFP4 weight only, and each run widens the weights to bf16.
The H3 video encoder is the other build, and it runs W4A4.

torchao's automatic kernel choice for rowwise FP8 fails on this stack with `RuntimeError:
cutlass cannot initialize`. `KernelPreference.TORCH` runs, and the H3-Image build sets it.

On the measured H3-Image transformer shapes, rowwise FP8 W8A8 was slower than bf16 for
every projection. At 4096 tokens: qkv 51.6 against 89.7 TFLOP/s, output 37.6 against 81.3,
up projection 88.0 against 99.6, down projection 36.6 against 89.1. The FP8 path spends
0.5 to 2.1 ms per layer in separate activation quantization kernels; #206 replaced them with
one Triton row kernel on 2026-12-06. The fp8 build is
still the default because the whole model at bf16 is about 127 GB, and this machine has
121.7 GiB. A build with an fp8 encoder and a bf16 transformer would need about 96 GiB
before activations. That build, an fp8 encoder with a bf16 transformer, was built and measured
on 2026-12-06, at `dd860f32`, before the Triton kernel (#206). On that tree it was faster on large
outputs and edits: a 2048 square took 21 to 22 s against 27 to 28 s for fp8, and a one-reference
2048 edit 57.9 s against 91.9 s. It was slower on small and cold runs. With the Triton kernel, fp8
is faster for every generate; see [fp8 and fp8-encoder time](#fp8-and-fp8-encoder-time-2026-12-07). It idled at 92.3 GiB after its first image and up to 103.9 after four references at 2048,
because the child kept the allocator pool of its largest job. Since 2026-12-07 the child frees
that pool after each answer, and the same sequence idles at 92.1 to 93.6 GiB.
A 2048 edit with four references peaked at 104.24 GiB warm and 102.80 GiB from a fresh load. The
fp8 build stays the default; the user made this build opt-in on 2026-12-06, as
`quantize = "fp8-encoder"`.

Attention at head dimension 128, bf16, no mask, non-causal, on the H3 and LTX shapes:

| Backend | 56 heads, 4096 | 56 heads, 8192 | 32 heads, 16384 |
| --- | ---: | ---: | ---: |
| Default, PyTorch SDPA | 87.2 TFLOP/s | 88.6 | 88.2 |
| Forced flash | 87.8 | 86.3 | 87.0 |
| Forced cuDNN | 95.6 | 94.0 | 93.9 |
| Forced efficient | 35.4 | 36.1 | 36.1 |
| Forced math | 2.4 | skipped, 14 GiB score matrix | skipped, 32 GiB |

The default is the bundled FlashAttention kernel, `pytorch_flash::flash_fwd_kernel`. The
cuDNN choice runs `cudnn_generated_fort_native_sdpa_sm80_flash_fprop_wmma_f16`. It is 5 to
12% faster, and its bf16 output differs from flash by a maximum of 9.8e-4 against a mean
magnitude of 3.0e-2. Both kernels are sm80 code. This wheel has no native SM121 attention
kernel. Rejected candidate: a scoped cuDNN choice is 5 to 12% faster on an attention-bound
edit, but it forces a backend and its output is not identical. The shipped backends keep
the default. A product A/B on H3-Image on 2026-12-06 agrees. Attention was 7.3% of the fp8
build's kernel time in an Nsight Systems timeline, and 8.8% of the fp8-encoder build's. Over
24 review cases, the forced cuDNN choice moved the warm request by -3 to +2%, inside the
run-to-run spread; four 1024 edits took 93.51 s against 93.70.

The H3 decoder down-projection is the one confirmed bias GEMM fault. At 1797 × 2048 × 8192,
a fused bias selected `cutlass_80_wmma_tensorop_bf16_s161616gemm` at 14.5 TFLOP/s and 4.15 ms.
A separate multiply and add selected `nvjet_sm121_tst_mma_128x224x64` at 70.5 TFLOP/s and
0.81 plus 0.04 ms. H3 video splits that projection. The fault is shape-specific. On the
LTX attention shapes, 8192 × 4096 × 4096 and 8192 × 12288 × 4096, the fused bias ran at 91.9
and 94.3 TFLOP/s. The split ran at 85.0 and 84.4, because the separate bias add cost more
than the better GEMM saved. The decode shape at 16 rows does not move. Do not apply the
split as a rule.

The resident figures for Qwen Turbo, H3-Image, LTX-2.5, H3, Drama-3 and YuE2 were measured
on this integrated device. They are used unchanged on a discrete card, so discrete
execution is unverified. AuK is the only provider that reads `is_integrated`; on Spark it
declares 16.2 GiB idle and a 15.3 GiB credit. A budget is not a credit. A build that was
not measured grants no credit, and another checkpoint grants no budget and no peak estimate
either. The Qwen rewriter's 15.8 GiB budget and 11.8 GiB credit apply only to the two default cards
at fp8.

Source: branch `gb10-compute`, the commits that add the CUDA probes and this section.
`scripts/measure/cuda/device_profile.py`, `baseline.py` and `attention.py` reproduce the
figures. The previous trace evidence for Qwen Turbo and the video attention shares is in the
2026-12-04 rows of the Spark workspace notes.

### Optimization outcomes, 2026-12-06

Each kernel-time share below comes from an Nsight Systems timeline of one request. No hardware
counter was read: Nsight Compute still stops at `ERR_NVGPUCTRPERM`. Kernel times come from CUDA
events. Studio times run through the studio on a port of their own, seed 7, with no other GPU job.

| Item | Evidence | Status |
| --- | --- | --- |
| AuK GEMMs | The bundled cuBLAS 12.8.3 ran every bf16 GEMM as the SIMT kernel `magma_sgemmEx`, 37 to 39% of a design's kernel time. cuBLAS 12.9 picks a tensor-core kernel. Warm requests took 23 to 41% less time. See [cuBLAS 12.9](#cublas-129-2026-12-06). | Shipped in #202 |
| H3 video rotary embedding | diffusers applies it to 96 of 128 channels with broadcast cos and sin, so eager PyTorch runs strided bf16 kernels. In an H3 Flash 1024 × 576 × 73 timeline its strided multiplies took 4% of kernel time. One 12,950-row chunk took 9.09 ms eager and 1.70 ms compiled, so the whole function is an estimated 13%, about 6 s of a 60 s generate. A `torch.compile` of that one function gave byte-identical clips. The base model's warm clip was faster in every round, the Flash warm clip not in every round, and the base cold clip landed up to 4.7 s above the eager range, 8.3 s in the first round. See the [H3 CUDA README](../../studio/l3_interface_adapters/gateways/video/cuda/minimax_h3/README.md#why-it-looks-like-this). | Rejected |
| LTX-2.5 projection on an sm80 kernel | `cutlass_80_tensorop_bf16_s16816gemm_relu_bf16_128x256` took 22% of the kernel time of a cold LTX-2.5 clip, 768 wide and 97 frames. It is the 9216 × 4096 × 4096 projection with its bias fused: 3.22 ms, 95.9 TFLOP/s in a CUDA-event bench. Without the bias the same GEMM runs `nvjet_sm121` in 2.96 ms. A separate bias add is estimated at about 0.66 ms, from its traffic at the 228 GB/s copy ceiling, more than the 0.27 ms gap. The measured split on the LTX attention shapes ran at 85.0 against 91.9 TFLOP/s fused. The feed-forward GEMMs already run `nvjet_sm121`. | Rejected |
| H3-Image attention backend | See the cuDNN paragraph above. | Rejected |
| Drama-3 decode | The CUDA graphs already ship. Warm generates took 1.35 to 1.41 s per audio second with them and 1.66 to 1.71 with `FISH_DRAMA3_CUDA_GRAPH=0`. In a timeline, `gemv` took 62% of kernel time and the fused MoE kernel 11%. | Already optimized |
| YuE2 decode | CUDA graphs and a static KV cache already ship. Warm decode with graphs: bf16 40.8 tokens/s against 36.6 eager, NVFP4 91 to 94 against 40.9. A compile in place of the graphs gained 1 to 2% and cost a 16 s first request. | Already optimized; compile rejected |
| H3 video NVFP4 activations | Each NVFP4 GEMM first takes the activation's absolute maximum for its per-tensor scale: the abs kernel 2.9 to 4.9%, the reduce 2.5% and the quantize kernel 2.9% of kernel time. The code is torchao 0.18's. The child now takes the amax in one pass, `torch.linalg.vector_norm(x, inf)`, and hands the input to torchao's own handlers; the quantize kernel is unchanged. The amax at 12,950 × 14,336 fell from 4.72 to 1.58 ms. Base H3 512 × 288 × 73 warm went from 102.21 and 101.35 s to 96.27 and 94.7 s, every clip byte-identical. See the [H3 CUDA README](../../studio/l3_interface_adapters/gateways/video/cuda/minimax_h3/README.md#why-it-looks-like-this). | Shipped in #205 |
| H3-Image fp8 activations | Each fp8 linear quantized its input in seven eager kernels, about 19% of kernel time in an Nsight trace. One Triton row kernel now does it in the same roundings. The bytes match torchao, and warm 1024 generates went from 6.06 to 6.53 s to 4.10 to 5.13 s. On 2026-12-07 a 2048 generate took 28.32 s with the kernel off and 21.0 to 21.4 s with it on, with equal pixels. See the [H3-Image CUDA README](../../studio/l3_interface_adapters/gateways/image/cuda/minimax_h3_image/README.md#fp8-activation-quantize). | Shipped in #206 |

### Image

#### Qwen-Image-2.1 Turbo CUDA (`qwen_image_2_1_turbo`)

| Request | Free drop (GiB) | Peak footprint (GiB) | Time (s) | Result | Source |
| --- | --- | --- | --- | --- | --- |
| generate, 512 × 512, 8 steps, bf16 (bf16, first run) | 34.72 | 18.75 | 26.0 | Decoded | 1 |
| generate, 512 × 512, 8 steps, bf16 | 0.01 | 2.16 | 3.0 | Decoded | 1 |
| generate, 768 × 768, 8 steps, bf16 | 2.90 | 2.18 | 7.0 | Decoded | 1 |
| generate, 1024 × 1024, 8 steps, bf16 | 3.81 | 2.18 | 12.0 | Decoded | 1 |
| generate, 1328 × 1328, 8 steps, bf16, decoded 1312 × 1312 | 5.76 | 2.20 | 20.0 | Decoded | 1 |

The free drops in this table came from one studio's case order, so a later case can reuse a
retained pool from an earlier one. The fresh-studio peaks that admission uses are under
[Memory estimates for admission](#memory-estimates-for-admission).

#### MiniMax H3-Image CUDA (`minimax_h3_image`)

The native-size study uses seed 7, six steps, and a resident child. The 1024-square generate and edit rows are medians of three runs; other rows use one request. These rows are Sources 4 and 5, before the Triton activation kernel (#206) and the allocator release (#216); the current warm fp8 times are in [fp8 and fp8-encoder time](#fp8-and-fp8-encoder-time-2026-12-07).
Peak RSS is the largest sampled process-tree resident memory. It can omit GPU allocations.

| Request | Peak RSS (GiB) | Time (s) | Result | Source |
| --- | ---: | ---: | --- | --- |
| fp8 generate 1024x576 | 1.43 | 38.42 | Decoded 1024 × 576 | 4 |
| fp8 generate 1024x1024 | 1.57 | 39.87 | Decoded 1024 × 1024 (3 runs) | 5 |
| fp8 generate 2048x2048 | 1.45 | 56.23 | Decoded 2048 × 2048 | 4 |
| fp8 edit 1024x576 | 1.75 | 50.54 | Decoded 1024 × 576 | 4 |
| fp8 edit 1024x1024 | 1.88 | 51.92 | Decoded 1024 × 1024 (3 runs) | 5 |
| fp8 edit 2048x2048 | 1.77 | 68.38 | Decoded 2048 × 2048 | 4 |
| fp8 edit match | 1.80 | 64.32 | Decoded 1600 × 900 | 4 |
| fp8 edit four | 2.01 | 90.76 | Decoded 1024 × 1024 | 4 |
| nvfp4 generate 1024x576 | 1.33 | 19.36 | Decoded 1024 × 576 | 4 |
| nvfp4 generate 1024x1024 | 1.38 | 20.92 | Decoded 1024 × 1024 (3 runs) | 5 |
| nvfp4 generate 2048x2048 | 1.36 | 34.30 | Decoded 2048 × 2048 | 4 |
| nvfp4 edit 1024x576 | 1.74 | 29.51 | Decoded 1024 × 576 | 4 |
| nvfp4 edit 1024x1024 | 1.77 | 31.23 | Decoded 1024 × 1024 (3 runs) | 5 |
| nvfp4 edit 2048x2048 | 1.75 | 44.29 | Decoded 2048 × 2048 | 4 |
| nvfp4 edit match | 1.78 | 41.24 | Decoded 1600 × 900 | 4 |
| nvfp4 edit four | 1.98 | 64.79 | Decoded 1024 × 1024 | 4 |

A batch is a chain of single runs. Measured 2026-12-02 on the DGX Spark through the Studio API,
fp8, transformers 5.24.1, seed 7: an edit with four 1024 × 1024 references and `count: 4`
returned four 1024 × 1024 images in 407.4 s, about four times the single "fp8 edit four" row.
Free memory went no lower than 50.2 GiB. With the model loaded, four 1024 × 1024 generates took
23.2 s. A cancel 10 s into a four-image generate ended the run 1 s later as `cancelled`, with the
finished image kept. Cancel stops the child, so the next generate reloaded the pack: 49.4 s against
about 6 s warm.

##### fp8 and fp8-encoder time, 2026-12-07

Measured through the Studio API on port 18766, resident child, six steps, seed 7, memory check
off, with 8766 stopped. Each figure is the request's elapsed time, warm, as the mean of two
runs where two ran; a first request after a load is left out. The fit takes the other rows; the
rows marked "held" were named before the fit and kept out of it. "fp8-encoder" is the mixed
build: fp8 text encoder, bf16 transformer.

| Request | fp8 (s) | fp8 estimate | fp8-encoder (s) | fp8-encoder estimate |
| --- | ---: | ---: | ---: | ---: |
| generate 1024 × 576 | 2.69 | 2.7 | 3.90 | 3.9 |
| generate 1024 × 1024 | 4.50 | 4.3 | 6.12 | 6.3 |
| generate 1152 × 864 | 4.02 | 4.1 | 6.25 | 6.1 |
| generate 864 × 1536 (held) | 5.21 | 5.4 | 7.85 | 7.8 |
| generate 1536 × 864 (held) | 5.30 | 5.4 | 7.70 | 7.8 |
| generate 2048 × 2048 | 21.20 | 20.4 | 21.97 | 21.2 |
| generate 2560 × 1440 | 16.68 | 17.3 | 18.15 | 18.9 |
| four generates at 1024 (held), per image | 4.02 | 4.3 | 5.78 | 6.3 |
| edit match, one reference at 1024 | 15.42 | 17.8 | 18.36 | 18.1 |
| two edits, one reference at 1024 (held), per image | 14.57 | 17.8 | 17.50 | 18.1 |
| edit 1024, two references at 1024 (held) | 36.47 | 32.6 | 31.13 | 32.3 |
| edit match, four references at 1024 | 77.23 | 65.4 | 60.51 | 61.8 |
| edit 1024, one reference at 2048 | 51.27 | 45.0 | 40.34 | 38.6 |
| edit 1024 × 576, one reference at 2048 | 44.62 | 40.5 | 36.65 | 35.4 |
| edit match, one reference at 1536 × 864 (held) | 33.32 | 26.2 | 28.83 | 24.8 |
| edit match, one reference at 2048 | 76.36 | 79.1 | 58.43 | 61.7 |
| edit match, four references at 2048 | 249.50 | 278.6 | 202.85 | 191.4 |

The engine resizes each reference's short edge into 1024 to 2048 and attends to all of its
pixels, so a reference costs by its own size, whatever the output's. One reference at 2048 with
a 1024 × 576 output took 44.6 s on fp8, where the estimate before this fit read 19.6 s. Four
references at 1024 took 77.2 s against 51.3 s for one at 2048, the same pixels, so each
reference also pays a fixed cost, mostly its encode. The estimate reads the output's pixels plus
each reference's pixels at its resized size, and charges each reference 6.80 s on fp8 and 7.75 s
on fp8-encoder. The worst miss is a long reference: 1536 × 864 grows to 1824 × 1024, and that
edit reads 21% low on fp8 and 14% low on fp8-encoder.

The first request after a load took 41.2 s (empty Triton cache) and 45.1 s (warm cache) more
than a warm one on fp8, and 57.0 and 60.5 s more on fp8-encoder. The compile cost is inside that
spread, so it is not measured on its own.

fp8 is faster for every generate and for an edit with one reference at 1024. fp8-encoder is
faster for two or more references, by 15% at two and 22% at four at 1024, and for any reference
of about 1536 or larger, by 13% to 23%.

#### NVFP4 configurations

These rows use the Qwen NVFP4 configuration or the H3 NVFP4 backend. The process footprint was not sampled in this table.

| Request | Free drop (GiB) | Time (s) | Result | Source |
| --- | --- | --- | --- | --- |
| `qwen_image_2_1_turbo`: generate, NVFP4, 512 × 512, 8 steps, reported steps 8 (first run) | 34.86 | 31.1 | Decoded | 2 |
| `qwen_image_2_1_turbo`: generate, NVFP4, 512 × 512, 8 steps, reported steps 8 | 0.01 | 3.0 | Decoded | 2 |
| `qwen_image_2_1_turbo`: generate, NVFP4, 768 × 768, 8 steps, reported steps 8 | 2.94 | 6.0 | Decoded | 2 |
| `qwen_image_2_1_turbo`: generate, NVFP4, 1024 × 1024, 8 steps, reported steps 8 | 3.32 | 11.0 | Decoded | 2 |
| `qwen_image_2_1_turbo`: generate, NVFP4, 1328 × 1328, 8 steps, reported steps 8, decoded 1312 × 1312 | 5.69 | 18.0 | Decoded | 2 |
| `qwen_image_2_1_turbo`: edit, NVFP4, 512 out, 1 reference, reported steps 8 | 0.21 | 3.1 | Decoded | 2 |
| `qwen_image_2_1_turbo`: edit, NVFP4, 1344 out, 1 reference at 2048, reported steps 8 | 6.50 | 25.2 | Decoded | 2 |

#### Edit requests

These requests compare generate and edit paths. Each timing includes the recorded request lifecycle.

| Request | Time (s) | Source |
| --- | --- | --- |
| Qwen generate, 512 × 512, 8 steps, warm | 3.0 | 1 |
| Qwen edit, one reference, match | 4.1 | 1 |
| Qwen edit, two references, match | 4.2 | 1 |

#### Prompt enhancement

Each timing includes a fresh enhancer load. H3 stores its prompt encoder as NVFP4 and expands it to BF16 at runtime.

What each enhancer costs before it writes, measured on 18 November 2026. Each figure is the
child's own `loaded ... in` line, or the time to its first sign of work where it has none.

| Enhancer | Machine | Environment | Load | First rewrite |
| --- | --- | --- | --- | --- |
| H3 Image PE | spark | cached, 188 ms | 182.5 s | not run |
| Qwen PE T2I | spark | cached, 4 ms | 4.5 s | 40 s |
| Qwen PE I2I | spark | cached, 2 ms | 4.9 s | 98 s |
| Gemma 3 for LTX | office, MLX | cached | about 2 s | 7 s |

The H3 encoder stores NVFP4 and expands it to BF16, so its load is the expansion and the
encoder computes in BF16 after it; that expansion is the whole cost. The other three load
weights directly, which is why they start in seconds. The Qwen and Gemma figures were taken
with the card already in the page cache, so a cold disk read adds to them. A rewrite keeps
the card resident, which is why the first-press figures below are much larger than a warm
press.

| Request | Time (s) | Result | Source |
| --- | --- | --- | --- |
| Rewrite for generate, first press | 109.3 | Structured result retained | 2 |
| Rewrite for edit, with a picture | 246.7 | Structured result retained | 2 |
| Enhance for generate, first press | 315.8 | Structured result retained | 3 |
| Enhance for edit, with a picture | 415.2 | Structured result retained | 3 |
| H3 enhance for edit, two references | 407.2 | Structured result retained | 3 |

### Video

#### LTX-2.5 CUDA (`ltx_2_5`)

| Request | Free drop (GiB) | Peak footprint (GiB) | Time (s) | Result | Source |
| --- | --- | --- | --- | --- | --- |
| generate, 768 × 448, 97 frames, distilled eight-step schedule | 0.32 | 12.43 | 46.4 | Decoded | 1 |
| generate, 1280 × 704, 97 frames, distilled eight-step schedule | 8.38 | 13.13 | 117.4 | Decoded | 1 |
| generate, 768 × 768, 97 frames, distilled eight-step schedule | 5.66 | 12.81 | 76.4 | Decoded | 1 |
| generate, 768 × 512, 97 frames, one keyframe at frame 0, strength 1.0 | 0.04 | 11.84 | 56.5 | Decoded | 1 |

The following LTX-2.5 requests use BF16, 97 frames, 24 fps, audio, and prompt enhancement. Their process footprint was not sampled.

| Size | Model state | Time (s) |
| --- | --- | --- |
| 768×768 | Fresh child; includes model loading | 114.041 |
| 1280×704 | Model resident; first request at this size | 121.371 |

#### MiniMax H3 CUDA (`minimax_h3`)

Measured on 2026-11-20 through the Studio operations API, from commit `3076ad7`: 512 × 288, 124
frames, seed 7, one request at a time, in Fast mode (20 steps) except the cancelled run. An idle studio with the model loaded
had 62 GiB less free memory than before its first clip.

| Request | Time (s) | Result |
| --- | --- | --- |
| generate, text, first clip of the child, load included | 226.7 | Decoded |
| generate, text, warm | 82.3 | Decoded |
| generate, first and last frame, warm | 88.5 | Decoded |
| generate, one picture and a 5 s audio track, warm | 360.6 | Decoded; this run muxed the input track, which `502393f` replaced with the generated sound at no change to the run |
| generate, 50 steps, cancelled at 60 s | 62.1 | Cancelled at step 19 |

The estimate's fit came from five more warm runs on 2026-11-21, from commit `502393f`: text, Fast
mode, seed 7. A step is the gap between two step reports.

| Request | Time per step (s) | Time (s) | Result |
| --- | --- | --- | --- |
| generate, 512 × 288, 124 frames | 3.30 | 79.5 | Decoded |
| generate, 512 × 512, 124 frames | 6.14 | 145.0 | Decoded |
| generate, 1024 × 576, 124 frames | 17.86 | 380.8 | Decoded |
| generate, 1280 × 704, 124 frames | 33.09 | 716.7 | Decoded |
| generate, 512 × 288, 345 frames | 11.52 | 271.3 | Decoded |

Pictures were measured on 2026-11-24 through the Studio operations API, from commit `6a9f2a0`:
512 × 288, 124 frames, seed 7, Fast mode, one request at a time. Free memory was 124.6 GiB before
the first clip and 47.7 GiB at its last step, one sample, not a sampled peak.

| Request | Time (s) | Result |
| --- | --- | --- |
| generate, two pictures, first clip of the child, load included | 527.9 | Decoded |
| generate, one picture and a 5 s audio track, warm | 222.9 | Decoded |

The [H3 CUDA notes](../../studio/l3_interface_adapters/gateways/video/cuda/minimax_h3/README.md)
hold the FP8 and NVFP4 comparison and the load measurements.

#### HyperFlow H3 Flash CUDA (`minimax_h3_flash`)

Measured on 2026-11-24 through the Studio operations API, from commit `1fe5643`: six steps, seed
7 unless the row says otherwise, one request at a time. An idle studio with the model loaded had
43.1 GiB less available memory than before its first clip. A step is the gap between two step
reports, read once a second.

| Request | Time per step (s) | Time (s) | Result |
| --- | --- | --- | --- |
| generate, 512 × 288, 124 frames, first clip of the child, load included | | 128.6 | Decoded |
| generate, 512 × 288, 124 frames | 3.0 | 32.1 | Decoded |
| generate, 512 × 512, 124 frames | 5.0 | 58.2 | Decoded |
| generate, 1024 × 576, 124 frames | 16.1 | 138.5 | Decoded |
| generate, 1280 × 704, 124 frames | 30.1 | 261.7 | Decoded |
| generate, 512 × 288, 345 frames | 10.0 | 109.3 | Decoded |
| generate, 512 × 288, seeds 8 and 9 | 3.0 | 33.1, 35.1 | Decoded |
| generate, two pictures, 512 × 288 | 17.1 | 142.5 | Decoded |
| generate, two pictures, 512 × 288, seeds 8 and 9 | 17.1 | 141.4, 140.4 | Decoded |
| generate, two pictures, 1024 × 576 | 39.2 | 304.9 | Decoded |
| generate, one picture and a 5 s audio track, 512 × 288 | 9.0 | 82.2 | Decoded |
| generate, first frame, 512 × 288 | 3.0 | 34.1 | Decoded |
| generate, first and last frame, 512 × 288 | 3.0 | 36.2 | Decoded |
| generate, 1024 × 576, cancelled at 40 s | | 41.1 | Cancelled at step 3, 1.0 s after the request |

Pictures were measured again on 2026-12-08 through the Studio operations API, from commit
`932ece86`: 512 × 288 pictures, 73 frames, seed 7, one request at a time, warm. The 5 s track had
the reference role.

| Request | Time per step (s) | Time (s) | Result |
| --- | --- | --- | --- |
| generate, one picture, 512 × 288 | 12.1 | 101.1, 98.4, 98.4 | Decoded |
| generate, one picture and a 5 s audio track, 512 × 288 | 12.2 | 100.7, 101.1 | Decoded |
| generate, two pictures, 512 × 288 | 30.6 | 226.7 | Decoded |
| generate, one picture, 1024 × 576 | 23.3 | 173.5 | Decoded |
| generate, one picture, 512 × 288, first clip of the child, load included | | 192.0 | Decoded |

Two pictures at 512 × 288 took 17.1 s a step at 124 frames on 2026-11-24, and 30.6 s a step at
73 frames on 2026-12-08. The cause is not known yet.

The text clips' sound measured 6.8 dB quieter than base H3 at seed 7 through the same path; the
picture clips were level. The child lifts a text-only clip's sound by 6.8 dB to match base H3.

On 2026-12-11 on Spark, seed 42, 124 frames, integrated LUFS and true peak:

| Run | Base | Flash with the lift | Flash without it |
|---|---|---|---|
| Edit of a clip | -41.5 / -29.9 dBFS | -15.3 / -2.7 dBFS | -22.1 / -9.4 dBFS |
| Picture + reference clip | -33.8 / -20.0 dBFS | -22.8 / -12.3 dBFS | -29.6 / -18.6 dBFS |
| Text | -50.5 | -46.7 | |

A Flash run with a source or listed media is louder than Base without the lift, so it gets none.

On 2026-12-04 the video decoder's down projections began adding their bias after the multiply. Fused,
that one shape ran on an sm80 kernel at 13.6 TFLOP/s and took 26 of the 56 s a 1280 × 704 decode
spent. A text clip at 1280 × 704, 124 frames, seed 7, through the studio on port 8770 with no other
GPU job:

| Build | First clip of the child (s) | Warm clip (s) |
| --- | --- | --- |
| Before | 346.5 | 251.9 |
| After | 330.6 | 225.7 |

Two runs of each build gave byte-identical files. Between the builds, the decoded frames measured
42.4 dB PSNR on the worst frame and 44.2 dB median, and the differences sit on edges.

A switch to `minimax_h3` released Flash before base H3 loaded, and a switch back released
base H3, under `[memory] policy = "boundary"` at 84%. The two did not stay loaded together.

#### H3 CUDA with references, and its source modes

These rows ran on the DGX Spark through the Studio API, NVFP4, the full schedule, one job
at a time. The drop is how far MemAvailable fell below the idle studio's baseline, so it holds the
resident weights; the lowest available is the sampler's floor. A row is warm unless it says cold.

Extend and video to audio on base H3 ran on 2026-12-10 from main `269f72e1`, seed 42, with synthetic
sources (testsrc2 and a 330 Hz sine, stereo 48 kHz). The first row was cold. The last row's final
minute overlapped a disk scan on the same machine, which can only lower the floor.

| Request | Drop (GiB) | Lowest available (GiB) | Time (s) | Result |
| --- | --- | --- | --- | --- |
| extend a 49-frame 512 × 288 source by 124 frames, cold | 70.73 | 47.77 | 194.57 | Decoded |
| extend a 145-frame 512 × 288 source by 124 frames | 65.88 | 52.62 | 52.99 | Decoded |
| extend a 49-frame 1280 × 704 source by 124 frames | 75.93 | 42.57 | 491.1 | Decoded |
| extend a 145-frame 1280 × 704 source by 124 frames | 76.74 | 41.76 | 492.06 | Decoded |
| extend a 145-frame 1280 × 704 source by 328 frames | 100.71 | 17.79 | 1790.31 | Decoded |
| video to audio, 124-frame 512 × 288 source | 68.20 | 50.3 | 55.25 | Decoded |
| video to audio, 345-frame 512 × 288 source | 69.61 | 48.89 | 166.12 | Decoded |
| video to audio, 124-frame 1280 × 704 source | 73.31 | 45.19 | 416.37 | Decoded |

The rest of that calibration ran on 2026-12-11 from main `b660e3ef`, seed 0, with the same kind
of synthetic sources, Base and then Flash.

| Request | Model | Drop (GiB) | Lowest available (GiB) | Time (s) | Result |
| --- | --- | --- | --- | --- | --- |
| video to audio, 345-frame 1280 × 704 source | Base | 90.43 | 28.57 | 1812.26 | Decoded |
| video to audio, 345-frame 1152 × 896 source | Base | 95.63 | 23.37 | 2238.96 | Decoded |
| edit to 1280 × 704 × 124, one picture | Base | 75.66 | 43.33 | 452.16 | Decoded |
| edit to 1280 × 704 × 124, nine pictures | Base | 81.92 | 37.08 | 576.81 | Decoded |
| extend a 49-frame 512 × 288 source by 124 frames | Flash | 48.40 | 70.6 | 38.04 | Decoded |
| extend a 145-frame 512 × 288 source by 124 frames | Flash | 48.65 | 70.35 | 38.73 | Decoded |
| extend a 49-frame 1280 × 704 source by 124 frames | Flash | 60.28 | 58.71 | 360.2 | Decoded |
| extend a 145-frame 1280 × 704 source by 124 frames | Flash | 60.93 | 58.06 | 363.5 | Decoded |
| extend a 145-frame 1280 × 704 source by 328 frames | Flash | 81.58 | 37.41 | 1289.93 | Decoded |
| video to audio, 124-frame 512 × 288 source | Flash | 51.56 | 67.43 | 45.83 | Decoded |
| video to audio, 345-frame 512 × 288 source | Flash | 52.55 | 66.44 | 134.06 | Decoded |
| video to audio, 124-frame 1280 × 704 source | Flash | 53.08 | 65.92 | 321.3 | Decoded |
| video to audio, 345-frame 1280 × 704 source | Flash | 62.45 | 56.54 | 1351.02 | Decoded |
| edit to 1280 × 704 × 124, one picture | Flash | 60.67 | 58.32 | 343.74 | Decoded |
| edit to 1280 × 704 × 124, nine pictures | Flash | 65.58 | 53.41 | 438.38 | Decoded |

Generate with reference clips and sounds ran on 2026-12-11, seed 42. Rows marked B ran on a measurement
build of `1e03b4e7` that takes three clips and three sounds; the others ran on `1e03b4e7`, except
the last, on `b5bbf822`. The B clips are 3.0 s at 512 × 288, the picture 512 × 512, and the sounds
6.0 s (speech, a drum loop) and 5.0 s. The other clips are 1920 × 1080 at 24 fps with sound,
1320 × 400 for the 345-frame clip, and the pictures 1024 × 576. Packed rows count the target and
the references together, as the memory estimate reads them. The 108,908-row run is the last
point of the media line; past it a Generate with media has no figure. Each cell reads time (s), lowest
available (GiB), drop (GiB).

| Request | Packed rows | Base | Flash |
| --- | --- | --- | --- |
| B: 512 × 288 × 73, one clip | 6,292 | 49.2, 52.78, 65.97 | 39.2, 70.13, 48.62 |
| 512 × 288 × 124, a picture and a 5.0 s sound | 7,038 | 42.5, not recorded, 63.40 | 34.6, not recorded, 46.09 |
| B: 512 × 288 × 124, a picture, speech, then the drum | 7,082 | 43.9, 55.46, 63.28 | 33.3, 72.72, 46.03 |
| B: the same, the drum first | 7,082 | 44.8, 55.47, 63.27 | 34.9, 72.30, 46.44 |
| B: 512 × 288 × 124, a picture and three sounds | 7,482 | 45.5, 55.41, 63.33 | 34.8, 72.35, 46.40 |
| 512 × 288 × 124, a 3.0 s clip with its sound | 8,862 | 66.9, not recorded, 66.81 | 53.5, not recorded, 49.15 |
| B: 512 × 288 × 73, two clips | 9,172 | 78.9, 52.70, 66.05 | 64.6, 70.09, 48.66 |
| B: 512 × 288 × 124, a clip with its sound, two sounds and a picture | 10,188 | 77.5, 52.48, 66.27 | 61.2, 69.60, 49.14 |
| B: 512 × 288 × 73, three clips | 12,052 | 110.5, 51.43, 67.31 | 90.2, 68.27, 50.48 |
| 512 × 288 × 345, one 14.375 s clip, no sound | 33,856 | 353.88, 47.48, 70.93 | 276.15, 63.76, 55.12 |
| the same clip with a drum track | | 375.28, 47.41, 71.49 | 283.17, 63.94, 54.94 |
| 1280 × 704 × 124, a 5.17 s clip with its sound | 39,580 | 437.5, 43.75, 75.21 | 335.0, 59.95, 59.01 |
| 1280 × 704 × 124, the same clip and nine pictures | 47,644 | 561.6, 36.36, 82.60 | not recorded, not recorded, 67.10 |
| 1280 × 704 × 345, a 14.40 s clip with its sound | 108,908 | 2228.53, 12.73, 105.90 | 1667.92, 31.61, 87.02 |
| 512 × 288 × 107, three 107-frame 1320 × 400 clips | | 200.41, 51.81, 67.16 | 158.95, 67.00, 51.94 |

Swapping the order of the two sounds changed the digests of the video and the sound on both
models, at the same seed. The
345-frame rows and the 107-frame row set the reference row limit of a Generate: the 345-frame
clip with its sound takes 16,858 reference rows, the limit, and three 107-frame clips take 14,784.

### Voice

#### Drama-3 CUDA (`drama_3`)

| Request | Free drop (GiB) | Peak footprint (GiB) | Time (s) | Result | Source |
| --- | --- | --- | --- | --- | --- |
| generate, 7 words, 5.4 s of decoded audio at 44100 Hz | 0.41 | 4.06 | 8.0 | Decoded | 1 |
| generate, 13 words, one delivery cue | 0.36 | 4.06 | 7.0 | Decoded | 1 |
| generate, 83 words, 32.6 s of decoded audio at 44100 Hz | 1.38 | 4.06 | 45.1 | Decoded | 3 |
| generate, 83 words, 32.6 s of decoded audio at 44100 Hz (second pass) | 1.30 | 4.07 | 45.1 | Decoded | 3 |
| clone, 7 s reference, 4.5 s of decoded audio at 44100 Hz | 0.31 | 4.19 | 7.1 | Decoded | 1 |
| generate, Traditional Chinese, 3.7 s of decoded audio at 44100 Hz | 0.02 | 3.97 | 6.0 | Decoded | 1 |
| generate, Simplified Chinese, 3.9 s of decoded audio at 44100 Hz | 0.32 | 3.97 | 6.0 | Decoded | 1 |
| generate, Traditional Chinese, 19.6 s of decoded audio at 44100 Hz | 2.07 | 4.03 | 27.1 | Decoded | 1 |
| generate, no reference, 4.2 s of decoded audio at 44100 Hz | 0.35 | 4.03 | 6.0 | Decoded | 1 |
| clone, synthetic zh_TW reference, 3.6 s of decoded audio at 44100 Hz | 0.30 | 4.07 | 6.1 | Decoded | 1 |
| clone, 4.6 s human reference, 2.7 s of decoded audio at 44100 Hz | 0.25 | 4.07 | 5.0 | Decoded | 1 |
| clone, 10 s human reference, 2.7 s of decoded audio at 44100 Hz | 0.29 | 4.07 | 5.1 | Decoded | 1 |

### Music

#### YuE2 CUDA (`yue_2`)

| Request | Free drop (GiB) | Peak footprint (GiB) | Time (s) | Result | Source |
| --- | --- | --- | --- | --- | --- |
| nvfp4, generate, style and one lyric line, 104.4 s of decoded audio at 48000 Hz | 10.29 | 5.35 | 120.3 | Decoded | 1 |
| nvfp4, generate, Mandarin style and lyric, 34.6 s of decoded audio at 48000 Hz | 3.30 | 5.47 | 33.1 | Decoded | 1 |
| bf16, generate, style and one lyric line, 67.6 s of decoded audio at 48000 Hz | 6.90 | 9.66 | 117.2 | Decoded | 3 |
| bf16, generate, Mandarin style and lyric, 41.7 s of decoded audio at 48000 Hz | 6.19 | 9.78 | 98.2 | Decoded | 1 |
| fp8, generate, style and one lyric line, 65.0 s of decoded audio at 48000 Hz | 18.59 | 14.29 | 203.4 | Decoded | 2 |
| fp8, generate, Mandarin style and lyric, 56.9 s of decoded audio at 48000 Hz | 6.64 | 11.26 | 131.3 | Decoded | 2 |
| generate, one repeated line, 159 characters, 39.8 s of decoded audio at 48000 Hz | 6.47 | 9.90 | 91.2 | Decoded | 1 |
| generate, one repeated line, 311 characters, 77.6 s of decoded audio at 48000 Hz | 7.18 | 9.93 | 137.3 | Decoded | 1 |
| generate, one repeated line, 463 characters, 84.9 s of decoded audio at 48000 Hz | 6.54 | 9.96 | 144.3 | Decoded | 1 |
| generate, style and no lyrics, 187.5 s of decoded audio at 48000 Hz | 6.70 | 10.16 | 231.5 | Decoded | 1 |

The rows above predate 2026-12-04. Before then, each song moved the generator to the CPU before the
audio decode, and on the Spark that copy took about 46 s with the GPU idle. Since then the generator
stays on the GPU. The same style and short lyric, 57.2 s of audio for bf16 and 61.4 s for nvfp4, ran
through the studio on port 8770 with no other GPU job:

| Backend | Before, warm (s) | After, warm (s) | Lowest MemAvailable, before and after (GiB) |
| --- | --- | --- | --- |
| `yue_2` (bf16) | 110.9, 103.7 | 61.9, 62.5 | 99.2, 98.8 (both backends in one run) |
| `yue_2_nvfp4` | 70.9, 49.3 | 36.3, 36.1 | |

The audio samples were identical before and after. A hash of the WAV file still changes on every
run, because the file's `PEAK` chunk holds the time it was written, so compare the samples instead.

On 2026-12-08 the child began to land the generator on the GPU itself, one tensor at a time
through ordinary memory. Before, the engine moved the model while its tensors were still mapped
from the checkpoint, and a mapped tensor reaches the GPU at about 0.14 GB/s on the Spark. Each
case ran a fresh studio on another port with no other GPU job. Cold means the weight files were
evicted from the page cache first. The bf16 and nvfp4 audio was identical before and after, on
12 bf16 songs and 6 nvfp4 songs:

| Backend, first song | Before (s) | After (s) | Peak free drop over every song, before and after (GiB) |
| --- | --- | --- | --- |
| `yue_2` (bf16), cold | 90.55, 95.24 | 44.02, 45.40 | 15.80-16.11, 11.53-11.91 |
| `yue_2` (bf16), warm | 80.71 | 38.15 | |
| `yue_2_nvfp4`, cold | 69.19 | 51.45 | 9.00-9.21, 8.76-8.99 |
| `yue_2_nvfp4`, warm | 58.87 | 43.13 | |

The second song in the same studio did not change: 26.19 against 26.40 s for bf16, 31.80 against
31.82 s for nvfp4.

fp8 changed on purpose. The engine quantizes the AR layers before its own move, so the first song
after a load used to quantize them on the CPU and every later song on the GPU, and the two round
differently. The same short request, three times after one fresh load, before and after:

| `yue_2` fp8 | First song (s) | Peak free drop, first song (GiB) | Audio of songs 1, 2 and 3 |
| --- | --- | --- | --- |
| Before | 128.36 | 19.32 | 68d88cd4, 91b7d448, 91b7d448 |
| After | 118.62 | 18.54 | 91b7d448, 91b7d448, 91b7d448 |

#### BF16 lyric lengths

The first and warm short requests use the same worker. The other cases use their recorded model states.

| Request | Free drop (GiB) | Time (s) | Result | Source |
| --- | --- | --- | --- | --- |
| `yue_2`: generate, bf16, 33 characters, 67.6 s of decoded audio at 48000 Hz (first run) | 17.87 | 207.4 | Decoded | 3 |
| `yue_2`: generate, bf16, 272 characters, 79.5 s of decoded audio at 48000 Hz | 5.64 | 147.3 | Decoded | 1 |
| `yue_2`: generate, bf16, 413 characters, 222.1 s of decoded audio at 48000 Hz | 7.82 | 333.9 | Decoded | 1 |
| `yue_2`: generate, bf16, 535 characters, 136.0 s of decoded audio at 48000 Hz | 6.13 | 198.4 | Decoded | 1 |
| `yue_2`: bf16, style and one lyric line | 1.72 | 17.0 | Succeeded (structured result) | 1 |

Longer lyrics on bf16, 2026-12-29. None reached a token budget. The first five rows ran through the
studio API with the limit raised in memory. The last four ran in a child of their own beside the idle
studio, with a token budget of 15,000 that none of them needed. A speech recognizer heard every verse
and bridge line of those four: 40 of 40 in English and 38 of 38 in Chinese, on both seeds. An earlier
check of the first five compared words by position and heard fewer lines on seed 8. It was not
repeated with the better comparison, so it settles nothing.

| Lyric | Seed | Song (s) | Tokens | Time (s) |
| --- | --- | --- | --- | --- |
| 776 characters, English | 8 | 162.6 | 5,856 | 183 |
| 1,193 characters, English | 7 | 239.1 | 8,784 | 307 |
| 1,193 characters, English | 8 | 203.1 | 7,376 | 236 |
| 1,582 characters, English | 7 | 186.0 | 6,848 | 217 |
| 359 characters, Chinese | 7 | 159.0 | 5,424 | 171 |
| 2,636 characters, English | 7 | 304.2 | 10,784 | 354 |
| 2,636 characters, English | 8 | 301.7 | 11,088 | 362 |
| 804 characters, Chinese | 7 | 270.0 | 8,928 | 303 |
| 804 characters, Chinese | 8 | 235.9 | 8,048 | 258 |

#### Transcription and Cover

These requests use a verified public 20-second reference. The repeat uses the same worker and cached transcription. HTTP (Hypertext Transfer Protocol) time includes polling; native time measures the operation. RSS means resident set size.

| Request | HTTP time (s) | Native time (s) | Free drop (GiB) | Peak RSS (GiB) |
| --- | --- | --- | --- | --- |
| transcribe first | 27.144 | 26.81980 | 5.809 | 13.10 |
| transcribe repeat | 1.068 | 0.07597 | -0.036 | 9.76 |
| cover | 72.229 | 71.25909 | 6.615 | 9.86 |

The 2026-12-05 follow-up ran Generate, Transcribe, Cover and Generate again on one studio,
then two NVFP4 generates. Peak is the whole-machine drop from before the request. Idle is
the drop after it.

| Step | Wall (s) | Peak (GiB) | Idle (GiB) |
| --- | ---: | ---: | ---: |
| bf16 generate, first | 99.56 | 16.03 | 11.8 |
| bf16 transcribe | 7.78 | 2.94 | 14.7 |
| bf16 cover | 24.83 | 1.26 | 13.7 |
| bf16 generate, warm | 39.28 | 2.57 | 13.4 |
| nvfp4 generate, first | 54.89 | 9.52 | 6.9 |
| nvfp4 generate, warm | 29.61 | 1.65 | 7.0 |

The transcriber stays loaded after its first use. The bf16 child idles at 14.7 GiB after a
transcription, and a later cover releases its temporary blocks to 13.7. The provider footprint
is 14.8 GiB, the measured 14.7 rounded up. The transcribe peak of 2.94 GiB is inside the
23.0 GiB estimate. The warm generate is 40 s against 100 s cold.

The NVFP4 sequence on 2026-12-05 ran Generate, Transcribe, Cover with the cached reference,
Cover with a new reference, Generate and Release on one child. The child's cache key is the
reference hash and the transcription task. The cached cover hit it, and the new reference
missed and re-transcribed. The ABC files were 568 to 685 characters. All WAV files were 48 kHz
stereo, finite and non-silent. Peak is the whole-machine drop from before the request.

| Step | Wall (s) | Peak (GiB) | Idle (GiB) | Cache |
| --- | ---: | ---: | ---: | --- |
| generate, first | 56.48 | 7.62 | 7.2 | |
| transcribe | 6.21 | 3.11 | 10.3 | miss |
| cover, cached reference | 22.00 | 1.87 | 9.6 | hit |
| cover, new reference | 27.71 | 2.52 | 9.3 | miss |
| generate, warm | 30.00 | 2.69 | 9.3 | |
| release | | | 0 | |

The NVFP4 child held 2.73 GiB allocated after load. The first transcription took it to 5.25,
of which 2.52 GiB is the transcriber. After a cover it held 5.50 allocated and 5.76 reserved,
so 0.26 GiB was retained blocks. The transcriber stays for the child's life, so the NVFP4
footprint is 10.3 GiB and the bf16 footprint is 14.8. The admission credit is the
pre-transcription idle, 7.2 GiB on nvfp4 and 11.8 on bf16. A section that picks the other
quantization moves the budget, the credit and the estimate together. The release emptied the resident list,
left no compute process, and returned MemAvailable to 118 GiB. The NVFP4 transcribe and cover
paths are now measured.

### Memory estimates for admission

The CUDA figures that admission uses were measured on 2026-11-28 on this machine, through the
studio API, one job at a time, with a fresh studio for each backend. Free memory is MemAvailable,
sampled five times a second from before the submit to the terminal status. A cold row includes
the model load; a warm row is the peak above the idle model, read from the baseline before the
load. Each estimate is the highest measured peak for its workflow, rounded up. The H3-Image
reference cost is the exception: it is a fit, and a test checks that it covers every measured
row. A load spike and a warm transient do not overlap, so each is charged alone. LTX-2.5 moves
on a straight line in latent tokens and the two H3 backends on a straight line in packed rows,
and each line continues past its largest measured clip.

| Backend | Cold peak (GiB) | Largest warm transient (GiB) | Footprint (GiB) | Estimate (GiB) |
| --- | ---: | ---: | ---: | --- |
| Qwen Turbo CUDA bf16 | 37.01 | 38.71, 10 references | 34.0 | 44.9 small, 52.3 above 1.2 MP; 69.2 edit, 74.3 above 4 references, 98.8 above 4 at 1344 |
| H3-Image CUDA fp8 | 61.99 | 16.3, four 2048-square references | 65.0 | 63.5 to 65.8 on the token line; 69.3 edit with one 2048-square reference, 78.6 with four, 70.3 with four at 1024 |
| H3-Image CUDA fp8-encoder (opt-in) | 93.05 | 11.9, four 2048-square references in a sequence | 95.2 | 96.0 flat; 98.3 edit with one reference at 1024, 109.1 with four at 2048 |
| LTX-2.5 CUDA | 82.46 | 15.31, 1920 by 1088 | 78.6 | 84 to 97 on the token line |
| H3 Flash CUDA | 48.96 | 13.03, 1280 by 704 | 43.8 | 50.5 to 58.5 on the row line; 3.5 per picture, 1.0 per track; 50.5 to 88.6 with reference clips or sounds, to 108,908 rows; edit 62.2 to 67.1, to 47,932 rows; extend 50.5 to 83.1, to 96,250 rows; video to audio 53.1 to 64.0, to 91,790 rows |
| Base MiniMax H3 CUDA | 70.34 | 9.81, 1280 by 704 | 62.3 | 71.8 to 74.0 on the row line; 3.5 per picture, 1.0 per track; 72.3 to 107.4 with reference clips or sounds, to 108,908 rows; extend 72.3 to 102.3, to 96,250 rows; video to audio 72.3 to 97.2, to 104,974 rows; edit 77.2 to 83.5, to 47,932 rows |
| Drama-3 CUDA | 46.85 | 4.21, 4,000 characters | 45.2 | 51 + 0.00015 per character |
| AuK Flash CUDA bf16 | 20.31 | 62.20, clone from a 120 s reference at a 120 s call | 16.2 | 20.9 short; 16.8 + (0.0414 per reference second + 0.027 per call second) squared, 84.2 at 120 and 120; an edit takes the same bound at its call |
| Base AuK CUDA bf16 | 20.06 | 24.53, 120 s design | 16.2 | 20.7 short; 16.8 + (0.053 per reference second + 0.0413 per call second) squared, 36.5 at a 64.5 s reference and a 24.8 s call; refused past a 64.5 s reference or a 60 s clone or edit call |
| YuE2 CUDA bf16 | 18.35 | 7.40, 10 s cover | 14.8 | 23 + small input terms; bounded past the rows, 26.42 at 16,000 tokens and guidance 2 |
| YuE2 CUDA nvfp4 | 9.70 | 3.83, 10 s transcription | 10.3 | 13 + small input terms; bounded past the rows, 16.42 at 16,000 tokens and guidance 2 |

On 2026-12-07 cold Base clones on the DGX Spark took the Base AuK row past its first 24.5-second
reference. Each started on a fresh child:

| Reference | Clone call | Whole-machine peak (GiB) | Run (s) | Estimate (GiB) |
| ---: | ---: | ---: | ---: | ---: |
| 44.5 s | 24.8 s | 27.03 | 305 | 28.2 |
| 64.5 s | 24.8 s | 35.92 | 505 | 36.5 |
| 24.5 s | 60 s | 27.14 | 325 | 31.1 |
| 64.5 s | 60 s | 48.05 | 796 | 51.6 |

A 120-second reference at a 24.8-second call passed 74.90 GiB and had not finished after 900
seconds. Flash made the 64.5-second clone in 34 seconds. So the Base capabilities refuse a
reference past 64.5 seconds and a requested clone past 60 seconds, and the refusal names Flash.
The rates were refit over the first three rows and the earlier ones. The 64.5-second reference
with a 60-second call was measured after the refit, and it stays under the bound.

An edit is one call, and until then it had no bound past 4 seconds. The same day cold edits
measured:

| Backend | Reference | Edit call | Whole-machine peak (GiB) | Run (s) | Estimate (GiB) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Flash | 24.5 s | 120 s | 31.62 | 69 | 34.9 |
| Flash | 64.5 s | 120 s | 46.10 | 114 | 51.7 |
| Flash | 120 s | 120 s | 78.46 | 205 | 84.2 |
| Base | 24.5 s | 120 s | 49.22, cancelled | 601 | |
| Base | 24.5 s | 60 s | 27.87 | 326 | 31.1 |

Each Flash edit stays under the clone bound at the same reference and call, so an edit takes
that bound. The Base edit at a 120-second call had not finished after 600 seconds, so Base caps
an edit call at 60 seconds, as it does a clone. An edit with no seconds runs as long as its
reference, so Base refuses one on a reference past 60 seconds and names Flash. A template such
as Speed sets an edit's call from the reference after admission reads the request. It cannot pass
the longest edit call, so an edit that names a template and no seconds pays the bound at that
call: 120 seconds on Flash, 60 on Base.

The H3-Image row is the first estimate for that backend, measured on 2026-12-05. A cold
1024-square generate moved MemAvailable by 61.99 GiB, which includes the load. Warm
generates stayed inside the resident pool, except the 2048-square run, which added 2.35 GiB.
That day a warm edit at 2048 square with one 2048-square reference peaked at 67.3 GiB, and
with four at 75.1; the refit below supersedes those two figures. The 8.36 GiB drop from the resident start was measured after the
one-reference edit had already raised the retained pool, so it is not the figure the
estimate uses. The line follows the 16-pixel output tokens.

The reference cost was refit on 2026-12-06. Each edit started on a freshly loaded model,
with real pictures and the output matching the first reference:

| References | Whole-machine peak (GiB) | Earlier estimate | Estimate |
| --- | ---: | ---: | ---: |
| One at 1024 | 63.61 | 64.5 | 65.5 |
| Two at 1024 | 65.91 | 65.2 | 67.1 |
| Four at 1024 | 68.28, 69.95 in a sequence | 66.5 | 70.3 |
| Four at 1536 | 71.49, 71.65 in a sequence | 70.7 | 73.8 |
| One at 2048 | 65.88, 66.35 in a sequence | 68.8 | 69.3 |
| Two at 2048 | 69.38, 71.68 in a sequence | 71.4 | 72.4 |
| Four at 2048 | 75.00, 76.74 in a sequence | 76.6 | 78.6 |

Four references at 1024 hold the tokens of one at 2048, but they cost 3.3 GiB more. The
earlier fit charged tokens only, so it read the 1024 and 1536 rows low. Each reference now
costs a fixed 1.1 GiB beside 2.0 GiB per 2048-square of tokens. The 16.3 GiB warm
transient is the in-sequence four-reference peak against the declared 60.4 GiB idle. The
estimator fails closed for another quantize, another checkpoint, a reference larger than
2048 square, and a canvas above 4.2 MP.

The opt-in fp8-encoder build keeps the transformer at bf16. It was measured on 2026-12-06 the
same way, with two fresh-load repeats per case, every request also run in a sequence, and a cold
reload right after a cancel. The generate line is the highest generate row plus the 1.5 GiB
margin. The edits use the fp8 reference fit on that line, and a test checks that every row sits
under its estimate by at least the margin. A sequence keeps the pool earlier requests grew, so
its rows set most cells:

| Case | Highest whole-machine peak (GiB) | Estimate |
| --- | ---: | ---: |
| Generate, any measured size | 94.41, 1024 by 576 and 2304 by 1728 in a sequence | 96.0 |
| One reference at 1024 | 96.2 in a sequence | 98.3 |
| Two at 1024 | 96.79 in a sequence | 99.9 |
| Four at 1024 | 100.65 in a sequence | 103.1 |
| Four at 1536 | 101.48 in a sequence | 105.6 |
| One at 2048 | 96.49 | 99.8 |
| Two at 2048 | 101.31 in a sequence | 102.9 |
| Four at 2048 | 104.24 in a sequence | 109.1 |

So the generate line is flat at 94.5 GiB, and the edit base is 0.7 GiB instead of 0.4; the
reference cost is the fp8 one. The credit was 92.3 GiB, the idle after its first image, and the
idle grew to 104 GiB after four references at 2048 while the child kept its allocator pool.
Since 2026-12-07 the child frees that pool, and the credit is 92.1 GiB. Admission counts the estimate less that
credit, plus the 8 GiB reserve, against the memory free now. The 84% residency boundary does
not refuse a run. With the memory check on, after four at 1024, four at 1536 and two at 2048,
four at 2048 was refused with 18.0 GiB free. That studio ran the estimate before this refit,
108.2 GiB, so it asked for 15.9 + 8 GiB; the refit asks for 16.8 + 8.

The footprints are the whole-machine idle each model held after its first run. The AuK rows
are the 2026-12-05 measurements with the weights at bf16. The child now skips the thinker's
f32 upcast on a shared-memory device, so the cold peak sits about 4 GiB above the idle
footprint. A card with its own memory keeps the f32 load and the earlier peaks, 31.0 and
30.0 GiB, with footprints of 30.3 and 29.4 GiB. The admission estimate keeps the
whole-machine peak, so a run whose model is loaded pays that difference as the load
transient. The YuE2 footprints are the post-transcription idle, because the transcriber stays
loaded for the child's life: 14.8 GiB on bf16, 10.3 on nvfp4 and 17.6 on fp8. The Qwen ten-reference edit at 1344 was the first request of a fresh studio and
took 97.28 GiB, load included; that is the 98.8 GiB estimate, the largest this machine offers.

The footprint is the boundary budget, the most a model can hold. Admission credits and
reclaims use a lower bound: the memory a resident model certainly holds. The YuE2 credit is
the pre-transcription idle, 11.8 GiB on bf16, 7.2 on nvfp4 and 11.0 on fp8; the budget stays the upper
figure. The Qwen rewriter at fp8, with its default cards, has a 15.8 GiB load-included budget and an 11.8 GiB credit. A credit is
the low end of a measured idle, not the budget. The AuK credit is 14.7 GiB, the low end of
the 14.71 to 15.83 GiB studio idle measured on 2026-12-07 once the child emptied its allocator
cache after each answer, while its 16.2 GiB budget stays above the idle measured with cuBLAS
12.9. Before that change a clone from a 120 s reference left the child idling 45.3 GiB below
the start. A discrete card has no
AuK credit, because the 30.3 and 29.4 GiB figures are the Spark's f32 idle on shared memory.
H3-Image's credit is 60.4 GiB, its idle after the layer drop; its 65.0 GiB budget stays above
it, at 62.3 at most since the child frees its allocator pool after each job. The opt-in
fp8-encoder build's credit is 92.1 GiB, its lowest idle after the first image; its 95.2 GiB
budget is its 93.6 GiB highest idle plus 1.5. A declared footprint is not by itself a guaranteed amount of reclaimable memory.

#### LTX-2.5 Edit on CUDA

Measured on 2026-12-02 through the Studio operations API, one edit at a time, each after a
memory release and a settled baseline. The peak is the baseline before any model loaded, less the
lowest MemAvailable, sampled five times a second, so a cold load is inside it. An H3-Image
download ran beside the second set, so those peaks may read high. The bound is what admission
charges: the generate line at the output shape plus the effect's margin, and each bound clears
its measured peak by at least 3.2 GiB.

| Effect | Output | Peak (GiB) | Bound (GiB) | Time (s) |
| --- | --- | ---: | ---: | ---: |
| day-to-night | 768 × 448, 97 frames | 87.73 | 91.4 | |
| day-to-night | 448 × 768, 97 frames | 87.48 | 91.4 | 122.5 |
| water-simulation | 1280 × 704, 97 frames | 91.37 | 95.7 | |
| water-simulation | 704 × 1280, 97 frames | 92.02 | 95.7 | 236.1 |
| clean-plate | 1024 × 576, 49 frames | 87.21 | 91.2 | |
| clean-plate | 576 × 1024, 49 frames | 87.54 | 91.2 | 98.3 |
| deblur | 960 × 544, 121 frames | 92.07 | 95.3 | |
| deblur | 544 × 960, 121 frames | 89.15 | 95.3 | 181.6 |
| decompression | 960 × 544, 121 frames | 90.90 | 94.8 | |
| decompression | 544 × 960, 121 frames | 91.11 | 94.8 | 162.5 |
| restore | 960 × 544, 97 frames | 91.83 | 95.4 | |
| restore | 544 × 960, 97 frames | 90.43 | 95.4 | 190.5 |
| upscale-2x | 768 × 768, 49 frames | 84.60 | 91.2 | |
| upscale-2x | 768 × 1280, 121 frames | 93.15 | 96.5 | 225.6 |
| layout-to-render | 1920 × 1088, 65 frames | 97.92 | 101.4 | |
| layout-to-render | 1088 × 1920, 65 frames | 95.37 | 101.4 | 277.7 |

The landscape rows were measured for the first CUDA Edit release; their times were not kept.
With admission set to require an estimate, the 704 × 1280 water edit was admitted and finished
in 230.7 s.

#### Layout shape sweep, 2026-12-05

One 512x512x25 source clip was generated through the studio, and its first frame was the look
image. The LTX-2.5 model stayed resident at 78.6 GiB for every row. Peak is the additional
MemAvailable drop above that model. Each output was checked with PyAV for width, height and
frame count.

| Output | Wall (s) | Peak above resident (GiB) | Check |
| --- | ---: | ---: | --- |
| 384x384x17 | 23.80 | 4.27 | 384x384x17 |
| 384x384x121 | 28.52 | 5.10 | 384x384x121 |
| 448x768x65 | 35.67 | 5.03 | 448x768x65 |
| 448x768x65, repeat | 26.06 | 4.82 | SHA-256 equal to the first |
| 1920x1088x65 | 149.59 | 14.06 | 1920x1088x65; 92.7 GiB warm total, against the 97.92 GiB cold peak and the 101.4 GiB bound |

The largest legal shape is the one nearest the boundary. It finished with 25.45 GiB of
MemAvailable still free. The 97.92 GiB figure from the isolation run is the measured cold
peak; 101.4 GiB is the admission bound, not a measurement. The sweep found no implementation
issue, so the Layout code did not change.

#### Layout source-clip sweep, 2026-12-05

The first sweep used one 512x512x25 source. These runs use longer and larger sources: a
512x512x121 source at the same output, and a 1920x1088x65 source at the same output. Peak is
the whole-machine total from the clean baseline before the source was generated. Bound is the
admission estimate for the output shape.

| Source | Output | Wall (s) | Total peak (GiB) | Bound (GiB) | Check |
| --- | --- | ---: | ---: | ---: | --- |
| 512x512x121 | 512x512x121 | 51.62 | 86.3 | 95.2 | 512x512x121 |
| 1920x1088x65 | 1920x1088x65 | 245.95 | 98.0 | 101.4 | 1920x1088x65 |

The 121-frame source generated in 93.54 s with an 86.24 GiB total peak. The large source
generated in 143.60 s with 86.75 GiB. The large source adds 0.1 GiB to the 97.92 GiB cold peak
measured with the smaller source, and the run stayed 3.4 GiB under the 101.4 GiB bound. The
measurements do not justify a change to the estimator.

#### Three-second H3 clips on CUDA

The child lowers the pipeline's 5 s floor to 3 s. Measured on 2026-12-02 through the Studio
operations API, 512 × 288, 73 frames, seed 7.

| Request | Time (s) | Result |
| --- | ---: | --- |
| Flash, text, first clip of the child, load included | 109.5 | 73 frames, 3.05 s of audio |
| Flash, first and last frame | 22.1 | 73 frames, 3.05 s of audio |
| Base H3, text, first clip of the child, load included | 189.9 | 73 frames, 3.05 s of audio |

### H3-Image pack setup

Each request uses the same public prompt, seed 7, six steps, and 1024 × 1024 output.
A build starts without a pack. A reload starts a fresh child with that pack; it is not warm inference.
Fresh and reloaded output PNGs match their corresponding original-pack output. The check compares tensor headers, not all fresh-pack payload bytes.

| Request | Time (s) | Peak RSS (GiB) | Minimum available (GiB) |
| --- | --- | --- | --- |
| fp8 / build-and-generate | 333.015 | 100.55 | 20.33 |
| fp8 / cached-reload-and-generate | 94.587 | 26.03 | 57.33 |
| nvfp4 / build-and-generate | 332.200 | 106.60 | 17.94 |
| nvfp4 / cached-reload-and-generate | 64.350 | 17.25 | 73.45 |

### The 19 November speed pass

Each table row ran through the Studio operations API on a DGX Spark, against a server on its
own port with the revision checked before the run. Times run from submission to terminal
status and include polling. A figure in the prose that came from driving the engine child
directly says so.

Image, MiniMax H3-Image fp8 (`minimax_h3_image`). The fp8 build now multiplies in fp8,
one scale per row, in the encoder and the transformer. The earlier build held
weights in fp8 or NVFP4 and widened them on every pass. Six steps, seed 7.

| Request | Before (s) | After (s) |
| --- | ---: | ---: |
| generate 1024 × 576 | 38.42 | 4.03 |
| generate 1024 × 1024 | 41.3 | 6.55 |
| generate 2048 × 2048 | 57.4 | 30.35 |
| edit 1024 × 1024, one 512 reference | 52.32 | 20.73 |
| edit 2048 × 2048, one 512 reference | 68.38 | 57.59 |
| edit 1024 × 1024, four 512 references | 90.76 | 94.48 |
| edit to Match, one 2048 reference | 91.0 | 90.2 |
| first image, pack load included | 95.0 | 43.2 to 58.3 |

An edit with a large reference does not gain, because the reference's tokens join the
sequence and attention takes most of the time: 77.9 of 88.1 s at 2048, timed in the child. Five prompt and seed
pairs and one edit looked the same before and after, including the rendered title of a text
poster. A studio idle with the fp8 model loaded held 77.4 GiB.

The text encoder has 64 layers, and H3 reads the state that enters layer 50. The child now drops layers 51 to 63 and the output head when it builds or loads a pack, so the pack is 59 GiB and a loaded studio holds 8.4 GiB less: 60.4 GiB against 68.8 GiB after the first image. Generate at 1024 and 2048 and the edit to Match gave the same bytes as before, from an old pack and from a new one, and the same time to within 0.3 s. A fresh build and its first image took 99.9 s, and available memory stayed at 53.6 GiB or more. An older pack still loads; the child skips the layers it drops.

Before that change, the pack was 66 GiB. Building it in a script that runs the child's own build took 49.9 s with the checkpoint on disk and
writing it 43.0 s, and available memory stayed at 45.8 GiB or more. The 17 November build
fell to 20.3 GiB. Two changes keep it there: each bf16 linear is quantized as it lands, and
the pack is written one tensor at a time. Without them the W8A8 build fell to 3.9 GiB.

Video, LTX-2.5 BF16 (`ltx_2_5`), with the transformer's repeated block compiled.
No prompt enhancement unless the row says so.

| Request | Eager (s) | Compiled (s) |
| --- | ---: | ---: |
| 768 × 768, 97 frames, warm | 70.8 | 53.0 |
| 768 × 768, 97 frames, first run, load included | 119.6 | 111.3 |
| 1280 × 704, 97 frames, first run at that size | 110.0 | 89.7 |
| 384 × 384, 25 frames, first run at that size | 7.6 | 12.1 |
| 384 × 384, 25 frames, repeat | 7.55 | 6.57 |
| 768 × 768, 97 frames, two keyframes | not run | 53.4 |
| 768 × 768, 97 frames, prompt enhancement, first run | not run | 120.9 |

Each canvas and length compiles its own graph, and the page offers 30. PyTorch compiles 8 at
most and runs every later one eager, so the child raises that limit to 64. In one process, the
tenth and eleventh lengths ran in 62.9 and 79.1 s on their first, compiling run, against 74.1
and 104.7 s eager before the change.

The child decodes a clip in tiles and hands PyTorch's cached memory back after each clip. A
clip's peak used to stay in the cache, so a session that grew to 99.7 GiB ran the next long clip
out of memory. Warm, the second run at each size, with audio and prompt enhancement:

| Clip | 5 s (s) | 10 s (s) | 15 s (s) |
| --- | ---: | ---: | ---: |
| 384 × 384 | 26.5 | 42.8 | 59.3 |
| 512 × 512 | 38.8 | 69.0 | 103.1 |
| 768 × 768 | 76.5 | 159.8 | 275.5 |
| 1024 × 576 | 77.5 | 159.9 | 275.3 |
| 1280 × 704 | 123.6 | 282.5 | 488.5 |
| 1920 × 1088 | 350.1 | not run | not run |

The 15 s clips at 768 × 768, 1024 × 576 and 1280 × 704 ran out of memory before the tiled
decode. Driven in the child, the 768 × 768, 15 s clip now peaks at 84.5 GiB with 14 GiB still
available, and a 5 s clip decodes in 4.4 s against 5.1 s. Tiled and whole frames differ by
45.3 dB, only where the tiles overlap. After every clip above, the engine held 78.2 GiB, its
weights. The 384 and 512 rows ran before the tiled decode.

Image, Qwen-Image-2.1 Turbo BF16 (`qwen_image_2_1_turbo`), with the transformer compiled for
dynamic shapes. Warm runs:

| Request | Eager (s) | Compiled (s) |
| --- | ---: | ---: |
| generate 768 × 768 | 6.6 | 5.1 |
| generate 1024 × 1024 | 11.7 | 9.0 |
| generate 1328 × 1328 | 19.1 | 15.4 |
| edit 1024, one reference | 14.5 | 12.5 |
| edit 1344, one reference | 26.6 | 22.8 |
| edit 1024, ten references | 48.5 | 46.2 |
| first generate of a fresh studio, load included | 19.2 | 17.5 |
| generate 768 × 768 from a picture, strength 0.4, five steps | | 4.4 |
| generate 1024 × 1024 from a picture, strength 0.4, five steps | | 7.1 |
| generate 1024 × 1024 from a picture, strength 0.75, two steps | | 4.3 |

A compile with static shapes gained the same, but each size and prompt length is its own
sequence length, and it ran out of recompiles by its second size. Dynamic shapes recompiled
three times over four sizes and two prompt lengths. An empty compile cache adds about 14 s to
the first image; a warm cache, under 2 s to the first edit. A compiled image is the same scene
as the eager one, and at 1328 small objects differ as they would with a nearby seed.

The Qwen child also hands PyTorch's cached memory back after each image. Without it, the child
held 66.7 GiB after a ten-reference edit and kept it. With it, the child held 34.4 to 41.8 GiB,
and the same requests took the same time: 9.0 against 9.1 s at 1024, 11.7 against 11.8 s for a
one-reference edit, 44.0 against 43.9 s for ten. The H3 fp8 child kept 4.3 GiB more after a large
edit, so it does not release.

Prepare, every Spark model with no H3 pack on disk, through `studio --prepare`: 632 s in all,
with available memory at 26 GiB or more. Qwen 44.6 s, H3 fp8 145.1 s, H3 NVFP4 291.4 s, LTX
43.6 s, Drama 65.0 s, YuE2 14.5 s, YuE2 NVFP4 26.1 s.

Music, YuE2 transcription (`yue_2`). The child keeps the transcriber after its first use.
A first transcription took 26.2 s with the child's own load; a cache miss after
it took 1.55 s, against about 21 s before, timed in the child.

Prompt enhancement, H3-Image's own enhancer, fp8, with its answer opened. Before the opening,
no generate press in four returned a caption in the child: the card ended its turn first.
After it, nine generate presses (three requests, three runs each, one in Mandarin) and two
edits all succeeded, at 159.3 to 229.7 s each. Each press starts a fresh enhancer, because
the studio releases a rewriter after every rewrite, so each pays the load again; the bf16
load alone measured 104 to 109 s. A
press dropped free memory by 55.3 GiB at most: the fp8 path loads bf16 and then quantizes.

The enhancer's load, stage by stage, timed in the child. It holds 28.3 GiB in every row.

| Load path | Read | Decode | To CUDA | To fp8 | Total |
| --- | ---: | ---: | ---: | ---: | ---: |
| Mapped shards, numpy decode | 3.4 s | 92.6 s | 3.0 s | 2.6 s | 112.1 s |
| Mapped shards, GPU decode | 0.1 s | 107.3 s | 2.9 s | 2.5 s | 117.6 s |
| One-pass reader, GPU decode, from disk | 14.5 s | 17.1 s | 3.0 s | 2.6 s | 42.2 s |
| One-pass reader, GPU decode, page cache | 1.1 s | 17.6 s | 3.0 s | 2.6 s | 28.6 s |

The GPU decode alone did not help, because a mapped shard reads its bytes by page faults
when the decode first touches them, at about 170 MB/s. A reader that takes each tensor's
bytes in one pass reads the 17.9 GB at about 1.2 GB/s. All 401 packed weights match the
numpy path byte for byte, read and decoded. Through the studio, with the enhancer's child
probed, a generate press then took 103.6 s against 171.4 s, and an edit 103.6 s against 176.9 s.

Prompt rewrite, Qwen cards (`qwen_image_2_1_turbo`), fp8 with fp8 multiplies, the turn ended at
`<|im_end|>`, and the answer opened with its JSON key. Ten presses took
33.7 to 44.3 s each, the first with the card's load. An edit of a poster took 38.2 and 40.8 s,
against 392.1 and 264.4 s before the answer opening.

These were measured and not adopted. Each ran on the engine child directly, not through the
API:

- Qwen-Image-2.1 Turbo in fp8 with fp8 multiplies: 15.6 s against 11.3 s at 1024, because
  the transformer is compute-bound and quantizing each activation costs more than it saves.
- Drama-3 with its codec decode compiled for dynamic shapes: the decode took 5.96 against 6.29 s
  for a 30 s paragraph, under 1% of the request, and the first request spent about 90 s
  compiling.
- The Qwen rewrite cards with NVFP4 multiplies in the feed-forward layers: 16.0 tokens/s
  against 14.8 for fp8, for a 4-bit build and one more kernel package.

## Mac and Spark comparison

These requests use the same public prompts, reference inputs, exposed settings, and seed 7 on both machines.
The backend identifiers differ. For Qwen, the Mac `cfg` mapped to CUDA `guidance` at the same value when these rows ran. Since 2026-12-12 the CUDA Edit takes `cfg` too, and still reads `guidance` when a request sends no `cfg`.
The earlier YuE2 CUDA adapter ignored `steps` and `cfg_scale`. These requests match its engine defaults.
The current adapter forwards both settings. See the component measurements for the real-model check.
The same seed does not guarantee identical random numbers or outputs across MLX and CUDA.
The H3 rows compare medians of three requests per machine. Each other row compares one request per machine.
The table covers four Qwen sizes, one LTX video, three Drama requests, three YuE2 requests, and H3 generation and edits at two Spark precisions.
The ratio is Mac time divided by Spark time. It does not isolate hardware speed.
For 1328-square Qwen, Mac output is 1328-square and Spark output is 1312-square.
H3 uses the selected canvas on both hosts. Audio durations differ.

| Model | M5 Pro precision | Spark precision | Model state |
| --- | --- | --- | --- |
| Qwen Turbo | BF16 | BF16 | Mac after warmup; Spark resident after warmup |
| LTX-2.5 | Native MLX Q8 pack | BF16 | Fresh pipeline or child on both hosts |
| Drama-3 | MLX 8-bit pack | FP8 W8A8 | Same-backend warmup on both hosts |
| YuE2 instrumental | Q8 generator, BF16 acoustic, FP32 decoder | BF16 | Same-backend warmup on both hosts |
| YuE2 lyrics | Q8 generator, BF16 acoustic, FP32 decoder | NVFP4 lyric stages, BF16 acoustic decoder | Same-backend warmup on both hosts |
| H3-Image | Native MLX int8 pack | FP8 transformer with NVFP4 text encoder, or NVFP4 pack | Mac per-call stages; Spark resident child |

| Request | M5 Pro (s) | Spark (s) | Mac / Spark |
| --- | --- | --- | --- |
| Qwen Turbo generate, 512 × 512, 8 steps | 5.160 | 3.009 | 1.71x |
| Qwen Turbo generate, 768 × 768, 8 steps | 12.221 | 7.020 | 1.74x |
| Qwen Turbo generate, 1024 × 1024, 8 steps | 23.305 | 12.033 | 1.94x |
| Qwen Turbo generate, 1328 × 1328, 8 steps | 46.486 | 20.048 | 2.32x |
| LTX-2.5 generate, 768 × 768, 97 frames | 115.829 | 137.379 | 0.84x |
| Drama-3 generate, 7 words | 4.047 | 6.031 | 0.67x |
| YuE2 generate, instrumental (Spark BF16, Mac Q8) | 262.982 | 270.690 | 0.97x |
| Drama-3 clone, one reference | 4.047 | 6.060 | 0.67x |
| YuE2 generate, short (Spark NVFP4, Mac Q8) | 144.177 | 71.175 | 2.03x |
| YuE2 generate, Mandarin lyric (Spark NVFP4, Mac Q8) | 39.288 | 30.063 | 1.31x |
| Drama-3 generate, 83 words | 26.216 | 56.122 | 0.47x |
| MiniMax H3-Image generate, 1024 × 1024, Spark FP8, Mac int8 | 16.754 | 39.872 | 0.42x |
| MiniMax H3-Image generate, 1024 × 1024, Spark NVFP4, Mac int8 | 16.754 | 20.920 | 0.80x |
| MiniMax H3-Image edit, 1024 × 1024, one reference, Spark FP8, Mac int8 | 40.001 | 51.917 | 0.77x |
| MiniMax H3-Image edit, 1024 × 1024, one reference, Spark NVFP4, Mac int8 | 40.001 | 31.232 | 1.28x |

### Linear kernel measurements

These Spark measurements cover isolated linear layers, not full requests.

| Measure | BF16 | NVFP4 weight-only | NVFP4 W4A4 |
| --- | --- | --- | --- |
| 512 tokens | 0.23 ms | 0.44 ms | 0.08 ms |
| 4096 tokens | 1.44 ms | 1.71 ms | 1.13 ms |
| 8192-square physical weights | 128 MiB | 36 MiB | 36 MiB |

## Current component measurements

These are component checks, not full request times. They use the final optimized paths.

| Component | Host and scope | Time | Memory |
| --- | --- | --- | --- |
| YuE2 CUDA transcription cache hit | Spark, same 20-second reference and task | 1.068 s HTTP; 0.07597 s native | 9.76 GiB sampled peak RSS |
| LTX-2.5 CUDA encoding | Spark, saved 1280 × 704 frames | 1.347 s median | 1.902 GiB peak process memory |
| H3 video encoding | M1 Pro, 97 frames at 1280 × 704 | 5.96 s median | 2.96 MiB peak traced Python allocation |
| LTX-2.5 CUDA prompt rewrite | Spark, warm child, NVFP4 enhancer with a static cache | 2.5 to 3.0 s | 7.14 GiB enhancer peak, inside the video child |
| H3-Image CUDA pack rewrite | Spark, existing FP8 pack, excluding quantization and fsync | 48.407 s | 45.96 GiB sampled peak process memory |

The encoding tests use three runs per path. The H3 video figure excludes the frame array and FFmpeg memory.
The pack rewrite checks all 3,722 stored tensors against the original. It is not a cold pack build.
See the [LTX CUDA notes](../../studio/l3_interface_adapters/gateways/video/cuda/ltx_2_5/README.md), [H3 video notes](../../studio/l3_interface_adapters/gateways/video/mlx/minimax_h3/README.md), and [H3 image notes](../../studio/l3_interface_adapters/gateways/image/cuda/minimax_h3_image/README.md) for the methods.

### H3-Image canvas and initial noise

On Spark, six 1 MP requests per noise method had median request times of 41.20 s with PyTorch noise and 41.19 s with NumPy noise.
Three 4 MP controls took 55.29 s median. The study used three prompts and seeds 7 and 731.
NumPy noise changes the output. This small visual sample does not establish equal image quality.
The gateway now uses the selected size, by user choice. See the [H3 image notes](../../studio/l3_interface_adapters/gateways/image/cuda/minimax_h3_image/README.md) for the test.

### AuK Flash CUDA

Measured on the DGX Spark on 2026-11-28 through the Studio API, with the child resident and
seed 7. Each row is one request; the three ran back to back. The first design of the process,
before the child was warm, took 16.7 s including its load. The outputs were PCM16 mono at
24 kHz and passed a non-silent check.

| Request | Audio length | Request time | Steps |
| --- | ---: | ---: | ---: |
| design, 4 s | 4.00 s | 3.3 s | 8 |
| clone, 4 s reference, 3 s | 3.00 s | 1.4 s | 4 |
| edit, 4 s reference, 3 s | 3.00 s | 1.3 s | 4 |

Design runs a voice sample and then one clone call, so it reports eight steps: four for each
call. With the weights cached, the load took 9.8 s. An engine probe of the same weights
allocated 21.4 GiB after the load and peaked at 25.3 GiB during a 4 s clip; the API requests
did not sample it. A cold studio on 2026-11-28 moved MemAvailable by 30.29 GiB for the same 4 s
design, which is the whole-machine footprint that admission uses. The weights on disk are
about 18 GB.

#### Automatic length, 2026-12-12

Measured on the DGX Spark through the Studio API of a studio on port 18790 at `6440d90e`, warm,
seed 7, `seconds: 0`, with 8766 idle and nothing else on the GPU. The scripts and the method
are those of the Mac rows under AuK Flash. A first design took 22.47 s with the load and is left
out.

| Request | Script (characters) | Predicted length (s) | Audio (s) | Speech calls | Time (s) |
| --- | ---: | ---: | ---: | ---: | ---: |
| design | 71 | 6.16 | 6.18 | 1 | 2.03 |
| design | 328 | 29.11 | 29.34 | 2 | 6.35 |
| design | 698 | 61.03 | 61.46 | 3 | 12.19 |
| clone | 71 | 6.16 | 6.18 | 1 | 1.55 |
| clone | 328 | 29.11 | 29.34 | 2 | 5.59 |
| clone | 698 | 61.03 | 61.46 | 3 | 11.43 |

A line through the short and the long rows gives design 0.89 s plus 0.184 s per audio second,
and clone 0.45 s plus 0.179; the middle rows read within 0.11 s of it. Design and Clone now use these Spark rates for both fixed and automatic lengths. Edit keeps the earlier 2.0 s plus 0.3 s per audio second.

#### The weights at BF16, 2026-12-05

Upstream builds the model in F32 and runs it under BF16 autocast (`infer_auk.py:103` and
`:201`), so the kernels already use BF16 values. The child now casts the Linear and Conv1d
weights to BF16 after the load, on a machine that shares memory, and releases the F32 blocks.
The checkpoint itself is F32 on disk, 5.7 GiB, and does not change; most of the saving is the
Qwen encoder, which upstream upcasts from BF16 to F32 on every load.

Same request in both trees: design, 4 s, seed 7, one studio on port 18766, with production
idle and its models released. Each row is the second call of the process; `nvidia-smi` was
read after it. The child digest was taken on both trees: `613bc130` baseline, `43d636d2` with
the cast.

| Child | Resident child | Cold | Warm | WAV SHA-256 | PCM SHA-256 |
| --- | ---: | ---: | ---: | --- | --- |
| F32 weights | 26,251 MiB | 23.89 s | 3.45 s | `8ad2e848` | `eebf923d` |
| BF16 weights | 13,381 MiB | 22.88 s | 3.45 s | `8ad2e848` | `eebf923d` |

The cold difference is noise. AuK Base shares the child and the cast; production offers Flash
only, and Base stays hidden unless the studio starts with `--all-backends`.

#### cuBLAS 12.9, 2026-12-06

The aarch64 torch 2.7.1+cu128 wheel bundles cuBLAS 12.8.3 in `torch/lib`. On compute capability
12.1 that copy ran every AuK bf16 GEMM, the DiT's and the thinker's, as
`magma_sgemmEx_kernel<float, bf16, bf16>`, a SIMT kernel: 37.6% of the kernel time of a 12 s
Flash design, read from an Nsight Systems trace with aten NVTX ranges. torch's own profiler
records no kernel in this environment: its CUPTI reports `CUPTI_ERROR_INVALID_DEVICE`. cuBLAS
12.9.1.4 from the `nvidia-cublas-cu12` wheel picks
`cutlass_80_tensorop_bf16_s16816gemm` for the same calls, as torch 2.8+cu129 does. AuK pins
torch below 2.8, so the child loads that cuBLAS before torch and keeps torch 2.7.1.

| bf16 GEMM, M × N × K | cuBLAS 12.8.3 | cuBLAS 12.9.1 |
| --- | ---: | ---: |
| DiT 652 × 6144 × 1536 | 1,097 µs, 11.2 TFLOP/s | 158 µs, 78.1 TFLOP/s |
| DiT 652 × 1536 × 3072 | 591 µs | 103 µs |
| DiT 652 × 4608 × 1536 | 756 µs | 133 µs |
| thinker 52 × 2048 × 11008 | 2,479 µs | 300 µs |
| thinker 52 × 151936 × 2048 | 6,184 µs | 3,536 µs |

Through the studio on port 18766, seed 7, the same requests from `main` and from the change.
Each tree repeated its own bytes. MemAvailable drops are from a baseline with every model
released.

| Request | Before (s) | After (s) | Peak drop before / after (GiB) | Idle after (GiB) |
| --- | ---: | ---: | ---: | ---: |
| Flash design 4 s, cold | 16.35 | 15.59 | 19.67 / 19.86 | 15.44 / 15.83 |
| Flash design 12 s, warm | 4.74 | 3.19 | 15.82 / 16.18 | 15.77 / 16.15 |
| Flash design 7 s, warm | 3.92 | 2.45 | | |
| Flash design 22 s, warm | 6.95 | 5.19 | | |
| Flash clone, 5.9 s reference, warm | 1.72 | 1.05 | 15.78 / 16.15 | 15.75 / 16.13 |
| Base design 4 s, cold | 41.7 | 30.5 | 19.57 / 19.83 | 15.11 / 15.82 |
| Base design 4 s, warm | 28.8 | 17.34 | 15.13 / 15.94 | 15.07 / 15.76 |

The peak stays under the 20.5 GiB estimate. The idle grew by 0.4 to 0.7 GiB, past the 15.6 GiB
budget, so both budgets are 16.2 GiB; the 15.3 GiB credit stays below the hold. The audio
changes with the kernel. Against the old output: a clone correlates 0.999 (SNR 25.8 dB, log-mel
distance 0.16 dB), a Base design 0.993 (18.7 dB, 0.31 dB), a 7 s Flash design 0.985 (15.3 dB,
0.63 dB) and a 22 s Flash design 0.840 (4.9 dB, 2.46 dB) at the same level: the four-step model
renders the long take differently, as H3-Image's six steps do after a kernel change.

#### The load no longer upcasts the thinker, 2026-12-05

Upstream loads the Qwen thinker at bf16, upcasts the whole model to f32, loads the checkpoint,
and moves it to the device. The thinker then runs under bf16 autocast, which casts each Linear
and Conv1d weight back on every call. On shared memory the child now skips that upcast. It
keeps those weights at bf16, upcasts every other thinker tensor to f32, and clones the
memory-mapped bf16 weights into ordinary memory so the device move does not read through the
map. The state before inference is the one the post-load cast leaves.

Direct child run, seed 7, 4 s design, one process each. Ready is from the process start and
includes the uv step. Idle is the MemAvailable drop after the call.

| Variant | Child | Cold peak (GiB) | Idle after the call (GiB) | Ready (s) | Warm call (s) | WAV SHA-256 |
| --- | --- | ---: | ---: | ---: | ---: | --- |
| Flash | main, f32 load | 27.22 | 16.8 | 19.85 | 0.95 | `eef57a7c5b9ccc3e` |
| Flash | branch, skip | 19.85 | 14.6 | 17.35 | 0.95 | `eef57a7c5b9ccc3e` |
| Base | main, f32 load | 26.16 | 15.3 | 14.28 | 6.32 | `7bacb5efe15e79f0` |
| Base | branch, skip | 19.77 | 14.5 | 11.70 | 6.36 | `7bacb5efe15e79f0` |

The studio holds the child and its pipes, so its idle is 15.3 to 15.6 GiB, which is the
provider footprint. The child's own allocator counters for the same pair, in GiB. Peak is the
maximum allocated since the last reset, so the load row includes its transient.

| Variant | Load allocated | Load reserved | Load peak | Call allocated | Call reserved | Call peak |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Flash, main | 11.60 | 11.92 | 21.45 | 12.04 | 12.45 | 12.13 |
| Flash, skip | 11.69 | 12.19 | 14.55 | 11.55 | 12.05 | 11.63 |
| Base, main | 11.59 | 11.91 | 21.45 | 12.04 | 12.48 | 12.13 |
| Base, skip | 11.69 | 12.19 | 14.55 | 12.13 | 12.62 | 12.22 |

The same sequence ran through both children: design 4 s, clone 5 s, edit 5 s, a Chinese
design, and a 12 s design, at seeds 7 and 11. Flash and Base produced byte-identical WAV
files between the two children in all ten cases. Unit tests cover the dtype split and the
discrete gate; a card with its own memory keeps the upstream load.

### AuK CUDA (base)

Measured on the DGX Spark on 2026-11-28 through the Studio API, with the child resident and
seed 7. One fresh studio served all four rows, and MemAvailable was sampled five times a
second. The outputs were PCM16 mono at 24 kHz and passed a non-silent check.

| Request | Audio length | Request time | Steps |
| --- | ---: | ---: | ---: |
| design, 4 s, cold, load included | 4.00 s | 55.5 s | 64 |
| design, 4 s, warm | 4.00 s | 28.5 s | 64 |
| clone, 4 s reference, 4 s | 4.00 s | 12.0 s | 32 |
| edit, 4 s reference, 4 s | 4.00 s | 11.6 s | 32 |

Design runs a voice sample and then one clone call, so it reports 64 steps: 32 for each call.
The load alone, from the child's start to ready, took 12.7 s with the weights cached. The cold
studio moved MemAvailable by 29.45 GiB, and the idle model then sat 29.39 GiB below the
pre-load baseline. The warm runs moved it by 0.02, 0.01 and 0.0 GiB. The base release is
6.3 GB; a machine that already has Flash's encoder adds about 6.3 GB, and a fresh machine
downloads about 18 GB.

The 2026-12-05 follow-up ran Base live through an isolated studio started with
`--all-backends`, after `{"kind": "prepare", "backend": "auk_base"}`. The prepare took 17.6 s
and moved MemAvailable by 20.32 GiB. A cold 4 s design then took 47.7 s, moved it by
19.40 GiB, and left the model idling 15.3 GiB below the start. The WAV was 192,044 bytes.
This run measured a 19.40 GiB peak and a 15.3 GiB idle, against the 20.4 GiB estimate and
15.6 GiB footprint in the admission table.

### Drama-3 stage profile

Each result is the median of three warm requests with seed 7. The diagnostic polls every 0.5 seconds.
The backends use different engines and weight formats. Stage timings include diagnostic overhead.

| Request | Host | Request median | Audio length | Request seconds per audio second |
| --- | --- | ---: | ---: | ---: |
| Short speech | M5 Pro | 2.54 s | 3.48 s | 0.730 |
| Short speech | Spark | 5.53 s | 3.58 s | 1.547 |
| Long speech | M5 Pro | 25.43 s | 34.83 s | 0.730 |
| Long speech | Spark | 56.27 s | 40.45 s | 1.391 |

Spark used CUDA graphs in every request. For long speech, median token queue wait was 47.42 s and audio decode was 8.50 s.
On the Mac, median frame generation was 22.47 s and audio decode was 2.57 s.
The stages can overlap. Different chunking and diagnostic synchronization prevent a direct stage-by-stage attribution.
All outputs passed finite, non-silent audio checks. The Mac diagnostic child was not hash-bracketed during each run.

### YuE2 CUDA settings experiment

These warm runs use the same public short lyric, seed 7, and guidance 1.0. Each median uses three requests.
The instrumented child includes the settings fix. Its extra metadata records the engine stage times.
The BF16 and NVFP4 outputs have different durations, so the results do not isolate precision alone.

| CUDA weights | Synthesis steps | Request median | Audio length | Request seconds per audio second | Synthesis median | Decode median |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| NVFP4 | 32 | 70.17 s | 104.36 s | 0.672 | 15.47 s | 16.27 s |
| NVFP4 | 8 | 67.17 s | 104.36 s | 0.644 | 4.08 s | 24.04 s |
| BF16 | 32 | 119.25 s | 67.56 s | 1.765 | 8.62 s | 52.47 s |

The 8-step runs reduce synthesis time. Decode time varies, so the total saving is smaller in this sample.
The test checks finite, non-silent stereo audio. It does not establish equivalent audio quality.
One 16-step request and one guidance 1.5 request also used their requested settings. A later request restored 32 steps.
Both CUDA live tests passed against the uninstrumented fix.

### YuE2 CUDA decoder tile experiment

A public request supplied one fixed 104.36-second audio latent. Each tile size decoded it three times after a warmup.
The isolated test synchronized CUDA and measured the decoder, not the full request.

| Core frames | Median decode | Peak CUDA allocation | Maximum waveform difference |
| --- | ---: | ---: | ---: |
| 1,024 | 5.185 s | 2.67 GiB | Reference |
| 2,048 | 4.817 s | 4.75 GiB | 0.0000091 |

The larger tile saves 0.37 s and adds about 2.1 GiB of peak allocation in this sample. The gateway keeps the current tile size.
Both outputs are finite, non-silent stereo audio. This does not establish perceptual equivalence.
The request driver could not find `ffprobe` after it saved the audio. A separate decoder check verified the files and source hashes.
The driver did not retain the full request time or its host memory samples. The table uses the saved decoder trials only.

### Qwen prompt rewriter, seeded, 2026-12-07

Each row is a rewrite with `rewrite_seed` set, so a repeat writes the same tokens and two
configurations can be compared on the same answers. The Mac rows ran through the studio's own
rewriter adapter, the Spark rows through the rewriter child's own load and generate. Three
generate requests and two edit requests, seeds 1 to 3, each twice; the edit carries one 1024 x
1024 picture. Every repeat matched its first run in text and token count, on both machines, and
every answer parsed as JSON. Time to first token includes the prefill; the system prompt is
about 2,450 of the prompt tokens in both modes.

| Machine, card | Mode | Load (s) | Prompt tokens | First token (s) | Tokens out | Decode (tokens/s) | Total (s) | Memory (GiB), engine's own count |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| M5 Pro, converted 4-bit | generate | 0.86 | 2,462 | 1.44 to 1.66 | 331 to 881 | 52.8 | 7.6 to 18.3 | MLX peak 7.15, active after 5.55 |
| M5 Pro, converted 4-bit | edit | 0.90 | 5,504 | 4.00 to 4.73 | 164 to 290 | 52.2 | 7.2 to 10.2 | MLX peak 7.22, active after 5.55 |
| Spark, fp8 | generate | 7.06 | 2,468 | 1.43 to 1.93 | 307 to 580 | 15.9 | 20.7 to 37.9 | torch peak allocated 11.77 |
| Spark, fp8 | edit | 4.96 | 5,510 | 3.62 to 4.26 | 126 to 274 | 15.6 | 11.6 to 21.2 | torch peak allocated 12.58 |
| Spark, bf16, seed 1 | generate | 3.97 | 2,468 | 1.13 to 1.67 | 315 to 709 | 10.5 | 31.6 to 68.7 | torch peak allocated 18.22 |

Releasing the Mac card returns MLX's active memory to 0.0 GiB. The total follows the tokens
out: on the Mac, the cat request wrote 331 tokens at seed 1 and 385 at seed 2. Compare decode
rates, not totals, across configurations. The same seed wrote other text on each machine:
1,733 characters on the Mac and 1,469 on the Spark for the cat request at seed 7. The bf16
row ran seed 1 only, once per request.

- The Spark child's torch reserved 18.8 GiB against 11.1 in use once an fp8 card loaded: the
  quantize left the bf16 blocks in torch's cache. The child now empties it after an fp8 load.
  The same seeded rewrites then wrote the same text at the same speed, and torch reserves
  12.3 GiB while the generate card writes and 13.6 for the edit, from 18.8 and 19.5. The
  rewriter's budget and credit were then refit from free memory on the studio path, a fresh
  studio per press: see [Memory estimates for admission](#memory-estimates-for-admission).
- Keeping the Mac card loaded saves at most its 0.9 s load and holds 5.55 GiB, and the
  shipped `immediate` policy frees it before the next model anyway, so the Mac declares no
  rewriter footprint.
- A prefix cache for the system prompt would save most of the generate prefill, 1.4 to 1.7 s
  on the Mac. A
  rewrite followed by a generate frees the rewriter under `immediate`, so the cache would
  rarely survive to the next rewrite. Not built.
- bf16 on the Spark reaches the first token sooner but decodes at 10.5 tokens/s against 15.9,
  so fp8 stays the setting.

### Qwen prompt rewriter pack, 2026-12-08

The fp8 rewriter now serves each card from a pack: the quantized weights, built once by a
prepare, and loaded straight onto the GPU. The pack also quantizes the output head and runs the
24 DeltaNet layers on fla-core's kernels. Spark, DGX Spark GB10, no other GPU job. Memory is the
drop in `MemAvailable` from the start of the run.

A pack loads bitwise-equal to the same configuration quantized at load: the output head and
three body layers compared with `torch.equal`, and the logits of one request had a largest
difference of 0.0.

Build, through a prepare in one child (both cards):

| Card | Build (s) | Peak (GiB) | Pack (bytes) | A second prepare: digest and load (s) |
| --- | --- | --- | --- | --- |
| generate | 92.7 | 35.5 | 10,890,833,640 | 53 to 55 |
| edit | 70.2 | 36.0 | 10,890,833,640 | 53 to 55 |

The child released the build: 2.1 GiB stayed in use after it exited.

Load, through the child protocol, one fresh child per row. Cold means none of the pack was in
the page cache (`mincore` 0.0). The first job includes the load.

| Card | Page cache | Load (s) | First job (s) | Peak (GiB) | Idle (GiB) |
| --- | --- | --- | --- | --- | --- |
| generate, pack | cold | 3.6 | 12.2 | 13.2 | 12.3 |
| generate, pack | warm | 2.4 | 9.5 | 12.5 | 12.4 |
| edit, pack | cold | 3.7 | 9.7 | 11.9 | 11.8 |
| edit, pack | warm | 2.2 | 8.9 | 12.3 | 12.3 |

The card quantized at load took 7.06 s to load for generate and 4.96 s for edit, in the
2026-12-07 rows above, and a press with its load lowered free memory by up to 20.6 GiB. A first
pack loader copied each tensor from the pack's memory map straight to the GPU, at about 190 MB/s:
57 s per card, with a first job of 63 to 67 s and a peak of 21.6 to 21.8 GiB. The child now
copies each tensor into ordinary memory first.

Rewrites, through the studio, one studio per session, eight requests in order with
`rewrite_seed` 1 or 2. Seconds per request:

| Session | fox | mug | cat-zh | poster | dog-ja | portrait | market | forest | Total | Peak (GiB) | Idle after (GiB) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| seed 1, quantized at load | 37.7 | 19.5 | 29.1 | 28.5 | 24.5 | 27.9 | 17.0 | 16.9 | 201.1 | 20.6 | 14.3 |
| seed 1, pack | 31.4 | 15.4 | 28.6 | 25.8 | 17.7 | 25.5 | 14.3 | 13.2 | 171.9 | 14.0 | 13.8 |
| seed 2, quantized at load | 36.4 | 19.4 | 30.5 | 29.1 | 22.5 | 26.3 | 17.8 | 13.2 | 195.2 | 22.2 | 16.7 |
| seed 2, pack | 30.8 | 15.4 | 26.3 | 25.8 | 16.4 | 19.5 | 15.3 | 13.7 | 163.2 | 15.7 | 15.6 |

The session totals fell 14.5% and 16.4%. The quantized-at-load session at seed 2 peaked at 22.2
GiB, above that child's 20.7 GiB budget, which was fit from one press per fresh studio. That
session peak set the in-place child's 22.3 GiB budget.

## GB10 lifecycle, 2026-12-04

Every CUDA backend was read at c3f16975 and measured on the DGX Spark through a studio of its own
on port 8770, with production idle and no other GPU job. The shared machine notes are in
`~/Workspace/AGENTS.md` on Spark. This section records what each backend was found to do.

"Measured" means a run on Spark with the request in the row. "Proposed" means the change is
measured but not shipped. "Still open" means no run covers the question.

### Findings and measured changes

| Backend | Finding | Evidence | Status |
| --- | --- | --- | --- |
| YuE2 | Upstream `decode()` moves the generator to the CPU every song. GB10 shares one memory between CPU and GPU, so the move frees nothing: 629 copies, 7.26 GB, 46 s of a warm song. `keep_generator()` skips the move, and every song workflow uses it. | Warm 108.5 and 114.0 s against 62.0 and 61.9 s; samples identical | Shipped in #165 |
| Qwen rewriter | The rewriter stays loaded after a Rewrite. It held 21.1 GiB idle after a Generate rewrite, and 22.4 after an Edit rewrite, until the child freed the blocks its fp8 quantize left cached (2026-12-07): then 14.1 to 14.2 and 15.6 to 16.0, with a press drop of 19.7 to 20.6. Served from its pack (2026-12-08) it idles at 13.06 to 14.84 GiB, 11.8 to 12.4 through the child protocol, with a press drop of 13.09 to 15.03, and 15.7 at most in an eight-rewrite session, which sets the budget. The boundary keeps it with a 15.8 GiB load-included budget; admission counts an 11.8 GiB credit, and a run whose peak does not fit frees it and rechecks. | Studio path, 1024x1024, seed 7; real run with 20 GiB simulated headroom. Refit 2026-12-07: studio path, a fresh studio per press, two presses per card and one more with the memory check on. Refit 2026-12-08 for the pack the same way, without the extra press, and from two eight-rewrite sessions in one studio each | Fixed |
| Image cancel | A CUDA image cancel kills the child. The residency kept the entry, so the next run was credited 34 or 65 GiB it did not hold. The use case now releases the active model when the backend's cancel stops its worker. | Real cancel on a copied tree | Fixed |
| Qwen compile cache | torch puts the inductor cache in `/tmp` (149 MB on this machine), so a reboot drops it. A fresh server with the cache took 25.59 s against 29.51 s with an empty cache, and the pixels matched. The Qwen image and LTX children now keep it under `~/.cache/open-imagine/torchinductor` unless the caller chose a path. | One pair; the LTX run created 71 MB there | Fixed |
| LTX IC-LoRA | The adapter is an in-context LoRA, a set of weights that conditions the edit. It reached CUDA through the memory-mapped file slow path on every edit. The child now reads the file into ordinary memory and passes the state dict to diffusers. | Studio path, seed 7: Restore fell from 94.34 to 87.11 s warm and Day-to-night from 54.79 to 53.54 s, with byte-identical MP4s. All eight adapters ran, and a Generate after them returned the same pixels. | Fixed |
| LTX Layout upsampler | The 0.95 GB upsampler is rebuilt on each Layout job, and `model.to(device)` moved memory-mapped weights. The move now stages through ordinary memory. | Studio path, 1280x704x65, seed 7: the warm Layout fell from 92.99 to 74.89 s, and the MP4s are byte-identical across four runs. | Fixed |
| YuE2 audio decoder | The decoder loads on every song, and decode moved it back to the CPU in a finally. On a machine that shares memory the return move frees nothing. The child now keeps the decoder on the device after the first song. | Studio path, seed 7: warm instrumentals 59.0 and 59.0 s against 61.0 and 61.3, covers 22.2 and 20.9 s against 23.9 and 22.0, and every PCM hash identical. The process holds about 1 GiB more after the first song. | Fixed |
| AuK Flash and Base | The Qwen thinker is upcast to F32 with the DiT and runs under BF16 autocast, so every Linear and Conv1d kernel casts its weight down on each call. The child now stores those weights at BF16 after the load, on shared memory only. Embeddings, norms and biases stay F32, and a card with its own memory keeps every weight F32. | Studio path, design 4 s, seed 7: the resident child fell from 26,251 to 13,381 MiB in `nvidia-smi`, and the WAV and PCM were identical. Warm 3.45 s in both trees. | Fixed |
| AuK Base | Base runs the same weights as Flash. Its measured allocated memory is 22.0 GiB and its reserved memory 25.7 GiB, against Flash's 22.0 and 25.4. The 29.4 GiB figure in the capability table is an estimate, not a measurement. Base is slower because its sampler runs 32 steps with CFG: 9.2 to 18.7 s per call against Flash's 0.9 to 1.8 s. | Three design calls, stage timings and allocator statistics | Measured |
| AuK Flash and Base | The load upcast the Qwen thinker to f32 before the device move. On shared memory the child now skips that upcast, keeps the autocast weights at bf16, upcasts the rest, and clones the memory-mapped weights through ordinary memory. | Direct child A/B: Flash cold peak 27.22 to 19.85 GiB and idle 16.8 to 14.6; Base 26.16 to 19.77 and 15.3 to 14.5; same WAV. Ten cases across Flash and Base (design, clone, edit, two languages, two seeds) are byte-identical. | Fixed |
| AuK CUDA | The reduced footprint and peak were applied to every CUDA host. The parent now reads CU_DEVICE_ATTRIBUTE_INTEGRATED and selects 15.6 GiB idle (16.2 since #202) and 20.5/20.4 GiB peak on shared memory, or 30.3/29.4 GiB idle and 31.0/30.0 GiB peak otherwise. | `resident_memory()` on Spark returned 15.6 on 2026-12-04; both profiles are unit-tested. | Fixed |
| YuE2 | The decoder wrapper left the VAE's `to` patched after the first song. It is now installed for one decode and restored in a finally. | Repeat, failure, both quantizers and the discrete gate are unit-tested; the live move sequence is unchanged. | Fixed |
| LTX export | After the pipeline returns, the uint8 conversion and the MP4 write take 1.01 s at 768x448x97. The historical 2.7 s for the same size includes the pipeline's float32 numpy copy. | One clip, instrumented `encode` | Measured |
| H3 export | The clip is a PIL list and the MP4 encoder stacks it again. After the pipeline returns, the stack and the write take 1.00 s at 640x384x124. | One clip, instrumented `encode` | Measured |
| Drama 3 | The lifecycle audit left two questions: whether the CUDA graph path runs in the child, and what the stages cost. The child log answers both. It captures four KV buckets (1024, 2048, 4096, 10240) in 5.8 s at load, after a 32-frame warm-up. The request then prefilled 60 rows in 0.14 s, decoded 273 frames in 14.73 s (18.54 frames/s) and peaked at 41.3 GiB on the device. No lifecycle change is warranted. | Child log for one 12.7 s generate, seed 7 | Measured |

### Mixed sequence, 2026-12-05

One studio on `3fead12`, seed 7, after a first pass left AuK, Qwen and YuE2 resident. Each row
gives the whole request, load included when the model was not resident, and the resident set
after it.

| Step | Wall | Resident after |
| --- | ---: | --- |
| Image generate, 512 square | 2.3 s | `qwen_image_2_1_turbo` |
| Image cancel, then generate | 15.8 s | `qwen_image_2_1_turbo` |
| LTX generate, 768x448x97 | 103.9 s | `ltx_2_5` |
| AuK Flash design, 4 s | 28.0 s | `auk_flash`, `ltx_2_5` |
| AuK Flash clone, 4 s reference | 1.7 s | `auk_flash`, `ltx_2_5` |
| YuE2 instrumental | 125.2 s | `auk_flash`, `yue_2` |
| Image generate again | 23.9 s | `auk_flash`, `qwen_image_2_1_turbo`, `yue_2` |

The cancel removed the image model from the resident list, and the next image run reloaded it.
The LTX clip matched the earlier Generate SHA-256, and the AuK WAV matched the A/B, so the
mixed loads do not change the output. Three models stayed resident at the end, under the
102 GiB boundary.

### Mixed sequence follow-up, 2026-12-05

One studio on the 2026-12-05 build, port 8770, `--all-backends`, seed 7. Each row gives the
whole request, load included when the model was not resident, and the resident set after it.

| Step | Wall (s) | Peak (GiB) | Resident after |
| --- | ---: | ---: | --- |
| Prompt rewrite, image | 35.60 | 21.24 | `qwen_image_2_1_turbo:rewriter` |
| LTX generate, 512 square, to make pressure | 72.50 | 81.61 | `qwen_image_2_1_turbo:rewriter`, `ltx_2_5` |
| Image generate, 512 square, from the rewritten prompt | 25.36 | 0.00 | `qwen_image_2_1_turbo` |
| LTX day-to-night, 768x448x97 | 85.12 | 86.80 | `ltx_2_5` |
| LTX Layout, 768x448x97 | 51.18 | 8.02 | `ltx_2_5` |
| LTX generate, 768x448x97 | 31.45 | 4.77 | `ltx_2_5` |
| Cancel during a cold LTX load | 2.0 before the cancel | 0.00 | none |

The rewrite loaded the rewriter at 21.2 GiB. The LTX generate then loaded beside it: 22.0 and
78.6 GiB of footprints put the boundary at 100.6 GiB, and 16.05 GiB of MemAvailable remained,
above the 8 GiB reserve. The image generate from the rewritten prompt freed both and loaded
Qwen, which idled 34.2 GiB below the 118.5 GiB machine baseline before the sequence. The
resident list and the memory both matched the credits. The image generate shows no peak of
its own: the eviction freed more than the load took between samples.

Before the day-to-night row, the edit was refused while the bf16 and NVFP4 YuE2 models were
resident at 20.8 GiB of footprints. Admission charged 91.4 GiB plus the 8 GiB reserve against
98.4 GiB free. The boundary kept the music models because their footprints fit, so the request
was refused rather than evicting them. The error named the release route. After the release,
the edit ran in 85.12 s. The refusal is safe: it leaks no memory and credits no absent model.
Since #187 the run releases a loaded model for its own peak instead; see the next section.

A cold LTX run was cancelled 2 s after submit, during the load. The operation ended
`cancelled` with `stopped at step 0`, the resident list was empty, no compute process remained,
and MemAvailable returned to 118 GiB.

#### Fixes measured on 2026-12-06

Each row was measured on the DGX Spark through a studio on a port of its own, with no other
GPU job.

| Area | Finding | Evidence | Status |
| --- | --- | --- | --- |
| Release for a request's peak | Admission refused a run whose peak did not fit beside loaded models, even when a release would make it fit. With the memory check on, a run that does not fit now releases another loaded model for its own peak, never the model it will use, and a declared budget only refuses a run that no release could fit. | LTX-2.5 loaded after a 768-wide 97-frame clip, 39.78 GiB free: an H3-Image 1024 generate released LTX-2.5 and ran in 44.26 s; a warm repeat took 5.63 s with no release. An LTX-2.5 1920 × 1088 × 361 run that no release could fit was refused, and H3-Image stayed loaded. | Shipped in #187 |
| Cancel, then generate | A kill ends the uv wrapper at once, but the engine stays in its process group while the kernel unmaps its model: 1.20 to 1.63 s after the cancel, while the operation read `cancelled` at 0.27 to 0.37 s. The next request measured memory the old engine still held. A kill now waits until the group is gone, up to 15 s. | Before: a 1024 H3-Image generate right after a cancelled 2048 was refused at 49.2 GiB free, and one right after a prepare released LTX-2.5 at 39.9 GiB. After, three trials: 118.58 to 119.15 GiB free at submit, each ran in 47 to 48 s with the reload. | Shipped in #193 |
| Engine stderr between jobs | The child writes stderr before its stdout answer, and two threads read the two pipes. One job's stderr line could become the next job's error, which the status route and the page show. The reader now places each line by its byte offset against the job's start. | CI caught it once. Each fix fails a unit test when it is removed. The CUDA gate passed at the branch. | Shipped in #203 |
| Checkpoint pins | Qwen Turbo, LTX-2.5 and Drama-3 loaded whatever snapshot `refs/main` named. They now default to the revision every Spark measurement ran on, and another revision gets no budget, credit or estimate. | The same requests before and after: the Qwen 1024 image, the LTX-2.5 clip and the Drama-3 audio were identical. | Shipped in #190 |
| H3-Image references | The fp8 edit estimate charged references by token count only. Four references at 1024 peaked 3.3 GiB above one at 2048, which holds the same tokens. Each reference now adds a fixed cost. | See [Memory estimates for admission](#memory-estimates-for-admission). | Shipped in #188 |

#### Investigated and not implemented

- Adapter cache: after the staged read the largest LTX adapter loads in under 1 s. A cache
  adds resident memory and a lifecycle for no measured win.
- Persistent Layout upsampler: the staged move takes under 0.3 s after the first load. Keeping
  the 0.95 GB upsampler resident adds memory and a second lifecycle to the model.

### Loader and decoder pairs

LTX IC-LoRA to CUDA, three repeats each, warm file cache:

| Adapter | Memory-mapped to CUDA | Ordinary memory to CUDA | Direct safetensors to CUDA |
| --- | ---: | ---: | ---: |
| Day-to-night | 1.13 to 1.41 s | 0.12 to 0.17 s | 0.05 to 0.06 s |
| Restore | 9.88 to 10.35 s | 0.60 to 0.91 s | 0.25 s |

Layout to Render, 1280x704, 65 frames, seed 7:

| Loader | Transfer | Wall, first | Wall, warm |
| --- | ---: | ---: | ---: |
| Rebuild from disk | 7.86 and 7.48 s | 175.85 s | 94.78 s |
| Read through ordinary memory | 0.27 and 0.13 s | 132.79 s | 83.15 s |

The cold wall pair includes cache effects. The two staged runs and the two baseline runs had
identical MP4 bytes.

Studio A/B, 2026-12-05, the same source clip and seed 7, one studio per tree, production
idle:

| Request | Memory-mapped (main) | Ordinary memory (branch) | MP4 SHA-256 |
| --- | ---: | ---: | --- |
| Day-to-night, warm | 54.79 s | 53.54 s | `25400e41` both |
| Restore, warm | 94.34 s | 87.11 s | `ac31df44` both |
| Layout, warm | 92.99 s | 74.89 s | `67d266ad` both |

The Layout row moves both the adapter and the upsampler. Five more adapters ran on the
branch with non-empty outputs: Deblur, Decompression, Water simulation, Upscale 2x and Clean
plate. A Generate after all eight edits returned the same SHA-256 as the Generate before
them.

YuE2 decode, one child, three songs:

| Run | Decode time |
| --- | --- |
| Baseline | 4.33, 3.49, 3.53 s |
| Decoder kept after the first decode | 4.01, 1.62, 1.61 s |

The shipped child keeps the decoder on the device after its first song. On the studio path
with seed 7, the warm instrumental fell from 61.0 s to 59.0 s, the second cover from 22.0 to
20.9 s, and every PCM hash was identical. The process held about 1 GiB more after the first
song. The build footprints and the peak estimates carry that extra GiB.

AuK Flash, four-second design, three calls, seed 7:

| Variant | Allocated at load | Reserved at load | Warm call |
| --- | ---: | ---: | ---: |
| F32 | 21.44 GiB | 21.52 GiB | 3.36 s |
| Linear and Conv1d in BF16 | 14.46 GiB | 22.23 GiB | 3.30 to 3.31 s |

The reserved figure rose in that scratch pair, so the allocator kept the freed blocks. The
shipped child calls `torch.cuda.empty_cache()` after the cast: a studio run then held 13.1 GiB
in `nvidia-smi` and idled 16.1 GiB on the machine, against 26.3 and 30.3 before. A second
bracketed pair repeated the
result: baseline 23.93 s cold and 3.39 s warm against 19.31 s and 3.31 s, with the same sample
digest and an unchanged child digest. The fixture is one four-second design, so treat the time
as indicative and the sample equality as the gate.

### Onboarding checklist for a CUDA model

1. Read the upstream engine at the pinned revision, not only the local adapter.
2. Look for device moves inside inference: `.cpu()`, `.to("cpu")`, offload hooks, `device_map`.
3. Ask whether the move reduces memory pressure on an integrated GPU. On GB10 it usually does not.
4. Measure the checkpoint load. A memory-mapped file reaches CUDA slowly; ordinary memory does not.
5. List the components that persist across requests and the ones rebuilt per request.
6. Profile each stage: load, encode, infer, decode, postprocess, export.
7. Record peak allocated and reserved CUDA memory, and the lowest free system memory.
8. Time a cold request and at least two warm repeats with one seed and one shape.
9. Compare decoded samples or pixels, not file hashes alone.
10. Keep discrete-GPU behaviour. Gate an integrated-only change on `is_integrated`.
11. Re-run the same model after an unrelated model has run, to catch allocator and residency effects.

## Coverage and limits

The 16 November campaign accounts for 183 planned case IDs. Of these, 178 reached their expected outcome.
Four use replacement reference fixtures. One Drama request unexpectedly reached `max_tokens`.
Expected outcomes include expected errors and limits. They do not all represent successful media generation.
Warmups, retries, comparison requests, and component checks are separate from that count.
The 17 November campaign ran all 46 case IDs that `parity_matrix.py` writes, on both machines.
45 succeeded on each. One row is a refusal, and one is a documented limit.

| Check | Coverage and result |
| --- | --- |
| Mac and Spark comparison | 15 matched rows. Public inputs and seed match; precision and some output geometry differ. |
| 17 November parity run | 46 cases on each machine. 45 succeeded on each. Spark refused Fast mode, which `ltx_2_5` does not offer. The Mac reached `max_tokens` on the 800-word Drama request. The Mac reports no free-memory figure. |
| macOS CPU suite | 3,601 tests passed with the 17 November changes. Statement and branch coverage reached 100%. |
| macOS CPU suite, 16 November | 3,587 tests passed after the H3 and YuE2 fixes. Statement and branch coverage reached 100%. |
| MLX product checks | Page: 181 checks passed. Batch: 12 passed. Backend switch: 19 passed. |
| H3 MLX video | Both real model tests passed. |
| Spark targeted suite | 690 tests passed. Real CUDA checks covered generation, edit, cancellation, and a backend switch. |
| Spark broad suite | 3,496 passed and 45 failed. Two Apple-only test modules could not load. |
| CUDA gate, 2026-12-06 | `uv run pytest --cov-config coverage.cuda.toml` on the Spark at the final #203 branch: 4,937 passed, with 100% coverage over the lines this host can load. The coverage omits the eight engine modules this host cannot import. |

The Spark broad-suite failures include unavailable Apple dependencies, a file-order assumption, and a macOS binary.
The November results do not establish full Linux test-suite support. The CUDA gate runs the
suite on Linux, apart from its skipped tests and the omitted engine modules.
The matrix does not measure output quality equivalence.

### Remaining unverified cases

- A live discrete-GPU run. The strategy selection is tested: the CUDA integrated attribute
  chooses the profile, and unit tests cover both branches. There is no card with its own
  memory here. The f32 figures of 30.3/29.4 GiB idle and 31.0/30.0 GiB peak are the Spark f32
  measurements, not a discrete VRAM or host-memory calibration. Discrete execution stays
  unverified until suitable hardware is available.
- Layout to Render at shapes between the sweep rows, and with source clips other than
  512x512x25, 512x512x121 and 1920x1088x65. The sweep covers the smallest, largest, portrait,
  both temporal extremes, a full-length 121-frame source and a large source.
- The Base AuK backend stays hidden in production. Its validation used an isolated studio
  started with `--all-backends`.

Older experiments and full provenance remain available in [the previous revision](https://github.com/CJHwong/open-imagine/blob/6530af727d5d1e664593e426372d9c713f1536a5/docs/reference/measured-memory-and-time.md).

## Prompt Assistant on CUDA, 2026-12-14

Machine: DGX Spark GB10, 121 GiB unified memory, torch 2.15.0, transformers 5.24.1, bf16
weights, CUDA child on port 18766. The target was the MiniMax H3 profile at
`duration_seconds` 3.04, and the text model was `Qwen/Qwen3-4B-Instruct-2507`.

All figures are seconds from the API's own `timings`. "Load" is the child's cold load.
The guide is about 4,400 prompt tokens. The cache is the child's last text prompt's KV state.

These rows are the run on the reviewed commit `648c7ed3`, with the same five cases.

| Run | Load | Prefill | Decode | Total | Prompt tokens (cached) | Generated | Peak GiB |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Qwen, cold Enhance | 56.9 | 1.57 | 10.9 | 69.5 | 4,400 (0) | 186 | 8.42 |
| Qwen, warm Enhance, new request | 0 | 0.10 | 14.3 | 14.4 | 4,412 (4,382) | 244 | 8.19 |
| Qwen, warm Japanese request | 0 | 0.09 | 13.7 | 13.8 | 4,419 (4,382) | 233 | 8.20 |
| Qwen, warm Refine, preserve | 0 | 0.13 | 5.8 | 5.9 | 4,448 (4,258) | 99 | 8.21 |
| Qwen, warm Refine, replace | 0 | 0.09 | 5.5 | 5.6 | 4,448 (4,422) | 95 | 8.19 |

Five more Enhance runs decoded for 12.2 to 15.6 s, each with 4,411 of 4,412 prompt tokens
cached. Two retried once because the first answer missed the sign text "OPEN", so their API
totals were 27.9 and 35.8 s. Five Refine runs decoded for 16.2 to 17.8 s, with 4,693 of
4,694 prompt tokens cached after the first.

Under the shipped `boundary` policy at 84%, the language model stayed beside either media
model alone. With Qwen resident, an image run took 25.9 s cold and the next prompt stayed
warm at 9.9 s. A video run after a cold prompt (70.1 s) took 95.1 s and left the language
model loaded, so the next prompt is warm. All three do not fit on this Spark: with the
image model resident, the video child ended after 12.5 s with
`CUDA_ERROR_OUT_OF_MEMORY`. A control run with no language model, image then video, also
failed to finish, so image plus video co-residency is the limit, not the Prompt Assistant.
Under `immediate`, each media run freed the language child and the next prompt paid a 62.6
to 65.8 s load.

Gemma 3 12B is not measured. Its repository `google/gemma-3-12b-it` is gated, the machine's
Hugging Face token is invalid, and a prepare ends with `401` "Cannot access gated repo".
Requests with 0, 1 and 4 pictures answer `503` and name the missing snapshot, so there is no
prefill or memory scaling figure.

The assisted clip used this run's enhanced prompt and the bare clip the original sentence,
both at 512x288, 73 frames, 24 fps and seed 7, with the video model warm. The assisted run
took 15.7 s and the bare run 14.9 s. At 1.0 s both show one red kite; the assisted frame
keeps the sunrise and the sun disk, and at 2.5 s the camera is closer. The bare frame shows
the sun disk at 1.0 s but loses it by 2.5 s. Neither frame shows a person, because the
prompt names none. An earlier pair from the same feature, with the assisted video cold,
took 92.4 s against 15.0 s and showed the same sun disk only in the assisted clip. The
MP4s are kept in the validation folder, not in the repository.

## ACE Music v1 Flash on M1 Pro (historical)

Machine: M1 Pro, 32 GiB unified memory, macOS arm64 (Darwin 27.2.0), Python 3.12, MLX 4-bit language model,
MLX 0.32.5, mlx-lm 0.32.2, mlx-dspark 0.21.3, ACE Music commit
`9ceb015365da1b90dbeaab9e64f8e75ca6db1e83`, weights revision
`24af681c6be59f85cca8213a898de2e0b854ea04`, through the studio child on 2026-12-18.

| Case | Audio s | Wall s | Notes |
|---|---:|---:|---|
| Generate, instrumental, seed 42, 8 steps | 144.88 | 249.0 | Cold load, no score; finite 48 kHz stereo, RMS 0.111 |
| Plan, seed 42, full planning | 0 | 33.9 | Cold load with audio workers; 3,420 ABC characters |
| Plan, seed 42, full planning | 0 | 31.6 | Cold load on the LM-only pipeline |

These are optional-platform figures. They do not set a default, a memory budget or a time
estimate. The MLX time and memory estimates come from the M5 Pro rows below; the CUDA time
and memory estimates come from the DGX Spark rows below. Worker logs held no prompt text.

## ACE Music v1 Flash on M5 Pro (primary)

Machine: Apple M5 Pro, 64 GiB unified memory, macOS arm64 (Darwin 27.2.0), Python 3.12,
ACE Music commit `9ceb015365da1b90dbeaab9e64f8e75ca6db1e83`, weights revision
`24af681c6be59f85cca8213a898de2e0b854ea04`, MLX 0.32.5, mlx-lm 0.32.2, mlx-dspark 0.21.3.
Through the Studio operation path on 2026-12-18 on the isolated measurement studio on port
18765, seed 7, default steps 16, full planning, while the office studio server on 8765
stayed idle. The prompts were synthetic. The reference fixtures were synthetic 10, 10.5, 30 and
63 second melodies at 48 kHz stereo. The run began with 0.79 GiB of swap in use and ended
with the same figure; compressed memory peaked at 1.10 GiB. Available is `vm_stat` free plus
inactive pages. RSS peak sums process-tree RSS sampled every 0.2 s. Footprint peak is the
`footprint -j` sum sampled every 5 samples. Ledger peak is the sum of each live process's
own kernel lifetime peak. It bounds the sampled sum from above, and counts shared pages per
process. Available drop is the fall from submit to lowest available; lowest available is the
minimum during the request.

| Step | Wall s | Audio s | Score chars | RSS peak GiB | Footprint peak GiB | Ledger peak GiB | Available drop GiB | Lowest available GiB | Result |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| generate, first, 33 lyric chars | 17.26 | 29.84 | 603 | 7.66 | 8.91 | 12.63 | 8.45 | 30.96 | Decoded |
| generate, long, 250 lyric chars | 32.33 | 71.00 | 1,155 | 5.63 | 10.64 | 11.18 | 4.84 | 29.16 | Decoded |
| plan, warm | 5.07 | 0 | 744 | 4.91 | 3.48 | 6.20 | 0.00 | 34.21 | Structured result |
| transcribe, 10 s, first | 9.13 | 0 | 207 | 2.60 | 17.33 | 17.36 | 14.63 | 22.41 | Score, cache miss |
| transcribe, repeat | 1.05 | 0 | 207 | 1.88 | n/a | 2.72 | 0.01 | 37.03 | Score, cache hit |
| cover, cached 10 s reference | 9.13 | 10.00 | 208 | 7.91 | 8.07 | 12.90 | 6.04 | 30.99 | Decoded, cache hit |
| cover, new 10.5 s reference | 21.24 | 11.00 | 203 | 5.60 | 20.60 | 24.09 | 11.33 | 22.45 | Decoded, cache miss |
| generate, instrumental | 60.53 | 123.08 | 2,014 | 6.87 | 10.81 | 13.04 | 6.91 | 28.99 | Decoded |
| generate, short, warm | 16.18 | 29.84 | 603 | 6.07 | 8.47 | 10.91 | 3.39 | 31.05 | Decoded |
| cancel during generate | 2.30 | 0 | 0 | 5.09 | 0.19 | 6.94 | 0.67 | 33.75 | Cancelled |
| release | 2.01 | 0 | 0 | 0.22 | 0.19 | 0.19 | 0.22 | 39.55 | Released, resident list empty |

All outputs were finite 48 kHz stereo. The model chose the song length: the planned
durations were 30, 71, 41, 10, 11 and 124 s. The sampler's five-sample footprint read missed
the short-lived cancel child, so its ledger peak is the useful figure. The first transcribe
ran after the plan left the LM-only pipeline resident; the new-reference cover ran after the
cached cover left the audio pipeline resident. Together those two overlaps set the high
ledger rows of 17.36 and 24.09 GiB.

The warm lyric runs fit 13.7 s plus 0.0745 s per lyric character; the instrumental row
costs 46.8 s more at zero characters. Plan is 5.1 s, transcribe is 10.2 s, and cover is
21.2 s. These constants fill the MLX `MusicEstimate`. The song length follows the planner,
so the line is a fit, not a prediction of the chosen duration. The reference rows show the
spread: transcribe took 9.1 s on a 10.5 s reference and 11.2 s on a 63 s reference, while a
new-reference cover took 21.2 s on 10.5 s and 39.5 s on 63 s. Model load is excluded; a cold
first generate took 17.26 s against 16.18 s warm.

#### MLX transcription matrix, 2026-12-18

A fresh child ran five transcription rows across two tasks and three lengths.
Each row was a cache miss. The first task is the default. A 63 s cover then ran on the same
child immediately after the transcription rows.

| Reference s | Task | Wall s | Audio s | Score chars | RSS peak GiB | Footprint peak GiB | Ledger peak GiB | Available drop GiB |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 10.5 | full | 9.13 | 0 | 228 | 0.99 | 14.83 | 14.83 | 15.05 |
| 31.5 | melody-full | 9.16 | 0 | 309 | 1.04 | 14.88 | 14.91 | 14.74 |
| 63.0 | melody-full | 11.21 | 0 | 657 | 1.21 | 15.06 | 15.08 | 14.86 |
| 31.5 | full | 9.16 | 0 | 415 | 1.16 | 15.00 | 15.07 | 14.76 |
| 63.0 | full | 11.22 | 0 | 911 | 1.16 | 15.00 | 15.07 | 14.68 |
| 63.0 | cover, melody-full | 39.47 | 62.36 | 0 | 7.44 | 14.96 | 15.13 | 14.69 |

The transcriber's footprint did not grow with reference length from 10.5 to 63 s, and the
two tasks read within 0.1 GiB of each other. The 63 s fresh cover stayed at 15.13 GiB ledger
because the audio pipeline was not resident before its transcription.

The MLX memory estimator returns 14.0 GiB for generate and instrumental, 7.0 GiB for plan,
18.0 GiB for transcribe, and 25.0 GiB for cover. Each constant sits above the highest
measured ledger peak for that mode: 13.04, 6.20, 17.36 and 24.09 GiB. The residence budget
is 14.0 GiB with no resident credit, because a released or plan-only child can hold no
audio pipeline. The estimate returns no figure for a reference above 63 s, an explicit
target or maximum above 124 s, a supplied ABC score, guidance other than 1, loop depth
other than 2, a retake, or text above the 4,096-character limit. The auto path measured
outputs up to 123.08 s. Admission reports a covered MLX run as measured. Live stream
preview and the later retake, FLAC, score-tool, example and plan-JSON features do not
change the measured generate rows.

## ACE Music v1 Flash on DGX Spark

Machine: DGX Spark GB10, 121.7 GiB unified memory, ACE Music commit
`9ceb015365da1b90dbeaab9e64f8e75ca6db1e83`, weights revision
`24af681c6be59f85cca8213a898de2e0b854ea04`, CUDA INT8 language model with vLLM 0.34.0,
PyTorch 2.14.0, torch 2.14.0+cu130, flash-linear-attention 0.6.0, compressed-tensors 0.17.0.
The child attached the reduced DSpark music drafter in `lm-int8/.acemusic/drafter`; the
language-model process command line showed `--drafter` with that path. Through the Studio
operation path on 2026-12-18 on the isolated measurement studio on port 18766, seed 7,
default steps 16, full planning, with the user studio on 8766 stopped and no other GPU job
running. The runs used `gpu_memory_utilization = 0.35`. The clean baseline available memory
was 118.21 GiB. Peak RSS sums the process-tree RSS sampled every 0.2 s. Available drop is
the fall from the request's start to the lowest `MemAvailable`; the lowest available
column carries the baseline context.

| Step | Wall s | Audio s | Score chars | Peak RSS GiB | Available drop GiB | Lowest available GiB | Notes |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| generate, first, 33 lyric chars | 62.18 | 29.84 | 649 | 21.92 | 26.12 | 92.10 | 746 tokens; 37.1 s load |
| generate, long, 250 lyric chars | 61.18 | 79.16 | 1,420 | 21.94 | 0.01 | 92.08 | 1,979 tokens; warm |
| plan | 51.12 | 0 | 531 | 21.62 | 0.00 | 92.89 | 40.1 s plan pipeline load |
| transcribe, 10 s, first | 21.07 | 0 | 206 | 9.16 | 6.14 | 99.60 | 16.6 s SheetSage2 load |
| transcribe, repeat | 1.02 | 0 | 206 | 5.71 | 0.00 | 105.15 | Cache hit |
| cover, cached 10 s reference | 50.13 | 10.00 | 208 | 22.08 | 13.69 | 91.46 | 39.1 s audio pipeline load |
| cover, new 10.5 s reference | 29.10 | 11.00 | 203 | 25.52 | 6.06 | 85.41 | Cache miss; 20.1 s prepare |
| generate, instrumental | 168.48 | 174.96 | 3,056 | 21.82 | 0.00 | 91.68 | 4,374 tokens; 41.1 s pipeline switch |
| generate, short, warm | 25.08 | 29.84 | 649 | 21.74 | 0.00 | 92.47 | 746 tokens; warm |
| cancel during generate | 3.65 | 0 | 0 | 13.94 | 0.00 | 93.00 | Cancelled |
| release | 2.00 | 0 | 0 | 0.25 | 0.00 | 118.58 | Released; available returns to baseline |

The CUDA child rebuilds a pipeline when the mode changes, so generate, cover and plan each
load their own pipeline. That cost 37.1 s on the first generate, 39.1 s on the first cover
and 40.1 s on the first plan. The instrumental row followed a cover and paid another 41.1 s
to switch back to the generate pipeline. The same-mode short warm row paid none. The
instrumental's generation without that switch took 127.4 s. Warm lyric runs fit 19.6 s plus
0.1664 s per lyric character; the instrumental costs 107.8 s more at zero characters. Plan
is 11.0 s, transcribe is 21.1 s, and cover is 29.1 s. These constants fill the CUDA INT8
`MusicEstimate`; model load is excluded. The time estimate is declared only for the measured
INT8 vLLM build with the default GPU share. The INT4 and BF16 builds stay without one.

The largest cumulative fall from the 118.21 GiB clean baseline was 32.80 GiB at the
new-reference cover, where the audio pipeline stayed resident while SheetSage2 ran. The cold
first generate moved it by 26.11 GiB, and a fresh 63 s cover moved it by 25.46 GiB. The
highest RSS peak was 25.52 GiB. After a generate the child idled at 21.92 GiB RSS, and its
highest idle reading after a cached cover was 22.08 GiB.

#### Spark transcription matrix, 2026-12-18

A fresh child ran the same rows as the M5 Pro matrix. A 63 s cover followed on that child.
Every row was a cache miss. Each transcription paid a new SheetSage2 process load.

| Reference s | Task | Wall s | Audio s | Score chars | Peak RSS GiB | Available drop GiB | Lowest available GiB |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 10.5 | full | 21.07 | 0 | 228 | 3.84 | 6.37 | 112.20 |
| 31.5 | melody-full | 20.11 | 0 | 309 | 3.88 | 6.27 | 111.68 |
| 63.0 | melody-full | 21.13 | 0 | 503 | 3.93 | 6.18 | 111.25 |
| 31.5 | full | 20.11 | 0 | 420 | 3.89 | 5.75 | 111.14 |
| 63.0 | full | 21.16 | 0 | 781 | 3.95 | 5.78 | 111.13 |
| 63.0 | cover, melody-full | 86.35 | 57.36 | 0 | 21.79 | 25.46 | 91.33 |

The CUDA memory estimator returns 28.0 GiB for generate and plan, above the 26.53 GiB
highest measured peak for those modes, and 34.0 GiB for transcribe and cover, above the
32.80 GiB worst overlap. The residence budget is 23.0 GiB, above the 22.08 GiB idle, with
no resident credit because a release or plan switch can leave no audio pipeline. It returns
no figure for a reference above 63 s, an explicit target or maximum above 175 s, a supplied
ABC score, guidance other than 1, text above 4,096 characters, loop depth other than 2, a
retake, or a build other than INT8 vLLM at `gpu_memory_utilization = 0.35`. Admission
reports a covered Spark run as measured.

The later feature set adds live PCM streaming, time and score-prefix retakes, FLAC export,
score transform and mashup tools, the 200-prompt example library, plan JSON, and loop depth
1 and 3 on both platforms. Those paths do not change the measured generate rows; loop depth
1 and 3 and retake remain outside the calibrated time and memory figures until measured.

#### ACE feature checks, 2026-12-19

Real runs through the Studio operation API on fresh cold servers confirmed the new paths on
both primary platforms. On the M5 Pro and DGX Spark respectively:

- The stream endpoint delivered 119 and 149 PCM chunks for songs of 29.64 and 37.16 seconds.
  The first chunk arrived at 16.40 s and 64.40 s from submit, including cold model load.
- FLAC export returned 5,677,245 and 6,891,298 bytes with a valid `fLaC` header.
- A time retake from 1.0 s with a new seed succeeded; the first 40,000 frames of the new WAV
  matched the source WAV byte for byte.
- The plan endpoint returned a versioned plan with score and length.
- A plan request at loop depth 1 succeeded and reported loop depth 1 in metadata.
- The examples endpoint returned 200 prompts, and score transform and mashup returned
  transformed and two-voice ABC scores.
