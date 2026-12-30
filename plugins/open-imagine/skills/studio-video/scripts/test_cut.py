"""The cut renderer follows the rules of the film editor: joins, framing, colour, titles and sound."""

import json
import math
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cut
from PIL import Image

SIZE = (64, 36)


def make_clip(path, color, seconds=2, tone=440):
    """One colour and one tone, as small as a clip can be."""
    path.parent.mkdir(parents=True, exist_ok=True)
    picture = ["-f", "lavfi", "-i", f"color={color}:s={SIZE[0]}x{SIZE[1]}:r=24:d={seconds}"]
    sound = ["-f", "lavfi", "-i", f"sine=frequency={tone}:sample_rate=48000:duration={seconds}"]
    code = ["-c:v", "libx264", "-qp", "0", "-pix_fmt", "yuv444p", "-colorspace", "bt709", "-c:a", "pcm_s16le"]
    subprocess.run(["ffmpeg", "-y", "-v", "error", *picture, *sound, *code, str(path)], check=True)


def shot(name, start, duration, **facts):
    return {
        "id": name,
        "clip": f"06-shots/{name}/v001/clip.mov",
        "start": start,
        "duration": duration,
        "clip_in": 0,
        **facts,
    }


def loud(path, start, seconds):
    """The mean level of a stretch in dB."""
    command = [
        "ffmpeg",
        "-hide_banner",
        "-ss",
        str(start),
        "-t",
        str(seconds),
        "-i",
        str(path),
        "-af",
        "volumedetect",
        "-f",
        "null",
        "-",
    ]
    told = subprocess.run(command, capture_output=True, text=True, check=True).stderr
    return float(told.split("mean_volume:")[1].split("dB")[0])


class OtherSpeeds(unittest.TestCase):
    def test_a_clip_of_a_phone_with_30_frames_plays_at_its_real_speed(self):
        with tempfile.TemporaryDirectory() as folder:
            clip = Path(folder) / "phone.mov"
            grey = "geq=lum='16+4*N':cb=128:cr=128"  # every frame is a little lighter than the one before it
            source = ["-f", "lavfi", "-i", f"color=black:s=64x36:r=30:d=2,{grey}"]
            subprocess.run(["ffmpeg", "-v", "error", *source, "-c:v", "libx264", "-qp", "0", str(clip)], check=True)
            pictures = list(cut.dressed(Path(folder), clip.name, {"clip": clip.name, "duration": 1.5}, SIZE, 36))
        light = [picture.convert("L").getpixel((30, 18)) for picture in pictures]
        self.assertAlmostEqual(light[24], 140, delta=7, msg="after one second 30 frames of the phone have passed")


