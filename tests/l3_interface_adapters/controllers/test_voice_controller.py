import base64

import pytest

from studio.l1_entities.errors import InvalidJob, InvalidSetting
from studio.l3_interface_adapters.gateways.voice.auk_runtime.capabilities import (
    auk_capabilities,
    auk_cuda_capabilities,
)
from tests.support.voice_audio import wav


def voice_job(request):
    from studio.l3_interface_adapters.controllers.voice_controller import voice_job as parse

    return parse(request, auk_capabilities("flash"))


def test_design_options_and_reference_decode():
    job = voice_job({"mode": "design", "text": "Hello", "voice": "A warm clear voice", "seed": 7})
    assert job.text == "Hello" and job.options["voice"] == "A warm clear voice"
    clone = voice_job({"mode": "clone", "text": "Hi", "reference": {"wav_base64": base64.b64encode(wav()).decode()}})
    assert clone.references[0].seconds > 0


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"mode": "design", "text": "Hello"},
        {"mode": "clone", "text": "Hi"},
        {"mode": "design", "text": "Hello", "voice": "warm", "seconds": -1},
        {"mode": "design", "text": "Hello", "voice": "warm", "seconds": float("nan")},
        {"mode": "clone", "text": "Hi", "reference": {"wav_base64": "no!"}},
    ],
)
def test_bad_voice_requests_are_refused(payload):
    with pytest.raises(InvalidJob):
        voice_job(payload)


@pytest.mark.parametrize(
    "extra",
    [
        {"backend": "other"},
        {"seed": True},
        {"seed": -1},
        {"seed": "1"},
        {"reference": "bad"},
        {"reference": {"wav_base64": 1}},
        {"reference": {"wav_base64": base64.b64encode(b"not audio").decode()}},
        {"reference": {"wav_base64": base64.b64encode(wav(seconds=0)).decode()}},
    ],
)
def test_other_invalid_inputs(extra):
    with pytest.raises(InvalidJob):
        voice_job({"mode": "design", "text": "Hello", "voice": "warm", **extra})


def test_oversize_reference_is_refused(monkeypatch):
    import studio.l3_interface_adapters.controllers.voice_controller as module

    monkeypatch.setattr(module, "MAX_AUDIO_BYTES", 1)
    with pytest.raises(InvalidJob, match="32 MiB"):
        voice_job({"mode": "clone", "text": "Hello", "reference": {"wav_base64": base64.b64encode(wav()).decode()}})


def test_reference_nan_samples_are_refused(monkeypatch):
    import numpy as np

    import studio.l3_interface_adapters.controllers.voice_controller as module

    monkeypatch.setattr(module.soundfile, "read", lambda *args, **kwargs: (np.array([[np.nan]]), 16000))
    with pytest.raises(InvalidJob, match="finite audio"):
        voice_job({"mode": "clone", "text": "Hello", "reference": {"wav_base64": base64.b64encode(wav()).decode()}})


def test_controller_maps_single_and_batch_requests():
    from unittest.mock import Mock

    from studio.l3_interface_adapters.controllers.voice_controller import VoiceController

    run = Mock()
    controller = VoiceController(run, auk_capabilities("flash"))
    payload = {"mode": "design", "text": "Hello", "voice": "A warm voice", "seed": 7}
    assert controller.run(payload) == run.execute.return_value
    assert run.execute.call_args.args[0].seed == 7
    completed, started, cancelled = Mock(), Mock(), Mock()
    assert controller.run_batch([payload], completed, started, cancelled) == run.execute_batch.return_value
    assert controller.capabilities()["max_batch_items"] == 16
    assert controller.capabilities()["max_batch"] == controller.capabilities()["max_batch_items"]
    assert controller.capabilities()["loading"]["policy"] == "download_on_prepare"


