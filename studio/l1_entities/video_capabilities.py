"""Static facts that the video form and controller need from a model."""

from dataclasses import dataclass, replace

from studio.l1_entities.capabilities import LookRow, Template
from studio.l1_entities.errors import InvalidJob, UnsupportedMode
from studio.l1_entities.estimate_stages import Stage, check_parts
from studio.l1_entities.lora import Lora, LoraUse, check_offer, parse_loras
from studio.l1_entities.reference import (
    AUDIO,
    CLIP,
    DRIVE,
    KEYFRAME,
    PICTURE,
    REFERENCE,
    SOURCE,
    VIDEO,
    ReferenceKind,
    ReferenceStrength,
)
from studio.l1_entities.reference_rows import ReferenceRows

# How a runtime names the sound of the source clip it shows the prompt: never, only when the source
# carries sound, or always, because it hands the model a soundtrack either way.
SOURCE_SOUND_NEVER = "never"
SOURCE_SOUND_WHEN_PRESENT = "when_present"
SOURCE_SOUND_ALWAYS = "always"
SOURCE_SOUND_LABELS = (SOURCE_SOUND_NEVER, SOURCE_SOUND_WHEN_PRESENT, SOURCE_SOUND_ALWAYS)

# The largest clip an edit takes. The request reader sizes its body cap from this number,
# because a clip crosses as base64 inside JSON: a cap below the encoded size would refuse a
# clip this limit accepts. One home for the number keeps the two from drifting apart.
MAX_CLIP_MEGABYTES = 64.0


@dataclass(frozen=True)
class VideoShape:
    ratio: str
    width: int
    height: int


