# AGENTS.md

Working rules for a coding agent in this repo. The layers, the naming rule and the wiring of a backend are in [studio/ARCHITECTURE.md](studio/ARCHITECTURE.md). This file holds the method: what to prove, and how.

## Hardware targets

The primary platforms are an M5 Pro Mac with 64 GB unified memory (MLX) and an NVIDIA DGX
Spark GB10 with 128 GB unified memory (CUDA). The M1 Pro 32 GB is an optional compatibility
target: its measurements stay labeled historical and never set a default, a memory budget, a
cache policy or a capability limit. Read
[docs/reference/hardware-targets.md](docs/reference/hardware-targets.md) before you choose a
model, a quantization, a runtime or a limit. Both primary platforms support a feature; a
hardware-specific engine sits behind one model ID and one API and page contract.

## Private operations keep no plaintext on disk

A caller that sends `X-Studio-Private-Key` owns its operations. This is a fixed rule, not a default.

1. Do not store plaintext, log or print the prompt, settings, references or results of a private operation.
   A run still makes some copies on this machine: scratch files, the LTX command line and the Qwen
   prompt cache. API.md lists them under "What a run still holds". Do not add a copy. Keep that list
   true when you change an engine. Encrypted results are the permitted storage copy.
2. Do not show a private operation to a caller without its key: not in `/api/v1/state`, not in a status, result or cancel route, and not on the page. Answer `404`, the same as for a missing operation.
   One exception, by the user's decision on 2026-11-07: the page's `POST /hidden/cancel` stops a
   private run that the page cannot see, because one GPU serves every caller. It answers `204`
   or `409` and names nothing about the run. Keep it that narrow.
3. Encrypt private results on disk with a key derived from the caller's original key.
   Keep downloads readable until explicit deletion or one hour after completion. Never store the encryption key.
4. Do not add a route that accepts the key until it keeps rules 1 to 3. Until then, the route refuses the header.
5. If a task seems to need a private caller's prompt, stop and ask the user.

## The GPU is shared

One model fits in memory at a time. A second job on the GPU makes every timing wrong, and two models can run the machine out of memory.

1. Before a GPU run, check port 8765, the default studio port. If a server runs there, ask the user to stop it. Never stop it yourself.
2. Run your own server on another port. Stop it when you finish.
3. Run one GPU job at a time. If a timing ran next to another GPU job, discard it and measure again.
   Never stop GPU work by pattern. The wrapper this runner writes takes the pipeline's module
   name as its first argument, so `ltx_pipelines.distilled` sits in the command line of every
   video child, the user's included: a `pkill -f` on that string killed a user's ten minute
   render on 2026-10-19. Kill by the pid you started, and check for your own jobs before you
   tell the user the machine is free.
   A lock file is not a signal that the machine is free. On 2026-10-19 one worker reclaimed a
   live lock as stale and another script never took the lock at all, so two 40 GB jobs met
   three times in one night; the reliable test is the process list, and the reliable gate is a
   token file one owner creates. Read a scratch script before you kill it: a kill took out a
   runner halfway through a queue of three wanted runs, and `kill -9` skips the trap that would
   have released its lock.
4. If a change touches only the page, run `uv run studio --stub --port <port>`. The stub keeps each backend's form and fakes the engine, so it uses no GPU and the user's server can keep running. A change to a backend or its engine still needs the real model. The server reads `page.html` once at start, so restart the stub after an edit to the page, or it keeps serving the old one. Restart it before a suite run as well, with no edit at all: the studio holds each workspace's model choice on the server, so a second run against the same server inherits the first run's choice and fails three Turbo checks, reading `about 20s` where the fresh run reads `about 10s` and naming Qwen-Image-2.1 where it names the Turbo checkpoint. That cost a rerun on 2026-10-18, with no page change behind it.
5. Run the real check against the tree you verified, and nothing else. Confirm the served files' digests match the ones you measured. Two runs died against a revision that was never under test.
6. Never pipe a check through a filter when you need its status. `| grep` makes the exit code the filter's, so a traceback reads as a pass.
7. Take the digest of what you measured at the same moment as the measurement, or bracket the run with it. A digest sampled later is not evidence about the bytes under test. One such digest belonged to a revision another worker's mutation script had rewritten, and the difference was reported as a flaky check that did not exist.
8. Measure the path the product takes, not a shorter one. A timing is a timing of that
   invocation: driving `python -m ltx_pipelines.distilled` from a scratch script is not the
   studio's run, because the studio writes a wrapper, patches the sampler and holds the
   transformer. On 2026-10-19 a figure from the direct path was compared against a figure from
   the studio's path, and the difference was read as a regression that did not exist. Take the
   wrapper the runner writes, or drive the studio, and say in the report which one it was.
