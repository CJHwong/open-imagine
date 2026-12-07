import pytest

from studio.l1_entities.video_job import VideoJob, VideoResult
from studio.l3_interface_adapters.gateways.video.mlx.ltx_2_5.ltx25_backend_gateway import (
    Ltx25BackendGateway,
)
from studio.l3_interface_adapters.gateways.video.shared.capabilities import ltx25_mlx_capabilities


class FakeRunner:
    def __init__(self):
        self.calls = []

    def run(self, job, progress=None, cancelled=None):
        self.calls.append((job, progress, cancelled))
        return VideoResult(b"mp4", job.width, job.height, job.num_frames, job.frame_rate, job.seed)


def test_the_gateway_hands_the_job_to_its_runner_and_reports_the_capabilities():
    capabilities = ltx25_mlx_capabilities()
    runner = FakeRunner()
    gateway = Ltx25BackendGateway(runner)
    job = VideoJob("a cat", 384, 384, 121, 24, 7)

    def progress(step, total, phase):
        return None

    def cancelled():
        return False

    result = gateway.run(job, progress, cancelled)

    assert gateway.capabilities() == capabilities
    assert runner.calls == [(job, progress, cancelled)]
    assert result.mp4 == b"mp4"
    assert result.seed == 7


def test_release_does_nothing_because_the_process_owns_the_weights():
    gateway = Ltx25BackendGateway(FakeRunner())

    assert gateway.release() is None


def test_the_gateway_accepts_a_run_without_progress_or_cancel():
    runner = FakeRunner()
    gateway = Ltx25BackendGateway(runner)
    job = VideoJob("a cat", 384, 384, 121, 24, 7)

    gateway.run(job)

    assert runner.calls[0][0] is job
    assert runner.calls[0][1] is None
    assert runner.calls[0][2] is None


def test_the_gateway_capabilities_come_before_any_run():
    gateway = Ltx25BackendGateway(pytest.fail)

    assert gateway.capabilities().backend_id == "ltx_2_5"


def test_the_gateway_hands_the_whole_batch_to_the_runner():
    from unittest.mock import Mock

    runner = Mock()
    runner.run_batch.return_value = ["retained"]
    gateway = Ltx25BackendGateway(runner)
    jobs = [VideoJob("cat", 384, 384, 9, 24, 7)]
    completed, started, progress, cancelled = (Mock() for _ in range(4))
    assert gateway.run_batch(jobs, completed, started, progress, cancelled) == ["retained"]
    runner.run_batch.assert_called_once_with(jobs, completed, started, progress, cancelled)


def test_a_prepare_hands_the_engine_build_to_the_runner():
    calls = []

    class PreparingRunner(FakeRunner):
        def prepare(self):
            calls.append("prepared")

    runner = PreparingRunner()

    Ltx25BackendGateway(runner).prepare()

    assert calls == ["prepared"]


def test_the_gateway_refuses_a_clip_whose_fitted_peak_passes_what_a_64_gib_mac_holds():
    from studio.l1_entities.errors import InvalidJob

    runner = FakeRunner()
    gateway = Ltx25BackendGateway(runner)
    job = VideoJob("a cat", 1920, 1088, 361, 24, 7)

    with pytest.raises(InvalidJob, match=r"66\.5 GiB.*56 GiB"):
        gateway.run(job)
    with pytest.raises(InvalidJob, match=r"66\.5 GiB"):
        gateway.run_batch([VideoJob("a cat", 384, 384, 25, 24, 7), job], None, None, None, None)
    assert runner.calls == []


def test_the_gateway_runs_a_clip_the_line_puts_under_the_ceiling():
    runner = FakeRunner()
    job = VideoJob("a cat", 1920, 1088, 241, 24, 7)

    Ltx25BackendGateway(runner).run(job)

    assert runner.calls[0][0] is job


def test_an_edit_keeps_its_own_figures_and_is_not_refused_by_the_generate_line():
    from studio.l1_entities.video_job import VideoEdit

    runner = FakeRunner()
    edit = VideoEdit("layout-to-render", 1.0, "layout.safetensors", b"clip", "clip.mp4")
    job = VideoJob("a cat", 1920, 1088, 361, 24, 7, edit=edit)

    Ltx25BackendGateway(runner).run(job)

    assert runner.calls[0][0] is job


def test_the_gateway_refuses_a_clip_drawn_against_a_track_on_the_track_line():
    from studio.l1_entities.errors import InvalidJob
    from studio.l1_entities.video_job import VideoAudio

    runner = FakeRunner()
    job = VideoJob("a cat", 1920, 1088, 121, 24, 7, audio=VideoAudio(b"wav", "voice.wav"))

    with pytest.raises(InvalidJob, match=r"59\.8 GiB"):
        Ltx25BackendGateway(runner).run(job)
    assert runner.calls == []


def test_the_gateway_counts_the_measured_keyframe_share_before_it_refuses():
    from studio.l1_entities.errors import InvalidJob
    from studio.l1_entities.video_job import VideoReference

    runner = FakeRunner()
    keyframe = VideoReference("key.png", b"png", 0, 1.0)
    # 1920x1088x265 reads 55.2 GiB on its own and 63.2 with the 8 GiB a keyframe adds.
    Ltx25BackendGateway(runner).run(VideoJob("a cat", 1920, 1088, 265, 24, 7))
    with pytest.raises(InvalidJob, match=r"63\.2 GiB"):
        Ltx25BackendGateway(runner).run(VideoJob("a cat", 1920, 1088, 265, 24, 7, references=(keyframe,)))
    assert len(runner.calls) == 1
