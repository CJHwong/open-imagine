from dataclasses import replace

from studio.l1_entities.video_estimate import run_seconds
from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.capabilities import BASE_ESTIMATE

# The text runs measured for BASE_ESTIMATE: width, height, frames, forwards, measured seconds.
# The fit took every run but 768 x 448 at 175 frames, which it never saw.
BASE_RUNS = (
    (512, 288, 73, 8, 78.0),
    (512, 512, 124, 8, 239.6),
    (768, 448, 124, 8, 323.4),
    (768, 448, 175, 8, 517.0),
    (1024, 576, 124, 8, 699.8),
    (512, 288, 73, 4, 51.8),
    (768, 448, 124, 4, 177.1),
    (1024, 576, 124, 4, 369.6),
)


def test_the_base_estimate_stays_within_seven_percent_of_each_measured_run_and_the_held_out_one():
    for width, height, frames, forwards, measured in BASE_RUNS:
        model = replace(BASE_ESTIMATE, forwards=forwards)
        figure = run_seconds(model, width, height, frames) + model.fixed_seconds

        assert abs(figure - measured) / measured < 0.07, (width, height, frames, forwards, figure)