@dataclass(frozen=True)
class VideoMode:
    """One thing the form can make, and everything it brings to the form.

    The image side declares its modes the same way, and for the same reason: what a mode takes
    and what it says are its own. `needs_clip` is the whole difference in inputs here, and the
    words follow it: an edit is handed a clip and says so on the box, the references and the
    button that starts it.
    """

    id: str
    label: str
    needs_clip: bool = False
    # A run that draws a clip can be driven by an audio track; a run that changes a clip
    # takes the clip as its whole input, so it takes no audio.
    accepts_audio: bool = False
    # The prompt aids this mode adds after the words. A mode whose text is a trigger word
    # carries none: the Look would be appended to the trigger and fight it.
    looks: tuple[LookRow, ...] = ()
    min_references: int = 0
    max_references: int = 0
    prompt_label: str = "Prompt"
    placeholder: str = ""
    """What this mode's prompt box asks for, said in the box itself rather than under the
    switch. A mode that leaves it empty keeps whatever the form ships with."""
    run_label: str = "Generate video"
    max_pictures: int = 0
    """How many pictures of who or what to show a clip takes, on no frame of their own. The
    prompt names each one as <Picture n>. Zero offers none."""
    pictures_with_keyframes: bool = False
    """Whether a clip can take pictures and keyframes together. An engine that runs them as
    two workflows takes one kind or the other."""
    clips_with_keyframes: bool = False
    """Whether a clip can take reference clips and keyframes together. An engine that has not
    shown the two in one layout takes one kind or the other."""
    keyframes_at_ends: bool = False
    """Whether a keyframe sits only on the first or the last frame. An engine that takes no
    keyframe between them refuses one there, so the form places none there."""
    numbered_keyframes: bool = False
    """Whether the engine packs keyframes as pictures, so the prompt names them first as
    <Picture n> and the pictures after them."""
    numbered_keyframes_beside_pictures: bool = True
    """Whether numbered keyframes keep their numbers when the run also takes pictures, reference
    clips or audio references. An engine that puts keyframes into the video rows beside listed
    media shows only that media to its vision tower, so there only the media is numbered."""
    reference_audio: bool = False
    """Whether an audio track is a reference like the pictures rather than a soundtrack. Such a
    track needs a picture beside it, the prompt names it as <Audio 1>, and it follows the
    pictures' rule for keyframes."""
    default_audio_role: str = ""
    """What a track sent without a role does: `drive` or `reference`, and empty on a mode that
    takes no track. A mode that declares both roles names it, so the order of its kinds never
    decides it. A mode with one role takes that one."""
    derived_default_audio_role: bool = False
    """True when the studio filled `default_audio_role` rather than the mode naming it, so a copy
    of the mode with other audio kinds fills it again."""
    audio_role_required: bool = False
    """Whether a track must name its role here. A mode sets it when its one role is not what a track
    without a role means on the model, so such a track is refused rather than read another way."""

    references: tuple[ReferenceKind, ...] = ()
    """The reference contract this mode exposes to the API and the page. Filled from the
    fields above when a model does not declare it. A declared contract fills those fields in
    turn, and `default_audio_role` decides what a track sent without a role does."""
    lists_media: bool = False
    """Whether the `references` array takes this mode's reference clips and audio references,
    in the order the model reads them. A mode says so itself: a mode without it takes
    keyframes and pictures there, and its track only in its own field, as it always has."""
    derived_references: bool = False
    """True when the studio built `references` from the fields above rather than the model
    declaring it. A copy of the record builds it again from those fields, so a field changed
    on the copy changes the contract, and the contract never overwrites the field."""
    max_media_references: int | None = None
    """The most pictures, reference clips and audio references one run takes together, or
    None when each kind's own limit is the only one."""
    page_form: bool = True
    """Whether the page's form draws this mode. A mode whose inputs the form has no control
    for yet, such as a source clip, stays in the API and off the form."""
    takes_loras: bool = True
    """Whether a run in this mode applies LoRAs. A mode without them offers none, and refuses a
    pick, whatever modes a LoRA names."""
    can_skip_audio: bool | None = None
    """Whether a run in this mode can leave its sound out. None takes the model's
    `can_skip_audio` for a mode that draws a new clip, and False for a mode that reads a clip:
    an edit or a source mode keeps the sound it works on or writes."""
    derived_can_skip_audio: bool = False
    """True when the studio filled `can_skip_audio` from the model's rather than the mode
    declaring it, so a copy of the record with another model value fills it again."""
    loras_with_audio: bool | None = None
    """Whether a run in this mode that follows an audio track can also apply LoRAs. None takes the
    model's `loras_with_audio`."""
    derived_loras_with_audio: bool = False
    """True when the studio filled `loras_with_audio` from the model's rather than the mode
    declaring it, so a copy of the record with another model value fills it again."""
    source_label: bool = False
    """Whether the prompt names the source clip, as <Video 1>, ahead of the pictures. An engine
    that reads the source as a reference to edit sets it; one that continues or scores the
    clip does not."""
    max_reference_rows: ReferenceRows | None = None
    """The packed rows the references of a run may take together: its clips, its pictures, its
    sounds and a track in the reference role. None sets no budget. It is not the whole
    conditioning: the source clip of an edit, the keyframes and a drive track keep their own
    limits, and the memory estimate charges them. A plan and a run count alike: each picture at
    its own size, or at 4:1 when a plan has only `picture_count`, and each clip, sound and
    reference track at the target's length."""
    source_sound_label: str = SOURCE_SOUND_NEVER
    """Whether the prompt names the source clip's sound as <Audio 1>, ahead of its <Video 1>: never,
    `when_present` when the source carries sound, or `always`. It follows what the runtime hands
    the model, so the plan's labels name what the run's prompt does."""
    adds_frames: bool = False
    """Whether a source mode makes new frames after its clip. Such a mode takes `num_frames` as
    the count of new frames, within the backend's own frame range. A source mode without it
    keeps the clip's length and refuses `num_frames`."""
    sized_source: bool = False
    """Whether a source mode makes a clip of the size and length the request names, as a
    generate run does, rather than the source's own. An edit sets it: it remakes its source on
    a canvas the person picks. An extend or a video-to-audio run keeps the source's size."""
    max_frames: int | None = None
    """The most frames a run in this mode takes, when it is fewer than the backend's
    `max_frames`. An extend that puts the source's last frame in the same clip as the new ones
    has one clip length less room. None keeps the backend's limit."""
    estimate: "VideoEstimate | None" = None
    """This mode's own time constants, read by the same formula as the model's. A source mode
    whose run costs what no Generate fit holds sets it; None takes the model's."""
    lora_estimate: "VideoEstimate | None" = None
    """The time constants of a run in this mode whose picked LoRA brings its own transformer
    calls, such as Remake. None leaves that run without a figure."""
    no_fast: str = ""
    """Why a run in this mode has no Fast mode, in the words its refusal uses. Empty when the
    mode takes Fast mode wherever the model does."""

    def numbers_keyframes(self, listed: int) -> bool:
        """Whether a run with this many pictures, reference clips and audio references names its
        keyframes as <Picture n>."""
        return self.numbered_keyframes and (self.numbered_keyframes_beside_pictures or not listed)

    def kind(self, name: str, role: str = "") -> ReferenceKind | None:
        """The kind this mode takes by that name, and for audio by that role, or None."""
        for kind in self.references:
            if kind.kind == name and (not role or kind.role == role):
                return kind
        return None


