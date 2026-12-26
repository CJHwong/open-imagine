"""The hand-over between an agent and the producer's editor. No model, network or GPU."""

import json
import sys
import tempfile
import threading
import unittest
import urllib.error
from pathlib import Path
from typing import Any
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).parent))
import live
import production_runner as runner
import review
from test_review import make_project

DONE = {"id": "op1", "status": "succeeded", "kind": "video", "prompt": "She waits", "result_url": "/r"}


class LiveTests(unittest.TestCase):
    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory()
        self.addCleanup(self.scratch.cleanup)
        self.root = Path(self.scratch.name)
        self.data, self.project = make_project(self.root)
        for name in ("SETTLE_SECONDS",):
            quick = patch.object(review, name, 0)
            quick.start()
            self.addCleanup(quick.stop)
        quick = patch.object(live, "POLL_SECONDS", 0)
        quick.start()
        self.addCleanup(quick.stop)

    def producer(self, act, **facts):
        path = self.root / live.EDITOR
        path.parent.mkdir(exist_ok=True)
        with path.open("a") as stream:
            stream.write(json.dumps({"at": "now", "act": act, **facts}) + "\n")

    def manifest(self):
        return json.loads(self.project.read_text())

    def take(self, shot, version):
        node = next(one for one in self.manifest()["shots"] if one["id"] == shot)
        return next(one for one in node["versions"] if one["id"] == version)

    def server(self, *answers):
        return Mock(spec=live.Server, deadline=float("inf"), call=Mock(side_effect=list(answers)))

    # ---- Catching up

    def test_catch_up_gives_notes_and_changes_once_and_open_notes_until_answered(self):
        self.producer("cut", on="SH02", text="now 2.5 s")
        self.producer("note", id="n1", on="SH01", text="slower")
        first = live.catch_up(self.project)
        self.assertEqual([line["text"] for line in first["changes"]], ["now 2.5 s"])
        self.assertEqual(first["producers_shots"], ["SH02"])
        second = live.catch_up(self.project)
        self.assertEqual(second["changes"], [])
        self.assertEqual([note["id"] for note in second["notes"]], ["n1"])
        live.answer(self.project, "n1", "Made it slower", "v002")
        self.assertEqual(live.catch_up(self.project)["notes"], [])

    def test_catch_up_keeps_the_last_word_on_each_thing(self):
        for text in ("now 2.5 s", "now 2 s", "x" * 900):
            self.producer("trim", on="SH01", text=text)
        self.producer("trim", on="SH02", text="now 4 s")
        changes = live.catch_up(self.project)["changes"]
        self.assertEqual([(line["on"], line["times"]) for line in changes], [("SH01", 3), ("SH02", 1)])
        self.assertLess(len(changes[0]["text"]), 300)

    def test_peek_leaves_the_changes_unread(self):
        self.producer("cut", on="SH02", text="shorter")
        live.catch_up(self.project, peek=True)
        self.assertEqual(len(live.catch_up(self.project)["changes"]), 1)

    def test_withdrawn_note_and_half_written_line_are_left_out(self):
        self.producer("note", id="n1", on="SH01", text="slower")
        self.producer("withdraw", note="n1")
        with (self.root / live.EDITOR).open("a") as stream:
            stream.write('{"act": "note", "id": "n2"')
        self.assertEqual(live.open_notes(self.project), [])

    def test_answering_an_unknown_note_fails(self):
        with self.assertRaisesRegex(ValueError, "No open note"):
            live.answer(self.project, "n9", "done")

    # ---- Not over the producer's head

    def test_a_job_waits_until_the_agent_read_what_the_producer_did_there(self):
        self.producer("words", on="SH01", text="She turns")
        live.require_caught_up(self.project, "SH02")
        with self.assertRaisesRegex(RuntimeError, "catch-up"):
            live.require_caught_up(self.project, "SH01")
        live.catch_up(self.project)
        live.require_caught_up(self.project, "SH01")

    def test_a_note_about_the_whole_film_stops_every_job_until_read(self):
        self.producer("note", id="n1", text="Warmer light everywhere")
        with self.assertRaises(RuntimeError):
            live.require_caught_up(self.project, "SH02")

    def finished_take(self):
        def change(data):
            data["shots"][0]["versions"].append({"id": "v002", "video": "take.mp4", "render_status": "complete"})
            return data

        (self.root / "take.mp4").write_bytes(b"clip")
        review.update(self.project, change, review.validate)
        (self.root / "07-edit").mkdir()
        cut = {"shots": [{"id": "SH01", "clip": "old.mp4", "clip_in": 3, "start": 0, "duration": 4}], "titles": [1]}
        (self.root / live.CUT).write_text(json.dumps(cut))

    def test_use_puts_the_take_in_the_film_and_keeps_the_rest_of_the_cut(self):
        self.finished_take()
        with patch.object(live, "seconds_of", return_value=5):
            live.use(self.project, "SH01", "v002")
        cut = json.loads((self.root / live.CUT).read_text())
        self.assertEqual((cut["shots"][0]["clip"], cut["shots"][0]["clip_in"], cut["titles"]), ("take.mp4", 1, [1]))
        self.assertEqual(self.manifest()["shots"][0]["selected"], "v002")

    def test_a_take_put_in_by_the_agent_leaves_the_cut_the_agents(self):
        self.finished_take()
        same = json.loads((self.root / live.CUT).read_text())
        (self.root / live.OURS).parent.mkdir(parents=True)
        (self.root / live.OURS).write_text(json.dumps(same))
        wanted = {"shots": [{"black": 1}, {"shot": "SH01", "take": "v001", "from": 3}, {"shot": "SH02"}]}
        (self.root / live.LIST).write_text(json.dumps(wanted))
        with patch.object(live, "seconds_of", return_value=5):
            live.use(self.project, "SH01", "v002")
        cut, ours, wanted = (json.loads((self.root / name).read_text()) for name in (live.CUT, live.OURS, live.LIST))
        self.assertEqual(cut["shots"], ours["shots"])
        self.assertEqual(
            wanted["shots"][1], {"shot": "SH01", "take": "v002", "from": 1}, "the next cut keeps this take"
        )
        self.assertEqual(wanted["shots"][2], {"shot": "SH02"})

    def test_what_the_producer_changed_in_the_cut_stays_theirs(self):
        self.finished_take()
        same = json.loads((self.root / live.CUT).read_text())
        (self.root / live.OURS).parent.mkdir(parents=True)
        (self.root / live.OURS).write_text(json.dumps(same | {"titles": []}))
        with patch.object(live, "seconds_of", return_value=5):
            live.use(self.project, "SH01", "v002")
        cut, ours = (json.loads((self.root / name).read_text()) for name in (live.CUT, live.OURS))
        self.assertEqual((cut["titles"], ours["titles"]), ([1], []))

    def test_use_refuses_a_take_that_ends_too_early(self):
        self.finished_take()
        with patch.object(live, "seconds_of", return_value=2), self.assertRaisesRegex(ValueError, "needs 4.00 s"):
            live.use(self.project, "SH01", "v002")
        self.assertEqual(self.manifest()["shots"][0]["selected"], "v001")

    def test_a_shot_the_producer_touched_changes_only_on_a_note(self):
        self.finished_take()
        self.producer("pick", on="SH01", take="v001")
        self.producer("note", id="n1", on="SH01", text="slower")
        live.catch_up(self.project)
        with patch.object(live, "seconds_of", return_value=5):
            with self.assertRaisesRegex(RuntimeError, "producer's now"):
                live.use(self.project, "SH01", "v002")
            live.use(self.project, "SH01", "v002", "n1")
        self.assertEqual(self.manifest()["shots"][0]["selected"], "v002")

    # ---- A take from the first moment

    def test_followed_job_is_visible_while_it_runs_and_ends_as_a_take(self):
        out, seen = "06-shots/SH01/v002/clip.mp4", []
        running = {**DONE, "status": "running", "progress": {"step": 2, "total": 6}}

        def call(method, path, body=None):
            if len(seen) == 2:
                state = json.loads((self.root / f"{out}.run/progress.json").read_text())
                seen.append((state["state"], state["step"], state["total"], self.take("SH01", "v002")["render_status"]))
            else:
                seen.append(None)
            return b"clip" if path == "/r" else json.dumps(running if len(seen) < 3 else DONE).encode()

        server = Mock(spec=live.Server, deadline=float("inf"), call=Mock(side_effect=call))
        with patch.object(runner, "validate_media"):
            live.follow(self.project, server, "op1", out, notes="slower turn")
        self.assertEqual(seen[2], ("running", 2, 6, "rendering"))
        take = self.take("SH01", "v002")
        self.assertEqual((take["render_status"], take["video"], take["notes"]), ("complete", out, "slower turn"))
        self.assertEqual(take["provenance"]["operation_id"], "op1")
        self.assertEqual(self.manifest()["shots"][0]["selected"], "v001")
        self.assertEqual(live.lines(self.project, live.AGENT)[-1]["act"], "made")

    def test_a_line_copies_a_designed_voice(self):
        def add(data):
            sample = {"id": "v001", "audio": "04-sound/A-VOICE/v001/take.wav", "inputs": []}
            data["assets"].append({"id": "A-VOICE", "kind": "voice", "versions": [sample], "selected": "v001"})
            data["assets"].append({"id": "SH01-L1", "kind": "dialogue", "versions": []})
            return data

        review.update(self.project, add, review.validate)
        sample = self.root / "04-sound/A-VOICE/v001/take.wav"
        sample.parent.mkdir(parents=True)
        sample.write_bytes(b"voice")
        request = {"kind": "voice", "backend": "drama_3", "mode": "clone", "text": "[calm] Hello.", "ref_text": "Hi."}
        path = "04-sound/A-VOICE/v001/take.wav"
        job = {
            "name": "line",
            "out": "04-sound/SH01-L1/v001/take.wav",
            "request": request,
            "references": [{"path": path}],
        }
        server = self.server(json.dumps({"id": "op1", "status_url": "/s"}).encode(), json.dumps(DONE).encode(), b"line")
        with patch.object(runner, "validate_media"), patch.object(runner, "require_generation_permission"):
            live.make(self.project, server, job)
        sent = next(call.args[2] for call in server.call.call_args_list if call.args[0] == "POST")
        self.assertEqual(sent["reference"], {"name": "take.wav", "wav_base64": "dm9pY2U="})
        self.assertNotIn("references", sent)
        take = next(one for one in self.manifest()["assets"] if one["id"] == "SH01-L1")["versions"][0]
        self.assertEqual(take["transcript"], "Hello.")
        self.assertEqual(take["inputs"], [{"asset_id": "A-VOICE", "version": "v001", "use": "audio"}])
        with self.assertRaisesRegex(ValueError, "one recording"):
            live.make(self.project, server, {**job, "out": "x.wav", "references": [{"path": path}] * 2})

    def test_failed_job_stays_as_a_take_with_its_reason(self):
        failed = json.dumps({**DONE, "status": "failed", "error": "out of memory"}).encode()
        with self.assertRaises(RuntimeError):
            live.follow(self.project, self.server(failed, failed), "op1", "06-shots/SH01/v002/clip.mp4")
        take = self.take("SH01", "v002")
        self.assertEqual((take["render_status"], take["error"]), ("failed", "out of memory"))
        self.assertNotIn("video", take)

    def test_result_that_cannot_be_read_is_not_a_finished_take(self):
        done = json.dumps(DONE).encode()
        unread = patch.object(runner, "validate_media", side_effect=ValueError("no stream"))
        with unread, self.assertRaisesRegex(RuntimeError, "could not be saved: no stream"):
            live.follow(self.project, self.server(done, done, b"x"), "op1", "06-shots/SH01/v002/clip.mp4")
        self.assertEqual(self.take("SH01", "v002")["render_status"], "failed")

    def test_first_take_of_a_written_shot_is_selected(self):
        def add(data):
            shot = {"id": "SH03", "added_by": "editor", "start": 1, "duration": 2, "purpose": "Dawn", "versions": []}
            data["shots"].append(shot)
            return data

        review.update(self.project, add, review.validate)
        out = self.root / "06-shots/SH03/v001/clip.mp4"
        out.parent.mkdir(parents=True)
        out.write_bytes(b"clip")
        making = live.Making(self.project, "06-shots/SH03/v001/clip.mp4", "video")
        making.begin()
        self.assertIsNone(self.manifest()["shots"][2].get("selected"))
        making.end(DONE, "op1")
        self.assertEqual(self.manifest()["shots"][2]["selected"], "v001")

    def test_a_take_says_who_it_was_made_from_and_with_what_seed(self):
        portrait = {"id": "v001", "image": "02-cast/portrait.png", "inputs": []}
        asset = {"id": "MINA", "versions": [portrait]}
        self.data["assets"].append(asset)
        self.project.write_text(json.dumps(self.data))
        job = {
            "request": {"kind": "video", "backend": "h3", "seed": 7, "prompt": "Dawn"},
            "references": [{"path": "05-board/first.png"}, {"path": portrait["image"]}],
        }
        live.Making(self.project, "06-shots/SH01/v002/clip.mp4", "video", job=job).begin()
        take = self.take("SH01", "v002")
        source = {"asset_id": asset["id"], "version": portrait["id"], "use": "image_reference"}
        self.assertEqual(take["inputs"], [source])
        self.assertEqual((take["provenance"]["backend"], take["provenance"]["seed"]), ("h3", 7))

    def earlier_take(self, saved):
        """SH01 v001 with its request, as the editor or the runner keeps it."""
        folder = self.root / "06-shots/SH01/v001/clip.mp4.run"
        folder.mkdir(parents=True)
        (folder / "request.json").write_text(json.dumps(saved))
        version = self.data["shots"][0]["versions"][0]
        version["video"] = "06-shots/SH01/v001/clip.mp4"
        version["provenance"] = {"request": "06-shots/SH01/v001/clip.mp4.run/request.json"}
        self.project.write_text(json.dumps(self.data))

    def test_again_turns_a_take_of_the_editor_into_a_job(self):
        def media(path):
            return {"path": path, "sha256": "x", "bytes": 1}

        first = {"kind": "keyframe", "name": "a.png", "image": media("05-board/a.png"), "frame_index": 0}
        line = {"name": "line.wav", "data": media("06-shots/line.wav"), "role": "drive"}
        self.earlier_take({"kind": "video", "seed": 7, "prompt": "Dawn", "references": [first], "audio": line})
        (self.root / "06-shots/SH01/v004").mkdir()  # a stopped job left its folder
        job = live.again(self.project, "SH01", "v001")
        self.assertEqual(job["out"], "06-shots/SH01/v005/clip.mp4")
        self.assertEqual(job["request"], {"kind": "video", "seed": 7, "prompt": "Dawn"})
        self.assertEqual(job["references"], [{"kind": "keyframe", "frame_index": 0, "path": "05-board/a.png"}])
        self.assertEqual(job["audio"], {"role": "drive", "path": "06-shots/line.wav"})

    def test_again_repeats_a_take_of_an_agent(self):
        old = {"request": {"kind": "video", "seed": 7}, "references": [{"kind": "picture", "path": "a.png"}]}
        self.earlier_take({"job": {**old, "out": "old", "answers": "n1"}, "signature": "x"})
        job = live.again(self.project, "SH01", "v001")
        self.assertEqual((job["request"], job["references"]), (old["request"], old["references"]))
        self.assertNotIn("answers", job)

    def test_again_says_when_a_file_was_not_kept(self):
        self.earlier_take({"kind": "video", "audio": {"name": "line.wav", "data": {"sha256": "x", "bytes": 1}}})
        with self.assertRaisesRegex(ValueError, "which file line.wav was"):
            live.again(self.project, "SH01", "v001")

    def test_a_file_outside_a_take_folder_changes_no_take(self):
        before = self.project.read_text()
        making = live.Making(self.project, "work/probe.png", "image")
        making.begin()
        making.end({"status": "succeeded"})
        self.assertEqual(self.project.read_text(), before)

    def test_a_server_that_does_not_answer_is_asked_for_a_while_and_then_named(self):
        off = urllib.error.URLError(ConnectionRefusedError(61, "refused"))
        for method in ("GET", "POST"):
            with (
                self.subTest(method=method),
                patch.object(runner, "call_studio", side_effect=[off, off, b"{}"]) as call,
                patch.object(live, "PATIENCE", 60),
                patch.object(live.time, "sleep"),
            ):
                self.assertEqual(live.Server("http://127.0.0.1:1").call(method, "/x"), b"{}")
                self.assertEqual(call.call_count, 3)
        with (
            patch.object(runner, "call_studio", side_effect=off),
            patch.object(live, "PATIENCE", 0),
            self.assertRaisesRegex(live.Away, "http://127.0.0.1:1"),
        ):
            live.Server("http://127.0.0.1:1").call("GET", "/x")

    def test_a_job_whose_answer_got_lost_is_never_sent_twice(self):
        with (
            patch.object(runner, "call_studio", side_effect=TimeoutError("timed out")) as call,
            patch.object(live, "PATIENCE", 60),
            self.assertRaisesRegex(RuntimeError, "may still run"),
        ):
            live.Server("http://127.0.0.1:1").call("POST", "/x", {})
        call.assert_called_once()

    def test_full_queue_is_asked_again_and_a_refusal_is_not(self):
        full = urllib.error.HTTPError("u", 429, "full", {}, None)
        refused = urllib.error.HTTPError("u", 400, "bad", {}, Mock(read=lambda: b"no such size"))
        with patch.object(live.time, "sleep") as sleep:
            with patch.object(runner, "call_studio", side_effect=[full, b"ok"]):
                self.assertEqual(live.Server("http://x/").call("POST", "/p", {}), b"ok")
            with (
                patch.object(runner, "call_studio", side_effect=[refused]) as call,
                self.assertRaisesRegex(RuntimeError, "no such size"),
            ):
                live.Server("http://x").call("POST", "/p", {})
        self.assertEqual((sleep.call_count, call.call_count), (1, 1))

    # ---- A note opens the gate for one take

    def job(self) -> dict[str, Any]:
        return {
            "name": "slower",
            "shot": "SH01",
            "out": "06-shots/SH01/v002/clip.mp4",
            "allowance_seconds": 1,
            "answers": "n1",
            "request": {"kind": "video", "mode": "generate", "seed": 1, "prompt": "She waits"},
        }

    def test_the_producers_note_asks_for_one_take_of_that_shot(self):
        self.producer("note", id="n1", on="SH01", text="slower")
        live.catch_up(self.project)
        accepted = json.dumps({"id": "op1"}).encode()
        done = json.dumps(DONE).encode()
        with patch.object(runner, "validate_media"):
            runner.run_job(self.server(accepted, done, b"clip"), self.project, self.job())
        self.assertEqual(self.take("SH01", "v002")["render_status"], "complete")
        again = {**self.job(), "out": "06-shots/SH01/v003/clip.mp4"}
        server = self.server()
        with self.assertRaisesRegex(RuntimeError, "already has its take"):
            runner.run_job(server, self.project, again)
        server.call.assert_not_called()

    def test_a_note_whose_take_is_being_made_asks_for_no_second_one(self):
        self.producer("note", id="n1", on="SH01", text="one more")
        live.catch_up(self.project)
        making = live.Making(self.project, "06-shots/SH01/v005/clip.mp4", "video", "SH01", "n1")
        making.begin()
        with self.assertRaisesRegex(RuntimeError, "already has its take"):
            live.require_one_take(self.project, "n1", "SH01")
        making.end({"status": "failed", "error": "no memory"})
        live.require_one_take(self.project, "n1", "SH01")

    def test_a_refused_job_leaves_its_take_folder_free(self):
        self.producer("note", id="n1", on="SH01", text="slower")
        with self.assertRaisesRegex(RuntimeError, "catch-up"):
            runner.run_job(self.server(), self.project, self.job())
        self.assertFalse((self.root / "06-shots/SH01/v002/clip.mp4.run").exists())

    def test_a_note_never_opens_the_gate_for_another_shot(self):
        self.producer("note", id="n1", on="SH02", text="slower")
        live.catch_up(self.project)
        server = self.server()
        with self.assertRaisesRegex(ValueError, "is about SH02"):
            runner.run_job(server, self.project, self.job())
        server.call.assert_not_called()

    def test_without_a_note_the_board_gate_and_the_budget_still_hold(self):
        job = self.job()
        del job["answers"]
        server = self.server()
        with self.assertRaisesRegex(RuntimeError, "video_attempt_limit"):
            runner.run_job(server, self.project, job)
        self.data["settings"].update(video_attempt_limit=6, video_attempts_per_shot=2)
        self.project.write_text(json.dumps(self.data))
        with self.assertRaises(ValueError):
            runner.run_job(server, self.project, {**job, "out": "06-shots/SH01/v003/clip.mp4"})
        server.call.assert_not_called()

    # ---- Two writers

    def test_a_save_of_the_editor_in_between_is_kept(self):
        calls = []

        def change(data):
            calls.append(1)
            if len(calls) == 1:
                self.project.write_text(json.dumps({**self.data, "title": "Renamed by the producer"}))
            data["status"] = "from the agent"
            return data

        review.update(self.project, change, review.validate)
        self.assertEqual(
            (self.manifest()["title"], self.manifest()["status"]), ("Renamed by the producer", "from the agent")
        )
        self.assertEqual(len(calls), 2)

    def test_an_editor_that_saves_over_the_agent_does_not_lose_the_agents_change(self):
        old, clobbered = self.project.read_text(), []

        def landed(path, stamp):
            if not clobbered:
                clobbered.append(path.write_text(old))
            return json.loads(path.read_text()).get("last_write", {}).get("agent") == stamp

        with patch.object(review, "landed", landed):
            review.update(self.project, lambda data: {**data, "status": "kept"}, review.validate)
        self.assertEqual(self.manifest()["status"], "kept")

    def test_many_agents_at_once_lose_nothing(self):
        def add(number):
            review.update(self.project, lambda data: {**data, f"agent{number}": True}, review.validate)
            live.record(self.project, "done", text=str(number))

        threads = [threading.Thread(target=add, args=(number,)) for number in range(12)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(sum(f"agent{number}" in self.manifest() for number in range(12)), 12)
        self.assertEqual(len(live.lines(self.project, live.AGENT)), 12)


if __name__ == "__main__":
    unittest.main()
