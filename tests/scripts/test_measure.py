"""CPU-only checks for the parity harness: a fake studio answers, the runner records.

The harness is what a performance conclusion rests on, so its own claims get tests: the
peak it prints, the campaign it reuses, the deadline it enforces, and the report that has
to say when two figures came from different campaigns.
"""

import base64
import ctypes
import importlib.util
import json
import sys
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

MEASURE = Path(__file__).parents[2] / "scripts" / "measure"


def load(name):
    spec = importlib.util.spec_from_file_location(name, MEASURE / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


run_matrix = load("run_matrix")
report = load("report")
build_assets = load("build_assets")


class Studio:
    """A studio that answers the routes the runner uses, and does nothing real."""

    def __init__(self, running_seconds=0.0, final="succeeded"):
        self.running_seconds = running_seconds
        self.final = final
        self.accepted_at = None
        self.submissions = 0
        self.cancels = 0
        self.result_reads = 0
        self.payloads = []
        self.base = ""
        self.known = True
        self.result_failures = 0
        self.bodies = []
        self.build = {}

    def forget(self):
        """What a restart does: the operation it accepted is no longer anywhere."""
        self.known = False

    def status(self):
        if self.accepted_at is not None and time.time() - self.accepted_at < self.running_seconds:
            return "running"
        return self.final

    @property
    def running(self):
        return self.status() == "running"


def handler_for(studio):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args) -> None:
            """Nothing here belongs on the terminal."""

        def _send(self, document, status=200):
            body = b"" if document is None else json.dumps(document).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            length = int(self.headers.get("Content-Length") or 0)
            document = json.loads(self.rfile.read(length) or b"{}")
            if self.path == "/api/v1/operations":
                studio.submissions += 1
                studio.accepted_at = time.time()
                studio.payloads.append(document)
                studio.known = True
                self._send({"id": "op-1"}, 201)
            elif self.path.endswith("/cancel"):
                studio.cancels += 1
                self._send(None, 204)
            else:
                self._send({"error": "no route"}, 404)

        def do_GET(self):
            if not studio.known:
                self._send({"error": "The operation expired or does not exist."}, 404)
            elif self.path == "/api/v1/operations/op-1":
                self._send({"status": studio.status(), "error": None})
            elif self.path == "/api/v1/operations/op-1/result":
                studio.result_reads += 1
                if studio.result_failures:
                    studio.result_failures -= 1
                    self._send({"error": "the result is not ready"}, 500)
                    return
                body = studio.bodies.pop(0) if studio.bodies else b"bytes"
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif self.path == "/api/v1/state":
                self._send({"studio": {"build": studio.build}})
            else:
                self._send({"error": "no route"}, 404)

    return Handler


@contextmanager
def served(**options):
    studio = Studio(**options)
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler_for(studio))
    studio.base = f"http://127.0.0.1:{server.server_address[1]}"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield studio
    finally:
        server.shutdown()
        server.server_close()


def one_case(case_id="case/one", kind="image"):
    return {"id": case_id, "kind": kind, "machines": {"mlx": {"prompt": "pear"}, "cuda": {"prompt": "pear"}}}


@pytest.fixture
def work(tmp_path):
    (tmp_path / "assets").mkdir()
    return tmp_path


def run(studio, work, case, monkeypatch, deadline=5.0, machine="mlx", force=False, out=None):
    monkeypatch.setattr(run_matrix, "POLL_SECONDS", 0.01)
    return run_matrix.run_case(
        studio.base,
        case,
        machine,
        run_matrix.fingerprint(case, {"machine": machine}),
        work / "assets",
        {},
        work,
        out or work / f"results-{machine}.jsonl",
        deadline,
        force,
    )


def test_the_peak_memory_sample_sees_a_drop_that_ends_before_the_result(work, monkeypatch):
    """The figure is the lowest sample during the run, not the difference between the two
    ends of it. A job that allocates and frees inside itself shows nothing at its ends."""
    monkeypatch.setattr(run_matrix, "memory_free_gib", lambda: 40.0 if studio.running else 100.0)
    with served(running_seconds=0.5) as studio:
        record = run(studio, work, one_case(), monkeypatch)

    assert record["status"] == "succeeded"
    assert record["free_start_gib"] == 100.0
    assert record["free_min_gib"] == 40.0
    assert record["peak_drop_gib"] == 60.0
    assert record["free_end_gib"] == 100.0


def test_a_finished_operation_is_fetched_again_without_being_generated_again(work, monkeypatch):
    """A download that failed after a successful run costs a download, not another run."""
    with served() as studio:
        first = run(studio, work, one_case(), monkeypatch)
        assert first["status"] == "succeeded" and studio.submissions == 1

        again = run(studio, work, one_case(), monkeypatch)

    assert again["status"] == "succeeded"
    assert studio.submissions == 1
    assert studio.result_reads == 2


def test_a_checkpoint_the_studio_forgot_is_submitted_again(work, monkeypatch):
    """A restart drops the in-memory operation. Polling it cannot end, and the case must
    run again rather than be lost to a 404."""
    with served() as studio:
        assert run(studio, work, one_case(), monkeypatch)["status"] == "succeeded"
        studio.forget()

        again = run(studio, work, one_case(), monkeypatch)

    assert again["status"] == "succeeded"
    assert studio.submissions == 2


def test_force_runs_the_case_again_instead_of_reusing_its_operation(work, monkeypatch):
    """A forced repeat is a new request. Reusing the checkpoint would report the old one
    as if it were this run's, which reads as zero seconds."""
    with served() as studio:
        assert run(studio, work, one_case(), monkeypatch)["status"] == "succeeded"

        again = run(studio, work, one_case(), monkeypatch, force=True)

    assert again["status"] == "succeeded"
    assert studio.submissions == 2


def test_a_warm_pass_into_its_own_results_file_runs_the_case_again(work, monkeypatch):
    """A warm pass repeats a cold case under the same id and fingerprint. Resuming the cold
    operation would file the cold run's figures as the warm row."""
    with served() as studio:
        cold = run(studio, work, one_case(), monkeypatch)
        warm = run(studio, work, one_case(), monkeypatch, out=work / "warm-mlx.jsonl")

    assert cold["status"] == warm["status"] == "succeeded"
    assert studio.submissions == 2


def test_a_resumed_operation_older_than_the_deadline_is_read_not_timed_out(work, monkeypatch):
    """The checkpoint names an operation that finished long ago. Its status is the answer,
    and judging the deadline first recorded it as a timeout of zero seconds."""
    with served() as studio:
        assert run(studio, work, one_case(), monkeypatch)["status"] == "succeeded"
        path = run_matrix.checkpoint_path(work, "mlx", "case/one", work / "results-mlx.jsonl")
        path.write_text(json.dumps({**json.loads(path.read_text()), "accepted_at": time.time() - 3600}))

        again = run(studio, work, one_case(), monkeypatch, deadline=5.0)

    assert again["status"] == "succeeded"
    assert studio.submissions == 1


def test_only_another_results_file_moves_the_checkpoint_folder(work):
    """A campaign already running keeps resuming from the folder it wrote."""
    default = run_matrix.checkpoint_path(work, "mlx", "a", work / "results-mlx.jsonl")
    assert default == run_matrix.checkpoint_path(work, "mlx", "a")
    assert default.parent.name == "phases-mlx"
    assert run_matrix.checkpoint_path(work, "mlx", "a", work / "warm-mlx.jsonl").parent.name == "phases-mlx-warm-mlx"


def test_a_case_that_never_ends_is_recorded_as_a_timeout_and_cancelled(work, monkeypatch):
    with served(running_seconds=600.0) as studio:
        record = run(studio, work, one_case(), monkeypatch, deadline=0.2)

    assert record["status"] == "timeout"
    assert "cancel requested=True" in record["error"]
    assert studio.cancels == 1


def test_two_ids_that_read_alike_write_different_files(work, monkeypatch):
    with served() as studio:
        first = run(studio, work, one_case("a/b"), monkeypatch)
        second = run(studio, work, one_case("a_b"), monkeypatch)

    assert first["file"] != second["file"]
    assert (work / first["file"]).is_file() and (work / second["file"]).is_file()


