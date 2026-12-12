import base64
import json
import shutil
import subprocess
import tempfile
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from studio.l1_entities.model_configuration_error import ModelConfigurationError
from studio.l1_entities.model_readiness import READY
from studio.l1_entities.video_estimate import estimate_clip
from studio.l1_entities.video_job import VideoSource
from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3 import download
from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3 import minimax_h3_backend_gateway as h3_gateway
from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.capabilities import (
    BASE_FORWARDS,
    CAPABILITIES,
    FAST_FORWARDS,
    FAST_MEASURED_ROWS,
    FLASH,
    FLASH_CAPABILITIES,
    FLASH_FORWARDS,
    flash_capabilities,
    video_rows,
)
from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.construction import (
    FLASH_PROVIDER,
    PROVIDER,
    minimax_h3_backend,
    minimax_h3_flash_backend,
)
from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.memory_estimate import (
    estimate_peak_gib,
    flash_estimate_peak_gib,
)
from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.minimax_h3_backend_gateway import (
    MinimaxH3BackendGateway,
)
from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.minimax_h3_flash_backend_gateway import (
    MinimaxH3FlashBackendGateway,
)
from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.runtime import (
    FLASH_PACK,
    FLASH_PICTURE_PACK,
    MAX_RESULT_BYTES,
    REFERENCE_PACK,
    missing_pack,
    model_files,
    weights_ready,
)
from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.storage_assets import flash_storage_assets
from studio.l4_frameworks_and_drivers.config import Config
from studio.l4_frameworks_and_drivers.model_readiness_gateway import FileModelReadinessGateway
from studio.plugins.video import (
    Cancelled,
    InvalidJob,
    Lora,
    LoraUse,
    VideoAudio,
    VideoJob,
    VideoPicture,
    VideoReference,
)


def test_badge_preserves_precision_and_frame_rate_without_a_middle_dot():
    assert CAPABILITIES.badge == "Q8, 24 fps"


def job(**changes):
    return replace(VideoJob("private test words", 512, 288, 73, 24, 7), **changes)


@pytest.fixture
def ready(tmp_path, media_tools):
    engine = tmp_path / "engine"
    models = tmp_path / "models"
    for path in (engine / "scripts/generate_staged.py", *model_files(models)):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"fixture weights")
    (models / "h3-dit-q8/quant_config.json").write_text('{"bits":8,"group_size":64}')
    (models / "h3-dit-q8/model.safetensors.index.json").write_text(
        '{"weight_map":{"test.weight":"model-1.safetensors"}}'
    )
    (models / "h3-dit-q8/model-1.safetensors").write_bytes(b"fixture weights")
    return SimpleNamespace(
        settings={"engine_dir": str(engine), "model_dir": str(models)},
        run_process=Mock(),
        capabilities=None,
        lora_paths={},
    )


@pytest.fixture
def offered(ready, tmp_path):
    """The context that the host builds from two [[minimax_h3.loras]] tables."""
    folder = tmp_path / "private-loras"
    folder.mkdir()
    for name in ("motion", "detail"):
        (folder / f"private-{name}.safetensors").write_bytes(b"fixture adapter")
    ready.capabilities = replace(
        CAPABILITIES,
        loras=(Lora("motion", "Motion", trigger="test motion"), Lora("detail", "Detail")),
        max_loras=2,
    )
    ready.lora_paths = {name: str(folder / f"private-{name}.safetensors") for name in ("motion", "detail")}
    return ready


def test_builtin_provider_and_factory_load_no_engine_or_model():
    gateway = minimax_h3_backend(Config("", (), "", (), {}), execute_process=Mock())

    assert gateway.capabilities() == CAPABILITIES
    assert PROVIDER.rewriter is None
    # The host reads the LoRA tables, so the record itself declares none.
    assert not CAPABILITIES.loras and not CAPABILITIES.loras_with_audio
    assert not CAPABILITIES.templates and CAPABILITIES.can_skip_audio
    # Only Generate leaves its sound out. A mode that reads a clip keeps the clip's sound.
    assert {mode.id: mode.can_skip_audio for mode in CAPABILITIES.modes} == {
        "generate": True,
        "extend": False,
        "video_to_audio": False,
        "edit": False,
    }
    # Fast mode is fewer steps, so the form shows H3's own note and not LTX's float16 one.
    assert CAPABILITIES.fast_mode and "half the denoise steps" in CAPABILITIES.fast_mode_note
    assert FAST_FORWARDS * 2 == BASE_FORWARDS
    assert CAPABILITIES.duration_presets == (73, 124, 175) and CAPABILITIES.max_frames == 175
    # The engine encodes 17n+5 frames. It snaps any other count up, and the worker then refuses
    # the clip only after the models load.
    assert CAPABILITIES.frame_step == 17
    assert all((frames - 5) % 17 == 0 for frames in (CAPABILITIES.min_frames, CAPABILITIES.max_frames))
    generate = CAPABILITIES.mode("generate")
    assert [mode.id for mode in CAPABILITIES.modes] == ["generate", "edit", "extend", "video_to_audio"]
    assert not generate.needs_clip and CAPABILITIES.private_media_reviewed
    # The page's form draws every mode, and only Extend makes new frames after its clip. Only an
    # edit takes the size and length that the person picks, as Generate does.
    assert [mode.page_form for mode in CAPABILITIES.modes] == [True, True, True, True]
    assert [mode.adds_frames for mode in CAPABILITIES.modes] == [False, False, True, False]
    assert [mode.sized_source for mode in CAPABILITIES.modes] == [False, True, False, False]
    assert generate.accepts_audio and generate.max_references == CAPABILITIES.max_references == 3
    gateway.release()
    gateway.release()


def test_gateway_passes_private_input_and_binary_result_over_pipes(ready):
    seen = []
    clip = b"\x00\x00\x00\x18ftypisom\x00\x00\x00\x00"

    def execute(command, **options):
        seen.append((command, options))
        options["consume"]('{"event":"step","step":1,')
        options["consume"]('"total":8}\nnot json\n[]\n{"event":"step","step":9,"total":8}\n')
        options["consume_output"](clip)

    ready.run_process = execute
    progress = Mock()

    result = MinimaxH3BackendGateway(ready).run(job(), progress)

    command, options = seen[0]
    assert "private test words" not in str(command) + str(options["environment"])
    assert json.loads(options["input_bytes"])["prompt"] == "private test words"
    assert options["terminate_group"] is True and options["timeout_seconds"] == 7200
    assert options["environment"]["HF_HUB_OFFLINE"] == "1"
    assert "private" not in options["failure_message"](2, ["private words"])
    assert result.mp4 == clip and result.seed == 7
    progress.assert_called_once_with(1, 8, 7)


def test_gateway_chooses_one_seed_and_can_run_without_a_progress_consumer(ready, monkeypatch):
    monkeypatch.setattr(
        "studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.minimax_h3_backend_gateway.secrets.randbelow",
        lambda _: 23,
    )

    def execute(_command, **options):
        options["consume"]('{"event":"step","step":1,"total":8}\n')
        options["consume_output"](b"\0\0\0\x18ftypisom")
        assert json.loads(options["input_bytes"])["seed"] == 23

    ready.run_process = execute

    result = MinimaxH3BackendGateway(ready).run(job(seed=None))

    assert result.seed == 23


def still(frame, name="private-still.png", strength=1.0):
    return VideoReference(name, b"\x89PNG private still " + str(frame).encode(), frame, strength)


def test_gateway_sends_keyframes_in_time_order_and_the_track_without_their_names(ready):
    seen = []

    def execute(command, **options):
        seen.append((command, options))
        options["consume_output"](b"\0\0\0\x18ftypisom")

    ready.run_process = execute
    track = VideoAudio(b"RIFF private track", "private-voice.m4a")

    MinimaxH3BackendGateway(ready).run(job(references=(still(72), still(0), still(36)), audio=track))

    command, options = seen[0]
    request = json.loads(options["input_bytes"])
    assert [keyframe["frame"] for keyframe in request["keyframes"]] == [0, 36, 72]
    assert base64.b64decode(request["keyframes"][1]["png"]) == still(36).png
    assert base64.b64decode(request["audio"]) == track.data
    assert "private-" not in options["input_bytes"].decode() + str(command) + str(options["environment"])


def test_gateway_sends_no_keyframes_and_no_track_for_a_text_clip(ready):
    def execute(_command, **options):
        request = json.loads(options["input_bytes"])
        assert request["keyframes"] == [] and request["audio"] is None
        assert request["audio_start"] == 0 and request["include_audio"] is True
        options["consume_output"](b"\0\0\0\x18ftypisom")

    ready.run_process = execute

    MinimaxH3BackendGateway(ready).run(job())


def test_gateway_sends_a_silent_clip_to_the_worker(ready):
    def execute(_command, **options):
        assert json.loads(options["input_bytes"])["include_audio"] is False
        options["consume_output"](b"\0\0\0\x18ftypisom")

    ready.run_process = execute

    MinimaxH3BackendGateway(ready).run(job(include_audio=False))


@pytest.mark.parametrize("start", [1.37, 2.75])
def test_gateway_sends_the_drive_start_to_the_worker(ready, start):
    def execute(_command, **options):
        assert json.loads(options["input_bytes"])["audio_start"] == start
        options["consume_output"](b"\0\0\0\x18ftypisom")

    ready.run_process = execute
    track = VideoAudio(b"RIFF private track", "private-voice.wav")

    MinimaxH3BackendGateway(ready).run(job(audio=track, audio_start_seconds=start))


@pytest.mark.parametrize(
    ("reason", "words"),
    [
        ("drive_past_end", "The soundtrack ends before its start, 1.37 s in."),
        ("drive_short", "The soundtrack holds less than 0.25 s of sound after its start, 1.37 s in."),
        ("drive_unreadable", "H3 could not read the audio track."),
        ("drive_silent", "The audio track holds no sound H3 can decode."),
    ],
)
def test_gateway_words_a_drive_the_worker_refused_from_the_job_s_own_start(ready, reason, words):
    """The start reads in two decimals, as every runtime words a time."""

    def execute(_command, **options):
        options["consume"](json.dumps({"event": "rejected", "reason": reason}) + "\n")
        raise AssertionError("the worker went on after its refusal")

    ready.run_process = execute
    track = VideoAudio(b"RIFF private track", "private-voice.wav")

    with pytest.raises(InvalidJob) as refusal:
        MinimaxH3BackendGateway(ready).run(job(audio=track, audio_start_seconds=1.3742))

    assert str(refusal.value) == words


def test_gateway_words_a_refused_drive_with_no_start_as_0_s_in(ready):
    def execute(_command, **options):
        options["consume"](json.dumps({"event": "rejected", "reason": "drive_short"}) + "\n")
        raise AssertionError("the worker went on after its refusal")

    ready.run_process = execute
    track = VideoAudio(b"RIFF private track", "private-voice.wav")

    with pytest.raises(InvalidJob) as refusal:
        MinimaxH3BackendGateway(ready).run(job(audio=track))

    assert str(refusal.value) == "The soundtrack holds less than 0.25 s of sound after its start, 0 s in."