def test_validate_checks_a_voice_request_without_running_the_model():
    from unittest.mock import Mock

    from studio.l3_interface_adapters.controllers.voice_controller import VoiceController

    controller = VoiceController(Mock(), auk_capabilities("flash"))

    job = controller.validate({"mode": "design", "text": "Hello", "voice": "A warm voice"})

    assert job.text == "Hello"
    assert job.options["voice"] == "A warm voice"


@pytest.mark.parametrize("seconds, expected", [(0, 4), (2, 2)])
def test_speed_template_uses_actual_reference_length_unless_duration_is_explicit(seconds, expected):
    payload = {
        "mode": "edit",
        "template": "Speed",
        "seconds": seconds,
        "reference": {"wav_base64": base64.b64encode(wav(seconds=6)).decode()},
    }
    job = voice_job(payload)
    assert job.text == "Adjust the speech speed to 1.5x."
    assert job.options["seconds"] == expected


def test_voice_template_checks_fields_and_compiles_the_instruction():
    job = voice_job(
        {
            "mode": "edit",
            "template": "Replace words",
            "template_values": {"original": "blue", "new": "green"},
            "reference": {"wav_base64": base64.b64encode(wav()).decode()},
        }
    )
    assert job.text == "Replace 'blue' with 'green'."
    assert job.options["seconds"] == 0


@pytest.mark.parametrize(
    "extra",
    [
        {"template": "missing"},
        {"template": "Speed", "template_values": []},
        {"template": "Speed", "template_values": {"speed": "0"}},
        {"template": "Speed", "template_values": {"typo": "1.5"}},
        {"template": "Replace words", "template_values": {"original": "blue"}},
        {"template": "Replace words", "template_values": {"original": "", "new": "green"}},
        {"template": "Replace words", "template_values": {"original": 4, "new": "green"}},
        {"template": "Pitch", "template_values": {"semitones": "bad"}},
        {"mode": "clone", "template": "Speed"},
    ],
)
def test_invalid_voice_templates_are_refused(extra):
    with pytest.raises(InvalidJob):
        voice_job({"mode": "edit", "reference": {"wav_base64": base64.b64encode(wav()).decode()}, **extra})


def test_speed_template_cannot_exceed_the_output_duration_limit():
    with pytest.raises(InvalidJob, match="120"):
        voice_job(
            {
                "mode": "edit",
                "template": "Speed",
                "template_values": {"speed": "0.5"},
                "reference": {"wav_base64": base64.b64encode(wav(seconds=80)).decode()},
            }
        )


def test_controller_rejects_nontext_or_unknown_models_without_loading():
    from unittest.mock import Mock

    from studio.l1_entities.errors import UnknownBackend
    from studio.l3_interface_adapters.controllers.voice_controller import VoiceController

    controller = VoiceController(Mock(), auk_capabilities("flash"))
    with pytest.raises(InvalidJob, match="Voice model id"):
        controller.run({"backend": 3})
    with pytest.raises(UnknownBackend):
        controller.model_capabilities("missing")
    controller.switch({"backend": "auk_flash"})
    with pytest.raises(UnknownBackend):
        controller.switch({"backend": "missing"})


@pytest.mark.parametrize("backend", [[], {}, True, None, ""])
def test_voice_controller_rejects_invalid_model_types(backend):
    from unittest.mock import Mock

    from studio.l3_interface_adapters.controllers.voice_controller import VoiceController

    controller = VoiceController(Mock(), auk_capabilities("flash"))
    with pytest.raises(InvalidJob):
        controller.run({"backend": backend})
    with pytest.raises(InvalidJob):
        controller.switch({"backend": backend})
    if not isinstance(backend, str):
        with pytest.raises(InvalidJob):
            controller.model_capabilities(backend)