@dataclass(frozen=True)
class VideoAdapter:
    """One edit recipe, and the prompt and strength that go with it.

    An empty file denotes Custom, which conditions on the clip without a task LoRA.

    The prompt is not decoration here. These adapters are triggered: four of them answer to a
    literal word, one wants an empty prompt, one wants the empty scene described rather than
    the thing to remove named. A person cannot guess that, so each adapter carries the text
    the page seeds into the box, and `prompt_mode` says what the box accepts:
    "text" for a prompt it needs, "optional" for one it reads if it is there, and "empty"
    for one it refuses.

    The sampling recipe is not a page control: `stage_2_conditioning` is a fact about how
    this adapter was measured, because the pipeline we drive samples eight sigmas at CFG 1.0
    and a card's step count or guidance would be a knob the engine ignores.
    """

    id: str
    label: str
    hint: str
    mode: str
    file: str
    prompt: str = ""
    prompt_mode: str = "text"
    strength: float = 1.0
    min_strength: float = 0.0
    max_strength: float = 2.0
    strength_step: float = 0.05
    stage_2_conditioning: bool = False
    min_references: int = 0
    max_references: int = 0
    reference_frame_index: int | None = None
    doubles_output: bool = False
    """The card renders at twice the reference's width and height. The form asks for the
    doubled shape, and the controller accepts one for this adapter and no other. Only the
    pixel spatial upscaler does this."""
    width: int = 0
    height: int = 0
    num_frames: int = 0
    """The size and length the card trained at. Zero means the run takes the clip's own. An
    effect is trained at one geometry, and a run at another leaves the distribution: clean
    plate at 384 x 384 kept the crowd, at 1024 x 576 and 49 frames it emptied the street."""
    card: str = ""
    """The collection the effect's weights come from, when they are fetched. Empty means the
    weights are the person's own to place, and the studio does not go looking for them."""
    cost_factor: float = 1.0
    """How this effect's time compares with the edit fit of `VideoEstimate`, which most of the
    effects follow. An effect whose measured runs sit off that fit says by how much here."""
    seconds: tuple[float, float, float] | None = None
    """This effect's own time fit, (overhead, step_cost, exponent): overhead + step_cost x
    (thousands of output tokens) ^ exponent. None takes the model's edit fit and
    `cost_factor`."""

    def __post_init__(self) -> None:
        if self.mode not in ("generate", "edit"):
            raise ValueError(f"an adapter's mode is generate or edit, not {self.mode!r}")
        if self.prompt_mode not in ("text", "optional", "empty"):
            raise ValueError(f"an adapter's prompt_mode is text, optional or empty, not {self.prompt_mode!r}")
        if self.prompt_mode == "empty" and self.prompt:
            raise ValueError(f"{self.id} refuses a prompt, so it cannot seed one")