def test_a_result_from_another_commit_is_not_reused(work, monkeypatch):
    """A model change is not a new case, it is a new campaign. The old figure stays put."""
    case = one_case()
    before = run_matrix.campaign_manifest("mlx", {})
    after = {**before, "git": "0000000"}
    assert run_matrix.fingerprint(case, before) != run_matrix.fingerprint(case, after)

    with served() as studio:
        row = run(studio, work, case, monkeypatch)
    out = work / "results-mlx.jsonl"
    out.write_text(json.dumps({**row, "fingerprint": run_matrix.fingerprint(case, before)}) + "\n")

    assert run_matrix.done(out, {case["id"]: run_matrix.fingerprint(case, before)}, work) == {case["id"]}
    assert run_matrix.done(out, {case["id"]: run_matrix.fingerprint(case, after)}, work) == set()


def test_a_success_whose_artifact_is_gone_is_not_reused(work, monkeypatch):
    """A results file copied between machines can travel without its media, and a run
    that trusted the row would report a campaign nobody can look at."""
    case = one_case()
    with served() as studio:
        row = run(studio, work, case, monkeypatch)
    out = work / "results-mlx.jsonl"
    out.write_text(json.dumps(row) + "\n")
    fingerprints = {case["id"]: row["fingerprint"]}
    assert run_matrix.done(out, fingerprints, work) == {case["id"]}

    (work / row["file"]).unlink()

    assert run_matrix.done(out, fingerprints, work) == set()


def test_a_success_whose_artifact_changed_is_not_reused(work, monkeypatch):
    case = one_case()
    with served() as studio:
        row = run(studio, work, case, monkeypatch)
    out = work / "results-mlx.jsonl"
    out.write_text(json.dumps(row) + "\n")
    (work / row["file"]).write_bytes(b"trunc")

    assert run_matrix.done(out, {case["id"]: row["fingerprint"]}, work) == set()


def test_a_saved_image_is_checked_through_its_json_wrapper(work):
    """The row hashes the decoded picture. The file holds the JSON that carried it."""
    picture = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + (32).to_bytes(4, "big") + (32).to_bytes(4, "big")
    wrapped = json.dumps({"images": [{"png_base64": base64.b64encode(picture).decode()}]}).encode()
    (work / "results").mkdir()
    (work / "results" / "one.bin").write_bytes(wrapped)
    record = {"file": "results/one.bin", "sha256": run_matrix.sha256(picture), "kind": "image"}

    assert run_matrix.saved(work, record)

    record["sha256"] = "0" * 64
    assert not run_matrix.saved(work, record)


def test_a_failed_download_is_recorded_and_the_next_run_fetches_it(work, monkeypatch):
    """A lost download is not a lost result. The row keeps the operation, so the next run
    collects the bytes instead of spending the GPU again."""
    with served() as studio:
        studio.result_failures = 1
        first = run(studio, work, one_case(), monkeypatch)

        assert first["status"] == "fetch_failed"
        assert "did not arrive" in first["error"]
        assert studio.submissions == 1

        again = run(studio, work, one_case(), monkeypatch)

    assert again["status"] == "succeeded"
    assert studio.submissions == 1
    assert studio.result_reads == 2


def test_an_asset_that_no_longer_matches_its_digest_is_refused(work):
    (work / "assets" / "ref.png").write_bytes(b"changed")
    (work / "assets.sha256").write_text("0  ref.png\n")

    with pytest.raises(SystemExit, match="same bytes"):
        run_matrix.resolve({"$file": "ref.png"}, work / "assets", run_matrix.load_assets(work))


def test_a_case_that_cites_an_unlisted_asset_is_refused(work):
    (work / "assets" / "ref.png").write_bytes(b"bytes")

    assert run_matrix.load_assets(work) == {}
    with pytest.raises(SystemExit, match="no digest"):
        run_matrix.resolve({"$file": "ref.png"}, work / "assets", run_matrix.load_assets(work))


def box(kind: bytes, body: bytes) -> bytes:
    return (len(body) + 8).to_bytes(4, "big") + kind + body


def chunk(kind: bytes, body: bytes) -> bytes:
    """A RIFF chunk: a little-endian size, and a pad byte after an odd body."""
    return kind + len(body).to_bytes(4, "little") + body + (b"\x00" if len(body) % 2 else b"")


def handler_box(handler: bytes) -> bytes:
    # hdlr: version and flags, a pre-defined field, then the handler name.
    return box(b"hdlr", b"\x00" * 8 + handler + b"\x00" * 12)


def one_second_wav() -> bytes:
    """Two channels of 16-bit PCM at 16 kHz: 64,000 bytes of frames make one second."""
    frames = b"\x00" * 64000
    return (
        b"RIFF"
        + (36 + len(frames)).to_bytes(4, "little")
        + b"WAVE"
        + b"fmt "
        + (16).to_bytes(4, "little")
        + (1).to_bytes(2, "little")
        + (2).to_bytes(2, "little")
        + (16000).to_bytes(4, "little")
        + (64000).to_bytes(4, "little")
        + (4).to_bytes(2, "little")
        + (16).to_bytes(2, "little")
        + b"data"
        + len(frames).to_bytes(4, "little")
        + frames
    )


def test_a_result_is_checked_against_what_its_own_bytes_say():
    """A succeeded status says the API answered. These facts say what it answered with."""
    png = (
        b"\x89PNG\r\n\x1a\n"
        + b"\x00\x00\x00\rIHDR"
        + (640).to_bytes(4, "big")
        + (480).to_bytes(4, "big")
        + b"\x00\x00\x00\x00IEND\x00\x00\x00\x00"
    )
    wrapped = json.dumps({"images": [{"png_base64": base64.b64encode(png).decode()}]}).encode()

    facts = run_matrix.output_facts(wrapped, "image")
    assert (facts["width"], facts["height"]) == (640, 480)
    assert facts["bytes"] == len(png)

    spoken = run_matrix.output_facts(one_second_wav(), "voice")
    assert (spoken["sample_rate"], spoken["channels"], spoken["audio_seconds"]) == (16000, 2, 1.0)

    sound = box(b"moov", box(b"trak", box(b"mdia", handler_box(b"soun"))))
    silent = box(b"moov", box(b"trak", box(b"mdia", handler_box(b"vide"))))
    assert run_matrix.output_facts(sound, "video")["audio_track"] is True
    assert run_matrix.output_facts(silent, "video")["audio_track"] is False


def test_a_video_with_no_track_is_not_credited_with_sound_because_the_word_appears():
    """`soun` sits in metadata, in a thumbnail or in a payload. A search for those four
    bytes answered yes to a file with no audio stream at all."""
    payload = box(b"ftyp", b"isom") + box(b"mdat", b"soun")

    assert run_matrix.output_facts(payload, "video")["audio_track"] is False