@pytest.mark.parametrize("variant", ["flash", "base"])
def test_design_templates_build_the_voice_without_replacing_the_script(variant):
    from studio.l3_interface_adapters.controllers.voice_controller import voice_job as parse
    from studio.l3_interface_adapters.gateways.voice.auk_runtime.capabilities import DESIGN_TEMPLATES

    caps = auk_capabilities(variant)
    for template in DESIGN_TEMPLATES:
        payload = {"mode": "design", "text": "Keep these spoken words.", "template": template.name, "seed": 7}
        job = parse(payload, caps)
        assert job.text == payload["text"]
        assert job.options["voice"] == template.text.format(**{field.id: field.default for field in template.fields})
        values = {field.id: "chosen " + field.id for field in template.fields}
        custom = parse({**payload, "voice": "ignored raw voice", "template_values": values}, caps)
        assert custom.text == payload["text"]
        assert custom.options["voice"] == template.text.format(**values)


@pytest.mark.parametrize(
    "extra",
    [
        {"text": ""},
        {"text": 1},
        {"template_values": []},
        {"template_values": {"speaker": ""}},
        {"template_values": {"speaker": None}},
        {"template_values": {"speaker": False}},
        {"template_values": {"unknown": "word"}},
    ],
)
def test_design_template_validation_keeps_script_and_field_requirements(extra):
    with pytest.raises(InvalidJob):
        voice_job({"mode": "design", "text": "Hello.", "template": "Voice profile", **extra})


def test_voice_text_parameters_reject_objects_instead_of_stringifying_them():
    with pytest.raises(InvalidJob, match="voice must contain text"):
        voice_job({"text": "Hello", "voice": {"prompt": "warm"}})


def test_backend_default_mode_and_required_reference_transcript():
    from studio.l1_entities.voice_capabilities import Capabilities, ModeSpec, ParamSpec, Template
    from studio.l3_interface_adapters.controllers.voice_controller import voice_job as parse

    generate = ModeSpec(
        "generate",
        "Generate",
        (),
        templates=(
            Template("Whisper", "", "[whispers] {script}", fields=(ParamSpec("script", "text", "A quiet evening."),)),
        ),
    )
    clone = ModeSpec("clone", "Clone", (ParamSpec("ref_text", "text", "", required=True),), 1, 1)
    caps = Capabilities(
        "drama_3", "Drama-3", "", (generate, clone), 16, default_mode="generate", reference_sample_rate=44100
    )
    assert parse({"text": "Hello"}, caps).mode == "generate"
    assert parse({"template": "Whisper"}, caps).text == "[whispers] A quiet evening."
    assert parse({"template": "Whisper", "template_values": {"script": "Hello"}}, caps).text == "[whispers] Hello"
    reference = {"wav_base64": base64.b64encode(wav()).decode()}
    for value in (None, "", "  ", {}, 3):
        with pytest.raises(InvalidJob, match="ref_text must contain text"):
            parse({"mode": "clone", "text": "Hello", "reference": reference, "ref_text": value}, caps)
    assert (
        parse(
            {"mode": "clone", "text": "Hello", "reference": reference, "ref_text": "The reference words."}, caps
        ).options["ref_text"]
        == "The reference words."
    )
    with pytest.raises(InvalidJob, match="at most 0"):
        parse({"text": "Hello", "reference": reference}, caps)


def test_drama_reference_limit_is_checked_before_the_engine():
    from studio.l3_interface_adapters.controllers.voice_controller import voice_job as parse
    from studio.l3_interface_adapters.gateways.voice.mlx.drama_3.capabilities import drama_capabilities

    with pytest.raises(InvalidJob, match="15 seconds or shorter"):
        parse(
            {
                "mode": "clone",
                "text": "New words.",
                "ref_text": "The recorded words.",
                "reference": {"wav_base64": base64.b64encode(wav(seconds=16)).decode()},
            },
            drama_capabilities(),
        )