@dataclass(frozen=True)
class VideoEstimate:
    """The constants behind the time that a clip costs, over the thousands of latent tokens
    of the clip. `video_estimate.py` holds the formula.

    Each pair is a constant and a slope. A Generate run loads with `load`, runs the steps of
    stage 1 on a quarter of the tokens and the steps of stage 2 on all of them, each as
    a N + b N^2, and decodes with `decode`, which grows with the megapixels of all the frames.
    `scale` turns that run into this runner's seconds, and `pack_factor` scales it for the
    precision of the weights. `fixed_seconds` is paid once per clip: the loads and the prompt
    pass. A request without the prompt pass saves `enhance_seconds` of it. Each LoRA adds
    `lora_seconds`. An audio track takes the guided path, which multiplies the clip by
    `guided_factor`, and so does a reference image when `guided_with_references` is set.
    `fixed_parts` names the pieces of `fixed_seconds` less `enhance_seconds`, in seconds that
    add up to it; a plan reports the prompt pass as one more stage when the clip pays for it.
    An Edit takes `edit`, a constant and a slope over the tokens of the output, with the
    loads of a clip as its floor. `edit_setup_seconds` is that floor and an Edit's reported
    setup when the Generate fit moved without an Edit run; None takes `fixed_seconds` less
    `enhance_seconds`. `excludes` names the time that no figure holds.

    A model with one stage sets `forwards` to the steps of its schedule. Its run then has no
    stage 1: it takes that many steps of `stage_2` on all the tokens.

    `picture_tokens` is the thousands of tokens that one picture adds to each step of a clip
    without a track, or of any clip when `track_adds_no_time` is set. A picture is encoded at its own size, not the clip's, so the figure does
    not move with the clip. A clip with a track keeps `guided_factor`, which was measured with
    a picture in it.

    A model whose Fast mode takes fewer transformer calls sets `fast_forwards`: a plan with
    Fast mode uses that count, and it no longer names the speedup as excluded time.
    `mux_seconds` is the seconds per second of clip that the audio mux and encode take, paid
    once per clip.
    """

    load: tuple[float, float]
    stage_1: tuple[float, float]
    stage_2: tuple[float, float]
    decode: tuple[float, float]
    scale: float = 1.0
    pack_factor: float = 1.0
    fixed_seconds: float = 0.0
    enhance_seconds: float = 0.0
    lora_seconds: float = 0.0
    guided_factor: float = 1.0
    guided_with_references: bool = False
    picture_tokens: float = 0.0
    edit: tuple[float, float] = (0.0, 0.0)
    edit_setup_seconds: float | None = None
    excludes: tuple[str, ...] = ()
    forwards: int = 0
    fast_forwards: int = 0
    mux_seconds: float = 0.0
    fixed_parts: tuple[Stage, ...] = ()
    drive_adds_no_time: bool = False
    """A drive track costs what the clip without a track costs, on a model whose fit prices
    a reference track. A plan with a drive then reads the fit without `guided_factor`."""
    track_adds_no_time: bool = False
    """A track of either role costs what the clip without a track costs: the model runs no
    guidance. A plan with a track then reads the fit as if it had none, pictures included."""
    source_edge: int = 0
    """The short edge a sized source, such as the clip an edit remakes, goes on. A model that sets
    it prices the source; 0 leaves the source out of the figure, and a plan names it."""
    source_rows: tuple[float, float] = (0.0, 0.0)
    """The thousands of rows a source adds to each step: per latent frame of the clip, and per
    thousand tokens of the source on `source_edge`."""
    source_seconds: tuple[float, float] = (0.0, 0.0)
    """A source's cost paid once per clip: a constant and a slope over its thousands of tokens."""
    source_area: float = 1344 / 768
    """The longest side a source keeps per pixel of its short side: diffusers' canvas rule, where
    a 768 short edge holds at most 768 x 1344. 0
    keeps the clip's own shape, for an engine that reads the source on its own canvas."""
    source_frames: int = 0
    """The most frames of the source a step reads, such as the history an extend carries. 0 reads
    every frame the plan counts."""
    large_canvas: tuple[int, float] = (0, 1.0)
    """A canvas of more pixels than the first number multiplies each forward by the second. A
    mode whose forwards step up past a canvas, as Flash's video to audio does, sets it."""

    def __post_init__(self):
        check_parts(self.fixed_parts, self.fixed_seconds - self.enhance_seconds, "The fixed cost")


