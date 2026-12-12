import base64
from dataclasses import replace
from unittest.mock import Mock

import pytest

from studio.l1_entities.errors import InvalidJob
from studio.l3_interface_adapters.controllers.music_controller import MusicController, music_job
from studio.l3_interface_adapters.gateways.music.mlx.yue_2.capabilities import yue2_capabilities
from tests.support.refusals import unwritable

CAPS = yue2_capabilities()
PAYLOAD = {"style": "piano pop", "lyrics": "[Verse]\nA quiet road", "seed": 7}


def test_music_input_preserves_lyrics_score_and_seed():
    job = music_job({**PAYLOAD, "abc": "X:1\nK:C\nCDEF|", "cot": "melody"}, CAPS)
    assert job.style == "piano pop" and job.lyrics == PAYLOAD["lyrics"]
    assert job.seed == 7 and job.cot == "melody" and job.abc.startswith("X:1")
    assert 0 <= music_job({**PAYLOAD, "seed": None}, CAPS).seed < 2**32
    assert 0 <= music_job({**PAYLOAD, "seed": ""}, CAPS).seed < 2**32


@pytest.mark.parametrize(
    "patch",
    [
        {"style": ""},
        {"style": 4},
        {"style": "a" * 4001},
        {"lyrics": " "},
        {"lyrics": None},
        {"lyrics": "a" * 20001},
        {"abc": 3},
        {"abc": "a" * 100001},
        {"cot": "bad"},
        {"cot": "off", "abc": "X:1"},
        {"mode": "edit"},
        {"backend": "other"},
        {"seed": True},
        {"seed": -1},
        {"seed": 2**32},
        {"seed": 3.2},
        {"seed": "1"},
    ],
)
def test_bad_composition_never_reaches_model(patch):
    with pytest.raises(InvalidJob):
        music_job({**PAYLOAD, **patch}, CAPS)


def test_sampling_overrides_are_carried_and_default_to_the_engine():
    assert music_job(PAYLOAD, CAPS).sampling == {}
    values = {
        "temperature": 0.8,
        "top_p": 0.9,
        "top_k": 40,
        "repetition_penalty": 1.1,
        "penalty_window": 32,
        "max_tokens": 4096,
    }
    assert music_job({**PAYLOAD, "sampling": values}, CAPS).sampling == values


@pytest.mark.parametrize(
    "sampling",
    [
        {"unknown": 1},
        {"temperature": "1"},
        {"temperature": True},
        {"top_k": 1.5},
        {"top_p": 0},
        {"top_p": 1.5},
        {"temperature": 6},
        {"penalty_window": 0},
        {"repetition_penalty": 0},
        {"max_tokens": 0},
        "1.0",
        [1],
    ],
)
def test_bad_sampling_never_reaches_model(sampling):
    with pytest.raises(InvalidJob, match="sampling"):
        music_job({**PAYLOAD, "sampling": sampling}, CAPS)


def test_controller_catalog_and_batch_validation():
    run, catalog, switch = Mock(), Mock(), Mock()
    catalog.active_id.return_value = "yue_2"
    catalog.visible_ids.return_value = ("yue_2",)
    catalog.get.return_value.capabilities.return_value = CAPS
    controller = MusicController(run, catalog, switch)
    assert controller.active_id() == "yue_2"
    assert controller.backends() == [
        {"id": "yue_2", "name": "YuE2", "description": CAPS.description, "engine": CAPS.engine}
    ]
    assert controller.capabilities()["channels"] == 2
    assert controller.model_capabilities() == CAPS
    for backend in (None, 4):
        with pytest.raises(InvalidJob):
            controller.model_capabilities(backend)
    for backend in (None, "", 4):
        with pytest.raises(InvalidJob):
            controller.run({**PAYLOAD, "backend": backend})
    controller.switch({"backend": "yue_2"})
    switch.execute.assert_called_once_with("yue_2")
    controller.run(PAYLOAD)
    assert run.execute.call_args.args == (music_job(PAYLOAD, CAPS), "yue_2")
    controller.run_batch([PAYLOAD, {**PAYLOAD, "seed": 8}], Mock(), Mock(), Mock())
    assert [job.seed for job in run.execute_batch.call_args.args[0]] == [7, 8]
    catalog.get.return_value.capabilities.return_value = replace(CAPS, max_batch=1)
    with pytest.raises(InvalidJob, match="at most 1"):
        controller.run_batch([PAYLOAD, PAYLOAD], Mock(), Mock(), Mock())


