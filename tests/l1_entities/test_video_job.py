import pytest

from studio.l1_entities.video_job import (
    VideoAudio,
    VideoClipReference,
    VideoJob,
    VideoPicture,
    VideoReference,
    VideoResult,
    VideoSource,
)


def test_video_job_keeps_prompt_settings_and_keyframes():
    reference = VideoReference(name="frame.png", png=b"png", frame_index=24, strength=0.8)
    job = VideoJob(
        prompt="A kite rises above the beach",
        width=960,
        height=544,
        num_frames=145,
        frame_rate=24,
        seed=42,
        references=(reference,),
    )

    assert job.references == (reference,)
    assert (job.width, job.height, job.num_frames, job.frame_rate, job.seed) == (960, 544, 145, 24, 42)


def test_video_result_can_hold_an_mp4_or_a_stub_record():
    result = VideoResult(mp4=None, width=768, height=768, num_frames=145, frame_rate=24, seed=None, stub=True)

    assert result.mp4 is None and result.stub is True


def job(**fields):
    return VideoJob("A kite", 960, 544, 145, 24, 42, **fields)


def test_a_job_without_an_order_reads_its_pictures_then_a_reference_track():
    pictures = (VideoPicture("a.png", b"a"), VideoPicture("b.png", b"b"))
    track = VideoAudio(b"RIFF", "voice.wav")

    assert job(pictures=pictures).reference_media() == pictures
    assert job(pictures=pictures, audio=track, audio_role="reference").reference_media() == (*pictures, track)
    assert job(pictures=pictures, audio=track, audio_role="drive").reference_media() == pictures


def test_an_order_interleaves_pictures_clips_and_audio_references():
    picture = VideoPicture("cast.png", b"p")
    clip = VideoClipReference("walk.mp4", b"v", with_sound=True)
    sound = VideoAudio(b"OggS", "rain.ogg")
    track = VideoAudio(b"RIFF", "voice.wav")

    ordered = job(
        pictures=(picture,),
        clips=(clip,),
        sounds=(sound,),
        order=("video", "audio", "picture"),
        audio=track,
        audio_role="reference",
    )

    assert ordered.reference_media() == (clip, sound, picture, track)


def test_an_order_names_every_reference_once():
    with pytest.raises(ValueError, match="order"):
        job(clips=(VideoClipReference("walk.mp4", b"v"),), order=("picture",))
    with pytest.raises(ValueError, match="order"):
        job(clips=(VideoClipReference("walk.mp4", b"v"),))


def test_a_track_role_is_drive_or_reference():
    assert job().audio_role == "drive"
    with pytest.raises(ValueError, match="drive or reference"):
        job(audio_role="soundtrack")


def test_a_reference_clip_is_motion_only_unless_it_keeps_its_sound():
    assert VideoClipReference("walk.mp4", b"v").with_sound is False


def test_a_source_is_the_clip_a_run_keeps():
    source = VideoSource("take.mp4", b"mp4")

    assert job(source=source).source == source


def test_a_track_starts_at_its_offset():
    assert job().audio_start_seconds == 0.0
    assert job(audio_start_seconds=2.5).audio_start_seconds == 2.5
    for value in (-1.0, float("nan"), float("inf")):
        with pytest.raises(ValueError, match="start"):
            job(audio_start_seconds=value)


def test_a_result_reads_its_measured_length_before_its_frames_at_its_rate():
    assert VideoResult(None, 512, 288, 121, 24, 7).seconds == pytest.approx(121 / 24)
    assert VideoResult(None, 512, 288, 138, 28, 7, duration=5.003).seconds == 5.003
    assert VideoResult(None, 512, 288, 0, 0, 7).seconds == 0.0
