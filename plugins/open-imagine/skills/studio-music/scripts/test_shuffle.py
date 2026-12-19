#!/usr/bin/env python3
"""Tests for how shuffle.py turns a prompt row into a Music request."""

import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import shuffle

ACE = {"default_planning": "full", "default_steps": 16, "duration_range": [0.08, 600.0]}
YUE = {"default_planning": "full", "default_steps": 32, "duration_range": None}
ROW = {"style": "Lo-fi hip hop with warm Rhodes and dusty drums."}


class PayloadTest(unittest.TestCase):
    def test_a_row_without_duration_builds_the_same_request_as_before(self):
        self.assertEqual(
            shuffle.payload_for(ROW, 7, YUE),
            {
                "kind": "music",
                "mode": "generate",
                "cot": "full",
                "style": ROW["style"],
                "lyrics": "",
                "instrumental": True,
                "steps": 32,
                "cfg_scale": 1.0,
                "seed": 7,
            },
        )

    def test_a_duration_goes_to_a_model_that_takes_one(self):
        payload = shuffle.payload_for({**ROW, "duration": 180}, 7, ACE)
        self.assertEqual(payload["duration"], 180.0)
        self.assertEqual(payload["steps"], 16)

    def test_a_duration_for_a_model_that_sets_its_own_length_is_refused(self):
        with self.assertRaisesRegex(ValueError, "sets its own length"):
            shuffle.payload_for({**ROW, "duration": 180}, 7, YUE)

    def test_a_duration_outside_the_range_is_refused(self):
        with self.assertRaisesRegex(ValueError, "0.08 to 600"):
            shuffle.payload_for({**ROW, "duration": 900}, 7, ACE)

    def test_every_request_is_checked_before_the_first_is_sent(self):
        rows = [(ROW, 1, 0), ({**ROW, "duration": 180}, 2, 0)]
        with self.assertRaisesRegex(ValueError, "sets its own length"):
            shuffle.payloads_for(rows, YUE)


class LoadPromptsTest(unittest.TestCase):
    def test_a_jsonl_file_with_one_line_loads_as_one_prompt(self):
        import tempfile

        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "prompts.jsonl"
            path.write_text('{"style": "Calm piano.", "instrumental": true}\n', encoding="utf-8")
            self.assertEqual(shuffle.load_prompts(path), [{"style": "Calm piano.", "instrumental": True}])


if __name__ == "__main__":
    unittest.main()
