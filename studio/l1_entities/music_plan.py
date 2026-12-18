"""A versioned, reusable Music request plan built from a job and its result."""

from typing import Any

from studio.l1_entities.music_job import MusicJob, MusicResult

PLAN_VERSION = 1


def plan_document(job: MusicJob, result: MusicResult | None = None) -> dict[str, Any]:
    """The plan inputs, with the generated score and length when a result exists."""
    document: dict[str, Any] = {
        "plan_version": PLAN_VERSION,
        "kind": "music",
        "style": job.style,
        "lyrics": job.lyrics,
        "mode": job.mode,
        "seed": job.seed,
        "cot": job.cot,
        "abc": job.abc,
        "instrumental": job.instrumental,
        "steps": job.steps,
        "cfg_scale": job.cfg_scale,
        "transcription_task": job.transcription_task,
        "sampling": dict(job.sampling),
        "duration": job.duration,
        "max_duration": job.max_duration,
        "bpm": job.bpm,
        "keyscale": job.keyscale,
        "timesignature": job.timesignature,
        "language": job.language,
        "plan_caption": job.plan_caption,
        "loop_depth": job.loop_depth,
        "score_semitones": job.score_semitones,
        "score_octaves": job.score_octaves,
    }
    if job.mode == "retake":
        document.update(
            {
                "retake_seconds": job.retake_seconds,
                "retake_abc_prefix": job.retake_abc_prefix,
            }
        )
    if result is not None:
        document["score"] = result.score
        document["seconds"] = result.seconds
    return document
