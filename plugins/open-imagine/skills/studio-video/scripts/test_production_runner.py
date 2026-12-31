"""No model, network or real GPU-token access in these checks."""

import base64
import copy
import io
import json
import sys
import tempfile
import time
import unittest
import urllib.error
from pathlib import Path
from typing import Any
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).parent))
import production_runner as runner
import review
from PIL import Image
from test_review import PASSING_VERDICT, make_project


class ProductionRunnerTests(unittest.TestCase):
    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory()
        self.addCleanup(self.scratch.cleanup)
        self.root = Path(self.scratch.name)
        self.data, self.project = make_project(self.root)
        self.data["settings"].update(video_attempt_limit=6, video_attempts_per_shot=2)
        self.project.write_text(json.dumps(self.data))
        self.job: dict[str, Any] = {
            "name": "proof",
            "shot": "SH01",
            "out": "take.mp4",
            "allowance_seconds": 90,
            "request": {"kind": "video", "mode": "i2v", "seed": 1},
            "references": [{"path": "SH01.png", "frame_index": 0, "strength": 1}],
        }
        self.slot = Mock(spec=runner.Slot, deadline=time.monotonic() + 1000)

    def approve_fixture(self):
        self.data["shots"][0]["staging"]["submission_spec"] = runner.job_spec(self.job)
        self.data = review.record_verdict(self.data, self.project, PASSING_VERDICT)
        self.data = review.approve(self.data, self.project, "Synthetic test fixture approval")
        self.project.write_text(json.dumps(self.data))

    def moving_job(self):
        for name in ("camera.mp4", "line.wav", "portrait.png"):
            (self.root / name).write_bytes(name.encode())
        self.job["request"]["mode"] = "generate"
        self.job["references"] = [
            {"kind": "video", "path": "camera.mp4", "with_sound": False},
            {"kind": "picture", "path": "portrait.png"},
            {"kind": "keyframe", **self.job["references"][0]},
        ]
        self.job["audio"] = {"path": "line.wav", "role": "drive", "start_seconds": 0.5}

    def test_movie_and_timed_audio_are_distinct_from_numbered_pictures(self):
        self.moving_job()
        self.approve_fixture()
        self.slot.call.side_effect = TimeoutError("stop after capturing request")
        with self.assertRaises(TimeoutError):
            runner.run_job(self.slot, self.project, self.job)
        body = self.slot.call.call_args.args[2]
        clip, portrait, key = body["references"]
        self.assertEqual(base64.b64decode(clip["data"]), b"camera.mp4")
        self.assertNotIn("image", clip)
        self.assertFalse(clip["with_sound"])
        self.assertEqual(base64.b64decode(portrait["image"]), b"portrait.png")
        self.assertEqual(key["frame_index"], 0)
        self.assertEqual(base64.b64decode(body["audio"]["data"]), b"line.wav")
        self.assertEqual(body["audio"]["role"], "drive")
        self.assertEqual(body["audio"]["start_seconds"], 0.5)
        self.assertNotIn("path", body["audio"])
        attempt = self.root / "take.mp4.run"
        self.assertEqual((attempt / "audio.wav").read_bytes(), b"line.wav")
        self.assertEqual((attempt / "reference-00.mp4").read_bytes(), b"camera.mp4")

    def test_track_role_and_media_bytes_are_reviewed(self):
        self.moving_job()
        self.approve_fixture()
        job = copy.deepcopy(self.job)
        job["audio"]["role"] = "reference"
        with self.assertRaisesRegex(ValueError, "differs"):
            runner.gate_job(self.project, job)
        for name in ("camera.mp4", "line.wav", "portrait.png"):
            with self.subTest(name=name):
                p = self.root / name
                p.write_bytes(b"replacement")
                with self.assertRaisesRegex(RuntimeError, "gate closed"):
                    runner.gate_job(self.project, self.job)
                p.write_bytes(name.encode())
        self.slot.call.assert_not_called()

    def test_a_delegated_film_needs_no_board_approval(self):
        self.project.write_text(json.dumps(review.delegate(self.data, "You take over from here.", 6, 2)))
        self.slot.call.side_effect = TimeoutError("stop after capturing request")
        with self.assertRaises(TimeoutError):
            runner.run_job(self.slot, self.project, self.job)
        self.slot.call.assert_called_once()

    def test_a_delegated_film_stops_at_its_limit(self):
        self.project.write_text(json.dumps(review.delegate(self.data, "You take over from here.", 1, 1)))
        earlier = self.root / "earlier.mp4.run"
        earlier.mkdir()
        (earlier / "submitted.json").write_text(json.dumps({"kind": "video", "shot": "SH01"}))
        with self.assertRaisesRegex(RuntimeError, "budget exhausted"):
            runner.run_job(self.slot, self.project, self.job)
        self.slot.call.assert_not_called()

    def ambience(self, number=1, width=512):
        name = f"RAIN-{number}"
        if not any(one["id"] == name for one in self.data["assets"]):
            self.data["assets"].append({"id": name, "kind": "ambience", "versions": [], "selected": None})
        self.project.write_text(json.dumps(self.data))
        request = {"kind": "video", "mode": "generate", "seed": 1, "width": width}
        return {"name": name, "out": f"{name}.mp4", "allowance_seconds": 0, "request": request, "asset": name}

    def test_an_ambience_is_no_take_of_a_shot(self):
        self.data["settings"] = {}
        for number in range(3):
            job = self.ambience(number)
            self.slot.call.side_effect = TimeoutError("stop after capturing request")
            with self.assertRaises(TimeoutError):
                runner.run_job(self.slot, self.project, job)
        self.assertEqual(self.slot.call.call_count, 3, "neither the gate nor the limit on takes is about a sound")
        self.data["settings"] = {"video_attempt_limit": 1, "video_attempts_per_shot": 1}
        self.project.write_text(json.dumps(self.data))
        runner.require_budget(self.project, self.job)

    def test_a_large_clip_is_no_ambience(self):
        with self.assertRaisesRegex(ValueError, "differs"):
            runner.gate_job(self.project, self.ambience(width=1280))

    def test_a_job_the_server_did_not_take_counts_as_no_take(self):
        self.project.write_text(json.dumps(review.delegate(self.data, "You take over from here.", 1, 1)))
        refused = urllib.error.URLError(ConnectionRefusedError(61, "refused"))
        for number, error in enumerate((runner.live.Away("off"), runner.live.Refused("422 bad prompt"), refused)):
            self.slot.call.side_effect = error
            with self.subTest(error=error), self.assertRaises(type(error)):
                runner.run_job(self.slot, self.project, {**self.job, "out": f"take-{number}.mp4"})
        runner.require_budget(self.project, self.job)
        self.assertTrue((self.root / "take-0.mp4.run/not-taken.json").is_file())

    def test_a_result_is_fetched_again_after_a_run_was_killed_during_the_download(self):
        folder, out = self.root / "take.mp4.run", self.root / "take.mp4"
        folder.mkdir()
        (folder / "terminal.json").write_text("{}")
        making = Mock(kind="video", folder=folder)
        self.slot.call.side_effect = [json.dumps({"status": "succeeded", "id": "op1"}).encode(), b"film"] * 2
        with patch.object(runner, "validate_media"):
            runner.collect(self.slot, "op1", out, making)
            runner.collect(self.slot, "op1", out, making)
        self.assertEqual(out.read_bytes(), b"film")
        self.assertEqual([path.name for path in self.root.glob("*.part")], [])
        self.slot.call.side_effect = [json.dumps({"status": "succeeded", "id": "op2"}).encode(), b"another film"]
        with patch.object(runner, "validate_media"), self.assertRaisesRegex(RuntimeError, "could not be saved"):
            runner.collect(self.slot, "op2", out, making)
        self.assertEqual(out.read_bytes(), b"film", "a take is never written over")

    def picture_of(self, backend):
        """One picture job. The server answers with a grey picture that carries a grid of two pixels."""
        grid, answer = Image.new("RGB", (32, 32)), io.BytesIO()
        grid.putdata([(120,) * 3 if (x + y) % 2 else (100,) * 3 for y in range(32) for x in range(32)])
        grid.save(answer, "PNG")
        result = {"images": [{"png_base64": base64.b64encode(answer.getvalue()).decode()}]}
        self.slot.call.side_effect = [b'{"id": "op"}', b'{"status": "succeeded"}', json.dumps(result).encode()]
        job = {"name": "photo", "out": "photo.png", "allowance_seconds": 0, "references": []}
        job["request"] = {"kind": "image", "backend": backend, "seed": 1, "prompt": "sand"}
        runner.run_job(self.slot, self.project, job)
        runner.run_job(self.slot, self.project, job)  # finished work is recognised, and nothing is asked again
        return (self.root / "photo.png").read_bytes(), answer.getvalue()

    def test_the_grid_of_the_picture_model_is_taken_away(self):
        saved, answer = self.picture_of("qwen_image_2_1_turbo")
        inside = Image.open(io.BytesIO(saved)).crop((1, 1, 31, 31))
        self.assertEqual(inside.getextrema(), ((110, 110),) * 3)
        self.assertEqual((self.root / "photo.png.run/answer.png").read_bytes(), answer)

    def test_a_picture_of_another_model_stays_as_it_came(self):
        self.assertEqual(*self.picture_of("minimax_h3_image"))

    def test_no_inline_or_external_audio(self):
        for track in ({"path": "../elsewhere.wav"}, {"path": "SH01.png", "data": "inline"}):
            with self.subTest(track=track), self.assertRaises(ValueError):
                runner.run_job(self.slot, self.project, {**self.job, "audio": track})
        self.slot.call.assert_not_called()

    def test_source_and_reference_bytes_cannot_bypass_local_media(self):
        for field in ("source", "pictures"):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "Inline media"):
                request = {**self.job["request"], field: {"data": "inline"}}
                runner.run_job(self.slot, self.project, {**self.job, "request": request})
        ref = {"kind": "video", "path": "SH01.png", "data": "inline"}
        with self.assertRaisesRegex(ValueError, "Inline media"):
            runner.run_job(self.slot, self.project, {**self.job, "references": [ref]})
        self.assertFalse((self.root / "take.mp4.run").exists())
        self.slot.call.assert_not_called()

    def test_alternate_spec_media_cannot_leave_the_project(self):
        self.moving_job()
        staging = self.data["shots"][0]["staging"]
        staging["submission_specs"] = [runner.job_spec(self.job), {"audio": {"path": "../elsewhere.wav"}}]
        with self.assertRaisesRegex(ValueError, "project-local"):
            review.shot_digests(self.data, self.project)

    def test_two_token_contenders_have_one_owner(self):
        path = self.root / "token"
        a, b = runner.Token(path, "a", 1), runner.Token(path, "b", 1)
        a.acquire()
        with self.assertRaises(FileExistsError):
            b.acquire()
        self.assertEqual(path.read_text(), a.text)
        with self.assertRaises(RuntimeError):
            b.release()
        a.release()
        self.assertFalse(path.exists())

    def test_replaced_token_is_not_removed(self):
        path = self.root / "token"
        token = runner.Token(path, "a", 1)
        token.acquire()
        path.write_text("someone else")
        with self.assertRaises(RuntimeError):
            token.release()
        self.assertEqual(path.read_text(), "someone else")

    def test_repo_resolution_order(self):
        checkout = self.root / "checkout"
        checkout.mkdir()
        (checkout / "studio.toml").write_text("")
        other = self.root / "other"
        other.mkdir()
        with patch.dict("os.environ", {"STUDIO_REPO": str(other)}):
            self.assertEqual(runner.resolve_repo(str(checkout)), checkout.resolve())
            with self.assertRaises(SystemExit):
                runner.resolve_repo(str(other))
        with patch.dict("os.environ", {"STUDIO_REPO": str(checkout)}):
            self.assertEqual(runner.resolve_repo(), checkout.resolve())
        with (
            patch.dict("os.environ", {}, clear=True),
            patch.object(Path, "cwd", lambda: checkout),
        ):
            self.assertEqual(runner.resolve_repo(), checkout.resolve())
        with (
            patch.dict("os.environ", {}, clear=True),
            patch.object(Path, "cwd", lambda: other),
            self.assertRaises(SystemExit),
        ):
            runner.resolve_repo()

    def test_direct_submission_without_review_cannot_post(self):
        with self.assertRaises(ValueError):
            runner.run_job(self.slot, self.project, self.job)
        self.slot.call.assert_not_called()

    def test_real_gate_rejects_stale_frame_before_post(self):
        self.approve_fixture()
        (self.root / "SH01.png").write_bytes(b"changed")
        with self.assertRaisesRegex(RuntimeError, "gate closed"):
            runner.run_job(self.slot, self.project, self.job)
        self.slot.call.assert_not_called()

    def test_actual_request_must_match_reviewed_job(self):
        self.approve_fixture()
        job = copy.deepcopy(self.job)
        job["request"]["seed"] = 2
        with self.assertRaisesRegex(ValueError, "differs"):
            runner.run_job(self.slot, self.project, job)
        self.slot.call.assert_not_called()

    def test_gate_is_checked_on_each_job(self):
        self.approve_fixture()
        runner.gate_job(self.project, self.job)
        self.data["shots"][0]["duration"] = 3
        self.project.write_text(json.dumps(self.data))
        with self.assertRaises(RuntimeError):
            runner.gate_job(self.project, self.job)

    def test_timed_out_post_is_not_retried(self):
        self.approve_fixture()
        self.slot.call.side_effect = TimeoutError("accepted status unknown")
        with self.assertRaises(TimeoutError):
            runner.run_job(self.slot, self.project, self.job)
        self.assertEqual(self.slot.call.call_count, 1)
        self.assertTrue((self.root / "take.mp4.run/client.json").exists())
        with self.assertRaises(FileExistsError):
            runner.run_job(self.slot, self.project, self.job)
        self.assertEqual(self.slot.call.call_count, 1)

    def test_corrupt_completed_file_cannot_be_resumed(self):
        self.approve_fixture()
        folder = self.root / "take.mp4.run"
        folder.mkdir()
        runner.save(folder / "complete.json", {"signature": "other", "sha256": "bad"})
        (self.root / "take.mp4").write_bytes(b"broken")
        with self.assertRaises(ValueError):
            runner.run_job(self.slot, self.project, self.job)
        self.slot.call.assert_not_called()

    def test_job_that_will_not_fit_never_posts(self):
        self.slot.deadline = time.monotonic() + 1
        with self.assertRaisesRegex(RuntimeError, "does not fit"):
            runner.run_job(self.slot, self.project, self.job)
        self.slot.call.assert_not_called()

    def test_export_registration_preserves_shot_definitions(self):
        (self.root / "preview.mp4").write_bytes(b"fixture")
        before = review.shot_digests(self.data, self.project)
        with patch.object(runner, "validate_media"), patch.object(runner.subprocess, "run") as build:
            runner.register_export(self.project, "preview.mp4", "Timed storyboard", "animatic")
        after = json.loads(self.project.read_text())
        self.assertEqual(before, review.shot_digests(after, self.project))
        self.assertEqual(after["exports"][0]["path"], "preview.mp4")
        self.assertEqual(after["exports"][0]["sha256"], runner.digest(b"fixture"))
        build.assert_called_once()

    def test_paths_cannot_escape_project(self):
        for value in ("../outside.png", ".env", "assets/.env.secret"):
            with self.assertRaises(ValueError):
                runner.local(self.root, value)

    def test_video_budget_blocks_third_attempt_even_if_gate_would_pass(self):
        self.approve_fixture()
        for number in (1, 2):
            folder = self.root / f"prior-{number}"
            folder.mkdir()
            runner.save(folder / "submitted.json", {"kind": "video", "shot": "SH01"})
        with self.assertRaisesRegex(RuntimeError, "budget exhausted.*SH01 has 2 of its 2 takes.*film 2 of"):
            runner.run_job(self.slot, self.project, self.job)
        self.slot.call.assert_not_called()

    def test_a_take_refused_at_the_limit_runs_under_the_same_name_when_the_limit_grows(self):
        self.project.write_text(json.dumps(review.delegate(self.data, "You take over from here.", 1, 1)))
        earlier = self.root / "earlier.mp4.run"
        earlier.mkdir()
        runner.save(earlier / "submitted.json", {"kind": "video", "shot": "SH01"})
        with self.assertRaisesRegex(RuntimeError, "budget exhausted"):
            runner.run_job(self.slot, self.project, self.job)
        self.assertFalse((self.root / "take.mp4.run").exists())
        self.project.write_text(json.dumps(review.delegate(self.data, "Make one more.", 2, 2)))
        self.slot.call.side_effect = TimeoutError("stop after capturing request")
        with self.assertRaises(TimeoutError):
            runner.run_job(self.slot, self.project, self.job)
        self.slot.call.assert_called_once()

    def test_a_take_without_approval_leaves_its_folder_free(self):
        with self.assertRaises((RuntimeError, ValueError)):
            runner.run_job(self.slot, self.project, self.job)
        self.assertFalse((self.root / "take.mp4.run").exists())
        self.slot.call.assert_not_called()

    def test_batch_cannot_bypass_per_job_gate_or_budget(self):
        self.job["request"]["items"] = [{"prompt": "one"}, {"prompt": "two"}]
        with self.assertRaisesRegex(ValueError, "exactly one"):
            runner.run_job(self.slot, self.project, self.job)
        self.slot.call.assert_not_called()

    def test_cpu_only_stub_does_not_hide_a_real_gpu_server(self):
        listing = "PID COMMAND\n11 uv run studio --stub --port 8823\n12 python /x/bin/studio --port 8818\n"
        with patch.object(runner.subprocess, "check_output", return_value=listing):
            self.assertEqual(runner.busy_processes(), ["12 python /x/bin/studio --port 8818"])

    def test_owned_server_cannot_submit_after_token_changes(self):
        slot = runner.Slot(self.root, "fixture", 1)
        slot.token = runner.Token(self.root / "token", "fixture", 1)
        slot.server = Mock()
        slot.server.poll.return_value = None
        slot.token.acquire()
        slot.assert_owned()
        slot.token.path.write_text("foreign owner")
        with self.assertRaisesRegex(RuntimeError, "Own live server"):
            slot.assert_owned()

    def test_changed_reviewed_end_guide_blocks_submission(self):
        self.approve_fixture()
        guide = self.root / "end.png"
        guide.write_bytes(b"reviewed end state")
        self.data["shots"][0]["staging"]["review_media_sha256"] = {"end.png": runner.digest(guide.read_bytes())}
        self.data = review.record_verdict(self.data, self.project, PASSING_VERDICT)
        self.data = review.approve(self.data, self.project, "Synthetic test fixture approval")
        self.project.write_text(json.dumps(self.data))
        guide.write_bytes(b"changed end state")
        with self.assertRaisesRegex(ValueError, "Reviewed guide changed"):
            runner.run_job(self.slot, self.project, self.job)
        self.slot.call.assert_not_called()

    def test_cpu_only_cli_never_constructs_slot(self):
        self.data["execution_constraints"] = {"gpu_allowed": False}
        self.project.write_text(json.dumps(self.data))
        for command in (["run", "planned.json"], ["discover"]):
            with (
                self.subTest(command=command),
                patch.object(runner, "Slot") as slot_class,
                patch.object(runner.sys, "argv", ["production_runner.py", str(self.project), *command]),
            ):
                with self.assertRaisesRegex(RuntimeError, "CPU preparation only"):
                    runner.main()
                slot_class.assert_not_called()

    def test_cpu_only_direct_helper_never_reads_inputs_or_posts(self):
        self.data["execution_constraints"] = {"gpu_allowed": False}
        self.project.write_text(json.dumps(self.data))
        self.job["references"] = [{"path": "does-not-exist.png"}]
        with self.assertRaisesRegex(RuntimeError, "CPU preparation only"):
            runner.run_job(self.slot, self.project, self.job)
        self.slot.call.assert_not_called()
        self.assertFalse((self.root / "take.mp4.run").exists())

    def test_generation_hold_applies_to_images_before_any_submission(self):
        self.data["generation_hold"] = {
            "scope": ["image", "voice", "video"],
            "resume_requires": "new producer decision",
        }
        self.project.write_text(json.dumps(self.data))
        self.job["request"]["kind"] = "image"
        with self.assertRaisesRegex(RuntimeError, "Generation is on hold"):
            runner.run_job(self.slot, self.project, self.job)
        self.slot.call.assert_not_called()

    def test_every_runner_backend_id_resolves_in_both_shipped_configs(self):
        repo = next(
            (parent for parent in Path(__file__).resolve().parents if (parent / "studio.toml").is_file()),
            None,
        )
        if repo is None:
            self.skipTest("the shipped configs are outside this checkout")
        from studio.l4_frameworks_and_drivers.config import load_config

        offered = {
            "image": "visible_backends",
            "voice": "visible_voice_backends",
            "video": "visible_video_backends",
        }
        for config_name in ("studio.toml", "studio.cuda.toml"):
            config = load_config(repo / config_name)
            for kind, backend_id in runner.BACKEND_IDS.items():
                with self.subTest(config=config_name, kind=kind):
                    self.assertIn(backend_id, getattr(config, offered[kind]))


if __name__ == "__main__":
    unittest.main()
