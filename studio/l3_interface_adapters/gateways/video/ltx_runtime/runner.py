"""Run one clip through the MLX q8 port, behind the studio's generic video job.

The port is a CLI with its own flags and its own habits. Everything a person does not see
lives here: the task a job maps to, the silence a short track needs, the keyframe flags, the
sampling path, and the lines its progress bar prints.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

from studio.l1_entities.errors import Cancelled, StudioError
from studio.l1_entities.video_job import VideoEdit, VideoJob, VideoResult
from studio.l3_interface_adapters.gateways.lora_files import LoraFiles
from studio.l3_interface_adapters.gateways.preparation import (
    build_script_environment,
    cached_snapshot,
    fetch_repository,
    is_hub_repository,
)
from studio.l3_interface_adapters.gateways.video.shared.engine_paths import (
    WRAPPER,
    checked_engine,
    checked_executable,
    child_command,
    engine_command,
)
from studio.l3_interface_adapters.gateways.video.shared.process_errors import crash_report as _crash_report

RUN_TIMEOUT_SECONDS = 60 * 60
FFMPEG_MISSING = "Set ffmpeg_path under [mlx_video] to ffmpeg."
# The source clip of an edit, in the run's scratch directory.
CONDITIONING = "conditioning.mp4"
# Weight loaders also print counters. Only the sampler's bar measures the render.
BAR = re.compile(r"^Denoising(?: \([^\r\n]*\))?:[^\r\n]*?\|\s*(\d+)/(\d+)\s*\[")

# A transfer can stall between progress updates. A child lets Cancel stop that read.
# Its import root must follow this runner, including when a copied tree serves the page.
LORA_FETCH = """import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from studio.l3_interface_adapters.gateways.video.shared.lora_fetch import fetch_lora
fetch_lora(sys.argv[2], sys.argv[3], Path(sys.argv[4]))
"""


DOWNLOAD_RECORDS = Path(".cache") / "huggingface" / "download"
"""Where the hub keeps its record of each file it downloaded into a folder."""


@dataclass(frozen=True)
class PackSource:
    """Where a pack that the config names as a folder comes from. `files` are the names a
    download takes. The hub moves a file into place only once it is whole, so a name that is
    missing means a download that never ran or never finished. `optional` names files a run
    can do without, so their absence alone does not start a download."""

    repository: str
    revision: str
    files: tuple[str, ...]
    optional: tuple[str, ...] = ()

    @property
    def required(self) -> tuple[str, ...]:
        return tuple(name for name in self.files if name not in self.optional)

    def missing(self, folder: str) -> bool:
        return not all((Path(folder) / name).is_file() for name in self.required)

    def absent(self, folder: str) -> tuple[str, ...]:
        return tuple(name for name in self.files if not (Path(folder) / name).is_file())

    def recorded(self, folder: str) -> bool:
        """Whether the folder holds this pack at this revision. A hub download into a folder,
        the prepare step's or `hf download --local-dir`, writes a record per file: the revision,
        the etag and the time. The hub reads a record older than its file as stale, and so does
        this check, so a file copied over the pack does not pass. Every required file must pass,
        and an optional file only when it is there."""
        root = Path(folder)
        present = [name for name in self.files if name not in self.optional or (root / name).is_file()]
        return all(self._recorded(root, name) for name in present)

    def _recorded(self, root: Path, name: str) -> bool:
        try:
            lines = (root / DOWNLOAD_RECORDS / f"{name}.metadata").read_text().splitlines()
            modified = (root / name).stat().st_mtime
            written = float(lines[2])
        except (OSError, IndexError, ValueError):
            return False
        # The hub allows one second, because a file's time is not always precise.
        return lines[0] == self.revision and modified - 1 <= written


class MlxVideoRunner:
    def __init__(
        self,
        settings: dict,
        model: str,
        enhances: bool,
        keyframe_two_stage: bool = False,
        process_runner: Callable = subprocess.run,
        model_key: str = "the model",
        enhanced_prompt: Callable | None = None,
        *,
        execute_process: Callable,
        lora_files: LoraFiles | None = None,
        hub_files: tuple[str, ...] = (),
        snapshot: Callable[..., str] | None = None,
        pack: PackSource | None = None,
    ):
        self._execute_process = execute_process
        self._pack = pack
        self._snapshot = snapshot or cached_snapshot
        # The files of a hub model the engine opens. Empty fetches the whole repository.
        self._hub_files = hub_files
        # The LoRAs a person picks, beside the effect adapters under lora_dir. A run that picks
        # one attaches them unfused: fusing into the int8 pack loses most of a small update. An
        # effect's run stays fused, because the mode applies to its adapter too, and its recipe
        # was measured fused.
        self._lora_files = lora_files or LoraFiles()
        self._enhanced_prompt = enhanced_prompt or (lambda prompt, image: False)
        self._cli = engine_command(settings)
        self._cli_configured = bool(settings.get("cli_path"))
        self._ffmpeg = str(settings.get("ffmpeg_path") or (shutil.which("ffmpeg") or ""))
        self._ffmpeg_configured = bool(settings.get("ffmpeg_path"))
        self._model = os.path.expanduser(model)
        self._batch_policy = settings.get("batch_policy", "auto")
        if self._batch_policy not in ("auto", "enhance_only", "sequential"):
            raise StudioError("Set batch_policy under [mlx_video] to auto, enhance_only or sequential.")
        self._model_key = model_key
        self._lora_dir = str(settings.get("lora_dir") or "")
        # Fetching a missing adapter is a download the person did not ask for, so the
        # setting decides. Off by default, and the file is named either way.
        self._fetches_loras = bool(settings.get("fetch_loras", False))
        # The CLI's separate Gemma 3 enhancement pass runs before either video pack.
        # LTX-2.5 still uses its pack-local Gemma 4 tower for prompt encoding afterwards.
        self._enhances = enhances
        # On 2.3 the distilled path holds the room until the last keyframe and lands the
        # change in one frame. The two-stage path builds it through the clip, so a keyframe
        # job takes it there. The 2.5 distilled path already builds it.
        self._keyframe_two_stage = keyframe_two_stage
        self._process_runner = process_runner

    def _prepared_job(self, job):
        if job.enhance and self._enhanced_prompt(job.prompt, job.references):
            return replace(job, enhance=False)
        return job

    def run(
        self,
        job: VideoJob,
        progress: Callable[[int, int, int], None] | None = None,
        cancelled: Callable[[], bool] | None = None,
    ) -> VideoResult:
        job = self._prepared_job(job)
        if not self._model:
            raise StudioError(f"Set {self._model_key} under [mlx_video] to a q8 pack id.")
        self._check_engine()
        if job.edit is not None and job.edit.stage_2_conditioning:
            # The source's track goes on after the render, so a missing ffmpeg is refused first.
            self._checked(self._ffmpeg, FFMPEG_MISSING)
        # Before any work: a missing file is refused here, and never reaches the engine as a name.
        loras = self._lora_files.paths(job.loras)
        environment = self._environment()
        with tempfile.TemporaryDirectory(prefix="studio-mlx-") as scratch:
            root = Path(scratch)
            output = root / "output.mp4"
            if job.edit is not None:
                command = self._edit_command(job, job.edit, root, output, cancelled, loras)
            else:
                images = self._write_references(job, root)
                audio = self._write_audio(job, root)
                arguments = self._arguments(job, output, images, audio, loras)
                command = [*self._cli, *arguments]
                triggers = self._lora_files.triggers(job.loras)
                if triggers and self._will_enhance(job):
                    # The CLI enhances inside its own process, so the trigger words go in there,
                    # after the enhancer: a rewrite could drop them, and the LoRA needs them.
                    environment["STUDIO_LORA_TRIGGERS"] = json.dumps(triggers)
                if (audio is not None or images or triggers) and self._will_enhance(job):
                    child = Path(__file__).with_name("mlx_video_generation_child.py")
                    command = child_command(self._cli, child, *arguments)
            if loras and not (job.edit is not None and job.edit.lora_file):
                environment["LTX2_LORA_MODE"] = "unfused"
            with self._lora_files.hidden():
                self._execute(command, progress, cancelled, fast_mode=job.fast_mode, environment=environment)
            if not output.is_file() or output.stat().st_size == 0:
                raise StudioError("The MLX video pipeline did not write an MP4 file.")
            if job.edit is not None and job.edit.stage_2_conditioning:
                output = self._with_source_audio(job, root, output, cancelled)
            mp4 = output.read_bytes()
        return VideoResult(mp4, job.width, job.height, job.num_frames, job.frame_rate, job.seed)

    def run_batch(self, jobs, completed, started, progress, cancelled) -> list[VideoResult]:
        from studio.l3_interface_adapters.gateways.video.ltx_runtime.batch import (
            BatchRecords,
            prefer_sequential,
            reuse_policy,
        )

        jobs = [self._prepared_job(job) for job in jobs]
        if cancelled():
            raise Cancelled("The video batch was cancelled.")
        if len({job.fast_mode for job in jobs}) > 1:
            return self._sequential_batch(jobs, completed, started, progress, cancelled)
        if self._batch_policy == "auto" and self._enhances and prefer_sequential(jobs, self._model):
            return self._sequential_batch(jobs, completed, started, progress, cancelled)
        enhancing = (
            self._batch_policy != "sequential"
            and self._enhances
            and len(jobs) > 1
            and all(job.edit is None for job in jobs)
            and any(job.enhance for job in jobs)
        )
        policy = reuse_policy(jobs, self._model) if self._batch_policy == "auto" else None
        if policy is None and not enhancing:
            return self._sequential_batch(jobs, completed, started, progress, cancelled)
        if not self._model:
            raise StudioError(f"Set {self._model_key} under [mlx_video] to a q8 pack id.")
        self._check_engine()
        # One pipeline serves the whole batch, and its LoRAs attach when it loads, so the
        # controller lets a batch through only with one set.
        loras = self._lora_files.paths(jobs[0].loras)
        with tempfile.TemporaryDirectory(prefix="studio-mlx-batch-") as scratch:
            root = Path(scratch)
            commands = []
            for index, job in enumerate(jobs, 1):
                if cancelled():
                    raise Cancelled("The video batch was cancelled.")
                item = root / str(index)
                item.mkdir()
                images = self._write_references(job, item)
                audio = self._write_audio(job, item)
                command = self._arguments(job, root / f"{index}.mp4", images, audio, loras)
                if audio is not None and job.enhance and self._enhances:
                    # The enhancement child consumes this marker before the a2v parser sees it.
                    command.append("--enhance-prompt")
                commands.append(command)
            manifest = root / "commands.json"
            manifest.write_text(json.dumps(commands))
            if enhancing:
                child = Path(__file__).with_name("mlx_video_batch_enhancement.py")
                self._execute(child_command(self._cli, child, str(manifest)), None, cancelled)
                commands = json.loads(manifest.read_text())
            # The enhancer has run by now, so the trigger words go after what it wrote.
            for job, command in zip(jobs, commands, strict=True):
                if self._will_enhance(job) and job.audio is None:
                    place = command.index("-p") + 1
                    command[place] = self._lora_files.with_triggers(command[place], job.loras)
            manifest.write_text(json.dumps(commands))
            records = BatchRecords(jobs, commands, root, completed, started, progress, cancelled)
            child = Path(__file__).with_name("mlx_video_batch_child.py")
            with self._lora_files.hidden():
                self._execute(
                    child_command(self._cli, child, policy or "sequential", str(manifest)),
                    None,
                    cancelled,
                    records.feed,
                    lambda: records.item_started_at,
                    fast_mode=jobs[0].fast_mode,
                    environment=self._environment() | ({"LTX2_LORA_MODE": "unfused"} if loras else {}),
                )
            if len(records.results) != len(jobs):
                raise StudioError("The MLX video batch ended before every item finished.")
            return records.results

    def _sequential_batch(self, jobs, completed, started, progress, cancelled) -> list[VideoResult]:
        results = []
        for index, job in enumerate(jobs, 1):
            if cancelled():
                raise Cancelled("The video batch was cancelled.")
            started(index, len(jobs))
            result = self.run(job, progress, cancelled)
            completed(index, result)
            results.append(result)
        return results

    def _will_enhance(self, job: VideoJob) -> bool:
        return job.enhance and self._enhances

    @staticmethod
    def _lora_flags(loras: tuple[tuple[str, float], ...]) -> list[str]:
        return [flag for path, strength in loras for flag in ("--lora", path, f"{strength:g}")]

    def _arguments(
        self,
        job: VideoJob,
        output: Path,
        images: list[Path],
        audio: Path | None,
        loras: tuple[tuple[str, float], ...] = (),
    ) -> list[str]:
        """The engine's own arguments, from its subcommand on, and never the launcher.

        The launcher is one path with `cli_path` and four words without it (`uv run --script
        ltx_engine.py`), so a caller that cut it off by position handed `run` to the engine as
        its subarguments. Each caller puts the launcher in front, or a child that runs the engine.
        """
        # A track turns the job into the audio-to-video task; every other job draws a clip,
        # and the distilled path is the fast one for both packs.
        # A prompt the enhancer will rewrite gets its trigger words after the rewrite.
        prompt = job.prompt if self._will_enhance(job) else self._lora_files.with_triggers(job.prompt, job.loras)
        arguments = [
            "a2v" if audio is not None else "generate",
            "-p",
            prompt,
            "-H",
            str(job.height),
            "-W",
            str(job.width),
            "-f",
            str(job.num_frames),
            "--frame-rate",
            str(job.frame_rate),
            "--model",
            self._model_folder(),
            "-o",
            str(output),
        ]
        if audio is not None:
            arguments.extend(("--audio", str(audio)))
        elif images and self._keyframe_two_stage:
            arguments.append("--two-stage")
        else:
            arguments.append("--distilled")
        # The audio latents are generated either way; this skips their decode and mux, so
        # the file is silent and the run saves that work.
        if not job.include_audio:
            arguments.append("--no-audio")
        # Pin the existing schedules so the progress total describes this invocation,
        # even if a later engine release changes its defaults.
        stage1 = 8 if "--distilled" in arguments else 30
        arguments.extend(("--stage1-steps", str(stage1), "--stage2-steps", "3"))
        if job.seed is not None:
            arguments.extend(("--seed", str(job.seed)))
        if audio is None and job.enhance and self._enhances:
            arguments.append("--enhance-prompt")
        for path, reference in zip(images, job.references, strict=True):
            arguments.extend(("--image", str(path), str(reference.frame_index), f"{reference.strength:g}"))
        arguments.extend(self._lora_flags(loras))
        return arguments

    def _edit_command(
        self,
        job: VideoJob,
        edit: VideoEdit,
        root: Path,
        output: Path,
        cancelled: Callable[[], bool] | None = None,
        loras: tuple[tuple[str, float], ...] = (),
    ) -> list[str]:
        """Keep existing effects on their measured single-stage recipes.

        Layout to Render uses a dedicated two-stage child, which forwards the look image
        and requires trained upscaler weights instead of the pinned port's random fallback.
        """
        clip = root / CONDITIONING
        clip.write_bytes(edit.clip)
        if edit.lora_file:
            lora = self._lora(edit, cancelled)
            arguments = ["ic-lora", "--lora", str(lora), f"{edit.strength:g}"]
            if edit.stage_2_conditioning:
                child = Path(__file__).with_name("mlx_layout_to_render_child.py")
                entrypoint = child_command(self._cli, child, *arguments)
            else:
                entrypoint = [*self._cli, *arguments]
        else:
            entrypoint = child_command(self._cli, Path(__file__).with_name("mlx_video_edit_child.py"))
        command = [
            *entrypoint,
            "-p",
            # An edit is not enhanced, so the trigger words go in as written.
            self._lora_files.with_triggers(job.prompt, job.loras),
            "--video-conditioning",
            str(clip),
            "1.0",
            "-H",
            str(job.height),
            "-W",
            str(job.width),
            "-f",
            str(job.num_frames),
            "--frame-rate",
            str(job.frame_rate),
            "--model",
            self._model_folder(),
            "--single-stage",
            "--stage1-steps",
            "8",
            "--stage2-steps",
            "0",
            "-o",
            str(output),
        ]
        if job.seed is not None:
            command.extend(("--seed", str(job.seed)))
        if edit.stage_2_conditioning:
            command.remove("--single-stage")
            command[command.index("--stage2-steps") + 1] = "3"
            command.extend(("--upsample-only", "--refine-steps", "3"))
            images = self._write_references(job, root)
            for path, reference in zip(images, job.references, strict=True):
                command.extend(("--image", str(path), "-1", f"{reference.strength:g}", "0"))
        # Layout's control-aware refinement keeps the effect and task LoRAs in both stages.
        command.extend(self._lora_flags(loras))
        return command

    def _lora(self, edit: VideoEdit, cancelled: Callable[[], bool] | None = None) -> Path:
        """The adapter's weights, on disk.

        A file that is missing is fetched from Lightricks when the setting allows it, and
        refused with the path when it does not. The fetch is a download, so it is the
        setting's decision and not the runner's.
        """
        if not self._lora_dir:
            raise StudioError("Set lora_dir under [mlx_video] to the adapter directory.")
        path = Path(self._lora_dir) / edit.lora_file
        if path.is_file():
            return path
        if not self._fetches_loras:
            raise StudioError(
                f"The adapter's weights are not on disk at {path}. Fetch the file from the "
                f"Lightricks collection at https://huggingface.co/Lightricks into {self._lora_dir}, "
                f"or set fetch_loras to true under [mlx_video] and the studio will fetch it."
            )
        self._execute(
            [
                sys.executable,
                "-c",
                LORA_FETCH,
                str(Path(__file__).resolve().parents[5]),
                edit.adapter,
                edit.lora_file,
                str(path.parent.absolute()),
            ],
            None,
            cancelled,
        )
        return path

    def _write_references(self, job: VideoJob, root: Path) -> list[Path]:
        paths = []
        for index, reference in enumerate(job.references):
            path = root / f"reference-{index}.png"
            path.write_bytes(reference.png)
            paths.append(path)
        return paths

    def _write_audio(self, job: VideoJob, root: Path) -> Path | None:
        """The track, padded to the clip's length.

        The port refuses a track shorter than the clip instead of trimming or looping it, so
        the runner gives it the length the form asked for and lets silence follow the speech.
        """
        if job.audio is None:
            return None
        ffmpeg = self._checked(self._ffmpeg, FFMPEG_MISSING)
        suffix = Path(job.audio.name).suffix or ".bin"
        # The source keeps its own name so ffmpeg never reads and writes one file.
        source = root / f"source{suffix}"
        source.write_bytes(job.audio.data)
        target = root / "padded.wav"
        seconds = job.num_frames / job.frame_rate + 0.1
        command = [
            ffmpeg,
            "-y",
            "-i",
            str(source),
            "-af",
            "apad",
            "-t",
            f"{seconds:.3f}",
            "-ar",
            "44100",
            "-ac",
            "2",
            str(target),
        ]
        self._run_ffmpeg(command, "The track could not be padded to the clip")
        return target

    def _with_source_audio(
        self, job: VideoJob, root: Path, rendered: Path, cancelled: Callable[[], bool] | None = None
    ) -> Path:
        """The rendered clip with the source clip's first audio track, padded or cut to the clip.

        Layout renders no track of its own. A silent source gives a result with no audio track.
        The engine reads the source's first frames at the source's own rate, so a source that is
        not at the output's frame rate drifts against its track. The rendered file is removed, so
        one copy of the result stays on disk.
        """
        if cancelled is not None and cancelled():
            raise Cancelled("video generation was cancelled")
        target = root / "with-source-audio.mp4"
        command = [
            self._checked(self._ffmpeg, FFMPEG_MISSING),
            "-nostdin",
            "-y",
            "-i",
            str(rendered),
            "-i",
            str(root / CONDITIONING),
            "-map",
            "0:v:0",
            "-map",
            "1:a:0?",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-af",
            "apad",
            "-t",
            f"{job.num_frames / job.frame_rate:.3f}",
            str(target),
        ]
        self._run_ffmpeg(command, "The source clip's track could not be copied onto the result")
        rendered.unlink()
        return target

    def _run_ffmpeg(self, command: list[str], failure: str) -> None:
        result = self._process_runner(command, capture_output=True)
        if result.returncode:
            detail = result.stderr.decode(errors="replace").strip().splitlines()[-1:] or [""]
            raise StudioError(f"{failure}: {detail[0]}")

    def prepare(self) -> None:
        """Build the engine's environment and fetch a hub model, so no clip does either.

        A configured `cli_path` is an engine someone installed, so it has no environment to
        build here. A model named as `owner/name` is fetched. A folder is the person's own,
        unless the model declares the pack that fills it and a file of that pack is missing.
        A complete folder makes no network call, so it keeps working offline.
        """
        if not self._cli_configured:
            build_script_environment(WRAPPER)
        if is_hub_repository(self._model):
            fetch_repository(self._model, allow_patterns=self._hub_files or None)
        elif self._pack is not None and self._pack.missing(self._model):
            # Only the absent names: a file already there may be the person's own finetune.
            pack = self._pack
            fetch_repository(
                pack.repository, revision=pack.revision, allow_patterns=pack.absent(self._model), local_dir=self._model
            )

    def _model_folder(self) -> str:
        """What the engine loads. A hub model goes as its cached snapshot folder: handed the
        repository id, the pinned engine lists the repository and downloads, inside the run,
        every file the prepare left out on purpose."""
        if is_hub_repository(self._model):
            return self._snapshot(self._model, self._hub_files or None)
        return self._model

    def _check_engine(self) -> None:
        self._cli = checked_engine(self._cli)

    _checked = staticmethod(checked_executable)

    def _environment(self) -> dict:
        """Give the engine the directory of the ffmpeg the studio resolved.

        The port finds ffmpeg on PATH when it muxes the MP4. A configured ffmpeg may sit
        outside the studio's PATH, so its directory goes first. One the studio found on
        its own PATH needs nothing.
        """
        if not self._ffmpeg or not self._ffmpeg_configured:
            return {}
        return {"PATH": str(Path(self._ffmpeg).parent) + os.pathsep + os.environ.get("PATH", "")}

    def _execute(
        self,
        command: list[str],
        progress: Callable[[int, int, int], None] | None,
        cancelled: Callable[[], bool] | None = None,
        consume: Callable[[str], None] | None = None,
        timeout_started: Callable[[], float | None] | None = None,
        *,
        fast_mode: bool | None = None,
        environment: dict | None = None,
    ) -> None:
        reporter = _RenderProgress(command, progress) if progress else None

        def feed(text):
            if consume:
                consume(text)
            if reporter:
                reporter.feed(text)

        environment = dict(environment or {})
        if fast_mode is not None:
            environment["LTX2_COMPUTE_DTYPE"] = "float16" if fast_mode else "float32"
        self._execute_process(
            command,
            cancelled,
            feed,
            timeout_started,
            environment=environment,
            timeout_seconds=RUN_TIMEOUT_SECONDS,
            timeout_message="The MLX video pipeline timed out after one hour.",
            cancel_message="video generation was cancelled",
            failure_message=_crash_report,
        )


class _RenderProgress:
    """Join sampler counters across stages and pipe reads."""

    def __init__(self, command: list[str], publish: Callable[[int, int, int], None]):
        self._total = sum(int(command[command.index(flag) + 1]) for flag in ("--stage1-steps", "--stage2-steps"))
        self._publish = publish
        self._pending = ""
        self._last = (0, 0)
        self._offset = 0
        self._phase = 1
        self._reported = -1

    def feed(self, text: str) -> None:
        records = re.split(r"[\r\n]", self._pending + text)
        self._pending = records[-1][-4096:]
        for record in records:
            # The engine can close its bar at n-1. Decoder loading is the first
            # reliable signal that every sampler has finished.
            if record.startswith(("[Loading decoders (", "[Decoding video ")):
                self._report(self._total)
            match = BAR.search(record)
            if match:
                self._counter(int(match.group(1)), int(match.group(2)))

    def _counter(self, step: int, total: int) -> None:
        previous, previous_total = self._last
        if previous_total and (total != previous_total or step < previous):
            self._offset += previous_total
            self._phase += 1
        self._last = (step, total)
        self._report(min(self._offset + step, self._total))

    def _report(self, completed: int) -> None:
        if completed > self._reported:
            self._publish(completed, self._total, self._phase)
            self._reported = completed
