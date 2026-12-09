"""A video request, its keyframes, and the encoded result."""

import math
from dataclasses import dataclass, field

from studio.l1_entities.lora import LoraSkip, LoraUse
from studio.l1_entities.reference import AUDIO, DRIVE, PICTURE, REFERENCE, ROLES, VIDEO


@dataclass(frozen=True)
class VideoReference:
    name: str
    png: bytes
    frame_index: int
    strength: float


@dataclass(frozen=True)
class VideoPicture:
    """A picture of who or what the clip shows, on no frame of its own.

    The prompt names it as <Picture n>, numbered in the order the request lists the pictures.
    A keyframe is a `VideoReference` instead: it pins one frame of the clip."""

    name: str
    png: bytes


@dataclass(frozen=True)
class VideoEdit:
    """A run that changes a clip it was given, and the adapter that does it.

    The adapter's own facts travel with the job because the runner is the last place that
    knows nothing: the controller reads them off the capabilities and hands them over, so the
    command line is built from the job alone.
    """

    adapter: str
    strength: float
    lora_file: str
    clip: bytes
    clip_name: str
    stage_2_conditioning: bool = False
    card: str = ""
    """The Lightricks collection the weights come from, when the studio may fetch them.
    Empty means the person placed the file themselves and the studio does not go looking."""


@dataclass(frozen=True)
class VideoAudio:
    """The track a run draws its clip against, and the name it came in under.

    The bytes stay as they arrived. The runner hands them to the engine's own environment,
    which decodes the container and writes the stereo PCM the audio VAE takes.
    """

    data: bytes
    name: str


@dataclass(frozen=True)
class VideoClipReference:
    """A clip the run reads as a reference, such as its motion or its camera, named in the
    prompt as <Video n>. The run does not change it and does not return it.

    `with_sound` conditions on the clip's own soundtrack as well. It is off by default: the
    sound adds rows to every step, and it takes an <Audio n> number before the clip's own."""

    name: str
    data: bytes
    with_sound: bool = False


@dataclass(frozen=True)
class VideoSource:
    """The clip a run keeps and works from: the clip it extends, or the clip it scores. The
    bytes stay as they arrived."""

    name: str
    data: bytes


@dataclass(frozen=True)
class VideoJob:
    prompt: str
    width: int
    height: int
    num_frames: int
    frame_rate: int
    seed: int | None
    references: tuple[VideoReference, ...] = field(default=())
    enhance: bool = False
    """Lengthen the prompt again inside the pipeline, with the video model's own enhancer.
    The studio's rewriter writes the longer text first, where it can be read and edited, and
    this is the model's own pass over whatever it is given. The pipeline replaces the prompt
    with what that pass writes and logs it as "Enhanced prompt: ...", which the runner reads
    and drops with the rest of the child's output, so the clip's record names the text the
    studio sent rather than the text the transformer read. Capturing that line is the way to
    close the gap, and it is measured rather than assumed: a run with the switch on logged
    the longer prompt."""
    edit: VideoEdit | None = None
    """Set for a run that changes a clip, and None for one that draws a clip."""
    audio: VideoAudio | None = None
    """Set for a run whose clip follows a track. On most backends the pipeline freezes the track
    and returns it in the output unchanged, so the run reads it as timing and mood, not as a
    source. A backend that sends `audio_track_note` reads it another way, which the note says."""
    fast_mode: bool = False
    """Use reduced transformer compute precision for this render; weights stay unchanged."""
    include_audio: bool = True
    """Write the audio the model generated jointly with the video.

    False writes a silent MP4 and saves the audio decode and mux. A run that follows a
    track keeps it: that audio is the input, and the controller refuses the pair."""
    loras: tuple[LoraUse, ...] = ()
    """The LoRAs this clip applies, checked against the model, in the order picked. The gateway
    resolves each id to its file; the job carries no path."""
    pictures: tuple[VideoPicture, ...] = ()
    """The pictures the clip shows, in the order the prompt numbers them."""
    audio_role: str = DRIVE
    """What `audio` is: a track the clip follows (`drive`), or a reference the model reads
    and writes a new soundtrack from (`reference`). The controller resolves it from the
    request's role, or from the mode when the request names none."""
    audio_start_seconds: float = 0.0
    """Where in the drive track the clip starts, in seconds. The clip's sound starts there too."""
    clips: tuple[VideoClipReference, ...] = ()
    """The reference clips, in the order the prompt numbers them."""
    sounds: tuple[VideoAudio, ...] = ()
    """The audio references the request listed, in the order the prompt numbers them."""
    order: tuple[str, ...] = ()
    """The kind of each listed reference, in the order the request sent them: picture, video
    or audio. The model reads its references in this order, so another order is another
    request. Empty means the pictures in their order, which is every request without a
    reference clip or an audio reference."""
    source: VideoSource | None = None
    """The clip an extend or a video-to-audio run keeps. On an extend, `num_frames` counts the
    new frames only."""
    mode: str = "generate"
    """The id of the mode the run is in, so a gateway whose modes share inputs, such as a source
    clip, tells an edit from an extend without guessing from the job's shape."""

    def __post_init__(self) -> None:
        if self.audio_role not in ROLES:
            raise ValueError(f"a track's role is drive or reference, not {self.audio_role!r}")
        if not math.isfinite(self.audio_start_seconds) or self.audio_start_seconds < 0:
            raise ValueError("a track's start is at or after 0 seconds")
        if not self.order and not (self.clips or self.sounds):
            return
        counts = (self.order.count(PICTURE), self.order.count(VIDEO), self.order.count(AUDIO))
        if len(self.order) != sum(counts) or counts != (len(self.pictures), len(self.clips), len(self.sounds)):
            raise ValueError("the reference order must name every picture, clip and audio reference once")

    def reference_media(self) -> tuple[VideoPicture | VideoClipReference | VideoAudio, ...]:
        """The references the model reads, in its order: the listed ones, then a track that
        is a reference, which goes last as it always has."""
        remaining = {PICTURE: iter(self.pictures), VIDEO: iter(self.clips), AUDIO: iter(self.sounds)}
        listed = tuple(next(remaining[kind]) for kind in self.order) if self.order else self.pictures
        track = (self.audio,) if self.audio is not None and self.audio_role == REFERENCE else ()
        return (*listed, *track)


@dataclass(frozen=True)
class VideoResult:
    mp4: bytes | None
    width: int
    height: int
    num_frames: int
    frame_rate: int
    seed: int | None
    stub: bool = False
    loras: tuple[LoraUse, ...] = ()
    """The LoRAs the clip ran with, each at the strength used. The host fills this from the
    job, so a gateway never has to."""
    duration: float | None = None
    """The clip's length in seconds as decoded, when the gateway measured it. A clip whose rate
    varies has no whole `frame_rate` that gives its length, so a reader takes `seconds` and
    never divides `num_frames` by `frame_rate` itself."""
    lora_skips: tuple[LoraSkip, ...] = ()
    """The LoRAs the run applied only in part, because the model removed blocks they reach."""

    @property
    def seconds(self) -> float:
        """The clip's length: the measured one, or the frames at the clip's own rate."""
        if self.duration is not None:
            return self.duration
        return self.num_frames / self.frame_rate if self.frame_rate else 0.0
