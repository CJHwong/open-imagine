import pytest

from studio.l1_entities.errors import InsufficientMemory
from studio.l2_use_cases.boundaries.memory_estimate_gateway import Bounded
from studio.l3_interface_adapters.api.resource_admission import GIB
from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3 import memory_estimate
from studio.l3_interface_adapters.gateways.video.shared.h3_peak import PeakLine
from studio.l3_interface_adapters.gateways.video.shared.h3_request_media import request_media
from tests.support.memory_estimates import admission_for, estimate
from tests.support.memory_estimates import calibrated_mac_estimate_platform as calibrated_mac_estimate_platform


def h3(**options):
    return estimate("video", "minimax_h3", **options)


@pytest.mark.parametrize(
    ("width", "height", "num_frames"),
    ((512, 288, 73), (512, 512, 175), (1280, 704, 73), (1024, 576, 175), (576, 1024, 175)),
)
def test_h3_keeps_the_smaller_run_figure_for_clips_up_to_its_rows(width, height, num_frames):
    assert h3(width=width, height=height, num_frames=num_frames) == pytest.approx(35.6)


@pytest.mark.parametrize(("width", "height"), ((1280, 704), (704, 1280)))
def test_h3_estimates_its_largest_measured_clip_in_either_orientation(width, height):
    assert h3(width=width, height=height, num_frames=175) == pytest.approx(49.6)


def test_h3_follows_a_straight_line_between_the_two_runs():
    # 37 latent frames of 40 x 22 rows, between 52 x 32 x 18 and 52 x 40 x 22.
    expected = 35.6 + (49.6 - 35.6) * (37 * 880 - 52 * 576) / (52 * 880 - 52 * 576)

    assert h3(width=1280, height=704, num_frames=124) == pytest.approx(expected)


def test_h3_counts_each_still_as_one_more_latent_frame_and_a_track_as_none():
    stills = [{"frame_index": 0}, {"frame_index": 174}]
    expected = 35.6 + (49.6 - 35.6) * (54 * 576 - 52 * 576) / (52 * 880 - 52 * 576)

    assert h3(width=1024, height=576, num_frames=175, references=stills) == pytest.approx(expected)
    drive = {"data": "track", "role": "drive"}
    assert h3(width=1024, height=576, num_frames=175, audio=drive) == pytest.approx(35.6)


def test_h3_counts_each_picture_at_the_most_rows_its_shape_can_take():
    # One picture at a 512 short side and 4:1 is 64 x 16 rows from the VAE and as many vision
    # tokens in the text, on top of 52 x 32 x 18.
    expected = 35.6 + (49.6 - 35.6) * (52 * 576 + 2 * 1024 - 52 * 576) / (52 * 880 - 52 * 576)

    assert h3(width=1024, height=576, num_frames=175, pictures=[{}]) == pytest.approx(expected)
    assert h3(width=512, height=288, num_frames=73, pictures=[{}] * 9) == pytest.approx(35.6)


def test_h3_names_no_figure_for_pictures_past_its_largest_run():
    # 37 x 40 x 22 rows and seven pictures of 2 x 1024 each pass the largest run's 52 x 40 x 22.
    # Six stay under it.
    assert h3(width=1280, height=704, num_frames=124, pictures=[{}] * 7) is None
    assert h3(width=1280, height=704, num_frames=124, pictures=[{}] * 6) is not None


@pytest.mark.parametrize(
    "media",
    (
        {"references": [{"frame_index": 0}], "pictures": [{}, {}]},
        {"references": [{"kind": "keyframe", "frame_index": 0}, {"kind": "picture"}, {"kind": "picture"}]},
        {"references": [{"frame_index": 0}, {"kind": "picture"}], "pictures": [{}]},
    ),
    ids=("legacy", "typed", "mixed"),
)
def test_h3_counts_one_keyframe_and_two_pictures_in_each_request_format(media):
    rows = 53 * 576 + 2 * 2 * 1024
    expected = 35.6 + (49.6 - 35.6) * (rows - 52 * 576) / (52 * 880 - 52 * 576)

    assert h3(width=1024, height=576, num_frames=175, **media) == pytest.approx(expected)


