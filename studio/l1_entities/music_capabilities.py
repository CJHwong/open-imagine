"""Music has composition inputs and stereo output, separate from speech."""

from dataclasses import dataclass

from studio.l1_entities.estimate_stages import Stage, check_parts


@dataclass(frozen=True)
class MusicEstimate:
    """Seconds for one request, from the measured rows.

    The engine chooses the song length, so the figure grows only with the lyrics sent,
    and an instrumental pays for the melody plan that it transfers.
    """

    generate_base_seconds: float
    generate_seconds_per_lyric_character: float
    instrumental_extra_seconds: float
    plan_seconds: float
    cover_seconds: float
    transcribe_seconds: float
    fixed_parts: tuple[Stage, ...] = ()
    """The pieces of `generate_base_seconds`, in seconds that add up to it, for the stages of
    a plan. The other modes have one measured figure each, which a plan does not split."""

    def __post_init__(self):
        check_parts(self.fixed_parts, self.generate_base_seconds, "The generate base")

    def seconds(self, mode: str, lyrics_characters: int = 0, instrumental: bool = False) -> float | None:
        """The measured figure for one request, or None for a mode this estimate does not hold."""
        if mode == "plan":
            return self.plan_seconds
        if mode == "cover":
            return self.cover_seconds
        if mode == "transcribe":
            return self.transcribe_seconds
        if mode != "generate":
            return None
        figure = self.generate_base_seconds + self.generate_seconds_per_lyric_character * max(0, lyrics_characters)
        return figure + self.instrumental_extra_seconds if instrumental else figure


@dataclass(frozen=True)
class MusicCapabilities:
    backend_id: str
    name: str
    badge: str
    modes: tuple[str, ...] = ("generate", "plan", "transcribe", "cover")
    synthesis_steps: tuple[int, ...] = (8, 16, 32)
    default_steps: int = 32
    max_reference_bytes: int = 32 * 1024 * 1024
    transcription_tasks: tuple[str, ...] = ("full", "melody-full", "melody-vocal")
    planning_modes: tuple[str, ...] = ("full", "melody", "off")
    default_planning: str = "full"
    sample_rate: int = 48000
    channels: int = 2
    max_style_characters: int = 4000
    max_lyrics_characters: int = 20000
    max_dense_lyrics_characters: int | None = None
    """The lyric limit for a script that writes a syllable per character, such as Chinese, or
    None when one limit serves every script. A mixed lyric counts each script by its limit."""
    max_text_characters: int | None = None
    """The caption and lyrics together. A model that counts them as one prompt sets this."""
    sampling_fields: tuple[str, ...] = (
        "temperature",
        "top_p",
        "top_k",
        "repetition_penalty",
        "penalty_window",
        "max_tokens",
    )
    """The per-stage sampling overrides this engine accepts, by their Studio field names."""
    cfg_scale_range: tuple[float, float] = (0.0, 5.0)
    """The guidance values this engine accepts, low and high inclusive."""
    sampling_bounds: tuple[tuple[str, float, float], ...] = ()
    """Per-field sampling bounds for an engine that differs from the shared Music bounds."""
    plan_controls: bool = False
    """Whether the form offers plan overrides: tempo, key, metre, language and a plan caption."""
    duration_range: tuple[float, float] | None = None
    """Target and maximum length bounds in seconds, or None when the engine chooses the length."""
    max_score_characters: int = 100000
    max_batch: int = 16
    description: str = "Songs from style and sectioned lyrics, with optional ABC composition."
    loading_note: str = "Install the pinned YuE environment and weights before generating."
    estimate: MusicEstimate | None = None
    # The seconds a cold load takes, which no figure holds, or None when unmeasured, and a
    # cost that a first run may add.
    load_seconds: float | None = None
    may_add: tuple[Stage, ...] = ()
    engine: str = "mlx"
    """The engine this build runs on. The same model id can be offered on MLX and CUDA."""
    templates: tuple[()] = ()
    """Music uses style, lyrics and scores in place of named templates."""
    streaming: bool = False
    """Whether the engine emits audio chunks during a run."""
    retake: bool = False
    """Whether the engine keeps completed sessions for time or score-prefix retakes."""
    loop_depths: tuple[int, ...] = ()
    """Layer loop depths the engine can load, or empty when it has no loop-depth control."""
    default_loop_depth: int | None = None
    score_tools: bool = False
    """Whether Studio offers transpose, vocal octave shift, remix and mashup score actions."""
    prompt_examples: bool = False
    """Whether the ACE 200-prompt example library is offered for this model."""