def test_a_base_cuda_reference_past_64_5_seconds_is_refused_and_flash_is_named():
    from studio.l3_interface_adapters.controllers.voice_controller import voice_job as parse
    from studio.l3_interface_adapters.gateways.voice.auk_runtime.capabilities import auk_cuda_capabilities

    def clone(seconds, capabilities):
        reference = {"wav_base64": base64.b64encode(wav(seconds=seconds)).decode()}
        return parse({"mode": "clone", "text": "New words.", "reference": reference}, capabilities)

    base = auk_cuda_capabilities("base")
    assert clone(64.5, base).references[0].seconds == pytest.approx(64.5)
    with pytest.raises(InvalidJob) as refused:
        clone(65, base)
    assert str(refused.value) == (
        "The AuK reference must be 64.5 seconds or shorter. "
        "AuK Flash takes references up to 120 seconds and runs much faster."
    )
    assert clone(65, auk_cuda_capabilities()).references[0].seconds == pytest.approx(65)


def test_a_base_cuda_edit_with_no_seconds_on_a_reference_past_60_seconds_is_refused_before_admission():
    from studio.l3_interface_adapters.controllers.voice_controller import voice_job as parse
    from studio.l3_interface_adapters.gateways.voice.auk_runtime.capabilities import auk_cuda_capabilities

    def edit(seconds, reference_seconds, capabilities, **extra):
        reference = {"wav_base64": base64.b64encode(wav(seconds=reference_seconds)).decode()}
        body = {"mode": "edit", "text": "Slow down.", "reference": reference, "seconds": seconds, **extra}
        return parse(body, capabilities)

    base = auk_cuda_capabilities("base")
    with pytest.raises(InvalidJob) as refused:
        edit(0, 60.01, base)
    assert str(refused.value) == (
        "An edit with no seconds runs as long as its reference, and AuK edits at most 60 seconds. "
        f"Set seconds to 60 or less. {BASE_CALL_NOTE}"
    )
    assert edit(60, 64.5, base).options["seconds"] == 60
    assert edit(0, 60, base).options["seconds"] == 0
    assert edit(0, 120, auk_cuda_capabilities()).options["seconds"] == 0
    assert parse(
        {"mode": "clone", "text": "Hi.", "reference": {"wav_base64": base64.b64encode(wav(seconds=64)).decode()}}, base
    )


BASE_CALL_NOTE = (
    "AuK on CUDA runs a clone or edit call of at most 60 seconds. "
    "AuK Flash takes calls up to 120 seconds and runs much faster."
)


@pytest.mark.parametrize("mode", ["clone", "edit"])
def test_a_base_cuda_call_past_60_seconds_names_the_limit_and_flash(mode):
    from studio.l3_interface_adapters.controllers.voice_controller import voice_job as parse
    from studio.l3_interface_adapters.gateways.voice.auk_runtime.capabilities import auk_cuda_capabilities

    def call(seconds, capabilities):
        reference = {"wav_base64": base64.b64encode(wav(seconds=4)).decode()}
        return parse({"mode": mode, "text": "New words.", "reference": reference, "seconds": seconds}, capabilities)

    base = auk_cuda_capabilities("base")
    assert call(60, base).options["seconds"] == 60
    with pytest.raises(InvalidJob) as refused:
        call(60.5, base)
    assert str(refused.value) == f"seconds must be between 0 and 60. {BASE_CALL_NOTE}"
    with pytest.raises(InvalidJob) as refused:
        call(61, base)
    assert str(refused.value) == f"seconds must be between 0 and 60. {BASE_CALL_NOTE}"
    assert call(61, auk_cuda_capabilities()).options["seconds"] == 61


def test_the_page_translations_of_the_base_cuda_notes_match_the_model_s_own_words():
    import json
    from pathlib import Path

    from studio.l3_interface_adapters.gateways.voice.auk_runtime.capabilities import auk_cuda_capabilities

    base = auk_cuda_capabilities("base")
    english = json.loads((Path(__file__).parents[3] / "studio/l4_frameworks_and_drivers/web/i18n/en.json").read_text())
    seconds = next(param for param in base.mode("clone").params if param.id == "seconds")
    assert english["label.limit.auk_base.seconds"] == seconds.limit_note
    assert english["label.limit.auk_base.reference"] == base.reference_limit_note