@pytest.mark.parametrize(
    "changes,reason",
    [
        ({"edit": object()}, "no clip to change"),
        ({"references": (still(0), still(24), still(48), still(72))}, "at most 3 H3 keyframes"),
        ({"references": (still(36), still(36))}, "its own frame"),
        ({"references": (still(73),)}, "its own frame"),
        ({"references": (still(-1),)}, "its own frame"),
        ({"num_frames": 175, "references": (still(175),)}, "its own frame"),
        ({"references": (still(True),)}, "its own frame"),
        ({"references": (still(0, strength=0.5),)}, "no strength setting"),
        (
            {"sounds": (VideoAudio(b"RIFF private", "private.wav"),), "order": ("audio",)},
            "beside a picture or a reference clip, and a keyframe is neither",
        ),
        (
            {
                "references": (still(0),),
                "audio": VideoAudio(b"RIFF private", "private.wav"),
                "audio_role": "reference",
            },
            "beside a picture or a reference clip, and a keyframe is neither",
        ),
        ({"audio": VideoAudio(b"RIFF private", "private.wav"), "audio_role": "reference"}, '"role": "drive"'),
        ({"width": 528}, "32 pixel grid"),
        ({"width": 224}, "256-1280 pixels a side"),
        ({"width": 1280, "height": 960}, "at most 901120 pixels"),
        ({"num_frames": 125}, "H3 size"),
        ({"num_frames": 74}, "H3 size"),
        ({"num_frames": 56}, "a 73-175 frame clip"),
        ({"num_frames": 192}, "a 73-175 frame clip"),
        ({"frame_rate": 30}, "at 24 fps"),
        ({"seed": -1}, "H3 seed"),
        ({"seed": True}, "H3 seed"),
    ],
)
def test_gateway_refuses_unsupported_inputs_before_starting_a_child(ready, changes, reason):
    with pytest.raises(InvalidJob, match=reason):
        MinimaxH3BackendGateway(ready).run(job(**changes))

    ready.run_process.assert_not_called()


@pytest.mark.parametrize("frames", range(73, 176, 17))
def test_gateway_runs_every_offered_length_with_a_still_on_its_last_frame(ready, frames):
    def execute(_command, **options):
        request = json.loads(options["input_bytes"])
        assert request["frames"] == frames
        assert [keyframe["frame"] for keyframe in request["keyframes"]] == [0, frames - 1]
        options["consume_output"](b"\0\0\0\x18ftypisom")

    ready.run_process = execute

    result = MinimaxH3BackendGateway(ready).run(job(num_frames=frames, references=(still(0), still(frames - 1))))

    assert result.num_frames == frames


@pytest.mark.parametrize("size", [(640, 480), (480, 640), (1024, 768), (1280, 704)])
def test_gateway_runs_a_size_of_any_ratio_up_to_the_largest_shape(ready, size):
    """A clip from a 4:3 picture keeps 4:3. The shapes are the page's menu, not a limit."""
    width, height = size

    def execute(_command, **options):
        request = json.loads(options["input_bytes"])
        assert (request["width"], request["height"]) == size
        options["consume_output"](b"\0\0\0\x18ftypisom")

    ready.run_process = execute

    result = MinimaxH3BackendGateway(ready).run(job(width=width, height=height))

    assert (result.width, result.height) == size


def test_gateway_refuses_cancellation_before_reading_weights(ready):
    with pytest.raises(Cancelled):
        MinimaxH3BackendGateway(ready).run(job(), cancelled=lambda: True)

    ready.run_process.assert_not_called()


def test_gateway_refuses_missing_media_tools_before_starting_a_model(ready, monkeypatch):
    monkeypatch.setattr(
        "studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.minimax_h3_backend_gateway.shutil.which",
        lambda _: None,
    )
    with pytest.raises(InvalidJob, match="ffmpeg and ffprobe"):
        MinimaxH3BackendGateway(ready).run(job())
    ready.run_process.assert_not_called()


def test_gateway_names_missing_engine_and_missing_weights(ready):
    script = Path(ready.settings["engine_dir"]) / "scripts/generate_staged.py"
    script.unlink()
    with pytest.raises(InvalidJob) as refused:
        MinimaxH3BackendGateway(ready).run(job())
    assert str(refused.value) == (
        'Install the pinned H3 engine source first, as "Install the engine" in the H3 setup guide says. '
        "Or pick another Video model."
    )
    script.touch()
    model_files(Path(ready.settings["model_dir"]))[0].unlink()
    with pytest.raises(InvalidJob) as refused:
        MinimaxH3BackendGateway(ready).run(job())
    assert str(refused.value) == (
        'H3 weights are incomplete. Complete them as "Install the engine" in the H3 setup guide says. '
        "Or pick another Video model."
    )


def test_a_prepare_fetches_no_h3_weights_so_each_model_names_the_step_that_installs_them():
    from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.construction import FLASH_PROVIDER, PROVIDER

    assert PROVIDER.setup == (
        'Install them as "Install the engine" in the H3 setup guide says, or pick another Video model.'
    )
    assert FLASH_PROVIDER.setup == (
        'Install them as "Install the Flash pack" in the H3 setup guide says, or pick another Video model.'
    )


def test_flash_names_its_own_setup_step_when_its_weights_are_incomplete(flash_ready):
    (Path(flash_ready.settings["model_dir"]) / FLASH_PACK / "flash.json").unlink()

    with pytest.raises(InvalidJob) as refused:
        MinimaxH3FlashBackendGateway(flash_ready).run(job())
    assert str(refused.value) == (
        'H3 Flash weights are incomplete. Complete them as "Install the Flash pack" in the H3 setup guide says. '
        "Or pick another Video model."
    )


def test_gateway_runs_the_worker_as_a_script_with_the_uv_that_runs_the_studio(ready, tmp_path, monkeypatch):
    launcher = tmp_path / "uv"
    launcher.write_bytes(b"uv")
    monkeypatch.setenv("UV", str(launcher))
    seen = []

    def execute(command, **options):
        seen.append(command)
        options["consume_output"](b"\0\0\0\x18ftypisom")

    ready.run_process = execute

    MinimaxH3BackendGateway(ready).run(job())

    assert seen[0] == [
        str(launcher.absolute()),
        "run",
        "--script",
        str(Path(h3_gateway.__file__).with_name("worker.py")),
        ready.settings["engine_dir"],
        ready.settings["model_dir"],
    ]


def test_gateway_finds_uv_on_path_when_the_UV_variable_is_unset(ready, media_tools, monkeypatch):
    monkeypatch.delenv("UV", raising=False)
    seen = []

    def execute(command, **options):
        seen.append(command)
        options["consume_output"](b"\0\0\0\x18ftypisom")

    ready.run_process = execute

    MinimaxH3BackendGateway(ready).run(job())

    assert seen[0][0] == str(Path(media_tools["uv"]).absolute())


def test_gateway_refuses_a_missing_uv_before_starting_a_child(ready, media_tools, monkeypatch):
    found = shutil.which
    monkeypatch.setattr(shutil, "which", lambda name: None if name == "uv" else found(name))
    monkeypatch.delenv("UV", raising=False)

    with pytest.raises(InvalidJob, match="Install uv"):
        MinimaxH3BackendGateway(ready).run(job())

    ready.run_process.assert_not_called()


def test_gateway_refuses_a_UV_that_names_no_file(ready, tmp_path, monkeypatch):
    monkeypatch.setenv("UV", str(tmp_path / "missing-uv"))

    with pytest.raises(InvalidJob, match="is not a file"):
        MinimaxH3BackendGateway(ready).run(job())

    ready.run_process.assert_not_called()


@pytest.mark.parametrize(
    "mode,reason",
    [
        ("empty", "did not return an MP4"),
        ("invalid", "did not return an MP4"),
        ("oversize", "output limit"),
        ("progress", "progress stream"),
    ],
)
def test_gateway_refuses_invalid_or_unbounded_worker_output(ready, mode, reason):
    def execute(_command, **options):
        if mode == "invalid":
            options["consume_output"](b"this is not an mp4")
        elif mode == "oversize":
            options["consume_output"](b"x" * (MAX_RESULT_BYTES + 1))
        elif mode == "progress":
            options["consume"]("x" * 16385)

    ready.run_process = execute

    with pytest.raises(InvalidJob, match=reason):
        MinimaxH3BackendGateway(ready).run(job())


def test_shapes_keep_their_named_ratio_on_the_32_pixel_grid():
    for shape in CAPABILITIES.shapes:
        a, b = map(int, shape.ratio.split(":"))
        assert shape.width % 32 == shape.height % 32 == 0
        assert CAPABILITIES.min_dimension <= min(shape.width, shape.height)
        assert max(shape.width, shape.height) <= CAPABILITIES.max_dimension
        # 1280 x 704 is LTX's own 16:9 class, 2.3 percent wide, so a clip from either model has
        # the same frame. Every other size keeps its ratio within 1 percent.
        tolerance = 0.025 if {shape.width, shape.height} == {1280, 704} else 0.01
        assert abs(shape.width / shape.height / (a / b) - 1) < tolerance


@pytest.mark.parametrize(
    "filename,value",
    [
        ("quant_config.json", '{"bits":4,"group_size":64}'),
        ("quant_config.json", "[]"),
        ("quant_config.json", "invalid"),
        ("model.safetensors.index.json", "[]"),
        ("model.safetensors.index.json", '{"weight_map":{}}'),
        ("model.safetensors.index.json", '{"weight_map":{"weight":"missing.safetensors"}}'),
        ("model.safetensors.index.json", '{"weight_map":{"weight":"../outside.safetensors"}}'),
        ("model.safetensors.index.json", '{"weight_map":{"weight":3}}'),
    ],
)
def test_gateway_refuses_a_wrong_quantization_or_incomplete_pack(ready, filename, value):
    (Path(ready.settings["model_dir"]) / "h3-dit-q8" / filename).write_text(value)
    with pytest.raises(InvalidJob, match="weights"):
        MinimaxH3BackendGateway(ready).run(job())
    ready.run_process.assert_not_called()


def test_gateway_offers_the_hosts_loras_and_sends_each_pick_as_its_file(offered):
    seen = []

    def execute(command, **options):
        seen.append((command, options))
        options["consume_output"](b"\0\0\0\x18ftypisom")

    offered.run_process = execute
    gateway = MinimaxH3BackendGateway(offered)

    gateway.run(job(loras=(LoraUse("detail", 0.4), LoraUse("motion", 0.7))))

    command, options = seen[0]
    request = json.loads(options["input_bytes"])
    assert gateway.capabilities() == offered.capabilities
    assert request["loras"] == [
        {"path": offered.lora_paths["detail"], "scale": 0.4},
        {"path": offered.lora_paths["motion"], "scale": 0.7},
    ]
    # The trigger words go after the prompt, as for every video model.
    assert request["prompt"] == "private test words, test motion"
    assert "private-" not in str(command) + str(options["environment"])