@pytest.mark.parametrize("mode", ["generate", "plan", "transcribe", "cover"])
def test_all_music_workflows_validate_before_loading(mode):
    payload = {**PAYLOAD, "mode": mode, "steps": 8, "cfg_scale": 2.5}
    if mode in ("transcribe", "cover"):
        payload.update(reference_audio=base64.b64encode(b"audio").decode(), reference_name="source.wav")
    if mode == "transcribe":
        payload.update(style="", lyrics="")
    job = music_job(payload, CAPS)
    assert job.mode == mode and job.steps == 8 and job.cfg_scale == 2.5
    assert job.reference_audio == (b"audio" if mode in ("transcribe", "cover") else b"")


def test_instrumental_does_not_require_lyrics_and_supplied_score_keeps_its_bytes():
    score = "\nX:1\nK:C\nCDEF|\n\n"
    job = music_job({**PAYLOAD, "lyrics": "", "instrumental": True, "abc": score}, CAPS)
    assert job.lyrics == "" and job.instrumental and job.abc == score


@pytest.mark.parametrize(
    "patch",
    [
        {"instrumental": 1},
        {"mode": "plan", "cot": "off"},
        {"instrumental": True, "cot": "off"},
        {"steps": 4},
        {"steps": True},
        {"steps": 8.0},
        {"cfg_scale": True},
        {"cfg_scale": -1},
        {"cfg_scale": 6},
        {"cfg_scale": float("nan")},
        {"cfg_scale": float("inf")},
        {"cfg_scale": "1"},
        {"transcription_task": "vocal"},
        {"reference_name": 4},
        {"reference_name": "x" * 256},
        {"reference_name": "bad\x00name"},
        {"reference_audio": 3},
        {"reference_audio": "!bad!"},
        {"reference_audio": "é"},
        {"reference_audio": "YXVkaW8="},
        {"mode": "cover"},
        {"mode": "transcribe"},
    ],
)
def test_unsupported_or_incomplete_workflow_never_reaches_model(patch):
    with pytest.raises(InvalidJob):
        music_job({**PAYLOAD, **patch}, CAPS)


def test_reference_limit_applies_to_encoded_and_decoded_bytes():
    caps = replace(CAPS, max_reference_bytes=1)
    for reference in ("YWI=", "YWJjZA=="):
        with pytest.raises(InvalidJob, match="32 MiB"):
            music_job({**PAYLOAD, "mode": "cover", "reference_audio": reference}, caps)


@pytest.mark.parametrize("mode", ["cover", "transcribe"])
def test_reference_workflows_refuse_a_conflicting_supplied_score(mode):
    with pytest.raises(InvalidJob, match="cannot be used together"):
        music_job({**PAYLOAD, "mode": mode, "abc": "X:1", "reference_audio": "YXVkaW8="}, CAPS)


def test_whitespace_only_score_is_absent():
    assert music_job({**PAYLOAD, "abc": "  \n", "cot": "off"}, CAPS).abc == ""


def test_a_music_plan_makes_the_run_s_checks_and_runs_nothing():
    run, catalog = Mock(), Mock()
    catalog.active_id.return_value = "yue_2"
    catalog.get.return_value.capabilities.return_value = CAPS
    controller = MusicController(run, catalog, Mock())

    response = controller.plan(PAYLOAD)

    assert (response.backend, response.mode, response.count) == ("yue_2", "generate", 1)
    assert response.estimate.total_seconds is not None
    run.execute.assert_not_called()
    with pytest.raises(InvalidJob, match="steps must be"):
        controller.plan({**PAYLOAD, "steps": 7})


def _music(**values):
    return {**values, "workspace": "music"}


AUDIO = base64.b64encode(b"audio").decode()


