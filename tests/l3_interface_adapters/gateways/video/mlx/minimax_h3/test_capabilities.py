from studio.l1_entities.video_estimate import estimate_clip
from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.capabilities import (
    BASE_FORWARDS,
    CAPABILITIES,
    FAST_FORWARDS,
)

# The text runs measured for the Base estimate: width, height, frames, Fast mode, seconds.
# The fit took every run but 768 x 448 at 175 frames, which it never saw.
BASE_RUNS = (
    (512, 288, 73, False, 78.0),
    (512, 512, 124, False, 239.6),
    (768, 448, 124, False, 323.4),
    (768, 448, 175, False, 517.0),
    (1024, 576, 124, False, 699.8),
    (1024, 576, 175, False, 1172.45),
    (512, 288, 73, True, 51.8),
    (768, 448, 124, True, 177.1),
    (1024, 576, 124, True, 369.6),
)


def test_the_base_plan_stays_within_seven_percent_of_each_measured_run_and_the_held_out_one():
    for width, height, frames, fast, measured in BASE_RUNS:
        figure = estimate_clip(CAPABILITIES.estimate, width, height, frames, fast_mode=fast)

        assert figure.steps == (FAST_FORWARDS if fast else BASE_FORWARDS)
        assert figure.total_seconds is not None
        assert abs(figure.total_seconds - measured) / measured < 0.07, (width, height, frames, fast, figure)


def test_a_plan_names_the_first_picture_after_two_keyframes_as_picture_3():
    """The gateway sends the pictures after the keyframes, which the prompt numbers first."""
    from studio.l3_interface_adapters.controllers.video_controller import plan_request

    body = {"width": 512, "height": 288, "num_frames": 73, "frame_rate": 24, "reference_count": 2, "picture_count": 1}

    labels = plan_request(body, CAPABILITIES.backend_id, CAPABILITIES).reference_labels

    assert [(one.kind, one.labels) for one in labels] == [
        ("keyframe", ("<Picture 1>",)),
        ("keyframe", ("<Picture 2>",)),
        ("picture", ("<Picture 3>",)),
    ]