def test_gateway_sends_no_loras_when_none_are_picked(offered):
    def execute(_command, **options):
        request = json.loads(options["input_bytes"])
        assert request["loras"] == [] and request["prompt"] == "private test words"
        options["consume_output"](b"\0\0\0\x18ftypisom")

    offered.run_process = execute

    MinimaxH3BackendGateway(offered).run(job())


@pytest.mark.parametrize(
    "changes,reason",
    [
        ({"loras": (LoraUse("unknown", 1.0),)}, "no LoRA called unknown"),
        ({"loras": (LoraUse("motion", 1.0),), "audio": VideoAudio(b"RIFF", "voice.wav")}, "follows a track"),
    ],
)
def test_gateway_refuses_a_lora_it_cannot_apply_before_starting_a_child(offered, changes, reason):
    with pytest.raises(InvalidJob, match=reason):
        MinimaxH3BackendGateway(offered).run(job(**changes))

    offered.run_process.assert_not_called()


def test_gateway_refuses_a_missing_lora_file_by_its_id_and_logs_nothing(offered, capsys):
    Path(offered.lora_paths["motion"]).unlink()

    with pytest.raises(InvalidJob, match="LoRA motion are not on disk") as refused:
        MinimaxH3BackendGateway(offered).run(job(loras=(LoraUse("motion", 1.0),)))

    offered.run_process.assert_not_called()
    assert "private-" not in str(refused.value)
    assert capsys.readouterr() == ("", "")


def test_gateway_refuses_a_lora_in_a_folder_it_cannot_read_by_its_id(offered):
    folder = Path(offered.lora_paths["motion"]).parent
    folder.chmod(0)
    try:
        with pytest.raises(InvalidJob, match="LoRA motion are not on disk") as refused:
            MinimaxH3BackendGateway(offered).run(job(loras=(LoraUse("motion", 1.0),)))
    finally:
        folder.chmod(0o755)

    # The error of a folder that cannot be read names the path, and a failure shows on the page.
    offered.run_process.assert_not_called()
    assert "private-" not in str(refused.value)


@pytest.mark.parametrize(
    "applied,unaccounted,reason",
    [
        (0, 0, "no layer that it can load in LoRA motion"),
        (0, 12, "No part of LoRA motion matches a layer"),
        (208, 51, "LoRA motion has 51 parts with no matching layer"),
        # The real engine counts one adaLN pair this way, on a file with one fc2 pair beside it.
        (1, 1, "LoRA motion has 1 part with no matching layer"),
    ],
)
def test_gateway_names_the_lora_that_the_engine_could_not_apply(offered, applied, unaccounted, reason):
    def execute(_command, **options):
        event = {"event": "lora_unfit", "index": 1, "applied": applied, "unaccounted": unaccounted}
        options["consume"](json.dumps(event) + "\n")
        raise AssertionError("the gateway kept reading after an unfit LoRA")

    offered.run_process = execute

    with pytest.raises(InvalidJob, match=reason):
        MinimaxH3BackendGateway(offered).run(job(loras=(LoraUse("detail", 1.0), LoraUse("motion", 0.5))))


@pytest.mark.parametrize(
    "event",
    [
        {"event": "lora_unfit", "index": 1, "applied": 0, "unaccounted": 0},
        {"event": "lora_unfit", "index": -1, "applied": 0, "unaccounted": 0},
        {"event": "lora_unfit", "index": True, "applied": 0, "unaccounted": 0},
        {"event": "lora_unfit", "index": 0, "applied": "0", "unaccounted": 0},
        {"event": "lora_unfit", "index": 0, "applied": 0},
    ],
)
def test_gateway_ignores_a_malformed_lora_event(offered, event):
    def execute(_command, **options):
        options["consume"](json.dumps(event) + "\n")
        options["consume_output"](b"\0\0\0\x18ftypisom")

    offered.run_process = execute

    result = MinimaxH3BackendGateway(offered).run(job(loras=(LoraUse("motion", 1.0),)))

    assert result.mp4[4:8] == b"ftyp"


@pytest.mark.parametrize("fast", [False, True])
def test_gateway_runs_fast_mode_as_half_the_forwards_and_reports_its_steps(ready, fast):
    seen = []
    forwards = FAST_FORWARDS if fast else BASE_FORWARDS

    def execute(_command, **options):
        seen.append(json.loads(options["input_bytes"]))
        # A total from the other schedule is not this run's progress.
        options["consume"](f'{{"event":"step","step":1,"total":{forwards}}}\n{{"event":"step","step":1,"total":12}}\n')
        options["consume_output"](b"\0\0\0\x18ftypisom")

    ready.run_process = execute
    progress = Mock()

    MinimaxH3BackendGateway(ready).run(job(fast_mode=fast), progress)

    assert seen[0]["forwards"] == forwards
    progress.assert_called_once_with(1, forwards, 7)


def test_the_measured_fast_clip_has_the_rows_its_note_names():
    # The measured clip came from one still, and each still adds one latent frame of rows.
    assert video_rows(1024, 576, 124, 1) == FAST_MEASURED_ROWS == 21888
    assert "1024 x 576 at 124 frames with one keyframe" in CAPABILITIES.fast_mode_note


@pytest.mark.parametrize(
    "width,height,frames,stills",
    [
        (1024, 576, 124, 1),
        (1024, 576, 124, 3),
        (1280, 704, 90, 0),
        (704, 1280, 175, 0),
    ],
)
def test_fast_mode_runs_a_clip_past_the_measured_one(ready, width, height, frames, stills):
    """The measured size is a note for the person, not a limit of the gateway."""

    def execute(_command, **options):
        options["consume_output"](b"\0\0\0\x18ftypisom")

    ready.run_process = Mock(side_effect=execute)
    references = tuple(still(frame) for frame in (0, frames // 2, frames - 1)[:stills])
    clip = job(fast_mode=True, width=width, height=height, num_frames=frames, references=references)

    MinimaxH3BackendGateway(ready).run(clip)

    ready.run_process.assert_called_once()


def write_flash_pack(models, pack, dropped):
    for path in model_files(models, pack):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"fixture weights")
    (models / pack / "quant_config.json").write_text('{"bits":8,"group_size":64}')
    (models / pack / "model.safetensors.index.json").write_text('{"weight_map":{"test.weight":"model-1.safetensors"}}')
    (models / pack / "model-1.safetensors").write_bytes(b"fixture weights")
    (models / pack / "flash.json").write_text(json.dumps({"hyperflow_gate": 0.25, "dropped_blocks": dropped}))


def test_the_reference_pack_is_ready_without_a_flash_record(tmp_path):
    # The Ref2VA pack is an 8-bit pack like the base one: no flash.json, and every shard present.
    for path in model_files(tmp_path, REFERENCE_PACK):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"fixture weights")
    folder = tmp_path / REFERENCE_PACK
    (folder / "quant_config.json").write_text('{"bits":8,"group_size":64}')
    (folder / "model.safetensors.index.json").write_text('{"weight_map":{"test.weight":"model-00001.safetensors"}}')
    assert not weights_ready(tmp_path, REFERENCE_PACK)
    assert missing_pack(tmp_path, REFERENCE_PACK)
    (folder / "model-00001.safetensors").write_bytes(b"fixture weights")
    assert weights_ready(tmp_path, REFERENCE_PACK)
    assert missing_pack(tmp_path, REFERENCE_PACK) is None
    assert not (folder / "flash.json").exists()


def test_a_missing_reference_pack_names_the_command_that_fetches_it(tmp_path):
    # Studio fetches no H3 weights, so the refusal is the user's only pointer to the recipe.
    refusal = missing_pack(tmp_path, REFERENCE_PACK)
    command = f"uv run python -m {download.__name__} --reference"
    assert refusal == (
        f"The h3-ref-dit-q8 folder in the H3 model folder is incomplete. Fetch it, about 21 GB, with `{command}`."
    )
    assert download.REFERENCE_SOURCE[2] == REFERENCE_PACK


def test_a_missing_flash_picture_pack_names_its_pinned_source(tmp_path):
    refusal = missing_pack(tmp_path, FLASH_PICTURE_PACK)
    assert refusal == (
        "The h3-flash-ref-dit-q8 folder in the H3 model folder is incomplete. Download `ref2va_int8_convrot` from "
        'VideoRebirthAI/hyperflow-h3-flash at 61f1311b and convert it, as "Install the Flash picture pack" in the '
        "H3 setup guide says."
    )


@pytest.fixture
def flash_ready(ready):
    """The model folder of `ready`, with a converted Flash transformer beside the base one."""
    write_flash_pack(Path(ready.settings["model_dir"]), FLASH_PACK, [6, 21, 22])
    return ready


@pytest.fixture
def flash_pictures_ready(flash_ready):
    """`flash_ready` with the picture pack too, on the record that the host builds for that folder."""
    write_flash_pack(Path(flash_ready.settings["model_dir"]), FLASH_PICTURE_PACK, [9])
    flash_ready.capabilities = flash_capabilities(True)
    return flash_ready


def test_flash_is_a_second_model_on_the_h3_settings_with_its_own_record():
    config = Config("", (), "", (), {"minimax_h3": {"model_dir": "/weights/h3"}})
    gateway = FLASH_PROVIDER.create(config, execute_process=Mock())

    assert FLASH_PROVIDER.backend_id == "minimax_h3_flash" and FLASH_PROVIDER.kind == "video"
    assert gateway.capabilities() == FLASH_CAPABILITIES == FLASH.capabilities
    # Flash takes text, keyframes and a track, as base H3 does. It has no Fast mode.
    generate = FLASH_CAPABILITIES.mode("generate")
    assert generate.accepts_audio and generate.max_references == 3
    assert not FLASH_CAPABILITIES.fast_mode and not FLASH_CAPABILITIES.fast_mode_note
    assert not FLASH_CAPABILITIES.loras
    # The sizes and the lengths are the ones of base H3, so one set of checks serves both.
    assert FLASH_CAPABILITIES.shapes == CAPABILITIES.shapes
    assert (FLASH_CAPABILITIES.min_frames, FLASH_CAPABILITIES.max_frames) == (73, 175)
    assert FLASH_CAPABILITIES.estimate is not None and FLASH_CAPABILITIES.estimate.forwards == FLASH_FORWARDS == 6
    assert FLASH_PROVIDER.estimator is not None and PROVIDER.estimator is not None
    # Flash charges base H3's figure as a bound: no run sampled a large Flash clip.
    # Each prices a run on the record it serves.
    flash, base = FLASH_PROVIDER.estimator(config), PROVIDER.estimator(config)
    assert (flash.func, flash.keywords) == (flash_estimate_peak_gib, {"capabilities": gateway.capabilities()})
    assert (base.func, base.keywords) == (estimate_peak_gib, {"capabilities": CAPABILITIES})
    # Flash owns only its transformers, inside the model folder of base H3.
    assert [(asset.location, asset.kind) for asset in flash_storage_assets(config)] == [
        ("/weights/h3/h3-flash-dit-q8", "weights"),
        ("/weights/h3/h3-flash-ref-dit-q8", "optional"),
    ]
    assert flash_storage_assets(Config("", (), "", (), {})) == ()
    assert FLASH_PROVIDER.storage_assets is flash_storage_assets