@pytest.mark.parametrize("backend", ("minimax_h3", "minimax_h3_flash"))
@pytest.mark.parametrize(
    "media",
    (
        {"pictures": [{}, {}, {}]},
        {"references": [{"kind": "picture"}] * 3},
        {"references": [{"kind": "picture"}] * 2, "pictures": [{}]},
    ),
    ids=("legacy", "typed", "mixed"),
)
def test_h3_admission_marks_three_pictures_past_the_measured_limit_unmeasured(backend, media):
    admission = admission_for(lambda: (64 * GIB, 64 * GIB))
    request = {"kind": "video", "backend": backend, "width": 1280, "height": 704, "num_frames": 158, **media}

    admission(request)
    assert admission.coverage(request) == "unmeasured"


def test_h3_admission_refuses_its_largest_clip_on_an_idle_mac_and_takes_a_shorter_one():
    # An idle 64 GiB Mac reported 87% free before the measured runs.
    admission = admission_for(lambda: (64 * GIB, int(0.87 * 64 * GIB)))
    request = {"kind": "video", "backend": "minimax_h3", "width": 1280, "height": 704}

    with pytest.raises(InsufficientMemory, match=r"49\.6 GiB"):
        admission({**request, "num_frames": 175})
    assert admission({**request, "num_frames": 124}) is None


@pytest.mark.parametrize("loras", ([{"id": "lora", "strength": 0.7}], '[{"id": "lora", "strength": 0.7}]'))
@pytest.mark.parametrize(("width", "height", "num_frames"), ((512, 288, 73), (1024, 576, 175), (576, 1024, 175)))
def test_h3_adds_the_measured_lora_figure_to_clips_up_to_the_smaller_run(width, height, num_frames, loras):
    assert h3(width=width, height=height, num_frames=num_frames, loras=loras) == pytest.approx(35.6 + 2.5)


def test_h3_fast_mode_keeps_the_figure_of_the_base_schedule():
    # Four forwards on the same weights peaked at the same 29.2 GiB worker footprint as eight.
    for size in ({"width": 1024, "height": 576, "num_frames": 124}, {"width": 1280, "height": 704, "num_frames": 73}):
        assert h3(**size, fast_mode=True) == pytest.approx(h3(**size))


def test_h3_grows_the_lora_figure_with_the_rows():
    # 52 latent frames of 40 x 22 rows, against 52 x 32 x 18 in the measured run.
    expected = 49.6 + 2.5 * 880 / 576

    assert h3(width=1280, height=704, num_frames=175, loras=[{"id": "lora"}]) == pytest.approx(expected)


def test_h3_admission_takes_one_lora_on_the_measured_clip_and_refuses_it_on_the_largest():
    admission = admission_for(lambda: (64 * GIB, int(0.87 * 64 * GIB)))
    request = {"kind": "video", "backend": "minimax_h3", "num_frames": 175, "loras": [{"id": "lora"}]}

    assert admission({**request, "width": 1024, "height": 576}) is None
    with pytest.raises(InsufficientMemory, match=r"53\.4 GiB"):
        admission({**request, "width": 1280, "height": 704})


@pytest.mark.parametrize(
    "changes",
    (
        {"mode": "remix"},
        {"loras": [{"id": "lora"}, {"id": "other"}]},
        {"loras": "not json"},
        {"loras": {"id": "lora"}},
        {"references": "still"},
        {"width": None},
        {"height": "bad"},
        {"num_frames": 0},
        {"width": 512, "height": 288, "num_frames": 192},
        {"num_frames": 74},
        {"width": 1312},
        {"width": 288, "height": 1312},
        {"num_frames": 175, "references": [{"frame_index": 0}]},
    ),
)
def test_h3_fails_closed_for_unmeasured_modes_and_inputs(changes):
    request = {"width": 1280, "height": 704, "num_frames": 124, **changes}

    assert h3(**request) is None