def test_mlx_auk_keeps_its_plain_range_message():
    with pytest.raises(InvalidJob) as refused:
        auk_capabilities("base").mode("clone").parse_options({"seconds": "121"})
    assert str(refused.value) == "seconds must be between 0 and 120"


def test_a_base_cuda_design_keeps_its_120_second_limit_and_no_flash_note():
    from studio.l3_interface_adapters.controllers.voice_controller import voice_job as parse
    from studio.l3_interface_adapters.gateways.voice.auk_runtime.capabilities import auk_cuda_capabilities

    base = auk_cuda_capabilities("base")
    design = {"mode": "design", "text": "Hello.", "voice": "A warm voice"}
    assert parse({**design, "seconds": 120}, base).options["seconds"] == 120
    with pytest.raises(InvalidJob) as refused:
        parse({**design, "seconds": 121}, base)
    assert str(refused.value) == "seconds must be between 0 and 120"


def test_a_base_cuda_edit_with_no_seconds_names_the_call_limit_and_flash():
    from studio.l3_interface_adapters.controllers.voice_controller import voice_job as parse
    from studio.l3_interface_adapters.gateways.voice.auk_runtime.capabilities import auk_cuda_capabilities

    reference = {"wav_base64": base64.b64encode(wav(seconds=60.5)).decode()}
    with pytest.raises(InvalidJob) as refused:
        parse({"mode": "edit", "text": "Slow down.", "reference": reference}, auk_cuda_capabilities("base"))
    assert str(refused.value) == (
        "An edit with no seconds runs as long as its reference, and AuK edits at most 60 seconds. "
        f"Set seconds to 60 or less. {BASE_CALL_NOTE}"
    )


def test_a_template_that_derives_a_base_cuda_call_past_60_seconds_says_so_and_names_flash():
    from studio.l3_interface_adapters.controllers.voice_controller import voice_job as parse
    from studio.l3_interface_adapters.gateways.voice.auk_runtime.capabilities import auk_cuda_capabilities

    def slowed(reference_seconds, capabilities):
        reference = {"wav_base64": base64.b64encode(wav(seconds=reference_seconds)).decode()}
        body = {"mode": "edit", "template": "Speed", "template_values": {"speed": "0.5"}, "reference": reference}
        return parse(body, capabilities)

    base = auk_cuda_capabilities("base")
    assert slowed(30, base).options["seconds"] == 60
    with pytest.raises(InvalidJob) as refused:
        slowed(31, base)
    assert str(refused.value) == (
        "At 0.5x the Speed template makes this edit 62 seconds long, and AuK edits at most 60 seconds. "
        f"Choose a faster speed or a shorter reference. {BASE_CALL_NOTE}"
    )
    with pytest.raises(InvalidJob, match=r"makes this edit 60\.1 seconds long"):
        slowed(30.02, base)
    assert slowed(31, auk_cuda_capabilities()).options["seconds"] == 62
    with pytest.raises(InvalidJob) as refused:
        slowed(61, auk_cuda_capabilities())
    assert str(refused.value) == (
        "At 0.5x the Speed template makes this edit 122 seconds long, and AuK Flash edits at most 120 seconds. "
        "Choose a faster speed or a shorter reference."
    )


def test_voice_template_locale_compiles_local_defaults_and_keeps_canonical_identity():
    job = voice_job(
        {"mode": "design", "text": "一段測試台詞。", "template": "Voice profile", "template_locale": "zh-TW"}
    )
    assert job.options["voice"] == "一位旁白員以溫暖而清晰的聲音說話。語速平穩、適中，表達方式自然、沉穩而精確。"  # noqa: RUF001
    assert job.text == "一段測試台詞。"
    english = voice_job({"mode": "design", "text": "Hello", "template": "Voice profile", "template_locale": "unknown"})
    assert english.options["voice"].startswith("A narrator speaks")
    with pytest.raises(InvalidJob, match="template_locale"):
        voice_job({"mode": "design", "text": "Hello", "template": "Voice profile", "template_locale": 123})