def test_flash_runs_six_forwards_on_its_own_pack(flash_ready):
    seen = []

    def execute(command, **options):
        seen.append(json.loads(options["input_bytes"]))
        options["consume"]('{"event":"step","step":1,"total":6}\n{"event":"step","step":1,"total":8}\n')
        options["consume_output"](b"\0\0\0\x18ftypisom")

    flash_ready.run_process = execute
    progress = Mock()

    MinimaxH3FlashBackendGateway(flash_ready).run(job(references=(still(0), still(72))), progress)

    assert seen[0]["flash"] is True and seen[0]["forwards"] == 6 and seen[0]["loras"] == []
    assert [keyframe["frame"] for keyframe in seen[0]["keyframes"]] == [0, 72]
    progress.assert_called_once_with(1, 6, 7)


def test_flash_offers_the_loras_of_the_h3_section(tmp_path):
    table = {"id": "motion", "label": "Motion", "path": str(tmp_path / "motion.safetensors")}
    config = Config("", (), "", (), {"minimax_h3": {"loras": [table]}})

    record = FLASH_PROVIDER.create(config, execute_process=Mock()).capabilities()

    assert record.backend_id == "minimax_h3_flash" and [lora.id for lora in record.loras] == ["motion"]


def test_flash_sends_a_track_or_a_lora_to_the_worker(flash_ready, offered):
    seen = []

    def execute(command, **options):
        seen.append(json.loads(options["input_bytes"]))
        options["consume_output"](b"\0\0\0\x18ftypisom")

    offered.run_process = execute
    gateway = MinimaxH3FlashBackendGateway(offered)

    gateway.run(job(audio=VideoAudio(b"private track", "private.wav")))
    gateway.run(job(loras=(LoraUse("motion", 0.8),)))

    assert seen[0]["flash"] is True and base64.b64decode(seen[0]["audio"]) == b"private track"
    assert seen[1]["flash"] is True and seen[1]["loras"] == [{"path": offered.lora_paths["motion"], "scale": 0.8}]


def test_base_h3_tells_the_worker_that_it_is_not_flash(ready):
    seen = []

    def execute(command, **options):
        seen.append(json.loads(options["input_bytes"]))
        options["consume_output"](b"\0\0\0\x18ftypisom")

    ready.run_process = execute

    MinimaxH3BackendGateway(ready).run(job())

    assert seen[0]["flash"] is False and seen[0]["forwards"] == 8


@pytest.mark.parametrize(
    "changes,reason",
    [
        ({"fast_mode": True}, "H3 Flash has no Fast mode"),
        ({"loras": (LoraUse("motion", 0.8),)}, "H3 has no LoRA called motion"),
    ],
)
def test_flash_refuses_fast_mode_and_a_lora_that_its_settings_do_not_offer(flash_ready, changes, reason):
    with pytest.raises(InvalidJob, match=reason):
        MinimaxH3FlashBackendGateway(flash_ready).run(job(**changes))
    flash_ready.run_process.assert_not_called()


@pytest.mark.parametrize("missing", ["flash.json", "model-1.safetensors"])
def test_flash_names_its_own_weights_when_its_pack_is_incomplete(flash_ready, missing):
    (Path(flash_ready.settings["model_dir"]) / FLASH_PACK / missing).unlink()

    with pytest.raises(InvalidJob, match="H3 Flash weights are incomplete"):
        MinimaxH3FlashBackendGateway(flash_ready).run(job())
    # The base pack is whole, so base H3 still runs.
    flash_ready.run_process = lambda command, **options: options["consume_output"](b"\0\0\0\x18ftypisom")
    assert MinimaxH3BackendGateway(flash_ready).run(job()).mp4


@pytest.mark.parametrize(
    "width,height,frames,measured",
    [(512, 288, 73, 59), (512, 512, 124, 170), (768, 448, 124, 247), (768, 448, 175, 388), (1024, 576, 124, 511)],
)
def test_the_flash_estimate_stays_near_the_runs_it_was_fitted_to(width, height, frames, measured):
    figure = estimate_clip(FLASH_CAPABILITIES.estimate, width, height, frames)

    # The figure is to the nearest 10 s, so it can stand 10 s from a run that the fit is 6 s from.
    assert figure.basis == "provisional" and figure.steps == 6
    assert figure.total_seconds == pytest.approx(measured, abs=10)


def test_the_flash_estimate_names_the_time_it_does_not_hold():
    figure = estimate_clip(FLASH_CAPABILITIES.estimate, 768, 448, 124)
    with_pictures = estimate_clip(FLASH_CAPABILITIES.estimate, 768, 448, 124, pictures=1)

    assert figure.excludes == ("weight download", "queue wait", "keyframe rows", "LoRA time")
    assert with_pictures.excludes == (*figure.excludes, "Pictures")


@pytest.mark.parametrize("text", ['{"hyperflow_gate":0.25}', "[]", "not json"])
def test_flash_weights_are_incomplete_without_the_facts_of_the_pack(flash_ready, text):
    (Path(flash_ready.settings["model_dir"]) / FLASH_PACK / "flash.json").write_text(text)

    with pytest.raises(InvalidJob, match="H3 Flash weights are incomplete"):
        MinimaxH3FlashBackendGateway(flash_ready).run(job())


def picture_png(width, height):
    import io

    from PIL import Image

    data = io.BytesIO()
    Image.new("RGB", (width, height), "green").save(data, "PNG")
    return data.getvalue()


def picture(name="private-cast.png", width=64, height=32):
    return VideoPicture(name, picture_png(width, height))


def test_gateway_sends_pictures_after_the_keyframes_in_order_at_their_size_without_names(ready):
    seen = []

    def execute(command, **options):
        seen.append(options)
        options["consume_output"](b"\0\0\0\x18ftypisom")

    ready.run_process = execute
    first, second = picture(width=64), picture(width=32)

    MinimaxH3BackendGateway(ready).run(job(references=(still(0),), pictures=(first, second)))

    request = json.loads(seen[0]["input_bytes"])
    assert [base64.b64decode(one) for one in request["pictures"]] == [first.png, second.png]
    assert request["picture_size"] == 512 and len(request["keyframes"]) == 1
    assert "private-" not in seen[0]["input_bytes"].decode()


@pytest.mark.parametrize(
    "pictures,reason",
    [
        ((picture(),) * 10, "at most 9 pictures"),
        ((picture(width=165, height=40),), "4:1"),
        ((picture(width=40, height=165),), "4:1"),
    ],
)
def test_gateway_refuses_pictures_the_engine_cannot_take_before_starting_a_child(ready, pictures, reason):
    with pytest.raises(InvalidJob, match=reason):
        MinimaxH3BackendGateway(ready).run(job(pictures=pictures))


def test_each_picture_counts_as_its_most_rows():
    assert video_rows(1024, 576, 124, 1, 1) == video_rows(1024, 576, 124, 1, 0) + 1024


def test_flash_offers_pictures_only_from_a_folder_that_holds_its_picture_pack(flash_ready):
    assert CAPABILITIES.mode("generate").max_pictures == 9
    assert CAPABILITIES.mode("generate").pictures_with_keyframes
    assert FLASH_CAPABILITIES.mode("generate").max_pictures == 0
    models = Path(flash_ready.settings["model_dir"])
    config = Config("", (), "", (), {"minimax_h3": {"model_dir": str(models)}})

    without = FLASH_PROVIDER.create(config, execute_process=Mock()).capabilities()
    write_flash_pack(models, FLASH_PICTURE_PACK, [9])
    offered = FLASH_PROVIDER.create(config, execute_process=Mock()).capabilities()

    assert without == FLASH_CAPABILITIES
    assert offered == flash_capabilities(True) != FLASH_CAPABILITIES
    assert offered.mode("generate").max_pictures == 9 and offered.mode("generate").pictures_with_keyframes
    assert offered.backend_id == "minimax_h3_flash" and offered.estimate is FLASH_CAPABILITIES.estimate
    # A pack without the facts that the converter writes last offers nothing.
    (models / FLASH_PICTURE_PACK / "flash.json").write_text('{"hyperflow_gate":0.25}')
    assert FLASH_PROVIDER.create(config, execute_process=Mock()).capabilities() == FLASH_CAPABILITIES


@pytest.mark.parametrize("state", ["absent", "empty", "whole"])
def test_flash_stays_ready_for_other_clips_whatever_the_state_of_its_picture_pack(flash_ready, state, tmp_path):
    models = Path(flash_ready.settings["model_dir"])
    config = Config("", (), "", (), {"minimax_h3": {"model_dir": str(models)}})
    if state == "empty":
        # The converter makes the folder before its first shard, so a stopped one leaves this.
        (models / FLASH_PICTURE_PACK).mkdir()
    if state == "whole":
        write_flash_pack(models, FLASH_PICTURE_PACK, [9])
    readiness = FileModelReadinessGateway({"minimax_h3_flash": flash_storage_assets(config)}, tmp_path / "hub")

    assert readiness.readiness("minimax_h3_flash").state == READY
    # The pack that every clip needs is still required.
    shutil.rmtree(models / FLASH_PACK)
    assert readiness.readiness("minimax_h3_flash").missing == ("Weights",)


def test_flash_sends_a_clip_with_pictures_and_a_keyframe_to_the_worker(flash_pictures_ready):
    seen = []

    def execute(command, **options):
        seen.append(json.loads(options["input_bytes"]))
        options["consume_output"](b"\0\0\0\x18ftypisom")

    flash_pictures_ready.run_process = execute
    cast = picture()

    MinimaxH3FlashBackendGateway(flash_pictures_ready).run(job(references=(still(0),), pictures=(cast,)))

    assert seen[0]["flash"] is True and seen[0]["forwards"] == 6
    assert [base64.b64decode(one) for one in seen[0]["pictures"]] == [cast.png]
    assert len(seen[0]["keyframes"]) == 1


def test_flash_refuses_a_picture_without_its_picture_pack_and_names_the_pack(flash_ready):
    with pytest.raises(InvalidJob, match="H3 Flash takes pictures only with its picture pack, h3-flash-ref-dit-q8"):
        MinimaxH3FlashBackendGateway(flash_ready).run(job(pictures=(picture(),)))
    flash_ready.run_process.assert_not_called()


def test_flash_refuses_a_picture_when_its_picture_pack_left_the_folder_after_start(flash_pictures_ready):
    models = Path(flash_pictures_ready.settings["model_dir"])
    (models / FLASH_PICTURE_PACK / "model-1.safetensors").unlink()
    gateway = MinimaxH3FlashBackendGateway(flash_pictures_ready)

    with pytest.raises(
        InvalidJob,
        match=r"The h3-flash-ref-dit-q8 folder in the H3 model folder is incomplete\. Download `ref2va_int8_convrot`",
    ):
        gateway.run(job(pictures=(picture(),)))
    flash_pictures_ready.run_process.assert_not_called()
    # The first pack is whole, so a clip without pictures still runs.
    flash_pictures_ready.run_process = lambda command, **options: options["consume_output"](b"\0\0\0\x18ftypisom")
    assert gateway.run(job()).mp4