def test_h3_charges_an_extend_of_unknown_size_its_largest_measured_reading_as_a_bound():
    # The request names no size: the studio reads it from the source clip.
    peak = h3(mode="extend", num_frames=73, source={"name": "clip.mp4", "data": "AAAA"})

    assert isinstance(peak, Bounded) and peak == 41.6


@pytest.mark.parametrize(
    ("mode", "size", "frames", "figure"),
    (
        ("extend", (512, 288), 73, 40.7),
        ("extend", (512, 288), 145, 40.7),
        ("extend", (768, 448), 73, 40.9),
        ("extend", (1280, 704), 73, 41.6),
        ("extend", (704, 1280), 73, 41.6),
        ("video_to_audio", (512, 288), 73, 41.2),
        ("video_to_audio", (512, 288), 124, 41.6),
        ("video_to_audio", (768, 448), 73, 42.5),
        ("video_to_audio", (1280, 704), 73, 44.6),
        ("video_to_audio", (1280, 704), 124, 47.2),
    ),
)
def test_h3_reads_a_source_run_of_known_size_off_its_measured_rows(mode, size, frames, figure):
    width, height = size
    sized = {"source_width": width, "source_height": height, "source_frames": frames}
    peak = h3(mode=mode, num_frames=73 if mode == "extend" else None, **sized)

    assert type(peak) is float and peak == pytest.approx(figure)


def test_h3_reads_a_source_size_between_or_under_runs_as_a_bound():
    # 1024 x 576 sits between the 768 x 448 and 1280 x 704 runs; 256 x 256 under the smallest.
    between = h3(mode="extend", num_frames=73, source_width=1024, source_height=576)
    under = h3(mode="video_to_audio", source_width=256, source_height=256, source_frames=73)

    assert isinstance(between, Bounded) and 40.9 < between < 41.6
    assert isinstance(under, Bounded) and under == 41.2


@pytest.mark.parametrize(
    "request_",
    (
        {"mode": "video_to_audio", "source_frames": 145, "source_width": 1280, "source_height": 704},
        {"mode": "extend", "num_frames": 124},
        {"mode": "extend"},
    ),
    ids=("score-145", "extend-124", "extend-no-length"),
)
def test_h3_names_no_figure_for_a_source_run_past_its_measured_rows(request_):
    # Every extend added 73 frames, and no video to audio ran a source past 124 frames.
    assert h3(**request_) is None


def test_h3_charges_a_video_to_audio_of_unknown_length_the_longest_run_as_a_bound():
    # An unknown source takes the largest canvas and the longest source the mode accepts.
    peak = h3(mode="video_to_audio")

    assert isinstance(peak, Bounded) and peak == 47.2


EDIT = {"mode": "edit", "width": 512, "height": 288, "num_frames": 73, "source": {"data": "AAAA"}}
EDIT_SOURCE = {"source_width": 512, "source_height": 288, "source_frames": 73}
PICTURE = {"kind": "picture", "data": "p", "width": 1024, "height": 576}


@pytest.mark.parametrize(("pictures", "figure"), ((0, 41.2), (1, 46.4), (9, 46.9)))
def test_h3_reads_each_calibration_edit_off_its_own_point(pictures, figure):
    peak = h3(**EDIT, **EDIT_SOURCE, references=[PICTURE] * pictures)

    assert type(peak) is float and peak == figure


def test_h3_an_edit_with_a_picture_never_reads_under_the_first_pictures_step():
    # A smaller edit with one picture has fewer rows than the bare 512 x 288 edit's point plus one
    # picture; a line from the bare edit would price it near 41 GiB, under the 46.4 one picture took.
    small = {**EDIT, "width": 448, "height": 256}
    peak = h3(**small, source_width=448, source_height=256, source_frames=73, references=[PICTURE])

    assert isinstance(peak, Bounded) and peak == 46.4


def test_h3_an_edit_past_its_runs_names_no_figure():
    assert h3(**{**EDIT, "width": 1280, "height": 704}, source_width=1280, source_height=704) is None
    assert h3(**EDIT, **EDIT_SOURCE, references=[PICTURE] * 10) is None