def test_localized_voice_choices_validate_wire_values_then_render_their_local_words():
    reference = {"wav_base64": base64.b64encode(wav()).decode()}
    job = voice_job(
        {
            "mode": "edit",
            "template": "Emotion",
            "template_locale": "zh-TW",
            "template_values": {"emotion": "happy"},
            "reference": reference,
        }
    )
    assert job.text == "將情緒改為開心。"
    with pytest.raises(InvalidJob, match="emotion must be one of"):
        voice_job(
            {
                "mode": "edit",
                "template": "Emotion",
                "template_locale": "zh-TW",
                "template_values": {"emotion": "not-an-option"},
                "reference": reference,
            }
        )
    pitch = voice_job({"mode": "edit", "template": "Pitch", "template_locale": "zh-TW", "reference": reference})
    assert pitch.text == "將音高提高 2 個半音。"


def test_localized_delivery_preserves_engine_tag_and_uses_the_local_spoken_default():
    from studio.l3_interface_adapters.controllers.voice_controller import voice_job as parse
    from studio.l3_interface_adapters.gateways.voice.mlx.drama_3.capabilities import drama_capabilities

    job = parse({"mode": "generate", "template": "Whisper", "template_locale": "zh-TW"}, drama_capabilities())
    assert job.text == "[whispers] 小聲一點，有人在聽。"  # noqa: RUF001


def test_a_voice_plan_makes_the_run_s_checks_and_runs_nothing():
    from unittest.mock import Mock

    from studio.l3_interface_adapters.controllers.voice_controller import VoiceController

    run = Mock()
    controller = VoiceController(run, auk_capabilities("flash"))

    response = controller.plan({"mode": "design", "text": "Hello", "voice": "A warm voice", "seconds": 4})

    assert (response.backend, response.mode) == ("auk_flash", "design")
    assert response.effective_options["seconds"] == 4
    assert response.estimate.basis == "constants"
    run.execute.assert_not_called()
    with pytest.raises(InvalidJob, match="text must contain"):
        controller.plan({"mode": "design", "text": "", "voice": "A warm voice"})


def test_a_refusal_past_a_noted_maximum_names_the_note_by_a_stable_key():
    from studio.l3_interface_adapters.controllers.voice_controller import voice_job as parse

    reference = {"wav_base64": base64.b64encode(wav()).decode()}
    with pytest.raises(InvalidSetting) as past:
        parse({"mode": "clone", "text": "Hi", "reference": reference, "seconds": 61}, auk_cuda_capabilities("base"))
    assert past.value.code == "setting.range"
    assert past.value.values["note_key"] == "auk_base.seconds"
    assert past.value.values["note"].startswith("AuK on CUDA runs")
    with pytest.raises(InvalidSetting) as plain:
        parse({"mode": "clone", "text": "Hi", "reference": reference, "seconds": -1}, auk_cuda_capabilities("base"))
    assert "note_key" not in plain.value.values


def test_a_voice_batch_over_max_batch_is_refused_before_any_run():
    from dataclasses import replace
    from unittest.mock import Mock

    from studio.l3_interface_adapters.controllers.voice_controller import VoiceController

    run = Mock()
    controller = VoiceController(run, replace(auk_capabilities("flash"), max_batch=2))
    payload = {"mode": "design", "text": "Hello", "voice": "A warm voice", "seed": 7}
    controller.run_batch([payload, payload], Mock(), Mock(), Mock())
    with pytest.raises(InvalidJob, match="A Voice batch takes at most 2 takes"):
        controller.run_batch([payload, payload, payload], Mock(), Mock(), Mock())
    assert run.execute_batch.call_count == 1