def test_flash_keeps_the_limit_of_nine_pictures(flash_pictures_ready):
    with pytest.raises(InvalidJob, match="H3 Flash takes at most 9 pictures"):
        MinimaxH3FlashBackendGateway(flash_pictures_ready).run(job(pictures=(picture(),) * 10))


def test_a_prepare_builds_the_worker_environment_a_run_reads_offline(ready, monkeypatch):
    built = []
    monkeypatch.setattr(h3_gateway, "build_script_environment", built.append)

    MinimaxH3BackendGateway(ready).prepare()

    assert built == [Path(h3_gateway.__file__).with_name("worker.py")]
    assert built[0].is_file()
    ready.run_process.assert_not_called()


def clip_bytes(**facts):
    """A clip as the stand-in ffprobe reads it."""
    values = {"frames": 73, "fps": 24, "width": 512, "height": 288, "channels": 2, "rate": 32000} | facts
    return b"\0\0\0\x18ftypfake" + json.dumps(values).encode()


def source_job(num_frames=73, **changes):
    # The studio names the mode; a source job that adds frames is an extend.
    return replace(
        job(),
        width=0,
        height=0,
        num_frames=num_frames,
        mode="extend" if num_frames else "video_to_audio",
        source=VideoSource("private-source.mp4", clip_bytes(**changes)),
    )


def returning(delivered):
    sent = []

    def execute(command, **options):
        sent.append(json.loads(options["input_bytes"]))
        options["consume_output"](delivered)

    return sent, execute


def test_an_extend_sends_the_source_its_canvas_and_a_window_that_holds_the_new_frames(ready):
    sent, ready.run_process = returning(clip_bytes(frames=187, fps=24))
    ending = still(72)

    result = MinimaxH3BackendGateway(ready).run(replace(source_job(fps=30, frames=91), references=(ending,)))

    request = sent[0]
    assert (request["width"], request["height"], request["frames"], request["extend_frames"]) == (512, 288, 90, 73)
    assert base64.b64decode(request["source"]) == clip_bytes(fps=30, frames=91)
    # The ending frame goes to the worker as the last frame of the whole clip.
    assert [keyframe["frame"] for keyframe in request["keyframes"]] == [-1]
    # The result reports what the clip delivers: the source at 24 fps, then the new frames.
    assert (result.width, result.height, result.num_frames, result.frame_rate) == (512, 288, 187, 24)


def test_a_video_to_audio_run_covers_the_source_and_keeps_its_rate(ready):
    sent, ready.run_process = returning(clip_bytes(frames=124, fps=30, width=768, height=448))

    result = MinimaxH3BackendGateway(ready).run(source_job(0, frames=124, fps=30, width=768, height=448))

    request = sent[0]
    assert (request["width"], request["height"], request["frames"]) == (768, 448, 107)
    assert "extend_frames" not in request and request["keyframes"] == []
    assert (result.num_frames, result.frame_rate) == (124, 30)


@pytest.mark.parametrize(
    ("new_frames", "frames", "fps"), [(73, 145, 24), (0, 124, 24), (73, 290, 48), (0, 248, 48), (73, 181, 30)]
)
def test_the_longest_measured_source_clip_of_each_mode_is_admitted(ready, new_frames, frames, fps):
    """A clip of exactly the limit passes at any rate. The limit is a frame count over a rate, and
    so is a clip's length, so the two agree to the last bit and no rounding moves the edge."""
    sent, ready.run_process = returning(clip_bytes(frames=frames + new_frames))

    MinimaxH3BackendGateway(ready).run(source_job(new_frames, frames=frames, fps=fps))

    assert len(sent) == 1


@pytest.mark.parametrize(("frames", "window"), [(0, 73), (73, 73), (74, 90), (175, 175), (400, 175)])
def test_a_source_window_is_the_shortest_clip_length_that_holds_the_frames(frames, window):
    assert h3_gateway._window(frames) == window


@pytest.mark.parametrize(
    ("size", "canvas"),
    [
        # A phone clip: past both the side and the pixel cap, it keeps its ratio within 1%.
        ((1920, 1080), (1248, 704)),
        ((1080, 1920), (704, 1248)),
        ((3840, 2160), (1248, 704)),
        # Within the side but past the pixel cap.
        ((1280, 1280), (928, 928)),
        # The largest canvas itself is not scaled.
        ((1280, 704), (1280, 704)),
    ],
)
@pytest.mark.parametrize("num_frames", [0, 73])
def test_an_oversize_source_is_read_scaled_onto_the_largest_canvas_that_fits(ready, size, canvas, num_frames):
    sent, ready.run_process = returning(clip_bytes(width=canvas[0], height=canvas[1]))

    MinimaxH3BackendGateway(ready).run(source_job(num_frames, width=size[0], height=size[1]))

    width, height = sent[0]["width"], sent[0]["height"]
    assert (width, height) == canvas
    assert width <= 1280 and height <= 1280 and width * height <= 1280 * 704
    assert abs(width / height - size[0] / size[1]) < 0.02 * size[0] / size[1]


def test_a_source_clip_is_read_on_its_size_on_the_32_pixel_grid(ready):
    sent, ready.run_process = returning(clip_bytes())

    MinimaxH3BackendGateway(ready).run(source_job(width=500, height=290))

    assert (sent[0]["width"], sent[0]["height"]) == (512, 288)


@pytest.mark.parametrize("added", (73, 0), ids=("extend", "video_to_audio"))
def test_an_unreadable_source_is_refused_without_a_path_or_a_log_line(ready, capsys, caplog, added):
    """The refusal comes before the worker starts, so an unreadable source loads no weights."""
    ready.run_process = Mock()
    broken = replace(source_job(added), source=VideoSource("/private/folder/private-source.mp4", b"not a clip"))

    with pytest.raises(InvalidJob) as refusal:
        MinimaxH3BackendGateway(ready).run(broken)

    assert str(refusal.value) == "H3 could not read the source clip."
    assert not ready.run_process.called
    output = capsys.readouterr()
    assert not output.out and not output.err and not caplog.records


@pytest.mark.parametrize(
    ("job_value", "reason"),
    [
        (lambda: source_job(width=4000, height=300), "short side is at least 256 pixels"),
        (lambda: source_job(frames=0), "could not read"),
        (lambda: source_job(frames=146), "at most 6.04 s"),
        (lambda: source_job(frames=291, fps=48), "at most 6.04 s"),
        (lambda: source_job(0, frames=125), "at most 5.17 s"),
        (lambda: replace(source_job(), fast_mode=True), "no Fast mode"),
        (lambda: replace(source_job(), pictures=(VideoPicture("private.png", b"png"),)), "no pictures"),
        (lambda: replace(source_job(), audio=VideoAudio(b"wav", "private.wav")), "no pictures"),
        (lambda: replace(source_job(0), references=(still(0),)), "no keyframe"),
        (lambda: replace(source_job(), references=(still(10),)), "on its last frame"),
        (lambda: replace(source_job(), references=(still(72), still(72, "second.png"))), "on its last frame"),
    ],
)
def test_a_source_run_refuses_what_its_mode_does_not_take_before_starting_a_child(ready, job_value, reason):
    ready.run_process = Mock()

    with pytest.raises(InvalidJob, match=reason):
        MinimaxH3BackendGateway(ready).run(job_value())

    assert not ready.run_process.called


def test_a_source_run_reports_the_steps_of_every_window(ready):
    progress = Mock()

    def execute(command, **options):
        options["consume"]('{"event":"step","step":9,"total":16}\n{"event":"step","step":9,"total":12}\n')
        options["consume_output"](clip_bytes(frames=217))

    ready.run_process = execute

    MinimaxH3BackendGateway(ready).run(source_job(175, frames=73), progress)

    progress.assert_called_once_with(9, 16, 7)


@pytest.mark.parametrize("error", [RuntimeError("probe"), subprocess.TimeoutExpired("ffprobe", 120)])
def test_a_source_probe_that_fails_or_hangs_names_no_file(ready, monkeypatch, error):
    def fail(_data):
        raise error

    monkeypatch.setattr(h3_gateway, "probe_media", fail)

    with pytest.raises(InvalidJob, match=r"^H3 could not read the source clip\.$"):
        MinimaxH3BackendGateway(ready).run(source_job())


def test_an_unreadable_result_of_a_source_run_is_refused(ready):
    _sent, ready.run_process = returning(b"\0\0\0\x18ftypbroken")

    with pytest.raises(InvalidJob, match="did not return a readable MP4"):
        MinimaxH3BackendGateway(ready).run(source_job())


def test_a_source_run_whose_rate_varies_reports_its_measured_length(ready):
    # 90 frames of a 29.97 fps source and 48 new ones at 24 fps: 138 frames in 5.003 s.
    _, ready.run_process = returning(clip_bytes(frames=138, fps=138 / 5.003))

    result = MinimaxH3BackendGateway(ready).run(source_job(0, frames=90, fps=29.97))

    assert (result.num_frames, result.frame_rate) == (138, 28)
    assert result.seconds == pytest.approx(5.003)
    assert result.num_frames / result.frame_rate == pytest.approx(4.93, abs=0.01)


def test_a_source_length_is_its_frames_at_the_model_rate_not_its_container(ready, monkeypatch):
    from studio.l1_entities.reference import SOURCE, ReferenceKind

    shortest = ReferenceKind(SOURCE, 1, 1, max_seconds=5.2, min_seconds=22 / 24)
    monkeypatch.setattr(h3_gateway, "VIDEO_TO_AUDIO", replace(h3_gateway.VIDEO_TO_AUDIO, references=(shortest,)))
    _, ready.run_process = returning(clip_bytes(frames=22))
    # 21 frames whose container reads 0.95 s, past 22/24 s: the model takes 0.875 s.
    with pytest.raises(InvalidJob, match=r"source clip of at least 0\.92 s"):
        MinimaxH3BackendGateway(ready).run(source_job(0, frames=21, container=0.95))
    # 27 frames at 30 fps last 0.9 s, under the shortest length, and resample to 22 frames at
    # 24 fps, which is the shortest length. The engine takes the 22.
    MinimaxH3BackendGateway(ready).run(source_job(0, frames=27, fps=30))


def edit_job(num_frames=73, width=1024, height=576, **facts):
    source = VideoSource("private-source.mp4", clip_bytes(**facts))
    return replace(job(), width=width, height=height, num_frames=num_frames, source=source)


def test_an_edit_sends_its_source_first_then_its_pictures_read_at_the_output_s_short_edge(media_tools):
    pictures = (VideoPicture("private-a.png", b"png a"), VideoPicture("private-b.png", b"png b"))
    edit = replace(edit_job(width=576, height=1024, frames=90), pictures=pictures)

    sent = h3_gateway._edit_references(edit)

    assert sent["reference_edge"] == 576
    assert [(entry["kind"], base64.b64decode(entry["data"])) for entry in sent["references"]] == [
        ("clip", edit.source.data),
        ("picture", b"png a"),
        ("picture", b"png b"),
    ]
    assert sent["references"][0]["with_sound"] is True