# Each refusal keeps its English for an API client and carries a code with its values, so a
# page writes the same rule in its own language.
@pytest.mark.parametrize(
    ("patch", "english", "code", "values"),
    [
        ({"backend": "other"}, "backend must be yue_2", "music.backend_match", {"backend": "yue_2"}),
        ({"mode": "edit"}, "Music mode must be generate, plan, transcribe or cover.", "music.mode", {}),
        (
            {"instrumental": "yes"},
            "instrumental must be true or false",
            "setting.boolean",
            _music(setting="instrumental"),
        ),
        (
            {"style": ""},
            "style must contain 1 to 4000 characters",
            "setting.length",
            _music(setting="style", low="1", high="4000"),
        ),
        (
            {"abc": 3},
            "abc must contain 0 to 100000 characters",
            "setting.length",
            _music(setting="abc", low="0", high="100000"),
        ),
        (
            {"mode": "cover", "abc": "X:1"},
            "Reference audio and a supplied ABC score cannot be used together. "
            "Render the reviewed score in Create song instead.",
            "music.reference_score",
            {},
        ),
        ({"cot": "bad"}, "cot must be full, melody or off", "setting.choice", _music(setting="cot")),
        (
            {"cot": "off", "abc": "X:1"},
            "A supplied score needs full or melody planning.",
            "music.score_planning",
            {},
        ),
        (
            {"mode": "plan", "cot": "off"},
            "Compose score needs melody or full planning.",
            "music.plan_planning",
            {},
        ),
        (
            {"instrumental": True, "cot": "off"},
            "Instrumental music needs melody or full planning.",
            "music.instrumental_planning",
            {},
        ),
        ({"steps": 9}, "steps must be 8, 16 or 32", "setting.choice", _music(setting="steps")),
        (
            {"cfg_scale": 6},
            "cfg_scale must be a number between 0 and 5",
            "setting.range",
            _music(setting="cfg_scale", low="0", high="5"),
        ),
        # A value of the wrong type is named as a type fault, not as a range fault.
        (
            {"cfg_scale": "1"},
            "cfg_scale must be a number between 0 and 5",
            "setting.number",
            _music(setting="cfg_scale"),
        ),
        (
            {"cfg_scale": float("nan")},
            "cfg_scale must be a number between 0 and 5",
            "setting.number",
            _music(setting="cfg_scale"),
        ),
        (
            {"seed": 1.5},
            "seed must be a whole number between 0 and 4294967295",
            "setting.whole",
            _music(setting="seed"),
        ),
        (
            {"transcription_task": "all"},
            "transcription_task must be full, melody-full or melody-vocal",
            "setting.choice",
            _music(setting="transcription_task"),
        ),
        (
            {"seed": -1},
            "seed must be a whole number between 0 and 4294967295",
            "setting.range",
            _music(setting="seed", low="0", high="4294967295"),
        ),
        ({"sampling": "1.0"}, "sampling must be an object", "setting.object", _music(setting="sampling")),
        (
            {"sampling": {"unknown": 1}},
            "sampling has no field named unknown",
            "setting.field",
            _music(setting="sampling", field="unknown"),
        ),
        (
            {"sampling": {"temperature": "1"}},
            "sampling.temperature must be a number",
            "setting.number",
            _music(setting="sampling.temperature"),
        ),
        (
            {"sampling": {"top_k": 1.5}},
            "sampling.top_k must be a whole number",
            "setting.whole",
            _music(setting="sampling.top_k"),
        ),
        (
            {"sampling": {"temperature": 6}},
            "sampling.temperature must be between 0 and 5",
            "setting.range",
            _music(setting="sampling.temperature", low="0", high="5"),
        ),
        (
            {"reference_name": 4},
            "reference_name must be a filename of at most 255 characters",
            "music.reference_name",
            {},
        ),
        (
            {"mode": "cover", "reference_audio": 3},
            "Reference audio must be base64 and no larger than 32 MiB",
            "music.reference_encoded",
            {},
        ),
        (
            {"mode": "cover", "reference_audio": "!!!!"},
            "Reference audio must be valid base64",
            "music.reference_base64",
            {},
        ),
        ({"mode": "cover"}, "Choose a reference audio file for this mode", "music.reference_missing", {}),
        (
            {"reference_audio": AUDIO},
            "Reference audio requires Cover song or Transcribe audio mode",
            "music.reference_mode",
            {},
        ),
    ],
)
def test_each_refusal_keeps_its_english_and_carries_a_code(patch, english, code, values):
    with pytest.raises(InvalidJob) as refused:
        music_job({**PAYLOAD, **patch}, CAPS)

    assert (str(refused.value), refused.value.code, refused.value.values) == (english, code, values)
    assert unwritable(refused.value) == []


def test_a_decoded_reference_past_the_limit_carries_a_code():
    with pytest.raises(InvalidJob) as refused:
        music_job({**PAYLOAD, "mode": "cover", "reference_audio": "YWI="}, replace(CAPS, max_reference_bytes=1))

    assert (str(refused.value), refused.value.code) == (
        "Reference audio must be no larger than 32 MiB",
        "music.reference_size",
    )


def test_the_controller_s_own_refusals_carry_a_code():
    catalog = Mock()
    catalog.active_id.return_value = "yue_2"
    catalog.get.return_value.capabilities.return_value = replace(CAPS, max_batch=1)
    controller = MusicController(Mock(), catalog, Mock())
    refusals = []
    for attempt in (
        lambda: controller.model_capabilities(4),
        lambda: controller.run({**PAYLOAD, "backend": ""}),
        lambda: controller.run_batch([PAYLOAD, PAYLOAD], Mock(), Mock(), Mock()),
    ):
        with pytest.raises(InvalidJob) as refused:
            attempt()
        refusals.append((str(refused.value), refused.value.code, refused.value.values))

    assert refusals == [
        ("backend must be a Music model id", "music.backend", {}),
        ("backend must be a nonempty Music model id", "music.backend_empty", {}),
        ("A Music batch takes at most 1 songs.", "music.batch", {"high": "1"}),
    ]