@dataclass(frozen=True)
class VideoCapabilities:
    backend_id: str
    name: str
    badge: str
    description: str
    shapes: tuple[VideoShape, ...]
    """Every size the model renders, lowest first within each shape.

    A shape appears in the order its first size does, and the first size of the shape named
    by `default_shape_ratio` is the one the form opens on: the lowest rung, because a prompt
    is usually tried before it is worth four minutes. The form draws one button per shape and
    one per size of the shape in front.
    """
    default_shape_ratio: str
    min_frames: int
    max_frames: int
    frame_step: int
    duration_presets: tuple[int, ...]
    default_frames: int
    frame_rate: int
    max_references: int
    min_reference_strength: float
    max_reference_strength: float
    reference_strength_step: float
    default_reference_strength: float
    min_seed: int | None
    max_seed: int | None
    min_dimension: int
    max_dimension: int
    dimension_step: int
    # The prompt aids this model was sampled on, in the same shape the image modes use, and
    # empty for a model that was never sampled. A template whose text names the reference
    # image is offered only while the video carries one, the way an image template that names
    # the region token is offered only while the brush is available.
    templates: tuple[Template, ...] = ()
    # The modes the form offers, and the adapters each one can carry. Both are empty for a
    # backend that has one way of working and no adapters, which is what the form draws then:
    # no mode switch, no adapter picker.
    modes: tuple[VideoMode, ...] = ()
    adapters: tuple[VideoAdapter, ...] = ()
    max_clip_megabytes: float = MAX_CLIP_MEGABYTES
    """The largest clip an edit will take. A conditioning clip is decoded whole, so the form
    refuses one past this rather than letting a run die in the pipeline."""
    # The weights' precision, recorded with every saved clip: a file that does not say whether
    # it came from bf16 or a quantized build cannot be compared with another one later.
    precision: str = "bf16"
    max_audio_megabytes: float = 32.0
    """The largest audio track a run will take. The track crosses the request as base64, so
    it sits well under the request's own ceiling, which the HTTP server sizes from the clip
    limit and the base64 cost of sending one."""
    fast_mode: bool = False
    """Whether this backend accepts the optional faster render path."""
    fast_mode_note: str = ""
    """What Fast mode changes on this backend, in the form's words. Empty keeps the form's
    own note, which describes the LTX-2.5 float16 path."""
    can_skip_audio: bool = False
    """Whether a Generate run can leave its audio track out of the file.

    The clip's audio is generated jointly with the video. The engine can skip the
    decode and the mux, which saves that work and writes a silent MP4. An Edit has
    no such choice: its output is the clip it was given, and it takes no audio input."""
    audio_track_note: str = ""
    """What the audio switch and an audio track do on this backend, in the form's words. Empty
    keeps the form's own note, which says a clip that follows a track keeps it."""
    loras: tuple[Lora, ...] = ()
    """The LoRAs a clip can pick, in every mode. A model that offers none hides the picker."""
    max_loras: int = 0
    """How many LoRAs one clip takes. Each one costs memory for the whole run."""
    loras_with_audio: bool = False
    """Whether a clip that follows an audio track can also pick LoRAs. An engine whose audio
    path cannot apply them says so here, and the form clears the picks when a track is set. A
    mode can say otherwise for itself."""
    estimate: VideoEstimate | None = None
    """The constants of the time that a clip costs. None means that a plan names no seconds."""
    load_seconds: float | None = None
    """The seconds a cold load takes when the clip's figure excludes the load, or None when
    unmeasured. A figure whose fixed part holds the loads needs none."""
    may_add: tuple[Stage, ...] = ()
    """A cost that a first run may add and no figure holds, such as compiling a new shape."""
    engine: str = "mlx"
    """The engine this build runs on. The same model id can be offered on MLX and CUDA."""
    max_media_megabytes: float = MAX_CLIP_MEGABYTES
    """The most media one run takes on a mode that lists media or takes a source, summed over
    the bytes sent in every field: each picture, still, track and clip, and the source. A plan
    checks the same sum. Other modes have no media budget; the body cap bounds them. A run
    that carries a reference clip, an audio reference or a source clip checks its stills again
    as decoded. The request reader sizes its body cap for one clip of `MAX_CLIP_MEGABYTES`, so
    the budget stays at or under that, and a run inside it never meets the cap."""
    most_pixels: int = 0
    """The most pixels of the canvas a source clip is read on. 0 takes the largest size the
    model makes."""
    private_media_reviewed: bool = False
    """Whether this runtime's path for reference clips, audio references and source clips
    keeps the private-operation contract. A private run that carries one of them is refused
    until the path is reviewed."""
    prompt_profile: str = ""
    """Prompt Assistant profile inherited by variants that share this writing guide."""

    def __post_init__(self) -> None:
        check_offer(self.loras, self.max_loras, f"video model {self.backend_id!r}")
        modes = {mode.id for mode in self.modes} or {"generate"}
        unknown = sorted({mode for lora in self.loras for mode in lora.modes} - modes)
        if unknown:
            raise ValueError(f"a LoRA of video model {self.backend_id!r} names modes it lacks: {', '.join(unknown)}")
        if self.max_media_megabytes > MAX_CLIP_MEGABYTES:
            raise ValueError(f"the media budget cannot pass the {MAX_CLIP_MEGABYTES:g} MB the request reader takes")
        for mode in self.modes:
            _check_listing(mode)
            _check_source_sound(mode)
            if mode.can_skip_audio and not mode.derived_can_skip_audio and not self.can_skip_audio:
                raise ValueError(f"mode {mode.id!r} leaves its sound out, so the model declares can_skip_audio")
        modes = tuple(self._with_silence(self._with_references(mode)) for mode in self.modes)
        object.__setattr__(self, "modes", tuple(self._with_lora_audio(mode) for mode in modes))

    def _with_silence(self, mode: VideoMode) -> VideoMode:
        if mode.can_skip_audio is not None and not mode.derived_can_skip_audio:
            return mode
        reads_clip = mode.needs_clip or mode.kind(SOURCE) is not None
        return replace(mode, can_skip_audio=self.can_skip_audio and not reads_clip, derived_can_skip_audio=True)

    def _with_lora_audio(self, mode: VideoMode) -> VideoMode:
        if mode.loras_with_audio is not None and not mode.derived_loras_with_audio:
            return mode
        return replace(mode, loras_with_audio=self.loras_with_audio, derived_loras_with_audio=True)

    def _with_references(self, mode: VideoMode) -> VideoMode:
        """The mode's reference contract, and the fields a client and the controller read
        from it. A declared contract wins; otherwise the fields above derive one."""
        if mode.references and not mode.derived_references:
            keyframe = mode.kind(KEYFRAME)
            picture = mode.kind(PICTURE)
            role = _default_audio_role(mode)
            return replace(
                mode,
                min_references=keyframe.minimum if keyframe else 0,
                max_references=keyframe.maximum if keyframe else 0,
                max_pictures=picture.maximum if picture else 0,
                keyframes_at_ends=bool(keyframe and keyframe.positions == (0, -1)),
                accepts_audio=bool(role),
                reference_audio=role == REFERENCE,
                default_audio_role=role,
                derived_default_audio_role=not _named_role(mode),
            )
        kinds = self._reference_kinds(mode)
        return replace(
            mode,
            references=kinds,
            derived_references=True,
            default_audio_role=_default_audio_role(replace(mode, references=kinds)),
            derived_default_audio_role=not _named_role(mode),
        )

    def _reference_kinds(self, mode: VideoMode) -> tuple[ReferenceKind, ...]:
        kinds = []
        if mode.max_references:
            kinds.append(
                ReferenceKind(
                    KEYFRAME,
                    mode.min_references,
                    mode.max_references,
                    positions=(0, -1) if mode.keyframes_at_ends else None,
                    strength=ReferenceStrength(
                        self.min_reference_strength,
                        self.max_reference_strength,
                        self.default_reference_strength,
                        self.reference_strength_step,
                    ),
                )
            )
        if mode.max_pictures:
            kinds.append(ReferenceKind(PICTURE, 0, mode.max_pictures))
        if mode.needs_clip:
            kinds.append(ReferenceKind(CLIP, 1, 1))
        if mode.accepts_audio:
            if mode.reference_audio:
                kinds.append(ReferenceKind(AUDIO, 0, 1, requires=(PICTURE,), role=REFERENCE))
            else:
                kinds.append(ReferenceKind(AUDIO, 0, 1, role=DRIVE))
        return tuple(kinds)

    def parse_loras(self, raw: object, mode: str) -> tuple[LoraUse, ...]:
        """The LoRAs a request picks, checked against the ones this model offers in this mode."""
        picks = parse_loras(raw, self.loras, self.max_loras, mode)
        if picks and not self.mode(mode).takes_loras:
            raise InvalidJob("This mode takes no LoRAs.", "video.no_loras")
        return picks

    def with_loras(self, mode: VideoMode, picks: tuple[LoraUse, ...]) -> VideoMode:
        """The mode with the inputs its picked LoRAs add or take away: the keyframes a LoRA adds,
        and no listed media (plain pictures, reference clips, audio references) under a LoRA that
        takes no plain pictures."""
        chosen = [lora for lora in self.loras if any(pick.id == lora.id for pick in picks)]
        added = [lora.keyframes for lora in chosen if lora.keyframes[1]]
        if not added and all(lora.pictures for lora in chosen):
            return mode
        kept = all(lora.pictures for lora in chosen)
        references = tuple(kind for kind in mode.references if kind.kind != KEYFRAME or not added)
        references = tuple(kind for kind in references if kept or not _listed(kind, mode))
        if added:
            fewest = max(low for low, _ in added)
            most = min(high for _, high in added)
            if fewest > most:
                raise InvalidJob(
                    "The picked LoRAs need keyframe counts that do not overlap. Pick one of them.",
                    "video.lora_keyframes",
                )
            references += (ReferenceKind(KEYFRAME, fewest, most),)
        role = mode.default_audio_role
        if not kept and mode.kind(AUDIO, DRIVE) is not None:
            # A reference needs a picture, and this LoRA takes the pictures away, so a track sent
            # without a role can only be the soundtrack.
            role = DRIVE
        return self._with_references(
            replace(mode, references=references, derived_references=False, default_audio_role=role)
        )

    def source_canvas(self, width: int, height: int) -> tuple[int, int]:
        """The canvas a source of this size is read on: its own size on the grid, or scaled down
        until it fits the largest side and `most_pixels`, then put on the grid. A source whose
        short side falls under `min_dimension` there is refused, as the run refuses it. The MLX
        gateway reads the same canvas. The CUDA child floors the short side first and takes the
        long side from it, so its long side can be one grid step shorter: this canvas never reads
        smaller than the run's."""
        step = self.dimension_step
        most = self.most_pixels or max(shape.width * shape.height for shape in self.shapes)
        grid = [max(step, round(side / step) * step) for side in (width, height)]
        if max(grid) > self.max_dimension or grid[0] * grid[1] > most:
            scale = min(self.max_dimension / max(width, height), (most / (width * height)) ** 0.5)
            grid = [max(step, int(side * scale) // step * step) for side in (width, height)]
        if min(grid) < self.min_dimension:
            raise InvalidJob(
                f"This model takes a source clip whose short side is at least {self.min_dimension} pixels once "
                f"it fits in {self.max_dimension} pixels a side and {most} pixels.",
                "video.source_too_small",
                low=str(self.min_dimension),
                high=str(self.max_dimension),
                pixels=str(most),
            )
        return grid[0], grid[1]

    def mode(self, mode_id: str) -> VideoMode:
        """The mode with this id. A backend with no modes has one, and it is generate."""
        if not self.modes:
            return VideoMode("generate", "Generate")
        for mode in self.modes:
            if mode.id == mode_id:
                return mode
        raise UnsupportedMode(f"This video model has no {mode_id} mode.", "video.mode_unsupported", mode=mode_id)

    def adapters_for(self, mode_id: str) -> tuple[VideoAdapter, ...]:
        return tuple(adapter for adapter in self.adapters if adapter.mode == mode_id)


def _named_role(mode: VideoMode) -> str:
    """The default role the mode itself names, or empty when it names none."""
    return "" if mode.derived_default_audio_role else mode.default_audio_role


def _listed(kind: ReferenceKind, mode: VideoMode) -> bool:
    """Whether a kind is listed media that a LoRA without plain pictures takes away: a picture, a
    reference clip, or an audio reference on a mode with no drive. On a mode with a drive the audio
    reference stays, and what that reference needs beside it refuses it once the pictures and
    clips are gone. A track sent without a role then drives: `with_loras` makes it the default."""
    if kind.kind in (PICTURE, VIDEO):
        return True
    return kind.kind == AUDIO and kind.role == REFERENCE and mode.kind(AUDIO, DRIVE) is None


def _default_audio_role(mode: VideoMode) -> str:
    """The role of a track sent without one, from the mode's audio kinds. A mode without a track
    has none, whatever it names, so a copy that drops its track stays valid."""
    roles = {kind.role for kind in mode.references if kind.kind == AUDIO}
    if not roles:
        return ""
    named = _named_role(mode)
    if named:
        if named not in roles:
            raise ValueError(f"mode {mode.id!r} defaults its track to {named!r}, a role it lacks")
        return named
    if len(roles) > 1:
        raise ValueError(f"mode {mode.id!r} takes a drive track and an audio reference, so it names default_audio_role")
    return roles.pop()


def _check_source_sound(mode: VideoMode) -> None:
    if mode.source_sound_label not in SOURCE_SOUND_LABELS:
        raise ValueError(
            f"mode {mode.id!r} names its source's sound {mode.source_sound_label!r}, not one of {SOURCE_SOUND_LABELS}"
        )
    if mode.source_sound_label != SOURCE_SOUND_NEVER and not mode.source_label:
        raise ValueError(f"mode {mode.id!r} names its source's sound, so it names the source too: set source_label")


def _check_listing(mode: VideoMode) -> None:
    """A mode that takes a reference clip, or more audio references than the one track, can
    receive them only in the `references` array, so it must list media."""
    if mode.lists_media:
        return
    if mode.kind(VIDEO) is not None:
        raise ValueError(f"mode {mode.id!r} takes reference clips, so it lists media")
    sounds = mode.kind(AUDIO, REFERENCE)
    if sounds is not None and sounds.maximum > 1:
        raise ValueError(f"mode {mode.id!r} takes {sounds.maximum} audio references, so it lists media")