9. The whole web/ tree is CPU work. Slices of it, and the UI suite, need no GPU: only `verify_page.py` and `verify_batch.py` do, because they generate and edit real images and assert on their pixels.
10. A page-only change can spend hours on the stub before any GPU time. That pays: one campaign of fuzzed clicks and a battery over every Look option, template and backend found 47 faults with no model loaded. Keep the instrument outside the repo, and rebuild it from this rule when a change is large: `pytest`, `verify_ui`, one walk over every Look option and template, and a fuzzer that presses real controls at random and reads the state the page publishes.
11. The stub fakes the engines, so it cannot see what a model writes. A change whose behaviour depends on the model's own words still needs a real run: the stub stayed green on the collage fault that a real rewriter produced.

## Backend flow

Run this flow when you add a backend. Also run it when you change one: its capabilities, its engine code, its weights, or the pinned mflux commit. For a change, run the steps the change touches, and always run steps 8 to 12.

1. **Test the engine primitives.** Read the engine code at the pinned commit. In a short script, test how it loads, how long the load takes, and whether the step callback fires. Also test whether it takes a reference as a PIL image, so that no image goes to disk. Test each primitive before you design around it.
2. **Declare the capabilities** in `gateways/<id>/capabilities.py`.
   - Take the defaults for steps, guidance and size from this model's own recommended settings. Do not copy them from another backend.
   - An edit mode defaults its size to "match", so the output keeps the reference's size.
   - Put every size on the 16-pixel grid. Keep its named ratio within 1%. Add the new `SIZES` to `test_every_size_keeps_its_named_ratio_on_the_16_pixel_grid` in `tests/l3_interface_adapters/gateways/image/mlx/qwen_image_2_1/test_capabilities.py`.
   - Leave out Looks and templates until step 5 proves them on this model.
3. **Measure the cost.** With the GPU free, measure the seconds per step for each mode at three sizes: about 0.25, 0.6 and 1 MP. For an edit, measure with 1 reference and with the maximum. Fit `step_cost`, `exponent` and `overhead` for the `Estimate`. Put the measured table in a comment next to it, with the machine and the quantization.
4. **Spike before you build an engine feature**, such as real batching. Measure it on the real engine first, and build it only if it wins. Write the result in the README section "Why it looks like this", whether it wins or not. For example, a batched flux2 run was 2 to 8% slower per image, so a batch stays a chain of single runs.
5. **Test the prompt aids on this model.** Sample; do not run every option.
   - Use one seed, 768 x 768, 20 steps and the model's own guidance. Put each image next to the bare prompt.
   - Take two or three options per Look row, the ones most likely to behave differently on this model. Take each template with its first fill-in.
   - Make one contact sheet per row, and look at every image.
   - Keep only the options that visibly work. Pick them with `pick_looks` in the backend's capabilities, and write the verdicts in that model's `gateways/<workspace>/<platform>/<model>/PROMPT_EVALUATION.md` and link it from `gateways/PROMPTS.md`.
   - Test an avoid part against a neutral negative at the same guidance, such as "low quality". Do not use a blank negative as the control: on qwen21, a blank negative turns true CFG off, so the two images differ in more than the avoid text. Keep an avoid part only if it wins on more than one seed, because it doubles the time of each image.
   - Before a full run, tell the user the image count and the time, and wait for approval.