@pytest.mark.parametrize(
    "media",
    (
        {"references": [{"kind": "video", "data": "c"}]},
        {"references": [{"kind": "video", "data": "c", "width": 512, "height": 288, "seconds": 1.0}]},
        {"references": [{"kind": "picture"}, {"kind": "audio", "data": "s"}]},
        {"audio": {"data": "t", "role": "reference"}},
    ),
    ids=("clip", "small-clip", "sound", "reference-track"),
)
def test_h3_never_charges_a_clip_or_a_sound_the_text_figure(media):
    # The keyframe path used to count each of these as one more latent frame.
    request = {"width": 512, "height": 288, "num_frames": 73}

    assert h3(**request) == pytest.approx(35.6)
    assert h3(**request, **media) is None


class EveryRowMeasured(PeakLine):
    """A line that reads every row it covers as measured, so a test sees only the estimator's
    own bound: the one an unknown size or length adds."""

    def at(self, rows):
        figure = super().at(rows)
        return None if figure is None else float(figure)


def test_h3_reads_a_clip_on_its_own_line_once_one_is_measured(monkeypatch):
    line = EveryRowMeasured(((1, 40.0), (100_000, 50.0)))
    monkeypatch.setattr(memory_estimate, "MEDIA_LINE", line)
    request = {"width": 512, "height": 288, "num_frames": 73}
    sized = {"kind": "video", "data": "c", "width": 512, "height": 288, "seconds": 2.0, "with_sound": True}

    unknown = h3(**request, references=[{"kind": "video", "data": "c"}])
    known = h3(**request, references=[sized])
    media = request_media({"references": [sized]}, "drive")
    assert media is not None
    expected = line.at(memory_estimate.generate_cost(512, 288, 73, media).rows)

    assert isinstance(unknown, Bounded) and unknown > known
    assert not isinstance(known, Bounded) and known == pytest.approx(expected)
    assert h3(**request, references=[sized], loras=[{"id": "lora"}]) is None


def test_h3_edit_of_an_unknown_source_is_a_bound_on_its_line(monkeypatch):
    request = {"mode": "edit", "width": 512, "height": 288, "num_frames": 73, "source": {"data": "AAAA"}}
    assert h3(**request) is None

    monkeypatch.setattr(memory_estimate, "EDIT_LINE", EveryRowMeasured(((1, 40.0), (100_000, 50.0))))
    unknown = h3(**request)
    known = h3(**request, source_width=512, source_height=288, source_frames=73, source_has_audio=False)
    with_sound = h3(**request, source_width=512, source_height=288, source_frames=73)
    assert isinstance(unknown, Bounded) and not isinstance(known, Bounded)
    assert known < with_sound <= unknown
    assert h3(**request, loras=[{"id": "remake"}]) is None
    assert h3(**{**request, "width": None}) is None


def test_h3_flash_charges_the_base_figure_as_a_bound():
    for request in ({"width": 512, "height": 288, "num_frames": 73}, {"mode": "extend", "num_frames": 73}):
        base = h3(**request)
        flash = estimate("video", "minimax_h3_flash", **request)
        assert isinstance(flash, Bounded) and flash == base
    assert estimate("video", "minimax_h3_flash", mode="edit") is None


SOURCE_REQUESTS = (
    {"mode": "extend", "num_frames": 73},
    {"mode": "video_to_audio", "source_frames": 73},
    {"mode": "video_to_audio", "source_frames": 124},
)


@pytest.mark.parametrize("request_", SOURCE_REQUESTS, ids=("extend", "v2a73", "v2a124"))
@pytest.mark.parametrize("size", ((1920, 1080), (3840, 2160), (1080, 1920)))
def test_h3_reads_a_large_source_on_the_canvas_the_engine_reads_it_on_not_none(request_, size):
    """A 1080p or a 4K source runs scaled onto the grid within the largest shape's pixels: 1248 x
    704 for 16:9. Read as its own size, the run named no figure and went unchecked at Run."""
    from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.capabilities import CAPABILITIES

    canvas = CAPABILITIES.source_canvas(*size)
    decoded = h3(**request_, source_width=size[0], source_height=size[1])
    on_canvas = h3(**request_, source_width=canvas[0], source_height=canvas[1])

    assert on_canvas is not None and decoded is not None and decoded == on_canvas
    planned = h3(**request_)
    assert planned is None or planned >= decoded