class Rules(unittest.TestCase):
    def test_a_dissolve_needs_a_neighbour_without_a_gap(self):
        touching = [shot("A", 0, 1), shot("B", 1, 1, join={"kind": "dissolve", "seconds": 0.5})]
        apart = [shot("A", 0, 1), shot("B", 1.5, 1, join={"kind": "dissolve", "seconds": 0.5})]
        self.assertEqual(cut.join_of(touching, 1), (0.5, touching[0]))
        self.assertEqual(cut.overlap(touching, 0), 0.5)
        self.assertIsNone(cut.join_of(apart, 1))
        self.assertEqual(cut.overlap(apart, 0), 0)

    def test_a_shot_rises_out_of_black_and_falls_at_its_end(self):
        shots = [shot("A", 0, 2, join={"kind": "black", "seconds": 1}, fade_out=1)]
        self.assertAlmostEqual(cut.strength(shots, 0, 0.5), 0.5 + 1 / 24)
        self.assertEqual(cut.strength(shots, 0, 1.0), 1)
        self.assertAlmostEqual(cut.strength(shots, 0, 1.75), 0.25)

    def test_a_half_frame_rounds_up_like_the_editor(self):
        self.assertEqual([cut.nearest(number) for number in (0.5, 1.5, 2.49)], [1, 2, 2])

    def test_a_close_framing_shows_the_side_it_names(self):
        picture = Image.new("RGB", SIZE, "red")
        picture.paste("blue", (SIZE[0] // 2, 0, *SIZE))
        right = cut.framed(picture, {"zoom": 2, "x": 1}, 0, SIZE)
        left = cut.framed(picture, {"zoom": 1, "end_zoom": 2, "x": -1}, 1, SIZE)
        self.assertEqual((right.getpixel((8, 18)), left.getpixel((55, 18))), ((0, 0, 255), (255, 0, 0)))
        self.assertIs(cut.framed(picture, {}, 0, SIZE), picture)

    def test_a_look_changes_light_and_warmth_and_a_plain_look_changes_nothing(self):
        grey = Image.new("RGB", (4, 4), (120, 120, 120))
        self.assertIsNone(cut.colours(0, 0, 0, 0))
        darker = grey.filter(cut.colours(-1, 0, 0, 0)).getpixel((0, 0))
        warm = grey.filter(cut.colours(0, 0, 0, 1)).getpixel((0, 0))
        self.assertTrue(all(abs(part - 60) <= 2 for part in darker), darker)
        self.assertGreater(warm[0], warm[2] + 20)

    def test_music_goes_down_under_a_line(self):
        ffmpeg = {"min": min, "clip": lambda x, low, high: max(low, min(high, x))}
        before, under, after = (eval(cut.dipped([(1, 2)]), {**ffmpeg, "t": time}) for time in (0.5, 1.5, 2.5))
        self.assertAlmostEqual(before, 1)
        self.assertAlmostEqual(under, cut.DIP)
        self.assertAlmostEqual(after, 1)

    def test_a_subtitle_stands_low_and_above_the_buttons_of_a_phone(self):
        for frame, share in (((1280, 704), 0.9), ((704, 1280), 0.76)):
            words = cut.lettering("給你啦", "small", "bottom", frame).point(lambda level: 255 if level > 250 else 0)
            _, top, _, bottom = words.getchannel("R").convert("L").getbbox()
            self.assertAlmostEqual((top + bottom) / 2 / frame[1], share, delta=0.02)

    def test_a_long_title_stays_inside_the_frame(self):
        words = cut.lettering("最後一碗 " * 12, "large", "middle", (640, 360))
        left, _, right, _ = words.getchannel("A").point(lambda level: 255 * (level > 200)).getbbox()
        self.assertGreater(left, 10)
        self.assertLess(right, 630)


class Levels(unittest.TestCase):
    """A video model makes one tap at -12 dB and the next one at -50. Each has to be heard in the film."""

    def level(self, words, kind, *part):
        """The measured gain in dB for two seconds of a sound that a formula makes."""
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "sound.wav"
            source = ["-f", "lavfi", "-i", f"aevalsrc='{words}':s=48000:d=2"]
            subprocess.run(["ffmpeg", "-v", "error", *source, "-c:a", "pcm_f32le", str(path)], check=True)
            return 20 * math.log10(cut.usual_gain(path, kind, *part))

    def test_one_faint_tap_comes_up_to_the_place_of_an_effect(self):
        tap = "0.01*sin(2*PI*800*t)*between(t,1,1.1)"  # -43 dB for a tenth of a second
        self.assertAlmostEqual(self.level(tap, "effect"), 23, delta=1)
        self.assertEqual(self.level(tap, "effect", 0, 0.9), 0, "there is nothing in this part, so nothing is lifted")

    def test_a_loud_sound_comes_down_and_a_voice_sits_above_the_music(self):
        tone = "0.5*sin(2*PI*800*t)"  # -9 dB
        self.assertAlmostEqual(self.level(tone, "effect"), -11, delta=1)
        self.assertGreater(self.level(tone, "dialogue"), self.level(tone, "music") + 5)
        self.assertLess(self.level(tone, "ambience"), self.level(tone, "music") - 8)

    def test_a_sharp_click_in_a_quiet_room_never_jumps_out_of_the_film(self):
        click = "0.7*between(t,1,1.001)"
        self.assertAlmostEqual(self.level(click, "effect"), 20 * math.log10(0.35 / 0.7), delta=0.5)

    def test_hiss_is_not_lifted_without_an_end(self):
        self.assertAlmostEqual(self.level("0.0005*sin(2*PI*800*t)", "effect"), 30, delta=0.1)


class Film(unittest.TestCase):
    """One small film from end to end: red, a dissolve to blue, a gap with a title, green."""

    @classmethod
    def setUpClass(cls):
        cls.home = tempfile.TemporaryDirectory()
        root = Path(cls.home.name)
        for name, color, tone in (("A", "red", 300), ("B", "blue", 400), ("C", "green", 500)):
            make_clip(root / f"06-shots/{name}/v001/clip.mov", color, tone=tone)
        make_clip(root / "04-sound/bed/v001/bed.mov", "black", 6, 1000)
        make_clip(root / "04-sound/line/v001/line.mov", "black", 1, 200)
        shots = [
            shot("A", 0, 1, gain=0),
            shot("B", 1, 1, join={"kind": "dissolve", "seconds": 0.5}, gain=0),
            shot("C", 3, 1.5, gain=0),
        ]
        edit = {"shots": shots, "titles": [{"text": "THE END", "size": "large", "start": 2, "end": 3}]}
        edit["sounds"] = [{"path": "04-sound/bed/v001/bed.mov", "at": 0, "dips": True}]
        (root / "07-edit").mkdir()
        (root / "07-edit/edit.json").write_text(json.dumps(edit))
        lines = [{"audio": "04-sound/line/v001/line.mov", "at": 0.25, "gain": 0.001}]
        project = {"shots": [{"id": "A"}, {"id": "B"}, {"id": "C", "dialogue": lines}]}
        (root / "project.json").write_text(json.dumps(project))
        cls.out = root / "08-exports/film.mp4"
        cls.told = cut.render(root / "project.json", cls.out, grain=0)
        frames = root / "frames"
        frames.mkdir()
        subprocess.run(["ffmpeg", "-v", "error", "-i", str(cls.out), f"{frames}/%03d.png"], check=True)
        cls.frames = [Image.open(path).convert("RGB") for path in sorted(frames.glob("*.png"))]

    @classmethod
    def tearDownClass(cls):
        cls.home.cleanup()

    def at(self, seconds, place=(4, 4)):
        return self.frames[round(seconds * 24)].getpixel(place)

    def test_it_lasts_as_long_as_the_edit(self):
        self.assertEqual((len(self.frames), self.told["seconds"], self.told["size"]), (108, 4.5, list(SIZE)))

    def test_each_shot_is_in_its_place_and_the_gap_is_black(self):
        red, blue, gap, green = self.at(0.5), self.at(1.8), self.at(2.1), self.at(4)
        self.assertGreater(red[0], 230)
        self.assertGreater(blue[2], 230)
        self.assertLess(max(gap), 12)
        self.assertGreater(green[1], 100)

    def test_halfway_through_a_dissolve_both_pictures_show(self):
        mixed = self.at(1.2)
        self.assertTrue(80 < mixed[0] < 180 and 80 < mixed[2] < 180, mixed)

    def test_the_film_names_its_colours_so_every_player_shows_the_same(self):
        names = ("color_range", "color_space", "color_transfer", "color_primaries")
        facts = ["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries", f"stream={','.join(names)}"]
        told = json.loads(subprocess.check_output([*facts, "-of", "json", str(self.out)], text=True))["streams"][0]
        self.assertEqual([told.get(name) for name in names], ["tv", "bt709", "bt709", "bt709"])

    def test_the_title_stands_in_the_gap_only(self):
        lit = sum(self.frames[round(2.5 * 24)].convert("L").histogram()[60:])
        # A black gap has none. The count of a title depends on the font: 39 with PingFang, 16 on the GitHub runner.
        self.assertGreater(lit, 8)
        self.assertEqual(len(self.frames[round(3.5 * 24)].getcolors()), 1, "the green shot shows nothing but green")

    def test_the_bed_goes_down_under_the_line(self):
        plain, under = loud(self.out, 1, 1), loud(self.out, 3.4, 0.7)
        self.assertAlmostEqual(plain - under, -20 * math.log10(cut.DIP), delta=1.5)

    def test_the_loudness_reaches_the_target(self):
        self.assertAlmostEqual(cut.loudness_of(self.out), -14, delta=1.2)

    def test_the_sound_has_a_hard_end_so_it_can_never_fill_the_disk(self):
        """`apad,atrim` alone ran on without an end in 5 of 24 runs of ffmpeg 9.1, about 0.6 GB each second."""
        root, asked = Path(self.home.name), []
        edit, data = (json.loads((root / name).read_text()) for name in ("07-edit/edit.json", "project.json"))
        silent, real = {"shots": edit["shots"], "sounds": []}, subprocess.run

        def run(command, **how):
            return real(command, **how) if command[0] == "ffprobe" else asked.append(command)

        with (
            patch.object(cut.subprocess, "run", run),
            patch.object(cut, "loudness_of", lambda _: -20),
        ):
            cut.mix(root, edit, data, -14, root / "sound.wav")
            cut.mix(root, silent, {"shots": []}, -14, root / "sound.wav")
        rough = [command for command in asked if command[-1].endswith("rough.wav")]
        self.assertEqual([command[command.index("-t") :][:2] for command in rough], [["-t", "4.5000"]] * 2)

    def test_a_sound_from_the_middle_of_its_file_starts_where_the_list_says(self):
        """`apad,atrim` lost the start of the first sound, and the whole sound of a film came 5.7 s too early."""
        root = Path(self.home.name)
        edit = json.loads((root / "07-edit/edit.json").read_text())
        bed = {"path": "04-sound/bed/v001/bed.mov", "from": 2.5, "at": 3}
        cut.mix(root, {"shots": edit["shots"], "sounds": [bed]}, {"shots": []}, None, root / "late.wav")
        self.assertLess(loud(root / "late.wav", 0, 2.9), -80)
        self.assertGreater(loud(root / "late.wav", 3.1, 1.3), -30)
        self.assertAlmostEqual(cut.heard(root / "late.wav"), 4.5, places=2)

    def test_the_bed_goes_down_under_a_voice_that_is_placed_like_a_sound(self):
        root, edit = Path(self.home.name), {"shots": []}
        line = {"path": "04-sound/line/v001/line.mov", "at": 2, "speech": True}
        edit["sounds"] = [line, line | {"at": 5, "from": 0.5}, line | {"at": 8, "speech": False}]
        self.assertEqual(cut.speech(root, edit, {"shots": []}), [(2, 3), (5, 5.5)])

    def test_a_film_of_the_wrong_length_is_refused(self):
        root = Path(self.home.name)
        with patch.object(cut, "length_of", lambda _: 9.0), self.assertRaisesRegex(SystemExit, "4.5.*9"):
            cut.right_length(self.out, {})
        self.assertFalse((root / "08-exports/none.mp4").exists())

    def test_no_script_pads_a_sound_without_an_end(self):
        scripts = [path for path in Path(cut.__file__).parent.glob("*.py") if not path.name.startswith("test_")]
        self.assertEqual([path.name for path in scripts if re.search(r"apad(?!=whole_dur)", path.read_text())], [])

    def test_a_film_that_appears_while_another_one_is_made_stays(self):
        root = Path(self.home.name)
        out = root / "08-exports/twice.mp4"

        def mix(*given):
            out.write_bytes(b"the other film")
            return real(*given)

        real = cut.mix
        with patch.object(cut, "mix", mix), self.assertRaises(FileExistsError):
            cut.render(root / "project.json", out, SIZE, 0)
        self.assertEqual(out.read_bytes(), b"the other film")

    def test_it_never_writes_over_a_film(self):
        with self.assertRaises(SystemExit):
            cut.render(Path(self.home.name) / "project.json", self.out)


if __name__ == "__main__":
    unittest.main()
