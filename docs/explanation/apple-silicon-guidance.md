# Apple Silicon and MLX guidance

This page holds lessons about MLX on Apple Silicon that apply beyond Open Imagine. Each point names its scope: general behavior of the hardware or macOS, behavior of one library version, or behavior of one model. The figures stay in the project pages: [Apple Silicon notes](../reference/apple-silicon.md) holds the method and the backend status, and [Measured memory and time](../reference/measured-memory-and-time.md) holds the measurements. The library versions below are the ones the Apple Silicon notes record: mlx 0.32.2 and mflux 0.23.0 on macOS 27.2.1, on one 64 GiB M5 Pro.

## How MLX uses memory

**Lazy evaluation moves the peak.** Scope: general to MLX. MLX builds a graph and computes it only when a result is materialized, for example by `mx.eval` or by a read on the host. A load can therefore look small, and the peak arrives during the first evaluation. Sample memory for the whole request, not only after the load.

**Mapped weights are not a promise of free memory.** Scope: general to MLX on macOS. MLX maps weight files, so RSS counts mapped file pages, and macOS can reclaim the clean ones. A resident reading tells you what a process touched, not what a release returns.

**Compiled state can outlive a release, so eager can be the safer default.** Scope: mlx 0.32.2 with the mflux 0.23.0 Qwen-Image-2.1 transformer. With compile on, a release left up to 9.87 GiB of MLX memory active, which was enough to refuse the next edit on a 64 GiB Mac. With compile off around the generate (#209), a release left under 1 KB. The generated pixels changed by a PSNR of 46 to 48 dB. Before you keep `mx.compile` on a model that loads and unloads, check the active memory after a release. Another model or another MLX version can behave differently.

**Release a component before the stage that needs the memory.** Scope: general practice; the figure is one model. A pipeline that keeps a component it no longer reads holds that memory through every later stage. The Qwen Turbo edit kept its text encoder, about 15 GB, through the denoise loop and the decode. Dropping it before the loop took the MLX peak from 31.92 to 17.19 GB with the same image bytes and the same time (#207). Load the component again only when a new prompt or reference needs it.

**8-bit weights trade little time for much memory.** Scope: one model, Qwen-Image-2.1 Turbo quantized at load by mflux 0.23.0. At 8 bits a generate needed about 6 GiB less headroom than bf16, took up to 10% longer, and matched by eye (PSNR 42.6 to 44.8 dB). The project made 8 bits the default for that model (#209). Quantization quality depends on the model, so test each model before you change its default.

**Wired memory keeps active work out of the pager.** Scope: the API, `mx.set_wired_limit`, is general to MLX; the evidence is two models on one Mac under memory pressure. Under memory pressure, macOS can page out the weights of a model that is still running. A temporary wired limit during the work, bounded by `max_recommended_working_set_size` and 75% of RAM, and restored after it, cut the paging in two cases: a three-image Qwen batch took 169.0 s against 199.3 s, and a Drama-3 request 60 s against 238 s, with identical outputs. The gain depends on the memory pressure at the time. The cost is less reclaimable memory for other applications while the work runs. Always restore the previous limit, also after an error or a cancel.

**The allocator cache is a policy, not a leak.** Scope: general to MLX. MLX keeps freed buffers in a cache for reuse. `mx.set_cache_limit` bounds it, and `mx.clear_cache` empties it. On Drama-3, clearing only after the whole result instead of after each chunk saved 1.1 to 1.5% of the time and cost about 0.7 GiB of peak memory, so the gateway kept the clear per chunk.

## How macOS reports memory

**A memory drop is elastic.** Scope: the mechanism is general to macOS; the figures are one LTX-2.5 canvas on one Mac. When free memory runs low, macOS compresses and swaps to give a run what is free. The same request then reads a larger drop when more memory is free at the submit. One LTX-2.5 Layout canvas dropped 31.59 GiB at 45.55 GiB free and 36.65 at 52.87. Record the free memory at the submit beside every drop, and do not fit an estimate to one run.

**A run that fills the machine reads low.** Scope: measured with MLX on one M5 Pro. When the headroom there fell below about 7 GiB, the drop stopped at what was free. That row shows a floor, not the peak. Never lower a bound from it.

**A finished run did not prove that it fit.** Scope: general to macOS. Swap lets a request finish with no free pages. One run finished with 6.8 GiB in swap.

**A footprint does not read low because of swap.** Scope: general to macOS. The footprint charges compressed and swapped pages at their original size, so it is an accounting figure, not the pages in RAM. The drop is what swap makes low. Never add system swap to a footprint. See [What a Mac footprint counts](../reference/apple-silicon.md#what-a-mac-footprint-counts).

**The pressure percentage is not headroom.** Scope: general to macOS. The `memory_pressure -Q` free percentage counts file-backed pages as free. Read `vm_stat` free plus inactive pages instead. Do not add speculative or purgeable pages: they are already in those counts.

**Measure the process tree and the allocator.** Scope: general to MLX. An MLX allocator counter covers one process. A model that runs in a child process has its own allocator, which the parent's counters do not see (see the [measurement runner](../../scripts/measure/README.md)). Sum the footprint of the whole process tree for the machine view, read each process's allocator for the model view, and say which figure a number is.

## How to admit work

**A budget is an upper bound, and a credit is a lower bound.** Scope: general to admission on shared memory. The budget is the most a model can hold. The credit is the memory it certainly holds, which another request may count as free. Grant a credit only from a measured resident reading, and declare 0 when none exists. See [Apple Silicon notes](../reference/apple-silicon.md#accounting-a-budget-is-not-a-credit).

**A warm release can be wasted.** Scope: general to admission; found on one model. Admission may release a warm model when a request does not fit. It decides from the most that release could return. Qwen Turbo at 8 bits held about 8 GB but carried its bf16 budget, about 28 GiB. So a release looked able to cover any shortfall: admission unloaded the warm model, measured 4.5 GiB returned, and still refused the request. The next request then paid a cold load. A budget that matches the 8-bit build does not fix it: about 7.5 GiB still looks enough to cover the 6.6 GiB shortfall, and the release returned less. Releasing only when free memory plus the credit covers the need avoids the wasted release, but then admission never releases a warm model whose credit is 0. The project accepts the wasted release, by a decision of 2026-12-07: a request that does not fit may still unload the warm model, and the next request pays the cold load.

**Split long work by the platform's memory.** Scope: one model, AuK, by platform. A long script runs as several calls, and the longest call sets the peak. The project splits AuK scripts at 12 seconds on the Mac and at 25 seconds on CUDA. On the Mac, an automatic design then needs at most 32.0 GiB instead of 40.6, so a Mac with 40 GiB free admits it. A requested length stays one call of up to 25 seconds. Pick the chunk length from the memory of each platform, not one length for all.