6. **Wire it in.** Follow "Add a backend" in ARCHITECTURE.md. Add the package to the `backends-independent` contract in `.importlinter`. Then prove that the contract can fail: add one import across adapters, see `lint-imports` fail, and remove the import.
7. **Test it.**
   - Put the test at the mirrored path under `tests/`, beside the module it covers. Mock the engine, so the test needs no model.
   - Write unit tests for how the form maps to the engine arguments.
   - Write one `live` test that loads the real weights.
   - Give each fix a test, then remove the fix once and watch that test fail.
   - Run a mutation proof against a copy of the tree, never the shared page directory. Another
     worker may be testing against that tree at the same moment, and a mutation running on it
     looks exactly like a flaky check in the report you read next.
   - After you restore a mutated file, delete its `__pycache__` entry or touch the file. A `.pyc`
     records its source's modification time in whole seconds and its size, so a restore within
     the same second at the same size leaves the mutated bytecode valid, and the next run tests
     the mutation. That cost one false red run on 2026-12-06.
   - Serve the copy from inside the copy. Start the studio with
     `cd <copy> && uv run --project <repo> python -c "from studio.__main__ import main; main()"`,
     and never with the `studio` console script. The console script puts its own `bin` directory
     on `sys.path`, so it imports the repo's `studio` and serves the unmutated tree. A green run
     then certifies the very thing it failed to test. Fetch the mutated file off the running
     server first, and read the result only once the mutation is in what it serves.
8. **Pass the gates.**
   - Run `prek run --all-files`. It runs ruff, ty, import-linter and the secret scan. `--all-files` skips untracked files; while files are untracked, pass `--files $(git ls-files -co --exclude-standard)` instead.
   - Run `uv run pytest`, then `uv run pytest -m live -k <id>`. The first one fails when the statement or branch coverage of `studio/` drops below 100%.
   - On a machine without the MLX stack (the CUDA server), `tests/conftest.py` turns a missing `mlx`, `mlx_vlm` or `mflux` into a skip, because those engines install on macOS only. The gate there takes `--cov-config coverage.cuda.toml`, which keeps 100% over the lines that host can load and omits the eight engine modules that cannot be imported. `uv run pytest --cov-config coverage.cuda.toml`. A module that joins that set fails the CUDA run until it is listed in that file, so the omission is a decision, not a drift.
   - Push from a Mac with the pre-push hook installed (`prek install`, once per clone). Hosted macOS runners are often unavailable, so branch protection requires `macos-local`, not `lint and tests`. The hook runs `scripts/macos-gate.sh`: the same sync, `prek run --all-files` and `pytest` steps, about 8 minutes. It skips the Blender tests of the studio-video skill when the branch changes neither that skill, the gate, the hook config nor `uv.lock`; CI still runs them. If they pass, `scripts/local-check.sh` posts `macos-local` for the pushed commit. A dirty tree or a push of another commit than HEAD posts nothing. The poster logs to `.git/local-check.log`. A push that skips the hook, or comes from the CUDA server, cannot merge until a Mac pushes the same commit.
9. **Prove it with real runs.** A green test is a gate, not proof.
   - `tests/e2e/verify_capabilities.py`, which needs no GPU. It also reads the page's geometry, so run it after a page change and not only after a backend change: a sentence added to the Look note took the closed section past the height it guards, and nothing else noticed.
   - `tests/e2e/verify_backends.py`, against `uv run studio --port <port> --backend <id>`.
   - `tests/e2e/verify_page.py` and `tests/e2e/verify_storage.py`, if the page changed.
   - `tests/e2e/verify_ui.py`, against `uv run studio --stub --backend qwen_image_2_1 --all-backends --port <port>`, if a control on the page changed. It needs no GPU, but it switches models, so the server has to offer more than one.
   - `tests/e2e/verify_app.py`, against `uv run studio --stub --backend qwen_image_2_1 --all-backends --port <port>`, if a file in `web/app/` changed. It needs no GPU.
   - `tests/e2e/verify_batch.py`, if a batch changed. It makes four pictures of four subjects and edits them twice, once without a press and once with one, so it needs the GPU and about twenty minutes.
   - In the browser, one generate, one edit, and one cancel during a run.