def sourced(**facts):
    """An edit whose source clip has these facts."""
    return replace(edit_job(), source=VideoSource("private-source.mp4", clip_bytes(**facts)))


def test_an_edit_says_whether_its_source_has_sound(media_tools):
    assert h3_gateway._edit_references(edit_job(channels=0))["references"][0]["with_sound"] is False


@pytest.mark.parametrize(("frames", "fps"), [(72, 24), (90, 30)])
def test_an_edit_refuses_a_source_shorter_than_the_clip_it_makes(media_tools, frames, fps):
    with pytest.raises(InvalidJob) as refusal:
        h3_gateway._edit_references(edit_job(frames=frames, fps=fps))

    # 90 frames at 30 fps are 72 frames at H3's 24, one short of a 73-frame clip.
    assert str(refusal.value) == (
        "The source clip runs 3 s, shorter than the 3.04 s clip to make. Choose a shorter clip, or a longer source."
    )


def test_an_edit_takes_a_source_as_long_as_the_clip_it_makes_and_refuses_one_past_its_limit(media_tools):
    assert h3_gateway._edit_references(edit_job(frames=73))["references"]
    with pytest.raises(InvalidJob, match=r"at most 7\.29 s"):
        h3_gateway._edit_references(edit_job(frames=176))
    with pytest.raises(InvalidJob, match=r"at least 0\.92 s"):
        h3_gateway._edit_references(edit_job(frames=21))


def test_a_base_edit_needs_the_reference_pack_and_names_it(ready):
    models = Path(ready.settings["model_dir"])
    gateway = MinimaxH3BackendGateway(ready)
    with pytest.raises(InvalidJob, match=r"^The h3-ref-dit-q8 folder in the H3 model folder is incomplete\. Fetch it"):
        gateway._check_reference_pack(models)

    write_flash_pack(models, REFERENCE_PACK, [])
    (models / REFERENCE_PACK / "flash.json").unlink()
    gateway._check_reference_pack(models)


def test_a_flash_edit_needs_the_flash_reference_pack(flash_ready):
    models = Path(flash_ready.settings["model_dir"])
    gateway = MinimaxH3FlashBackendGateway(flash_ready)
    with pytest.raises(
        InvalidJob,
        match=r"^The h3-flash-ref-dit-q8 folder in the H3 model folder is incomplete\. ",
    ):
        gateway._check_reference_pack(models)

    write_flash_pack(models, FLASH_PICTURE_PACK, [9])
    gateway._check_reference_pack(models)


@pytest.mark.parametrize(("width", "height"), [(1000, 200), (200, 1000)])
def test_an_edit_refuses_a_source_past_4_to_1_before_the_worker(media_tools, width, height):
    with pytest.raises(
        InvalidJob, match=r"^The source clip is wider than 4:1 or taller than 1:4\. Crop it, or choose another\.$"
    ):
        h3_gateway._edit_references(sourced(width=width, height=height))


def test_an_edit_takes_a_source_at_exactly_4_to_1(media_tools):
    assert h3_gateway._edit_references(sourced(width=1024, height=256))["references"]


def test_an_edit_has_no_fast_mode(media_tools):
    with pytest.raises(InvalidJob, match=r"^An H3 edit has no Fast mode\. Turn Fast mode off\.$"):
        h3_gateway._edit_references(replace(edit_job(), fast_mode=True))


def test_an_edit_run_sends_its_size_its_references_and_the_edit_prompt(ready):
    write_flash_pack(Path(ready.settings["model_dir"]), REFERENCE_PACK, [])
    (Path(ready.settings["model_dir"]) / REFERENCE_PACK / "flash.json").unlink()
    sent, ready.run_process = returning(clip_bytes(frames=73, fps=24))
    pictures = (picture("private-a.png", 64, 64),)
    edit = replace(edit_job(width=768, height=448, frames=90), mode="edit", pictures=pictures, prompt="Make it night.")

    MinimaxH3BackendGateway(ready).run(edit)

    request = sent[0]
    # The size and length the person picked, as on Generate, and not the source's own.
    assert (request["width"], request["height"], request["frames"]) == (768, 448, 73)
    assert [entry["kind"] for entry in request["references"]] == ["clip", "picture"]
    assert request["reference_edge"] == 448
    # The source goes as a reference only: the worker would read `source` as a clip to extend.
    assert request["source"] is None and request["pictures"] == [] and request["transformer"] is None
    assert request["prompt"] == "The target video is an edited version of <Video 1>. Make it night."
    assert request["forwards"] == 8


def test_an_edit_without_the_reference_pack_refuses_before_the_worker(ready):
    edit = replace(edit_job(frames=90), mode="edit")

    with pytest.raises(InvalidJob, match=r"^The h3-ref-dit-q8 folder in the H3 model folder is incomplete\. Fetch it"):
        MinimaxH3BackendGateway(ready).run(edit)
    ready.run_process.assert_not_called()


@pytest.fixture
def remake(offered):
    """The gateway as the host builds it from a table that declares Remake's transformer."""
    return MinimaxH3BackendGateway(offered, transformers={"motion": "fl2va"})


def test_a_remake_runs_on_its_transformer_with_its_painted_keyframes_and_six_forwards(remake, offered):
    sent, offered.run_process = returning(clip_bytes(frames=73, fps=24))
    steps = []
    painted = replace(edit_job(frames=90), mode="edit", references=(still(12), still(40)))
    picks = (LoraUse("motion", 1.0),)

    def execute(command, **options):
        sent.append(json.loads(options["input_bytes"]))
        options["consume"]('{"event":"step","step":1,"total":6}\n')
        options["consume_output"](clip_bytes(frames=73, fps=24))

    offered.run_process = execute
    # No reference pack in the folder: Remake runs on the first pack.
    remake.run(replace(painted, loras=picks), progress=lambda *step: steps.append(step))

    request = sent[0]
    assert request["transformer"] == "fl2va" and request["forwards"] == 6
    # Painted keyframes keep their own frames; only an extend's ending one reads -1.
    assert [keyframe["frame"] for keyframe in request["keyframes"]] == [12, 40]
    assert [entry["kind"] for entry in request["references"]] == ["clip"]
    assert steps and steps[0][:2] == (1, 6)


def test_flash_refuses_a_lora_that_declares_its_own_transformer(flash_ready):
    flash_ready.lora_paths = {"motion": __file__}
    gateway = MinimaxH3FlashBackendGateway(flash_ready, transformers={"motion": "fl2va"})

    with pytest.raises(InvalidJob, match=r"^LoRA motion runs on H3 Base only\. Switch the model to H3 Base"):
        gateway.run(replace(edit_job(frames=90), mode="edit", loras=(LoraUse("motion", 1.0),)))
    flash_ready.run_process.assert_not_called()


def test_a_source_run_follows_its_named_mode_and_not_its_frame_count(ready):
    sent, ready.run_process = returning(clip_bytes(frames=73, fps=24))

    # A frame count reads as an extend by its shape. The named mode makes it a video-to-audio run.
    MinimaxH3BackendGateway(ready).run(replace(source_job(73), mode="video_to_audio"))

    assert "extend_frames" not in sent[0] and sent[0]["source"] is not None


def test_the_host_passes_the_transformer_each_lora_table_declares(tmp_path):
    adapter = tmp_path / "private-remake.safetensors"
    adapter.write_bytes(b"fixture adapter")
    table = {
        "id": "remake",
        "label": "Remake",
        "path": str(adapter),
        "modes": ["edit"],
        "keyframes": [1, 4],
        "transformer": "fl2va",
    }
    config = Config("", (), "", (), {"minimax_h3": {"loras": [table]}})

    assert minimax_h3_backend(config, execute_process=Mock())._transformers == {"remake": "fl2va"}
    assert minimax_h3_flash_backend(config, execute_process=Mock())._transformers == {}


def test_flash_offers_no_remake_table_and_base_keeps_it(tmp_path):
    # Flash refuses a transformer LoRA at run time, so offering it would plan a run that fails.
    for name in ("remake", "old_film"):
        (tmp_path / f"{name}.safetensors").write_bytes(b"fixture adapter")
    remake = {
        "id": "remake",
        "label": "Remake",
        "path": str(tmp_path / "remake.safetensors"),
        "modes": ["edit"],
        "keyframes": [1, 4],
        "transformer": "fl2va",
    }
    old_film = {"id": "old_film", "label": "Old film", "path": str(tmp_path / "old_film.safetensors")}
    config = Config("", (), "", (), {"minimax_h3": {"loras": [remake, old_film]}})

    base = minimax_h3_backend(config, execute_process=Mock()).capabilities()
    flash = minimax_h3_flash_backend(config, execute_process=Mock()).capabilities()

    assert [lora.id for lora in base.loras] == ["remake", "old_film"]
    assert [lora.id for lora in flash.loras] == ["old_film"]


def test_the_plan_prices_a_remake_pick_at_the_forwards_its_run_takes(tmp_path):
    # The gateway sends REMAKE_FORWARDS for a Remake run, and the plan reads the offered record.
    from studio.l1_entities.lora import LoraUse
    from studio.l2_use_cases.plan_video_use_case import PlanVideoRequest, PlanVideoUseCase
    from studio.l3_interface_adapters.gateways.in_memory.video_backend_catalog_gateway import (
        InMemoryVideoBackendCatalogGateway,
    )
    from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.capabilities import REMAKE_FORWARDS

    for name in ("remake", "old_film"):
        (tmp_path / f"{name}.safetensors").write_bytes(b"fixture adapter")
    remake = {
        "id": "remake",
        "label": "Remake",
        "path": str(tmp_path / "remake.safetensors"),
        "modes": ["edit"],
        "keyframes": [1, 4],
        "transformer": "fl2va",
    }
    old_film = {"id": "old_film", "label": "Old film", "path": str(tmp_path / "old_film.safetensors")}
    config = Config("", (), "", (), {"minimax_h3": {"loras": [remake, old_film]}})
    gateway = minimax_h3_backend(config, execute_process=Mock())
    backend = gateway.capabilities().backend_id
    assert {lora.id: lora.forwards for lora in gateway.capabilities().loras} == {"remake": 6, "old_film": 0}
    assert {lora.id: lora.keyframes_as_pictures for lora in gateway.capabilities().loras} == {
        "remake": True,
        "old_film": False,
    }
    assert REMAKE_FORWARDS == 6

    plans = PlanVideoUseCase(InMemoryVideoBackendCatalogGateway({backend: gateway}, backend, (backend,)))
    clip = PlanVideoRequest(backend=backend, mode="edit", width=832, height=480, num_frames=226, frame_rate=24)
    assert plans.execute(replace(clip, loras=(LoraUse("remake", 1.0),))).estimate.steps == 6