def test_h3_a_source_plan_never_reads_under_any_canvas_the_engine_takes():
    from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.capabilities import CAPABILITIES

    sides = range(CAPABILITIES.min_dimension, CAPABILITIES.max_dimension + 1, CAPABILITIES.dimension_step)
    most = max(shape.width * shape.height for shape in CAPABILITIES.shapes)
    for request_ in SOURCE_REQUESTS:
        planned = h3(**request_)
        for width, height in ((wide, tall) for wide in sides for tall in sides if wide * tall <= most):
            decoded = h3(**request_, source_width=width, source_height=height)
            if decoded is None:
                assert planned is None, (request_, width, height)
            else:
                assert planned is None or planned >= decoded, (request_, width, height)


def test_h3_a_source_too_small_for_the_run_is_priced_on_its_own_size():
    assert h3(mode="extend", num_frames=73, source_width=100, source_height=100) == 40.7


# A track sent without a role. Generate makes it a reference (decision D3), and no Generate with a
# reference track was measured, so the estimate names no figure, as for a track named a reference.
ROLELESS = {"width": 1024, "height": 1024, "num_frames": 73, "references": [{"kind": "picture"}]}
TRACK = {"data": "track", "seconds": 4.0}


def test_h3_prices_a_track_without_a_role_in_the_role_the_run_gives_it():
    assert h3(**ROLELESS, audio={**TRACK, "role": "drive"}) == pytest.approx(35.6)
    assert h3(**ROLELESS, audio={**TRACK, "role": "reference"}) is None
    assert h3(**ROLELESS, audio=TRACK) is None
    assert h3(**ROLELESS, has_audio=True) is None


def test_h3_flash_without_its_picture_pack_prices_a_track_without_a_role_as_the_soundtrack():
    from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.capabilities import flash_capabilities

    request = {"width": 512, "height": 288, "num_frames": 73, "audio": TRACK}

    without_pack = memory_estimate.flash_estimate_peak_gib(request, capabilities=flash_capabilities(False))
    with_pack = memory_estimate.flash_estimate_peak_gib(request, capabilities=flash_capabilities(True))

    assert isinstance(without_pack, Bounded) and without_pack == pytest.approx(35.6)
    assert with_pack is None


def test_h3_prices_a_track_without_a_role_as_the_soundtrack_under_a_lora_that_takes_no_pictures():
    from studio.l1_entities.lora import Lora
    from studio.l3_interface_adapters.gateways.lora_files import LoraFile, LoraFiles
    from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.capabilities import CAPABILITIES
    from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.construction import offer

    style = Lora("style", "Style", modes=("generate",), pictures=False)
    record = offer(LoraFiles((LoraFile(style, "style.safetensors"),), max_loras=1), CAPABILITIES)
    request = {"width": 512, "height": 288, "num_frames": 73, "audio": TRACK}

    picked = memory_estimate.estimate_peak_gib({**request, "loras": [{"id": "style"}]}, capabilities=record)
    driven = memory_estimate.estimate_peak_gib(
        {**request, "audio": {**TRACK, "role": "drive"}, "loras": [{"id": "style"}]}, capabilities=record
    )

    assert picked is not None and picked == pytest.approx(driven)
    assert memory_estimate.estimate_peak_gib(request, capabilities=record) is None


def test_the_entries_price_a_track_on_the_record_they_serve(tmp_path, monkeypatch):
    from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3 import construction
    from studio.l4_frameworks_and_drivers.config import Config

    config = Config("", (), "", (), {"minimax_h3": {"model_dir": str(tmp_path)}})
    request = {"width": 512, "height": 288, "num_frames": 73, "audio": TRACK}

    assert construction.memory_estimator(config)(request) is None
    assert construction.flash_memory_estimator(config)(request) == pytest.approx(35.6)
    monkeypatch.setattr(construction, "weights_ready", lambda models, pack: True)
    assert construction.flash_memory_estimator(config)(request) is None