def test_a_truncated_video_is_not_credited_with_a_track_it_does_not_hold():
    whole = box(b"moov", box(b"trak", box(b"mdia", handler_box(b"soun"))))

    assert run_matrix.output_facts(whole[: len(whole) // 2], "video")["audio_track"] is False


def test_a_wav_with_a_metadata_chunk_before_the_audio_is_read_by_its_chunks():
    """A search for `data` finds the word in a LIST block before the samples, and the
    seconds then come from whatever number follows it."""
    frames = b"\x00" * 32000
    wav = (
        b"RIFF"
        + (0).to_bytes(4, "little")
        + b"WAVE"
        + chunk(b"LIST", b"INFOdata" + (999999).to_bytes(4, "little"))
        + b"fmt "
        + (16).to_bytes(4, "little")
        + (1).to_bytes(2, "little")
        + (1).to_bytes(2, "little")
        + (16000).to_bytes(4, "little")
        + (32000).to_bytes(4, "little")
        + (2).to_bytes(2, "little")
        + (16).to_bytes(2, "little")
        + b"data"
        + len(frames).to_bytes(4, "little")
        + frames
    )

    facts = run_matrix.output_facts(wav, "music")

    assert (facts["sample_rate"], facts["channels"], facts["audio_seconds"]) == (16000, 1, 1.0)


def test_a_truncated_wav_reports_no_seconds_rather_than_the_size_it_claims():
    wav = (
        b"RIFF"
        + (0).to_bytes(4, "little")
        + b"WAVE"
        + b"fmt "
        + (16).to_bytes(4, "little")
        + (1).to_bytes(2, "little")
        + (1).to_bytes(2, "little")
        + (16000).to_bytes(4, "little")
        + (32000).to_bytes(4, "little")
        + (2).to_bytes(2, "little")
        + (16).to_bytes(2, "little")
        + b"data"
        + (64000).to_bytes(4, "little")
    )

    assert run_matrix.output_facts(wav, "voice")["audio_seconds"] == 0


def test_a_truncated_png_reports_no_size():
    head = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + (640).to_bytes(4, "big") + (480).to_bytes(4, "big")

    assert "width" not in run_matrix.output_facts(head, "image")


def test_building_assets_again_over_an_owned_directory_is_refused(tmp_path, monkeypatch):
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets.sha256").write_text("0  ref.png\n")
    monkeypatch.setattr(
        sys, "argv", ["build_assets.py", "--work", str(tmp_path), "--image-backend", "a", "--voice-backend", "b"]
    )

    with pytest.raises(SystemExit, match="copying the directory"):
        build_assets.main()


def test_the_report_does_not_compare_figures_from_two_campaigns():
    record = {"status": "succeeded", "seconds": 12.0, "active": 9.0, "fingerprint": "old"}

    assert report.cell(record, "new") == "other campaign"
    assert report.cell(record, "old") == "9.0"
    assert report.cell({"status": "failed", "seconds": 3.0}, "old") == "failed"
    assert report.cell(None, "old") == "not run"


def test_the_report_says_when_the_machines_differ():
    lines = report.provenance(
        Path("/nowhere"), {"mlx": {"git": "aaa", "assets": {}}, "cuda": {"git": "bbb", "assets": {}}}
    )

    assert any("differ in git" in line for line in lines)
    assert any("no campaign manifest" in line for line in report.provenance(Path("/nowhere"), {"mlx": {}, "cuda": {}}))


def test_a_row_from_another_campaign_is_not_counted_as_coverage(tmp_path, monkeypatch, capsys):
    """The table says `other campaign` and the coverage count has to agree with it, or a
    stale success reads as a finished case."""
    case = {"id": "qwen_image_2_1_turbo/generate/one", "kind": "image", "machines": {"mlx": {}, "cuda": {}}}
    (tmp_path / "matrix.jsonl").write_text(json.dumps(case) + "\n")
    manifest = {"git": "abc", "assets": {}}
    for machine in ("mlx", "cuda"):
        (tmp_path / f"campaign-{machine}.json").write_text(json.dumps(manifest))
    row = {
        "id": case["id"],
        "status": "succeeded",
        "fingerprint": run_matrix.fingerprint(case, manifest),
        "active": 1.0,
    }
    for machine in ("mlx", "cuda"):
        folder = tmp_path / "results" / machine
        folder.mkdir(parents=True)
        (folder / "one.bin").write_bytes(f"{machine} bytes".encode())
        row.update(file=f"results/{machine}/one.bin", sha256=run_matrix.sha256(f"{machine} bytes".encode()))
        (tmp_path / f"results-{machine}.jsonl").write_text(json.dumps(row) + "\n")
    stale = {
        "id": case["id"],
        "status": "succeeded",
        "fingerprint": "old",
        "active": 1.0,
        "file": "results/cuda/one.bin",
        "sha256": run_matrix.sha256(b"cuda bytes"),
    }
    (tmp_path / "results-cuda.jsonl").write_text(json.dumps(stale) + "\n")
    monkeypatch.setattr(sys, "argv", ["report.py", "--work", str(tmp_path)])

    assert report.main() == 0

    printed = capsys.readouterr().out
    assert "0 of 1 cases succeeded on both engines" in printed
    assert "1.0" in printed and "other campaign" in printed


def test_a_stale_or_failed_warm_row_does_not_hide_a_good_cold_row():
    base = {"status": "succeeded", "fingerprint": "now", "active": 3.0}
    warm = {"status": "succeeded", "fingerprint": "now", "active": 2.0}

    assert report.pick(base, warm, "now") is warm
    assert report.pick(base, {"status": "succeeded", "fingerprint": "old"}, "now") is base
    assert report.pick(base, {"status": "failed", "fingerprint": "now"}, "now") is base
    assert report.pick(base, None, "now") is base


def test_the_job_span_starts_when_the_studio_started_the_job():
    """The accept time is when a queued job began waiting. The studio's own timestamps say
    when it began running, and that is the figure two machines compare."""
    assert run_matrix.durations({"started_at": 110.0, "finished_at": 130.0}, 100.0, 131.0) == {
        "queue_wait": 10.0,
        "active": 20.0,
    }
    assert run_matrix.durations({"started_at": 110.0}, 100.0, 131.0) == {"queue_wait": 10.0, "active": 21.0}
    assert run_matrix.durations({"status": "succeeded"}, 100.0, 131.0) == {"active": 31.0}


def offered(workspace, backend_id):
    return {"backend": backend_id, "precision": "fp8" if workspace == "video" else ""}


def test_the_campaign_identity_changes_with_the_models_the_studio_serves():
    case = one_case()
    fast = run_matrix.campaign_manifest(
        "mlx", {}, run_matrix.live_configuration({"studio": {"image": {"backends": [{"id": "a"}]}}}, offered)
    )
    full = run_matrix.campaign_manifest(
        "mlx", {}, run_matrix.live_configuration({"studio": {"image": {"backends": [{"id": "b"}]}}}, offered)
    )

    assert run_matrix.fingerprint(case, fast) != run_matrix.fingerprint(case, full)


def test_the_live_configuration_leaves_out_the_parts_that_move():
    """The active selection and the resident list change as a campaign runs. A fingerprint
    that held either would refuse a campaign its own resume."""
    state = {
        "studio": {
            "image": {"active": "a", "backends": [{"id": "a"}, {"id": "b"}], "capabilities": {"sizes": ["512"]}},
            "memory": {"policy": "boundary", "boundary_gib": 40, "resident": ["a"]},
        }
    }

    live = run_matrix.live_configuration(state, offered)

    assert live["memory_policy"] == "boundary"
    assert live["memory_boundary_gib"] == 40
    assert "resident" not in json.dumps(live)
    assert "active" not in json.dumps(live)
    assert sorted(live["offered"]) == ["image/a", "image/b"]

    moved = json.loads(json.dumps(state))
    moved["studio"]["image"]["active"] = "b"
    assert run_matrix.live_configuration(moved, offered) == live


def test_a_changed_tree_is_not_recorded_as_clean(monkeypatch):
    monkeypatch.setattr(run_matrix.subprocess, "run", Mock(return_value=SimpleNamespace(stdout=" M studio/x.py\n")))

    assert run_matrix.git_dirty() is True


def test_a_tree_whose_state_cannot_be_read_is_not_called_clean(monkeypatch):
    monkeypatch.setattr(run_matrix.subprocess, "run", Mock(side_effect=OSError("no git")))

    assert run_matrix.git_dirty() == "unknown"


def test_a_case_that_throws_stops_its_memory_sampler_and_becomes_a_failed_row(work, monkeypatch):
    stopped = []

    class Sampler:
        def __init__(self, *args, **kwargs):
            pass

        def start(self):
            pass

        def finish(self):
            stopped.append(True)
            return {}

    def explode(*_):
        raise RuntimeError("the studio went away")

    monkeypatch.setattr(run_matrix, "MemorySampler", Sampler)
    monkeypatch.setattr(run_matrix, "_drive", explode)
    with served() as studio:
        record = run(studio, work, one_case(), monkeypatch)

    assert stopped == [True]
    assert record["status"] == "case_failed" and "the studio went away" in record["error"]


def test_a_voice_row_keeps_the_audio_length_beside_the_wall_time(work, monkeypatch):
    """The wall time is written last. Under one key it would replace the clip's length."""

    class Sampler:
        def __init__(self, *args, **kwargs):
            pass

        def start(self):
            pass

        def finish(self):
            return {}

    monkeypatch.setattr(run_matrix, "MemorySampler", Sampler)
    facts = run_matrix.output_facts(one_second_wav(), "voice")
    monkeypatch.setattr(run_matrix, "_drive", lambda *_args, **_kwargs: {"status": "succeeded", **facts})
    with served() as studio:
        record = run(studio, work, one_case(kind="voice"), monkeypatch)

    assert record["audio_seconds"] == 1.0


@pytest.mark.parametrize("value", ["nan", "inf", "-1"])
def test_a_deadline_that_is_not_finite_and_positive_stops_the_run(tmp_path, monkeypatch, value):
    monkeypatch.setattr(
        sys, "argv", ["run_matrix.py", "--machine", "mlx", "--work", str(tmp_path), "--deadline", value]
    )

    with pytest.raises(SystemExit, match="zero or more seconds"):
        run_matrix.main()


def test_a_build_that_dies_leaves_the_old_assets_and_manifest_alone(tmp_path, monkeypatch):
    """Assembling beside the set in use is what makes a failed build cheap: the previous
    fixtures and the manifest that describes them are still there, and nothing else is."""
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "music-10s.wav").write_bytes(b"old")
    (tmp_path / "assets.sha256").write_text("0  music-10s.wav\n")
    before = (tmp_path / "assets.sha256").read_text()

    def half_a_build(_base, _body, name, target, _deadline):
        (target / name).write_bytes(b"new")
        raise SystemExit("stop here")

    monkeypatch.setattr(build_assets, "run", half_a_build)
    monkeypatch.setattr(
        sys,
        "argv",
        ["build_assets.py", "--work", str(tmp_path), "--image-backend", "a", "--voice-backend", "b", "--force"],
    )

    with pytest.raises(SystemExit, match="stop here"):
        build_assets.main()

    assert (tmp_path / "assets" / "music-10s.wav").read_bytes() == b"old"
    assert [one.name for one in (tmp_path / "assets").iterdir()] == ["music-10s.wav"]
    assert (tmp_path / "assets.sha256").read_text() == before


def test_a_build_swaps_in_the_whole_new_set(tmp_path, monkeypatch):
    """The new set replaces the old one only once it is complete, and the manifest that
    names it goes in with it."""
    from PIL import Image

    def fake_run(_base, _body, name, target, _deadline):
        if name == "picture-1024.png":
            Image.new("RGB", (1024, 1024), (10, 20, 30)).save(target / name)
        else:
            (target / name).write_bytes(name.encode())
        return target / name

    monkeypatch.setattr(build_assets, "run", fake_run)
    monkeypatch.setattr(
        sys,
        "argv",
        ["build_assets.py", "--work", str(tmp_path), "--image-backend", "a", "--voice-backend", "b"],
    )

    assert build_assets.main() == 0

    assets = tmp_path / "assets"
    assert (assets / "picture-1024.png").is_file()
    assert (assets / "voice-short.wav").read_bytes() == b"voice-short.wav"
    assert (assets / "scripts.json").is_file()
    assert not (tmp_path / "assets.new").exists()
    listed = (tmp_path / "assets.sha256").read_text().splitlines()
    assert len(listed) == len(list(assets.iterdir()))
    assert all(line.split("  ")[1] in {one.name for one in assets.iterdir()} for line in listed)


def test_a_torn_last_line_keeps_the_rows_before_it(work):
    """The runner appends one line per trial. A process that dies mid-append must not cost
    the campaign every completed row it had."""
    path = work / "results-mlx.jsonl"
    path.write_text(json.dumps({"id": "a"}) + "\n" + json.dumps({"id": "b"}) + "\n" + '{"id": "c"')

    assert [record["id"] for record in run_matrix.rows(path)] == ["a", "b"]


def test_a_bad_line_before_the_end_stops_the_run(work):
    path = work / "results-mlx.jsonl"
    path.write_text(json.dumps({"id": "a"}) + "\n{broken\n" + json.dumps({"id": "c"}) + "\n")

    with pytest.raises(SystemExit, match="is not a record"):
        run_matrix.rows(path)


def test_two_case_ids_that_slug_alike_keep_two_checkpoints(work):
    first = run_matrix.checkpoint_path(work, "mlx", "a/b")
    second = run_matrix.checkpoint_path(work, "mlx", "a_b")

    assert first != second
    assert first.name.startswith("a_b-") and second.name.startswith("a_b-")


def test_a_corrupt_checkpoint_costs_a_rerun_not_the_campaign(work, capsys):
    path = work / "phases-mlx" / "one.json"
    path.parent.mkdir()
    path.write_text("{not json")

    assert run_matrix.read_checkpoint(path, "fp") == {}
    assert "runs again" in capsys.readouterr().out


def test_a_repeat_trial_keeps_both_artifacts(work, monkeypatch):
    """The same case and fingerprint, two runs, two sets of bytes. The second must not
    overwrite the first, or the earlier row points at media it never produced."""
    case = one_case()
    with served() as studio:
        studio.bodies = [b"first", b"second"]
        first = run(studio, work, case, monkeypatch, force=True)
        second = run(studio, work, case, monkeypatch, force=True)

    assert first["file"] != second["file"]
    assert (work / first["file"]).read_bytes() == b"first"
    assert (work / second["file"]).read_bytes() == b"second"
    assert run_matrix.saved(work, first) and run_matrix.saved(work, second)


def report_work(tmp_path, row_overrides=None, warm=None):
    """A work directory the report can read: one image case, one campaign, two machines."""
    case = {"id": "qwen_image_2_1_turbo/generate/one", "kind": "image", "machines": {"mlx": {}, "cuda": {}}}
    (tmp_path / "matrix.jsonl").write_text(json.dumps(case) + "\n")
    manifest = {"git": "abc", "assets": {}}
    for machine in ("mlx", "cuda"):
        (tmp_path / f"campaign-{machine}.json").write_text(json.dumps(manifest))
    expected = run_matrix.fingerprint(case, manifest)
    for machine in ("mlx", "cuda"):
        folder = tmp_path / "results" / machine
        folder.mkdir(parents=True)
        (folder / "one.bin").write_bytes(f"{machine} bytes".encode())
        row = {
            "id": case["id"],
            "status": "succeeded",
            "fingerprint": expected,
            "active": 1.0,
            "file": f"results/{machine}/one.bin",
            "sha256": run_matrix.sha256(f"{machine} bytes".encode()),
        }
        row.update(row_overrides or {})
        (tmp_path / f"results-{machine}.jsonl").write_text(json.dumps(row) + "\n")
        if warm is not None:
            warm_row = {**row, **warm}
            (tmp_path / f"warm-{machine}.jsonl").write_text(json.dumps(warm_row) + "\n")
    return expected


def report_cases(tmp_path, cases, times=None, no_time=None):
    """A work directory with any case list and a successful row for every case.

    A row is written only for a machine the case schedules, which is what a campaign
    produces. `times` names a figure per (machine, case id); `no_time` leaves the time
    fields off, to exercise the report's note for a record that carries none.
    """
    (tmp_path / "matrix.jsonl").write_text("".join(json.dumps(case) + "\n" for case in cases))
    manifest = {"git": "abc", "assets": {}}
    for machine in ("mlx", "cuda"):
        (tmp_path / f"campaign-{machine}.json").write_text(json.dumps(manifest))
    expected = {case["id"]: run_matrix.fingerprint(case, manifest) for case in cases}
    for machine in ("mlx", "cuda"):
        folder = tmp_path / "results" / machine
        folder.mkdir(parents=True)
        lines = []
        for index, case in enumerate(cases):
            if machine not in case.get("machines", {}):
                continue
            body = f"{machine} {case['id']}".encode()
            name = f"{index}.bin"
            (folder / name).write_bytes(body)
            row = {
                "id": case["id"],
                "status": "succeeded",
                "fingerprint": expected[case["id"]],
                "file": f"results/{machine}/{name}",
                "sha256": run_matrix.sha256(body),
            }
            if no_time is None or (machine, case["id"]) not in no_time:
                row["active"] = (times or {}).get((machine, case["id"]), 1.0 + index)
            lines.append(json.dumps(row))
        (tmp_path / f"results-{machine}.jsonl").write_text("\n".join(lines) + "\n")
    return expected


def test_a_case_whose_media_is_gone_is_not_counted_as_coverage(tmp_path, monkeypatch, capsys):
    """The runner will not skip a case whose artifact is missing. The report must not count
    one either, or a copied campaign prints a full table nobody can inspect."""
    report_work(tmp_path)
    monkeypatch.setattr(sys, "argv", ["report.py", "--work", str(tmp_path)])

    assert report.main() == 0
    assert "1 of 1 cases succeeded on both engines with their media" in capsys.readouterr().out

    (tmp_path / "results" / "mlx" / "one.bin").unlink()

    assert report.main() == 0
    printed = capsys.readouterr().out
    assert "0 of 1 cases succeeded on both engines with their media" in printed
    assert "mlx (no media)" in printed
    assert "1 of 1 succeeded by status alone" in printed
    assert "| no media |" in printed


def test_a_failed_warm_trial_is_listed_even_when_the_cold_row_succeeded(tmp_path, monkeypatch, capsys):
    """Survivorship bias hides the trial that went wrong, which is the one worth seeing."""
    report_work(tmp_path, warm={"status": "failed", "error": "the engine stopped"})
    monkeypatch.setattr(sys, "argv", ["report.py", "--work", str(tmp_path)])

    assert report.main() == 0

    printed = capsys.readouterr().out
    assert "warm trials did not succeed" in printed
    assert "the engine stopped" in printed
    assert "1 of 1 cases succeeded on both engines with their media" in printed


def test_strict_reports_a_failed_case_in_its_exit_status(work, monkeypatch):
    (work / "matrix.jsonl").write_text(json.dumps(one_case()) + "\n")
    with served(final="failed") as studio:
        monkeypatch.setattr(
            sys,
            "argv",
            ["run_matrix.py", "--machine", "mlx", "--base", studio.base, "--work", str(work), "--strict"],
        )
        assert run_matrix.main() == 1
    with served(final="failed") as studio:
        monkeypatch.setattr(
            sys,
            "argv",
            ["run_matrix.py", "--machine", "mlx", "--base", studio.base, "--work", str(work)],
        )
        assert run_matrix.main() == 0


def test_a_studio_running_another_commit_is_refused(work, monkeypatch):
    """The runner reads its own checkout. If the studio serves another commit, a figure
    from it would be attributed to code nobody measured."""
    (work / "matrix.jsonl").write_text(json.dumps(one_case()) + "\n")
    monkeypatch.setattr(run_matrix, "git_sha", lambda: "runner-sha")
    with served() as studio:
        studio.build = {"commit": "another-sha", "dirty": False}
        monkeypatch.setattr(
            sys, "argv", ["run_matrix.py", "--machine", "mlx", "--base", studio.base, "--work", str(work)]
        )

        with pytest.raises(SystemExit, match="would be attributed"):
            run_matrix.main()


def test_the_report_names_its_columns(tmp_path, monkeypatch, capsys):
    """Two machines produced the reference page. The runner is generic, so a column can be
    named without editing the script before another machine's campaign is printed."""
    report_work(tmp_path)
    monkeypatch.setattr(
        sys, "argv", ["report.py", "--work", str(tmp_path), "--label", "mlx=MacBook", "--label", "cuda=Spark"]
    )

    report.main()

    assert "| Case | MacBook (s) | Spark (s) |" in capsys.readouterr().out


def test_a_label_that_names_no_machine_is_refused(tmp_path, monkeypatch):
    report_work(tmp_path)
    monkeypatch.setattr(sys, "argv", ["report.py", "--work", str(tmp_path), "--label", "mac=MacBook"])

    with pytest.raises(SystemExit, match="MACHINE=TEXT"):
        report.main()


def test_an_asset_set_left_under_its_old_name_is_put_back(tmp_path):
    """A publish that dies between its two renames leaves the set under `.old`. The next
    build or campaign uses it instead of nothing."""
    assets = tmp_path / "assets"
    previous = tmp_path / "assets.old"
    previous.mkdir()
    (previous / "keep.png").write_bytes(b"bytes")

    build_assets.recover(assets)

    assert (assets / "keep.png").read_bytes() == b"bytes"
    assert not previous.exists()


def test_two_builds_never_share_a_staging_folder(tmp_path, monkeypatch):
    (tmp_path / "assets").mkdir()
    seen = []

    def stop(_base, _body, name, target, _deadline):
        seen.append(target)
        raise SystemExit("stop here")

    monkeypatch.setattr(build_assets, "run", stop)
    for _ in range(2):
        monkeypatch.setattr(
            sys,
            "argv",
            ["build_assets.py", "--work", str(tmp_path), "--image-backend", "a", "--voice-backend", "b", "--force"],
        )
        with pytest.raises(SystemExit, match="stop here"):
            build_assets.main()

    assert seen[0] != seen[1]
    assert all(target.name.startswith("assets.building-") for target in seen)


def test_an_interrupted_line_is_dropped_before_anything_is_appended(work):
    """`rows()` skips a damaged last line, but a record appended after it joins it and
    both are lost. The repair runs once, before the first append of a run."""
    path = work / "results-mlx.jsonl"
    path.write_text(json.dumps({"id": "ok"}) + "\n" + '{"id":"torn"')

    run_matrix.repair_tail(path)

    assert path.read_text() == json.dumps({"id": "ok"}) + "\n"
    run_matrix.repair_tail(path)
    assert path.read_text() == json.dumps({"id": "ok"}) + "\n"


def test_a_torn_tail_then_two_appends_stay_readable(work):
    path = work / "results-mlx.jsonl"
    path.write_text(json.dumps({"id": "ok"}) + "\n" + '{"id":"torn"')
    run_matrix.repair_tail(path)
    with path.open("a") as handle:
        handle.write(json.dumps({"id": "one"}) + "\n")
        handle.write(json.dumps({"id": "two"}) + "\n")

    assert [record["id"] for record in run_matrix.rows(path)] == ["ok", "one", "two"]


def test_reuse_cannot_waive_a_changed_model_configuration(work, monkeypatch):
    case = one_case()
    (work / "matrix.jsonl").write_text(json.dumps(case) + "\n")
    monkeypatch.setattr(run_matrix, "git_sha", lambda: "runner-sha")
    with served() as studio:
        studio.build = {"commit": "runner-sha", "dirty": False}
        monkeypatch.setattr(
            sys,
            "argv",
            ["run_matrix.py", "--machine", "mlx", "--base", studio.base, "--work", str(work), "--reuse-compatible"],
        )
        assert run_matrix.main() == 0
        recorded = json.loads((work / "campaign-mlx.json").read_text())
        # A different live model configuration, with the reuse flag set.
        (work / "campaign-mlx.json").write_text(json.dumps({**recorded, "studio": {**recorded["studio"], "extra": 1}}))

        with pytest.raises(SystemExit, match="reuse-compatible covers only"):
            run_matrix.main()


def test_dirty_trees_are_told_apart_by_their_content(monkeypatch):
    class Answer:
        def __init__(self, stdout):
            self.stdout = stdout

    def git(arguments, **_):
        if arguments[:2] == ["git", "diff"]:
            return Answer(f"diff {monkeypatch.diff_text}")
        return Answer("")

    monkeypatch.setattr(run_matrix.subprocess, "run", git)
    monkeypatch.diff_text = "one"
    first = run_matrix.git_changes()
    monkeypatch.diff_text = "two"

    assert first and run_matrix.git_changes() != first


def test_a_tree_that_cannot_be_read_has_no_change_digest(monkeypatch):
    monkeypatch.setattr(run_matrix.subprocess, "run", Mock(side_effect=OSError("no git")))

    assert run_matrix.git_changes() is None


def report_with_media(tmp_path, monkeypatch, capsys, warm_row, keep_warm=True):
    report_work(tmp_path, warm=warm_row)
    if not keep_warm:
        (tmp_path / "results" / "mlx" / "one.bin").unlink()
    monkeypatch.setattr(sys, "argv", ["report.py", "--work", str(tmp_path)])
    report.main()
    return capsys.readouterr().out


def test_a_warm_row_that_lost_its_media_does_not_replace_a_sound_cold_row(tmp_path, monkeypatch, capsys):
    """The cold row still has the only inspectable output for the case."""
    printed = report_with_media(tmp_path, monkeypatch, capsys, {"status": "succeeded", "file": "results/mlx/gone.bin"})

    assert "| 1.0 |" in printed or "1.0" in printed
    assert "0 of 1 cases succeeded on both engines with their media" not in printed


def test_the_report_names_the_precision_each_backend_was_built_at(tmp_path, monkeypatch, capsys):
    case = {
        "id": "minimax_h3_image/generate/1024",
        "kind": "image",
        "machines": {"mlx": {"backend": "minimax_h3_image"}, "cuda": {}},
    }
    (tmp_path / "matrix.jsonl").write_text(json.dumps(case) + "\n")
    manifest = {
        "git": "abc",
        "assets": {},
        "studio": {"offered": {"image/minimax_h3_image": {"badge": "bf16"}}},
    }
    for machine in ("mlx", "cuda"):
        (tmp_path / f"campaign-{machine}.json").write_text(json.dumps(manifest))
    monkeypatch.setattr(sys, "argv", ["report.py", "--work", str(tmp_path)])

    report.main()

    printed = capsys.readouterr().out
    assert "mlx models: minimax_h3_image bf16" in printed
    assert "compare hardware, not identical weights" in printed


def test_the_report_prints_a_table_for_voice_and_music(tmp_path, monkeypatch, capsys):
    """The coverage list named these cases while the tables skipped them, because the
    group names did not match the id prefixes the manifest writes."""
    voice = "drama3/generate/sentence50"
    music = "yue2/generate/short"
    cases = [
        {"id": voice, "kind": "voice", "machines": {"mlx": {"backend": "drama_3"}, "cuda": {"backend": "drama_3"}}},
        {"id": music, "kind": "music", "machines": {"mlx": {"backend": "yue_2"}, "cuda": {"backend": "yue_2"}}},
    ]
    report_cases(
        tmp_path,
        cases,
        times={("mlx", voice): 2.0, ("cuda", voice): 5.0, ("mlx", music): 3.0, ("cuda", music): 6.0},
    )
    monkeypatch.setattr(sys, "argv", ["report.py", "--work", str(tmp_path)])

    assert report.main() == 0

    printed = capsys.readouterr().out
    assert "### Voice" in printed
    assert f"| `{voice}` | 2.0 | 5.0 |" in printed
    assert "### Music" in printed
    assert f"| `{music}` | 3.0 | 6.0 |" in printed


def test_the_report_groups_h3_rows_by_the_backend_each_machine_ran(tmp_path, monkeypatch, capsys):
    """A boundary case can run one backend on one machine and another on the other. Its
    row belongs with the rows that name the same pair, so a comparison stays within one
    pair of weights."""
    flash = "h3/flash/control"
    base = "h3/base/control"
    labels = "h3/labels"
    cases = [
        {"id": flash, "kind": "video", "machines": {"cuda": {"backend": "minimax_h3_flash"}}},
        {"id": base, "kind": "video", "machines": {"cuda": {"backend": "minimax_h3"}}},
        {
            "id": labels,
            "kind": "video",
            "machines": {"mlx": {"backend": "minimax_h3"}, "cuda": {"backend": "minimax_h3"}},
        },
    ]
    report_cases(tmp_path, cases)
    monkeypatch.setattr(sys, "argv", ["report.py", "--work", str(tmp_path)])

    assert report.main() == 0

    printed = capsys.readouterr().out
    flash_heading = "**M5 Pro**: not offered; **DGX Spark**: `minimax_h3_flash`."
    base_heading = "**M5 Pro**: not offered; **DGX Spark**: `minimax_h3`."
    labels_heading = "**M5 Pro**: `minimax_h3`; **DGX Spark**: `minimax_h3`."
    assert "### H3" in printed
    assert flash_heading in printed and base_heading in printed and labels_heading in printed
    assert printed.index(flash_heading) < printed.index(f"`{flash}`") < printed.index(base_heading)
    assert printed.index(base_heading) < printed.index(f"`{base}`") < printed.index(labels_heading)
    assert printed.index(labels_heading) < printed.index(f"`{labels}`")


def test_the_report_names_a_backend_or_a_time_that_was_not_recorded(tmp_path, monkeypatch, capsys):
    """The grouping reads the recorded backend and never derives it from the id. A record
    that carries no backend, and a row that carries no time, each say so."""
    case = "h3/unknown/control"
    cases = [{"id": case, "kind": "video", "machines": {"mlx": {}, "cuda": {"backend": "minimax_h3"}}}]
    report_cases(tmp_path, cases, no_time={("cuda", case)})
    monkeypatch.setattr(sys, "argv", ["report.py", "--work", str(tmp_path)])

    assert report.main() == 0

    printed = capsys.readouterr().out
    assert "**M5 Pro**: backend not recorded; **DGX Spark**: `minimax_h3`." in printed
    assert f"| `{case}` | 1.0 | no time |" in printed


def test_the_existing_image_and_video_tables_keep_their_shape(tmp_path, monkeypatch, capsys):
    """The new workspace and H3 sections are additions. The image and video tables keep
    the same header, separator and row form they had before."""
    image = "qwen_image_2_1_turbo/generate/one"
    video = "ltx25/generate/one"
    cases = [
        {
            "id": image,
            "kind": "image",
            "machines": {"mlx": {"backend": "qwen_image_2_1_turbo"}, "cuda": {"backend": "qwen_image_2_1_turbo"}},
        },
        {
            "id": video,
            "kind": "video",
            "machines": {"mlx": {"backend": "ltx_2_5"}, "cuda": {"backend": "ltx_2_5"}},
        },
    ]
    report_cases(
        tmp_path,
        cases,
        times={("mlx", image): 1.0, ("cuda", image): 2.0, ("mlx", video): 3.0, ("cuda", video): 4.0},
    )
    monkeypatch.setattr(sys, "argv", ["report.py", "--work", str(tmp_path)])

    assert report.main() == 0

    printed = capsys.readouterr().out
    image_start = printed.index("### Image")
    video_start = printed.index("### Video")
    coverage_start = printed.index("### Coverage")
    assert printed[image_start:video_start] == (
        f"### Image\n\n| Case | M5 Pro (s) | DGX Spark (s) |\n|---|---|---|\n| `{image}` | 1.0 | 2.0 |\n\n"
    )
    assert printed[video_start:coverage_start] == (
        f"### Video\n\n| Case | M5 Pro (s) | DGX Spark (s) |\n|---|---|---|\n| `{video}` | 3.0 | 4.0 |\n\n"
    )


def test_one_case_that_raises_is_one_failed_row_and_the_campaign_goes_on(work, monkeypatch):
    """An HTTP call that throws used to end the whole campaign. The row names it, the
    sampler still reports, and the next run retries this case because it is not finished."""

    def explode(*_args, **_kwargs):
        raise OSError("the studio went away")

    monkeypatch.setattr(run_matrix, "_drive", explode)
    case = one_case()
    record = run_matrix.run_case(
        "http://127.0.0.1:1",
        case,
        "mlx",
        run_matrix.fingerprint(case, {"machine": "mlx"}),
        work / "assets",
        {},
        work,
        work / "results-mlx.jsonl",
        5.0,
    )

    assert record["status"] == "case_failed"
    assert "the studio went away" in record["error"]
    assert record["id"] == case["id"]


def test_the_campaign_records_every_engine_pin_and_the_studio_lock():
    """A child's PEP 723 header pins its engine's packages, so its digest is that lock.
    A trial that ran under different pins is a different trial."""
    manifest = run_matrix.campaign_manifest("mlx", {})

    pins = manifest["pins"]
    assert "uv.lock" in pins
    assert any(name.endswith("qwen21_cuda_child.py") for name in pins), sorted(pins)
    assert all(len(digest) == 64 for digest in pins.values())


def test_the_sampler_records_the_host_counters_and_page_deltas(monkeypatch):
    values = [
        {
            "available_gib": 50.0,
            "free_gib": 40.0,
            "compressed_gib": 1.0,
            "swap_used_gib": 2.0,
            "counters": {"Swapouts": 10},
        },
        {
            "available_gib": 30.0,
            "free_gib": 20.0,
            "compressed_gib": 3.0,
            "swap_used_gib": 5.0,
            "counters": {"Swapouts": 25},
        },
        {
            "available_gib": 40.0,
            "free_gib": 30.0,
            "compressed_gib": 2.0,
            "swap_used_gib": 4.0,
            "counters": {"Swapouts": 20},
        },
    ]
    monkeypatch.setattr(run_matrix, "memory_free_gib", lambda: 100.0)
    monkeypatch.setattr(run_matrix, "host_memory", lambda: values.pop(0) if values else None)
    monkeypatch.setattr(run_matrix, "listening_pid", lambda port: None)
    monkeypatch.setattr(run_matrix, "studio_state", lambda base: None)

    sampler = run_matrix.MemorySampler("http://127.0.0.1:1", interval=0.01)
    sampler.start()
    # Wait for the thread to take the middle sample, not for a fixed time: a slow runner
    # missed it within 0.03 s. Whether the thread or finish() takes the last one, the end is 40.
    deadline = time.monotonic() + 10
    while len(values) > 1 and time.monotonic() < deadline:
        time.sleep(0.001)
    result = sampler.finish()

    assert result["available_start_gib"] == 50.0
    assert result["available_min_gib"] == 30.0
    assert result["available_end_gib"] == 40.0
    assert result["available_drop_gib"] == 20.0
    assert result["compressed_max_gib"] == 3.0
    assert result["swap_used_max_gib"] == 5.0
    assert result["counters"] == {"Swapouts": 10}


def test_the_stage_recorder_keeps_each_transition_once():
    recorder = run_matrix.StageRecorder()
    first = {"stage": "running", "phase": 1, "step": 0, "total": 4}

    recorder.observe(first)
    recorder.observe(dict(first))
    recorder.observe({"stage": "running", "phase": 1, "step": 1, "total": 4})

    stages = recorder.finish()
    assert [(stage["stage"], stage["step"]) for stage in stages] == [("running", 0), ("running", 1)]


def test_the_sampler_reads_the_studio_memory_and_mlx_from_the_state(monkeypatch):
    monkeypatch.setattr(run_matrix, "memory_free_gib", lambda: 100.0)
    monkeypatch.setattr(
        run_matrix,
        "host_memory",
        lambda: {"available_gib": 50.0, "free_gib": 40.0, "compressed_gib": 1.0, "swap_used_gib": 2.0, "counters": {}},
    )
    monkeypatch.setattr(run_matrix, "listening_pid", lambda port: None)
    states = iter(
        [
            {"studio": {"memory": {"resident": [], "mlx": {"active_bytes": 0, "cache_bytes": 0, "peak_bytes": 5}}}},
        ]
    )
    later = {
        "studio": {"memory": {"resident": ["yue_2"], "mlx": {"active_bytes": 7, "cache_bytes": 8, "peak_bytes": 9}}}
    }
    monkeypatch.setattr(run_matrix, "studio_state", lambda base: next(states, later))

    sampler = run_matrix.MemorySampler("http://127.0.0.1:1", interval=0.01)
    sampler.start()
    time.sleep(0.03)
    result = sampler.finish()

    assert result["mlx_active_max_bytes"] == 7
    assert result["mlx_cache_max_bytes"] == 8
    assert result["mlx_peak_max_bytes"] == 9
    assert result["resident_start"] == []
    assert result["resident"] == ["yue_2"]


def test_the_sampler_drops_an_mlx_peak_that_an_earlier_case_set(monkeypatch):
    """The studio's peak is a high-water mark over its life. A warm case that never reaches
    the cold case's peak would otherwise report the cold case's figure as its own."""
    monkeypatch.setattr(run_matrix, "memory_free_gib", lambda: 100.0)
    monkeypatch.setattr(run_matrix, "host_memory", lambda: None)
    monkeypatch.setattr(run_matrix, "listening_pid", lambda port: None)
    state = {
        "memory": {"resident": ["qwen_image_2_1_turbo"], "mlx": {"active_bytes": 7, "cache_bytes": 0, "peak_bytes": 36}}
    }
    monkeypatch.setattr(run_matrix, "studio_state", lambda base: state)

    sampler = run_matrix.MemorySampler("http://127.0.0.1:1", interval=0.01)
    sampler.start()
    time.sleep(0.03)
    result = sampler.finish()

    assert result["mlx_active_max_bytes"] == 7
    assert result["mlx_peak_max_bytes"] is None
    assert result["resident_start"] == ["qwen_image_2_1_turbo"]


def test_the_sampler_credits_no_mlx_peak_when_it_could_not_read_the_start(monkeypatch):
    """Without the start figure, a peak an earlier case set cannot be told from this one's."""
    monkeypatch.setattr(run_matrix, "memory_free_gib", lambda: 100.0)
    monkeypatch.setattr(run_matrix, "host_memory", lambda: None)
    monkeypatch.setattr(run_matrix, "listening_pid", lambda port: None)
    later = {"memory": {"resident": [], "mlx": {"active_bytes": 7, "cache_bytes": 0, "peak_bytes": 36}}}
    states = iter([None])
    monkeypatch.setattr(run_matrix, "studio_state", lambda base: next(states, later))

    sampler = run_matrix.MemorySampler("http://127.0.0.1:1", interval=0.01)
    sampler.start()
    time.sleep(0.03)
    result = sampler.finish()

    assert result["mlx_active_max_bytes"] == 7
    assert result["mlx_peak_max_bytes"] is None


@pytest.mark.parametrize(
    "state",
    (
        {"memory": "x"},
        {"memory": {"mlx": [1]}},
        {"studio": {"memory": [1]}},
        {"memory": {"resident": "abc", "mlx": {"peak_bytes": 5}}},
    ),
)
def test_a_malformed_memory_block_does_not_stop_the_case(monkeypatch, state):
    """The sampler starts outside the case's error handling, so a bad block would end the campaign."""
    monkeypatch.setattr(run_matrix, "memory_free_gib", lambda: 100.0)
    monkeypatch.setattr(run_matrix, "host_memory", lambda: None)
    monkeypatch.setattr(run_matrix, "listening_pid", lambda port: None)
    monkeypatch.setattr(run_matrix, "studio_state", lambda base: state)

    sampler = run_matrix.MemorySampler("http://127.0.0.1:1", interval=0.01)
    sampler.start()
    time.sleep(0.03)
    result = sampler.finish()

    assert "resident_start" not in result
    assert "resident" not in result
    assert result.get("mlx_peak_max_bytes") is None


@pytest.mark.parametrize("state", ({"studio": {"memory": "x"}}, {"studio": {"memory": [1]}}, {"studio": [1]}))
def test_a_malformed_studio_block_leaves_the_live_configuration_empty(state):
    assert run_matrix.live_configuration(state, lambda workspace, backend: {})["memory_policy"] is None


def test_a_state_answer_that_is_not_an_object_has_no_memory_block():
    assert run_matrix.studio_memory([]) is None
    assert run_matrix.studio_memory(None) is None


GIB = 1024**3


def _footprint_document(monkeypatch, document):
    def footprint(command, timeout):
        Path(command[2]).write_text(json.dumps(document))
        return ""

    monkeypatch.setattr(run_matrix.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(run_matrix, "_command", footprint)


def test_a_footprint_reading_keeps_the_sum_the_deduplicated_total_and_the_swapped_part(monkeypatch):
    """Two processes that share 1 GiB: the per-process sum counts it twice, the tool's own total
    once. The tool lists a shared object apart from both processes, with its own swapped bytes."""
    _footprint_document(
        monkeypatch,
        {
            "processes": [
                {"pid": 1, "footprint": 2 * GIB, "categories": {"a": {"swapped": GIB // 2}, "b": {"swapped": 0}}},
                {"pid": 2, "footprint": GIB, "categories": {"a": {"swapped": GIB // 4}}},
            ],
            "shared": [{"pids": [1, 2], "categories": {"Untagged": {"swapped": GIB // 4}}}],
            "total footprint": 2 * GIB,
        },
    )

    assert run_matrix.footprint_reading([1, 2]) == {"sum": 3.0, "dedup": 2.0, "swapped": 1.0}


def test_a_footprint_reading_without_a_total_has_no_deduplicated_figure(monkeypatch):
    _footprint_document(monkeypatch, {"processes": [{"pid": 1, "footprint": GIB, "categories": {}}]})

    assert run_matrix.footprint_reading([1]) == {"sum": 1.0, "dedup": None, "swapped": 0.0}


@pytest.mark.parametrize(
    "document",
    (
        [1],
        {"processes": [{"pid": 1, "footprint": GIB, "categories": [1]}]},
        {"processes": [{"pid": 1, "footprint": GIB, "categories": {"a": 1}}]},
        {"processes": [{"pid": 1, "footprint": GIB, "categories": {"a": {"swapped": "x"}}}]},
        {"processes": [{"pid": 1, "footprint": GIB, "categories": {}}], "total footprint": "x"},
    ),
)
def test_a_footprint_document_of_another_shape_reads_as_nothing(monkeypatch, document):
    """The sampler runs outside a case's error handling, so a changed schema must not end the campaign."""
    _footprint_document(monkeypatch, document)

    assert run_matrix.footprint_reading([1]) is None


def test_a_footprint_reading_is_none_off_macos_or_without_a_document(monkeypatch):
    monkeypatch.setattr(run_matrix.platform, "system", lambda: "Linux")
    assert run_matrix.footprint_reading([1]) is None
    monkeypatch.setattr(run_matrix.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(run_matrix, "_command", lambda command, timeout: "")
    assert run_matrix.footprint_reading([1]) is None


@pytest.mark.skipif(sys.platform != "darwin", reason="the footprint ledger is macOS only")
def test_the_ledger_reads_the_footprint_and_its_peak_not_the_resident_size(tmp_path):
    """The real call. A clean read-only mapping raises the resident size, not the footprint. A
    freed block lowers the footprint, and the lifetime peak keeps it, even after a reset of the
    interval peak, which any process may make and something on a Mac already does."""
    import mmap

    pid = run_matrix.os.getpid()

    def reading():
        ((key, (current, lifetime)),) = run_matrix.ledger_footprints([pid]).items()
        assert key[0] == pid and key[1] <= run_matrix.mach_now()
        assert lifetime != key[1]
        return current, lifetime

    file = tmp_path / "clean.bin"
    file.write_bytes(b"\1" * (256 * 1024 * 1024))
    before, _ = reading()
    with open(file, "rb") as handle, mmap.mmap(handle.fileno(), 0, prot=mmap.PROT_READ) as view:
        total = sum(view[offset] for offset in range(0, len(view), 16384))
        mapped, _ = reading()
    assert total == 16384
    assert mapped - before < 64 * 1024 * 1024

    unheld, _ = reading()
    # A fresh mapping, not a bytearray: malloc may hand back pages it already dirtied.
    block = mmap.mmap(-1, 256 * 1024 * 1024)
    for offset in range(0, len(block), 16384):
        block[offset] = 1
    held, held_peak = reading()
    block.close()
    freed, freed_peak = reading()

    ctypes.CDLL("/usr/lib/libSystem.B.dylib").proc_reset_footprint_interval(pid)
    _, reset_peak = reading()

    assert held - unheld > 200 * 1024 * 1024
    assert held - freed > 200 * 1024 * 1024
    assert held_peak >= held
    assert freed_peak == held_peak == reset_peak
    assert run_matrix.ledger_footprints([2**22 + 12345]) == {}


@pytest.mark.skipif(sys.platform != "darwin", reason="the footprint ledger is macOS only")
def test_the_ledger_keys_a_process_by_its_start_on_the_same_clock_as_mach_now():
    """A child started after the stamp carries a start after it; this process started before."""
    import subprocess

    stamp = run_matrix.mach_now()
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(5)"])
    try:
        readings = run_matrix.ledger_footprints([run_matrix.os.getpid(), child.pid])
    finally:
        child.kill()
        child.wait()
    starts = {pid: start for pid, start in readings}

    assert 0 < starts[run_matrix.os.getpid()] < stamp <= starts[child.pid] <= run_matrix.mach_now()


def test_the_ledger_is_empty_off_macos_or_without_the_system_library(monkeypatch):
    monkeypatch.setattr(run_matrix.platform, "system", lambda: "Linux")
    assert run_matrix.ledger_footprints([1]) == {}
    assert run_matrix.mach_now() is None
    monkeypatch.setattr(run_matrix.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(ctypes, "CDLL", Mock(side_effect=OSError("gone")))
    assert run_matrix.ledger_footprints([1]) == {}
    assert run_matrix.mach_now() is None


def _ledger_sampler(monkeypatch, before, ledgers, since=100):
    """A sampler over a root pid 10 whose reads walk `ledgers`, then repeat the last one."""
    reads = list(ledgers)
    monkeypatch.setattr(run_matrix, "memory_free_gib", lambda: 100.0)
    monkeypatch.setattr(run_matrix, "host_memory", lambda: None)
    monkeypatch.setattr(run_matrix, "studio_state", lambda base: None)
    monkeypatch.setattr(run_matrix, "listening_pid", lambda port: 10)
    monkeypatch.setattr(run_matrix, "rss_gib", lambda pids: 0.1)
    monkeypatch.setattr(run_matrix, "process_tree", lambda root: [10])
    monkeypatch.setattr(run_matrix, "mach_now", lambda: since)
    monkeypatch.setattr(run_matrix, "footprint_reading", lambda pids: {"sum": 37.0, "dedup": 36.5, "swapped": 1.5})
    first = iter([before])
    monkeypatch.setattr(
        run_matrix,
        "ledger_footprints",
        lambda pids: next(first, None) or (reads.pop(0) if len(reads) > 1 else reads[0]),
    )
    sampler = run_matrix.MemorySampler("http://127.0.0.1:1", interval=0.01)
    sampler.start()
    deadline = time.monotonic() + 10
    while (len(reads) > 1 or sampler.samples < 6) and time.monotonic() < deadline:
        time.sleep(0.001)
    return sampler.finish()


ROOT = (10, 1)


def test_the_sampler_keeps_a_child_peak_after_the_child_exits_and_drops_an_old_root_peak(monkeypatch):
    """The root's kernel peak of 21 came from an earlier case, so its sampled 2 counts. The child
    started during the case and spiked to 40 between samples before it exited; 40 counts."""
    child = (11, 150)
    result = _ledger_sampler(
        monkeypatch,
        {ROOT: (1 * GIB, 21 * GIB)},
        [
            {ROOT: (1 * GIB, 21 * GIB)},
            {ROOT: (2 * GIB, 21 * GIB), child: (30 * GIB, 30 * GIB)},
            {ROOT: (2 * GIB, 21 * GIB), child: (35 * GIB, 40 * GIB)},
            {ROOT: (1 * GIB, 21 * GIB)},
        ],
    )

    assert result["footprint_ledger_peak_gib"] == 37.0
    assert result["footprint_lifetime_peak_gib"] == 42.0
    assert result["footprint_peak_gib"] == 37.0
    assert result["footprint_dedup_peak_gib"] == 36.5
    assert result["footprint_swapped_max_gib"] == 1.5


def test_the_sampler_counts_the_kernel_peak_of_an_old_process_that_rose(monkeypatch):
    """The root peaked at 21 before the case and at 25 between two samples of this one."""
    result = _ledger_sampler(
        monkeypatch, {ROOT: (1 * GIB, 21 * GIB)}, [{ROOT: (3 * GIB, 21 * GIB)}, {ROOT: (2 * GIB, 25 * GIB)}]
    )

    assert result["footprint_lifetime_peak_gib"] == 25.0


def test_the_sampler_does_not_add_children_that_ran_one_after_another(monkeypatch):
    """Two stage children in turn, the second on the first one's reused pid: the tree held the
    root and one child at a time, so the peak is 1 + 30, not 1 + 30 + 20."""
    result = _ledger_sampler(
        monkeypatch,
        {ROOT: (1 * GIB, 1 * GIB)},
        [
            {ROOT: (1 * GIB, 1 * GIB), (11, 150): (30 * GIB, 30 * GIB)},
            {ROOT: (1 * GIB, 1 * GIB), (11, 150): (10 * GIB, 30 * GIB)},
            {ROOT: (1 * GIB, 1 * GIB), (11, 160): (20 * GIB, 20 * GIB)},
            {ROOT: (1 * GIB, 1 * GIB)},
        ],
    )

    assert result["footprint_lifetime_peak_gib"] == 31.0


def test_the_sampler_writes_no_ledger_field_when_the_ledger_cannot_be_read(monkeypatch):
    monkeypatch.setattr(run_matrix, "memory_free_gib", lambda: 100.0)
    monkeypatch.setattr(run_matrix, "host_memory", lambda: None)
    monkeypatch.setattr(run_matrix, "studio_state", lambda base: None)
    monkeypatch.setattr(run_matrix, "listening_pid", lambda port: 10)
    monkeypatch.setattr(run_matrix, "rss_gib", lambda pids: 0.1)
    monkeypatch.setattr(run_matrix, "process_tree", lambda root: [10])
    monkeypatch.setattr(run_matrix, "ledger_footprints", lambda pids: {})
    monkeypatch.setattr(run_matrix, "footprint_reading", lambda pids: None)

    sampler = run_matrix.MemorySampler("http://127.0.0.1:1", interval=0.01)
    sampler.start()
    time.sleep(0.05)
    result = sampler.finish()

    assert not any(name.startswith("footprint_") for name in result)