@pytest.mark.parametrize(
    "scope",
    [
        {"keyframes": [1, 4]},
        {"modes": ["edit", "generate"], "keyframes": [1, 4]},
        {"modes": ["edit"]},
        {"modes": ["edit"], "keyframes": [0, 4]},
        {"modes": ["edit"], "keyframes": [1, 5]},
    ],
)
def test_a_transformer_table_outside_edit_with_1_to_4_painted_frames_stops_the_start(tmp_path, scope):
    adapter = tmp_path / "private-remake.safetensors"
    adapter.write_bytes(b"fixture adapter")
    table = {"id": "remake", "label": "Remake", "path": str(adapter), "transformer": "fl2va", **scope}
    config = Config("", (), "", (), {"minimax_h3": {"loras": [table]}})
    refusal = (
        r"^\[\[minimax_h3\.loras\]\] remake: a LoRA with transformer fl2va runs on edit with 1 to 4 "
        r'painted frames, so set modes = \["edit"\] and keyframes within \[1, 4\]$'
    )

    for factory in (minimax_h3_backend, minimax_h3_flash_backend):
        with pytest.raises(ModelConfigurationError, match=refusal):
            factory(config, execute_process=Mock())


def test_a_lora_table_that_names_an_unknown_transformer_stops_the_start(tmp_path):
    adapter = tmp_path / "private-remake.safetensors"
    adapter.write_bytes(b"fixture adapter")
    table = {"id": "remake", "label": "Remake", "path": str(adapter), "modes": ["edit"], "transformer": "ref2va"}
    config = Config("", (), "", (), {"minimax_h3": {"loras": [table]}})
    refusal = r"^\[\[minimax_h3\.loras\]\] remake: transformer must be one of fl2va, not 'ref2va'$"

    for factory in (minimax_h3_backend, minimax_h3_flash_backend):
        with pytest.raises(ModelConfigurationError, match=refusal):
            factory(config, execute_process=Mock())


def stand_in_clip(frames=48, fps=24, width=1920, height=1080, channels=2):
    """A clip as the stand-in ffprobe reads it from its standard input."""
    facts = {"frames": frames, "fps": fps, "width": width, "height": height, "channels": channels, "rate": 44100}
    return base64.b64encode(b"\0\0\0\x18ftypfake" + json.dumps(facts).encode()).decode("ascii")


def test_a_private_runs_media_facts_are_read_from_a_pipe_and_write_no_file(media_tools, tmp_path, monkeypatch):
    """The memory check at Run reads a private run's clips too, so not one byte may reach disk."""
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.chdir(scratch)
    # tempfile caches its folder at the first call, so the environment alone would not move it.
    monkeypatch.setenv("TMPDIR", str(scratch))
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    payload = {
        "mode": "edit",
        "references": [{"kind": "video", "data": stand_in_clip(), "with_sound": True}],
        "source": {"name": "s.mp4", "data": stand_in_clip(73, 24, 512, 288, 0)},
    }

    decoded = MinimaxH3BackendGateway(Mock(capabilities=None)).media_facts(payload)

    [clip] = decoded["references"]
    assert (clip["width"], clip["height"], clip["seconds"], clip["has_audio"]) == (1920, 1080, 2.0, True)
    assert (decoded["source_width"], decoded["source_height"], decoded["source_frames"]) == (512, 288, 73)
    assert decoded["source_has_audio"] is False
    assert not list(scratch.iterdir())


@pytest.mark.parametrize("data", ("bm90IGEgY2xpcA==", stand_in_clip(frames=0)))
def test_a_clip_ffprobe_cannot_read_keeps_no_facts(media_tools, data):
    decoded = MinimaxH3BackendGateway(Mock(capabilities=None)).media_facts(
        {"references": [{"kind": "video", "data": data}]}
    )

    assert "width" not in decoded["references"][0]


def test_a_sounds_length_at_run_is_read_from_its_bytes_and_its_sent_seconds_dropped(monkeypatch):
    """A `seconds` the request sends is a claim, not a fact; the memory check reads the track."""
    heard = []

    def probe_sound(data, longest):
        heard.append((data, longest))
        if data == b"broken":
            raise RuntimeError("H3 could not read the audio track.")
        return 20.0

    monkeypatch.setattr(h3_gateway, "probe_sound", probe_sound)
    track = base64.b64encode(b"track").decode("ascii")
    broken = base64.b64encode(b"broken").decode("ascii")
    payload = {
        "num_frames": 73,
        "references": [
            {"kind": "audio", "data": track, "seconds": 0.1},
            {"kind": "audio", "data": broken, "seconds": 0.1},
        ],
        # A drive adds no rows, so nothing reads it.
        "audio": {"name": "t.wav", "data": track, "seconds": 0.1, "role": "drive"},
    }

    decoded = MinimaxH3BackendGateway(Mock(capabilities=None)).media_facts(payload)

    read, unreadable = decoded["references"]
    assert read["seconds"] == 20.0 and "seconds" not in unreadable
    assert "seconds" not in decoded["audio"]
    assert heard == [(b"track", 73 / 24), (b"broken", 73 / 24)]


@pytest.mark.parametrize(("pack", "read"), ((True, True), (False, False)))
def test_a_track_without_a_role_is_read_only_where_the_record_makes_it_a_reference(monkeypatch, pack, read):
    """Generate makes such a track a reference (decision D3), which adds rows. Flash without its
    picture pack makes it the soundtrack, which adds none."""
    from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.capabilities import flash_capabilities

    heard = []
    monkeypatch.setattr(h3_gateway, "probe_sound", lambda data, longest: heard.append(data) or 4.0)
    track = base64.b64encode(b"track").decode("ascii")
    payload = {"num_frames": 73, "audio": {"name": "t.wav", "data": track}}

    base = MinimaxH3BackendGateway(Mock(capabilities=None)).media_facts(payload)
    flash = MinimaxH3BackendGateway(Mock(capabilities=flash_capabilities(pack))).media_facts(payload)

    assert base["audio"]["seconds"] == 4.0
    assert ("seconds" in flash["audio"]) is read


# Reference clips and audio references on Generate and Edit.


def sound_bytes(**facts):
    """A track with sound and no picture, as the stand-in ffprobe reads it."""
    return b"\0\0\0\x18ftypfake" + json.dumps({"channels": 2, "rate": 32000} | facts).encode()


def reference_clip(name="private-clip.mp4", with_sound=False, **facts):
    from studio.l1_entities.video_job import VideoClipReference

    return VideoClipReference(name, clip_bytes(**facts), with_sound)


def sound(name="private-sound.wav"):
    return VideoAudio(sound_bytes(), name)


def with_reference_pack(context):
    models = Path(context.settings["model_dir"])
    write_flash_pack(models, REFERENCE_PACK, [])
    (models / REFERENCE_PACK / "flash.json").unlink()
    return context


def decoded(entries):
    return [(entry["kind"], base64.b64decode(entry["data"])) for entry in entries]


# Every field a run without a clip or a sound has always sent, in its order. The worker refuses
# `pictures` beside `references`, and these runs keep their transformer, so they keep this shape.
PLAIN_FIELDS = [
    "prompt",
    "width",
    "height",
    "frames",
    "seed",
    "keyframes",
    "pictures",
    "picture_size",
    "audio",
    "audio_start",
    "include_audio",
    "source",
    "transformer",
    "loras",
    "forwards",
    "flash",
]


@pytest.mark.parametrize("flash", [False, True])
@pytest.mark.parametrize(
    "changes",
    [
        {},
        {"references": (still(0), still(48))},
        {"pictures": (picture(), picture(width=32))},
        {"references": (still(0),), "pictures": (picture(),), "audio": VideoAudio(b"RIFF drive", "private-d.wav")},
    ],
)
def test_text_keyframes_and_pictures_alone_keep_the_fields_they_always_sent(flash_pictures_ready, flash, changes):
    sent, flash_pictures_ready.run_process = returning(clip_bytes(frames=73, fps=24))
    gateway = (MinimaxH3FlashBackendGateway if flash else MinimaxH3BackendGateway)(flash_pictures_ready)

    gateway.run(job(**changes))

    request = sent[0]
    assert list(request) == PLAIN_FIELDS
    assert [base64.b64decode(item) for item in request["pictures"]] == [
        item.png for item in changes.get("pictures", ())
    ]
    assert request["picture_size"] == 512 and request["flash"] is flash


def test_generate_sends_pictures_clips_and_sounds_in_the_order_listed_beside_a_drive(ready):
    sent, ready.run_process = returning(clip_bytes(frames=73, fps=24))
    first, second = picture(), picture(width=32)
    voiced, silent = reference_clip(with_sound=True), reference_clip(frames=30)
    listed = job(
        pictures=(first, second),
        clips=(voiced, silent),
        sounds=(sound(),),
        order=("picture", "video", "audio", "video", "picture"),
        audio=VideoAudio(b"RIFF drive", "private-drive.wav"),
        references=(still(0),),
    )

    MinimaxH3BackendGateway(with_reference_pack(ready)).run(listed)

    request = sent[0]
    assert decoded(request["references"]) == [
        ("picture", first.png),
        ("clip", voiced.data),
        ("audio", listed.sounds[0].data),
        ("clip", silent.data),
        ("picture", second.png),
    ]
    assert [entry.get("with_sound") for entry in request["references"]] == [None, True, None, False, None]
    # The pictures go in the references only, and a Generate clip is read at the worker's own edge.
    assert request["pictures"] == [] and "reference_edge" not in request
    assert all("edge" not in entry for entry in request["references"])
    # The drive stays a drive, and the keyframe stays a keyframe, beside the references.
    assert base64.b64decode(request["audio"]) == b"RIFF drive"
    assert [keyframe["frame"] for keyframe in request["keyframes"]] == [0]


def test_a_reference_track_goes_last_in_the_references_and_never_drives_the_clip(ready):
    sent, ready.run_process = returning(clip_bytes(frames=73, fps=24))
    track = VideoAudio(sound_bytes(), "private-voice.wav")
    cast = picture()

    MinimaxH3BackendGateway(with_reference_pack(ready)).run(job(pictures=(cast,), audio=track, audio_role="reference"))

    request = sent[0]
    assert decoded(request["references"]) == [("picture", cast.png), ("audio", track.data)]
    assert request["audio"] is None and request["pictures"] == []


def test_a_base_clip_with_a_reference_needs_the_reference_pack_and_names_it(ready):
    with pytest.raises(InvalidJob, match=r"^The h3-ref-dit-q8 folder in the H3 model folder is incomplete\. Fetch it"):
        MinimaxH3BackendGateway(ready).run(job(clips=(reference_clip(),), order=("video",)))
    ready.run_process.assert_not_called()


def test_a_flash_record_without_the_reference_pack_refuses_clips_and_sounds(flash_ready):
    gateway = MinimaxH3FlashBackendGateway(flash_ready)
    for listed in (
        job(clips=(reference_clip(),), order=("video",)),
        job(pictures=(picture(),), sounds=(sound(),), order=("picture", "audio")),
    ):
        with pytest.raises(InvalidJob, match=r"only with its reference pack, h3-flash-ref-dit-q8\. Install the pack"):
            gateway.run(listed)
    flash_ready.run_process.assert_not_called()