10. **Get a review.** Get an independent code review of the change. Fix each finding the way step 7 says, then run steps 8 and 9 again.
11. **Update the docs.**
    - In the README: the models table, the weight setup, and the license. The weight setup is a recipe that downloads to the default `model_dir`.
    - The backend's section in `studio.toml`.
    - ARCHITECTURE.md, if a rule changed.
12. **Clean up.** Delete the scratch scripts and images. Stop your server and your background jobs. Commit only when the user says so. Commit messages follow Conventional Commits, with body lines of 100 characters at most.


## How a model gateway runs

One gateway interface serves every engine. Two transports sit behind it.

1. An engine whose dependencies differ from the studio's runs as a PEP 723 script child. The child
   header pins its packages, and the gateway runs `run --script` with the uv from `UV`.
   Pin each package with `==` or a git commit, and add `exclude-newer` under `[tool.uv]`,
   except in a script that reads the PyTorch index, which publishes no upload times. Declare
   the script in the provider's `environments`, so a prepare is due until uv has built it.
   `test_child_script_headers.py` and `test_engine_environments.py` fail otherwise.
2. The launcher is `os.environ.get("UV") or shutil.which("uv")`, made absolute. The parent uv
   exports `UV`, so the child uses the same uv and version as the studio. Refuse with a clear
   message when neither exists.
3. Do not add the engine to `pyproject.toml` or `uv.lock`. Do not create a venv, a runtime project
   or a `python_path`. An engine runs in process only when its dependency set already matches the
   studio's.
4. Keep the residency. A model that was warm between calls stays in a resident child. A model that
   loaded per call keeps loading per call. Never make a warm path cold.
5. Cancellation and progress use the existing contract. The host stops the child, and the child
   reports its step events.
6. An asset the engine needs that is neither a pip package nor a weight, such as a source
   directory, arrives through the child's own `--download` step. Check each file against the
   pinned revision, write the set into a cache directory, and put that directory on the child's
   `sys.path`. Do not install it into the engine's environment.
7. A prepare downloads only in a process a Cancel can kill: `fetch_repository`, `run_step`,
   `build_script_environment` or a `StdioChild`. A hub call on the studio's own thread cannot be
   stopped, so a library that downloads inside its load gets the same files fetched first, with
   the patterns the library itself asks for.

## Where to fetch a model

1. Prefer a pre-quantized pack in the engine's own layout. For an MLX engine that means a directory
   with `quant_config.json` and `model.safetensors.index.json`. A single file from another
   framework, such as ComfyUI, diffusers or SVDQuant, does not load.
2. Check the pack against the loader before you adopt it: the tensor keys, the bit width, the group
   size and the AdaLN setting. A matching `quant_config.json` and key set is the evidence.
3. Record the repository, the revision, the license and the size in the setup guide.
4. Download a conversion source only when no native pack exists. Build the pack with the engine's
   own converter, and state whether the source can be deleted. A release packed as nvfp4 for
   sglang converts in two steps: dequantize each linear to bf16, then let `mlx_vlm.convert`
   quantize. `scripts/convert_h3_image_pe.py` is the working example, and it reads a weight and
   its scales through the index, because they do not always share a shard.
5. Put the files under the configured `model_dir`, in the folder names the runtime checks.
6. Prove a pack with one live run on the studio path at port 8765, then record the memory and time
   in `docs/reference/measured-memory-and-time.md`.

## Skill changes

The agent skill ships as the plugin in `plugins/open-imagine/`. A change there raises `version` in both `.claude-plugin/plugin.json` and `.codex-plugin/plugin.json`; CI fails otherwise.

Its eval suite is in `plugins/open-imagine/evals/`. Each case asks for a prompt with the server offline, and a judge grades the reply, with and without the plugin. Run it after a change to the skill's rules:

```sh
claude plugin eval ./plugins/open-imagine --no-publish
```

It calls a real model, so CI does not run it. Add a case when you add a rule that a reply
can show. Without `--no-publish`, the CLI uploads the report to claude.ai.