def test_a_flash_clip_with_pictures_names_the_reference_pack_not_the_pictures(flash_ready):
    flash_ready.capabilities = flash_capabilities(True)
    listed = job(pictures=(picture(),), clips=(reference_clip(),), order=("picture", "video"))

    with pytest.raises(InvalidJob) as refusal:
        MinimaxH3FlashBackendGateway(flash_ready).run(listed)

    assert str(refusal.value).startswith("The h3-flash-ref-dit-q8 folder in the H3 model folder is incomplete.")
    assert "remove the pictures" not in str(refusal.value)


def test_a_flash_clip_runs_with_the_reference_pack(flash_pictures_ready):
    sent, flash_pictures_ready.run_process = returning(clip_bytes(frames=73, fps=24))

    MinimaxH3FlashBackendGateway(flash_pictures_ready).run(job(clips=(reference_clip(),), order=("video",)))

    assert sent[0]["flash"] is True and [entry["kind"] for entry in sent[0]["references"]] == ["clip"]


def test_a_mode_without_reference_clips_refuses_them_by_its_name(ready):
    extend = replace(source_job(), clips=(reference_clip(),), order=("video",))

    with pytest.raises(InvalidJob, match=r"^An H3 extend run takes no reference clip or audio reference\.$"):
        MinimaxH3BackendGateway(ready).run(extend)


@pytest.mark.parametrize(
    ("clip", "message"),
    [
        (b"not a clip", r"^H3 could not read reference clip 2\.$"),
        (clip_bytes(frames=0), r"^H3 could not read reference clip 2\.$"),
        (clip_bytes(width=0), r"^H3 could not read reference clip 2\.$"),
        (clip_bytes(frames=21), r"^This mode takes a reference clip of at least 0\.92 s\. Use a longer clip\.$"),
        (clip_bytes(width=1200, height=288), r"^Reference clip 2 is wider than 4:1 or taller than 1:4\."),
        (clip_bytes(channels=0), r"^Reference clip 2 has no sound\. Send it without its sound"),
    ],
)
def test_a_reference_clip_the_engine_cannot_take_is_refused_by_its_number_before_the_worker(ready, clip, message):
    from studio.l1_entities.video_job import VideoClipReference

    clips = (reference_clip(), VideoClipReference("private-bad.mp4", clip, True))

    with pytest.raises(InvalidJob, match=message) as refusal:
        MinimaxH3BackendGateway(with_reference_pack(ready)).run(job(clips=clips, order=("video", "video")))

    assert "private" not in str(refusal.value)
    ready.run_process.assert_not_called()


def test_a_clip_of_27_frames_at_30_fps_is_the_22_frames_the_engine_takes(ready):
    sent, ready.run_process = returning(clip_bytes(frames=73, fps=24))

    MinimaxH3BackendGateway(with_reference_pack(ready)).run(
        job(clips=(reference_clip(frames=27, fps=30),), order=("video",))
    )

    assert sent


@pytest.mark.parametrize("track", [b"RIFF private", sound_bytes(channels=0), sound_bytes(packets=0)])
def test_an_audio_reference_with_no_sound_is_refused_by_its_number_before_the_worker(ready, track):
    sounds = (sound(), VideoAudio(track, "private-bad.wav"))
    listed = job(pictures=(picture(),), sounds=sounds, order=("picture", "audio", "audio"))

    with pytest.raises(InvalidJob, match=r"^H3 could not read audio reference 2\. Choose another track\.$"):
        MinimaxH3BackendGateway(with_reference_pack(ready)).run(listed)
    ready.run_process.assert_not_called()


def test_a_remake_takes_no_reference_clip_or_sound(remake, offered):
    painted = replace(
        edit_job(frames=90),
        mode="edit",
        references=(still(12),),
        clips=(reference_clip(),),
        order=("video",),
        loras=(LoraUse("motion", 1.0),),
    )

    with pytest.raises(InvalidJob, match=r"^H3 remakes a clip from its painted frames only\."):
        remake.run(painted)
    offered.run_process.assert_not_called()


def test_an_edit_sends_its_further_clips_at_the_reference_edge_after_its_source(ready):
    sent, ready.run_process = returning(clip_bytes(frames=73, fps=24))
    cast, extra, voice = picture(), reference_clip(with_sound=True), sound()
    edit = replace(
        edit_job(width=768, height=448, frames=90),
        mode="edit",
        pictures=(cast,),
        clips=(extra,),
        sounds=(voice,),
        order=("audio", "picture", "video"),
        references=(still(0), still(40)),
    )

    MinimaxH3BackendGateway(with_reference_pack(ready)).run(edit)

    request = sent[0]
    assert decoded(request["references"]) == [
        ("clip", edit.source.data),
        ("audio", voice.data),
        ("picture", cast.png),
        ("clip", extra.data),
    ]
    # The source at the output's short edge, the further clip at the reference edge.
    assert request["reference_edge"] == 448
    assert [entry.get("edge") for entry in request["references"]] == [None, None, None, 288]
    assert [keyframe["frame"] for keyframe in request["keyframes"]] == [0, 40]
    assert request["pictures"] == [] and request["audio"] is None


def test_an_edit_takes_a_sound_alone_beside_its_source(ready):
    sent, ready.run_process = returning(clip_bytes(frames=73, fps=24))
    track = VideoAudio(sound_bytes(), "private-voice.wav")
    edit = replace(edit_job(frames=90), mode="edit", audio=track, audio_role="reference")

    MinimaxH3BackendGateway(with_reference_pack(ready)).run(edit)

    assert [entry["kind"] for entry in sent[0]["references"]] == ["clip", "audio"]


def test_a_private_clip_and_sound_cross_only_the_pipe(ready, tmp_path):
    seen = []

    def execute(command, **options):
        seen.append((command, options))
        options["consume_output"](clip_bytes(frames=73, fps=24))

    ready.run_process = execute
    listed = job(
        pictures=(picture(),),
        clips=(reference_clip(with_sound=True),),
        sounds=(sound(),),
        order=("picture", "video", "audio"),
    )
    gateway = MinimaxH3BackendGateway(with_reference_pack(ready))
    before = sorted(tmp_path.rglob("*"))

    gateway.run(listed)

    command, options = seen[0]
    # No name and no path of an input reaches the worker, its command or its environment. The
    # worker reads every reference from the request on its stdin into /open-imagine-memory paths.
    assert "private-" not in options["input_bytes"].decode() + str(command) + str(options["environment"])
    assert "private" not in options["failure_message"](2, ["private words"])
    # The gateway wrote nothing beside the model folder it was given.
    assert sorted(tmp_path.rglob("*")) == before


def test_a_mode_that_takes_loras_with_a_track_lets_them_through(offered):
    sent, offered.run_process = returning(clip_bytes(frames=73, fps=24))
    generate = replace(offered.capabilities.mode("generate"), loras_with_audio=True, derived_loras_with_audio=False)
    offered.capabilities = replace(
        offered.capabilities, modes=(generate, *(mode for mode in offered.capabilities.modes if mode.id != "generate"))
    )
    driven = job(audio=VideoAudio(b"RIFF drive", "private-d.wav"), loras=(LoraUse("detail", 1.0),))

    MinimaxH3BackendGateway(offered).run(driven)

    assert sent[0]["loras"][0]["scale"] == 1.0


@pytest.mark.parametrize("error", [RuntimeError("probe"), subprocess.TimeoutExpired("ffprobe", 120)])
def test_a_sound_probe_that_fails_or_hangs_names_no_file(ready, monkeypatch, error):
    def fail(_data, _longest):
        raise error

    monkeypatch.setattr(h3_gateway, "probe_sound", fail)
    listed = job(pictures=(picture(),), sounds=(sound(),), order=("picture", "audio"))

    with pytest.raises(InvalidJob, match=r"^H3 could not read audio reference 1\. Choose another track\.$"):
        MinimaxH3BackendGateway(with_reference_pack(ready)).run(listed)


def test_a_sound_that_counts_no_time_is_refused_by_its_number(ready, monkeypatch):
    heard = []

    def silent(data, longest):
        heard.append(longest)
        return 0.0

    monkeypatch.setattr(h3_gateway, "probe_sound", silent)
    listed = job(pictures=(picture(),), sounds=(sound(),), order=("picture", "audio"))

    with pytest.raises(InvalidJob, match=r"^H3 could not read audio reference 1\. Choose another track\.$"):
        MinimaxH3BackendGateway(with_reference_pack(ready)).run(listed)
    ready.run_process.assert_not_called()
    assert heard == [listed.num_frames / 24]


@pytest.mark.parametrize(
    ("clips", "refusal"),
    [
        ((), r"^The h3-flash-ref-dit-q8 folder in the H3 model folder is incomplete\."),
        # Without the pack the record lists no clip, so a run that brings one is told the pack.
        ((reference_clip(),), r"only with its reference pack, h3-flash-ref-dit-q8\. Install the pack"),
    ],
    ids=("pictures", "pictures-and-a-clip"),
)
def test_a_flash_edit_without_its_reference_pack_names_the_pack(flash_ready, clips, refusal):
    edit = replace(
        edit_job(frames=90),
        mode="edit",
        pictures=(picture(),),
        clips=clips,
        order=("picture", *("video" for _ in clips)),
    )

    with pytest.raises(InvalidJob, match=refusal):
        MinimaxH3FlashBackendGateway(flash_ready).run(edit)
    flash_ready.run_process.assert_not_called()


def test_a_listed_sound_takes_loras_by_the_same_rule_as_a_track(offered):
    with_reference_pack(offered)
    listed = job(pictures=(picture(),), sounds=(sound(),), order=("picture", "audio"), loras=(LoraUse("detail", 1.0),))

    with pytest.raises(InvalidJob, match="applies no LoRA to a clip that follows a track"):
        MinimaxH3BackendGateway(offered).run(listed)
    offered.run_process.assert_not_called()


def test_flash_sends_a_listed_sound_as_base_does(flash_pictures_ready):
    # Row 4 of the MLX GPU requests: a picture, then a listed sound, at 512 x 288 x 124.
    context = with_reference_pack(flash_pictures_ready)
    sent = []

    def execute(_command, **options):
        sent.append(json.loads(options["input_bytes"]))
        options["consume_output"](b"\0\0\0\x18ftypisom")

    context.run_process = execute
    row = job(num_frames=124, pictures=(picture(),), sounds=(sound(),), order=("picture", "audio"))

    context.capabilities = CAPABILITIES
    MinimaxH3BackendGateway(context).run(row)
    context.capabilities = flash_capabilities(True)
    MinimaxH3FlashBackendGateway(context).run(row)

    base, flash = sent
    assert [entry["kind"] for entry in base["references"]] == ["picture", "audio"]
    assert flash["references"] == base["references"]
    # A listed sound is a reference, never the drive.
    assert base["audio"] is None and flash["audio"] is None
    differ = {key for key in base.keys() | flash.keys() if base.get(key) != flash.get(key)}
    assert differ == {"flash", "forwards"}
