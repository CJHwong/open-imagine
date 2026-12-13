"""The published reference must offer usable examples and typed discovery records."""

import base64
from dataclasses import asdict, fields

import pytest

from studio.l1_entities.capabilities import Capabilities, ModeSpec, ParamSpec, Template
from studio.l1_entities.errors import InvalidJob
from studio.l1_entities.lora import Lora
from studio.l1_entities.video_capabilities import VideoAdapter, VideoCapabilities, VideoEstimate, VideoMode
from studio.l3_interface_adapters.api.openapi import openapi_document
from studio.l3_interface_adapters.api.prompt_builder import prepare_prompt
from studio.l3_interface_adapters.api.request_mapper import image_form
from studio.l3_interface_adapters.controllers.form_controller import plan_request as image_plan_request
from studio.l3_interface_adapters.controllers.music_controller import music_job
from studio.l3_interface_adapters.controllers.video_controller import plan_request as video_plan_request
from studio.l3_interface_adapters.controllers.video_controller import video_job
from studio.l3_interface_adapters.controllers.voice_controller import voice_job
from studio.l3_interface_adapters.gateways.image.mlx.qwen_image_2_1_turbo.capabilities import qwen21_turbo_capabilities
from studio.l3_interface_adapters.gateways.music.mlx.yue_2.capabilities import yue2_capabilities
from studio.l3_interface_adapters.gateways.video.shared.capabilities import ltx25_mlx_capabilities
from studio.l3_interface_adapters.gateways.voice.mlx.drama_3.capabilities import drama_capabilities


def test_generate_routes_offer_named_payloads_instead_of_generated_defaults():
    document = openapi_document()
    for route in (
        "images/generate",
        "images/edit",
        "videos/generate",
        "videos/edit",
        "images/rewrite",
        "videos/rewrite",
        "operations",
    ):
        media = document["paths"]["/api/v1/" + route]["post"]["requestBody"]["content"]["application/json"]
        assert media["examples"], route
        assert all(example["summary"] and isinstance(example["value"], dict) for example in media["examples"].values())


def test_structured_video_example_uses_the_measured_template():
    document = openapi_document()
    examples = document["paths"]["/api/v1/videos/generate"]["post"]["requestBody"]["content"]["application/json"][
        "examples"
    ]
    body = examples["slow_push_in"]["value"]
    capabilities = ltx25_mlx_capabilities()
    mode = {**asdict(capabilities.mode("generate")), "templates": asdict(capabilities)["templates"]}
    prepared = prepare_prompt(body, mode, video=True)
    job = video_job(prepared, capabilities)
    assert "slowly moves toward the teapot" in job.prompt
    assert job.width == 384 and job.num_frames == 121


def test_custom_no_lora_example_is_a_valid_video_edit_and_never_an_image_example():
    document = openapi_document()
    paths = document["paths"]
    examples = paths["/api/v1/videos/edit"]["post"]["requestBody"]["content"]["application/json"]["examples"]
    body = {
        **examples["custom_no_lora"]["value"],
        "mode": "edit",
        "clip": {"name": "clip.mp4", "data": base64.b64encode(b"clip bytes").decode()},
    }

    job = video_job(body, ltx25_mlx_capabilities())

    assert job.edit is not None and job.edit.lora_file == ""
    assert job.edit.adapter == "custom"
    image_examples = paths["/api/v1/images/edit"]["post"]["requestBody"]["content"]["application/json"]["examples"]
    assert "custom_no_lora" not in image_examples


def test_image_example_uses_the_official_turbo_schedule():
    document = openapi_document()
    examples = document["paths"]["/api/v1/images/generate"]["post"]["requestBody"]["content"]["application/json"][
        "examples"
    ]
    body = examples["product_photo"]["value"]
    capabilities = qwen21_turbo_capabilities()
    options = capabilities.mode("generate").parse_options({key: str(value) for key, value in body.items()})
    assert options["steps"] == 8


def test_discovery_schemas_describe_fields_clients_need_to_build_a_request():
    schemas = openapi_document()["components"]["schemas"]
    for name, record in [
        ("ImageCapabilities", Capabilities),
        ("ImageMode", ModeSpec),
        ("Parameter", ParamSpec),
        ("Template", Template),
        ("VideoCapabilities", VideoCapabilities),
        ("VideoEstimate", VideoEstimate),
        ("VideoMode", VideoMode),
        ("VideoAdapter", VideoAdapter),
        ("Lora", Lora),
    ]:
        assert set(field.name for field in fields(record)) <= set(schemas[name]["properties"]), name
    assert schemas["Studio"]["properties"]["image"]["properties"]["capabilities"]["$ref"].endswith("/ImageCapabilities")
    assert schemas["Studio"]["properties"]["video"]["properties"]["capabilities"]["$ref"].endswith("/VideoCapabilities")


def test_the_template_schema_names_the_blank_syntax_the_api_fills():
    text = openapi_document()["components"]["schemas"]["Template"]["properties"]["text"]["description"]
    assert "{{field}}" in text and "[field]" not in text


def test_each_media_workspace_publishes_where_to_check_templates_before_generation():
    document = openapi_document()
    schemas = document["components"]["schemas"]
    for name in ("ImageMode", "VideoCapabilities", "VoiceMode", "MusicCapabilities"):
        assert schemas[name]["properties"]["templates"]["type"] == "array", name

    operations = {
        operation["operationId"]: operation for path in document["paths"].values() for operation in path.values()
    }
    for name in ("readStudio", "startOperation", "generateImage", "generateVideo", "generateVoice", "generateMusic"):
        description = operations[name]["description"].lower()
        assert "read the selected model's templates" in description, name
        assert "custom request" in description, name


def test_a_queued_operation_is_typed_and_reports_its_position():
    operation = openapi_document()["components"]["schemas"]["Operation"]["properties"]
    assert "queued" in operation["status"]["enum"]
    assert operation["queue_position"]["type"] == "integer"
    assert operation["queue_position"]["minimum"] == 1


def test_media_examples_identify_replacements_and_keyframe_image_bytes_are_real():
    examples = openapi_document()["paths"]["/api/v1/videos/generate"]["post"]["requestBody"]["content"][
        "application/json"
    ]["examples"]
    encoded = examples["first_keyframe"]["value"]["references"][0]["image"]
    assert base64.b64decode(encoded, validate=True).startswith(b"\x89PNG")
    supplied = examples["supplied_speech"]
    assert "replace" in supplied["description"].lower()
    assert supplied["value"]["audio"]["data"].startswith("<")


def test_voice_discovery_describes_actual_records():
    from studio.l1_entities import voice_capabilities as voice

    schemas = openapi_document()["components"]["schemas"]
    for name, record in [
        ("VoiceCapabilities", voice.Capabilities),
        ("VoiceMode", voice.ModeSpec),
        ("VoiceParameter", voice.ParamSpec),
        ("VoiceTemplate", voice.Template),
        ("LoadingPolicy", voice.LoadingPolicy),
    ]:
        assert {field.name for field in fields(record)} <= set(schemas[name]["properties"]), name


def test_voice_examples_cover_design_clone_and_edit_with_explicit_media_replacements():
    examples = openapi_document()["paths"]["/api/v1/voice/generate"]["post"]["requestBody"]["content"][
        "application/json"
    ]["examples"]
    assert {item["value"]["mode"] for item in examples.values()} == {"generate", "design", "clone", "edit"}
    assert len(examples["designed_narration"]["value"]["voice"]) > 120
    assert examples["clone_reference"]["value"]["reference"]["wav_base64"].startswith("<replace")


def test_batch_examples_obey_the_shared_batch_contract():
    from studio.l2_use_cases.prepare_batch_use_case import PrepareBatchUseCase

    normalize_batch = PrepareBatchUseCase().execute

    document = openapi_document()
    examples = document["paths"]["/api/v1/operations"]["post"]["requestBody"]["content"]["application/json"]["examples"]
    for name, kind in [("image_storyboard", "image"), ("video_shots", "video"), ("voice_segments", "voice")]:
        payload = examples[name]["value"]
        items = normalize_batch(payload)
        assert len(items) == 2
        assert all(item["kind"] == kind for item in items)
    assert "reference" in normalize_batch(examples["voice_segments"]["value"])[1]
    schemas = document["components"]["schemas"]
    assert schemas["BatchRequest"]["properties"]["items"]["maxItems"] == 16
    route = document["paths"]["/api/v1/operations/{id}/items/{index}/result"]["get"]
    assert "audio/wav" in route["responses"]["200"]["content"]


def test_inactive_model_discovery_needs_no_model_switch():
    paths = openapi_document()["paths"]
    for workspace, schema in [("images", "ImageCapabilities"), ("videos", "VideoCapabilities")]:
        route = paths["/api/v1/" + workspace + "/backends/{id}"]["get"]
        assert route["responses"]["200"]["content"]["application/json"]["schema"]["$ref"].endswith("/" + schema)
        assert route["parameters"][0]["name"] == "id"


def test_voice_template_request_preserves_typed_values_and_automatic_speed_duration():
    document = openapi_document()
    schema = document["components"]["schemas"]["VoiceRequest"]
    assert schema["anyOf"] == [{"required": ["text"]}, {"required": ["template"]}]
    assert schema["properties"]["template"]["type"] == "string"
    values = schema["properties"]["template_values"]["additionalProperties"]
    assert values == {"type": ["string", "number"]}
    examples = document["paths"]["/api/v1/voice/generate"]["post"]["requestBody"]["content"]["application/json"][
        "examples"
    ]
    request = examples["change_speed"]["value"]
    assert request["template"] == "Speed"
    assert request["template_values"] == {"speed": "1.5"}
    assert request["seconds"] == 0
    assert "text" not in request
    batch_values = document["components"]["schemas"]["BatchRequest"]["properties"]["items"]["items"]["properties"][
        "template_values"
    ]
    assert batch_values["additionalProperties"] == {"type": ["string", "number"]}


def test_audio_trim_example_is_a_complete_pcm_request():
    import io
    import wave

    from studio.l3_interface_adapters.api.audio_trim import trim_audio

    operation = openapi_document()["paths"]["/api/v1/audio/trim"]["post"]
    example = operation["requestBody"]["content"]["application/json"]["examples"]["middle_second"]
    selected, duration = trim_audio(example["value"])
    assert duration == 1
    with wave.open(io.BytesIO(selected), "rb") as stream:
        assert stream.getnframes() == 8
    assert "audio/wav" in operation["responses"]["200"]["content"]
    assert "400" in operation["responses"]


def test_voice_model_examples_name_flash_and_base_without_loading():
    paths = openapi_document()["paths"]
    examples = paths["/api/v1/voice/backend"]["post"]["requestBody"]["content"]["application/json"]["examples"]
    assert {item["value"]["backend"] for item in examples.values()} == {
        "auk_flash",
        "auk_base",
    }
    examples = paths["/api/v1/voice/generate"]["post"]["requestBody"]["content"]["application/json"]["examples"]
    assert examples["clone_with_auk"]["value"]["backend"] == "auk_base"


def test_design_template_examples_keep_spoken_text_separate_from_voice_fields():
    document = openapi_document()
    examples = document["paths"]["/api/v1/voice/generate"]["post"]["requestBody"]["content"]["application/json"][
        "examples"
    ]
    request = examples["design_template"]["value"]
    assert request["template"] == "Narration" and request["text"]
    assert "voice" not in request
    assert request["template_values"]["tone"] == "warm and thoughtful"
    schema = document["components"]["schemas"]["VoiceRequest"]
    condition = schema["allOf"][0]["then"]
    assert condition["required"] == ["text"]
    assert condition["anyOf"] == [{"required": ["voice"]}, {"required": ["template"]}]
    batch = document["paths"]["/api/v1/operations"]["post"]["requestBody"]["content"]["application/json"]["examples"][
        "voice_design_templates"
    ]["value"]
    assert batch["kind"] == "voice" and len(batch["items"]) == 2
    assert all(item["template"] and item["text"] for item in batch["items"])


def test_voice_prompt_references_are_discoverable_and_do_not_claim_upstream_api_features():
    from urllib.parse import urlsplit

    document = openapi_document()
    guides = document["x-voice-prompt-guides"]
    assert len(guides) >= 20
    assert {backend for guide in guides for backend in guide["models"]} == {"drama_3", "auk_flash", "auk_base"}
    assert all(urlsplit(guide["url"]).scheme == "https" and guide["scope"] and guide["topics"] for guide in guides)
    assert {urlsplit(guide["url"]).hostname for guide in guides} <= {
        "docs.fish.audio",
        "huggingface.co",
        "speech.fish.audio",
        "sgl-project.github.io",
        "recipes.vllm.ai",
        "github.com",
        "auk-project.github.io",
    }
    voice = next(tag for tag in document["tags"] if tag["name"] == "voice")
    for guide in guides:
        assert guide["url"] in voice["description"]
    assert "Studio does not expose" in voice["description"]
    assert "previous_takes" in voice["description"] and "multi-reference speaker casting" in voice["description"]
    assert "Unknown top-level fields" in voice["description"] and "ignored, not rejected" in voice["description"]
    for path in ["/api/v1/voice/generate", "/api/v1/voice/backends/{id}", "/api/v1/voice/capabilities"]:
        operation = next(iter(document["paths"][path].values()))
        assert "https://docs.fish.audio/features/text-to-speech/drama-3" in operation["description"]
        assert "https://github.com/Tencent-Hunyuan/AuK/blob/main/docs/COOKBOOK.md" in operation["description"]
    guides[0]["models"].clear()
    assert openapi_document()["x-voice-prompt-guides"][0]["models"] == ["drama_3"]


def test_visual_prompt_guides_are_available_at_model_discovery_and_generation():
    document = openapi_document()
    tags = {tag["name"]: tag["description"] for tag in document["tags"]}
    image_link = "https://huggingface.co/Qwen/Qwen-Image-2.1"
    video_link = "https://docs.ltx.io/api-documentation/implementation-guides/prompting-guide"
    assert image_link in tags["images"]
    assert video_link in tags["videos"]
    assert "not a separate comprehensive 2.1 prompt manual" in tags["images"]
    assert "multi-shot section is explicitly about LTX-2.5" in tags["videos"]
    assert "discovered modes" in tags["videos"]
    assert "send enhance=false to keep a prompt word for word" in tags["videos"]
    operations = {
        operation["operationId"]: operation for path in document["paths"].values() for operation in path.values()
    }
    for name in ("generateImage", "editImage", "readImageBackend"):
        assert image_link in operations[name]["description"]
    for name in ("generateVideo", "editVideo", "readVideoBackend"):
        assert video_link in operations[name]["description"]


def test_drama_token_default_matches_capabilities_and_named_example():
    from studio.l3_interface_adapters.gateways.voice.mlx.drama_3.capabilities import drama_capabilities

    document = openapi_document()
    default = document["components"]["schemas"]["VoiceRequest"]["properties"]["max_tokens"]["default"]
    example = document["paths"]["/api/v1/voice/generate"]["post"]["requestBody"]["content"]["application/json"][
        "examples"
    ]["drama_delivery"]["value"]
    assert (
        default
        == example["max_tokens"]
        == drama_capabilities().mode("generate").parse_options({})["max_tokens"]
        == 2048
    )


def test_video_rewrite_describes_real_image_grounding_and_cache_identity():
    route = openapi_document()["paths"]["/api/v1/videos/rewrite"]["post"]
    assert "vision tower" in route["description"]
    assert "first reference image" in route["description"]
    sample = route["requestBody"]["content"]["application/json"]["examples"]["animate_reference"]
    assert base64.b64decode(sample["value"]["references"][0]["png_base64"], validate=True).startswith(b"\x89PNG")
    assert "same first image" in sample["description"]


def test_every_plan_example_passes_the_checks_of_the_model_it_names():
    paths = openapi_document()["paths"]
    content = "requestBody", "content", "application/json", "examples"

    def examples(path):
        node = paths[path]["post"]
        for key in content:
            node = node[key]
        return [example["value"] for example in node.values()]

    from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.capabilities import CAPABILITIES

    video_models = {"ltx_2_5": ltx25_mlx_capabilities, "minimax_h3": lambda: CAPABILITIES}
    for body in examples("/api/v1/videos/plan"):
        video_plan_request(body, body["backend"], video_models[body["backend"]]())
    for body in examples("/api/v1/images/plan"):
        assert body["backend"] == "qwen_image_2_1_turbo"
        values = {key: value for key, value in body.items() if key != "mode"}
        request = image_plan_request(image_form(values, body["mode"]))
        options = qwen21_turbo_capabilities().mode(request.mode).parse_options(request.options)
        assert options["resolution"] == "match"
    for body in examples("/api/v1/voice/plan"):
        assert voice_job(body, drama_capabilities()).text
    for body in examples("/api/v1/music/plan"):
        assert music_job(body, yue2_capabilities()).lyrics


def test_model_cleanup_requires_ids_and_a_reviewed_revision():
    paths = openapi_document()["paths"]
    plan = paths["/api/v1/model-storage/plan"]["post"]["requestBody"]["content"]["application/json"]["schema"]
    remove = paths["/api/v1/model-storage/remove"]["post"]["requestBody"]["content"]["application/json"]["schema"]
    assert plan["additionalProperties"] is False
    assert plan["properties"]["include_runtime"]["default"] is False
    assert remove["required"] == ["models", "revision"]
    assert "get" in paths["/api/v1/model-storage"]


def test_the_reference_offers_the_model_list_and_the_prepare_operation():
    document = openapi_document()
    schemas = document["components"]["schemas"]
    kinds = [option["properties"]["kind"]["const"] for option in schemas["OperationRequest"]["oneOf"]]

    assert document["paths"]["/api/v1/models"]["get"]["operationId"] == "listModels"
    assert "prepare" in kinds
    assert set(schemas["OperationPrepareRequest"]["properties"]) == {"workspace", "backend"}
    assert "never downloads" in document["paths"]["/api/v1/operations"]["post"]["description"]


def test_the_api_document_names_the_product_open_imagine():
    document = openapi_document()

    assert document["info"]["title"] == "Open Imagine"
    assert "Open Imagine page" in document["info"]["description"]


def test_every_image_door_documents_the_decimal_string_seed_a_large_seed_needs():
    """A JSON number above 2^53 loses digits in a client that stores it as a double. The
    image doors also take the digits as a string, so the reference must say so. The answer
    still names an integer, which keeps the value the server used."""
    schemas = openapi_document()["components"]["schemas"]
    exact = [{"type": "integer"}, {"type": "string", "pattern": "^[0-9]+$"}]
    for name in ("ImageRequest", "ImageEditRequest", "ImagePlanRequest"):
        assert schemas[name]["properties"]["seed"]["anyOf"] == exact, name
    assert schemas["Image"]["properties"]["seed"]["type"] == "integer"


def _plan_rule_applies(condition, mode):
    """Whether an allOf condition holds for a plan mode, for the keywords this schema uses."""
    if "anyOf" in condition:
        return any(_plan_rule_applies(part, mode) for part in condition["anyOf"])
    if "not" in condition:
        return not _plan_rule_applies(condition["not"], mode)
    if set(condition) == {"required"}:
        return mode is not None
    expected = condition["properties"]["mode"]
    if mode is None:
        return False
    if "enum" in expected:
        return mode in expected["enum"]
    return mode == expected["const"]


def _plan_fields(schema, mode):
    """The fields the schema requires, and the fields it forbids, for one plan mode."""
    required, forbidden = set(), set()
    for rule in schema["allOf"]:
        if not _plan_rule_applies(rule["if"], mode):
            continue
        branch = rule["then"]
        required |= set(branch.get("required", ()))
        for clause in branch.get("not", {}).get("anyOf", ()):
            forbidden |= set(clause["required"])
        forbidden |= set(branch.get("not", {}).get("required", ()))
    return required, forbidden


def test_a_video_plan_schema_requires_only_the_fields_its_mode_reads():
    """The server refuses width, height and frame_rate in a source mode, so the schema must
    not name them as required there. Generate and Edit render at their own size and need them."""
    schema = openapi_document()["components"]["schemas"]["VideoPlanRequest"]
    own_size = {"width", "height", "num_frames", "frame_rate"}

    assert "required" not in schema
    assert _plan_fields(schema, None) == (own_size, set())
    assert _plan_fields(schema, "generate") == (own_size, set())
    assert _plan_fields(schema, "edit") == (own_size, set())
    assert _plan_fields(schema, "extend") == ({"num_frames"}, {"width", "height", "frame_rate"})
    assert _plan_fields(schema, "video_to_audio") == (
        set(),
        {"width", "height", "frame_rate", "num_frames"},
    )


def test_a_source_plan_leaves_out_the_fields_the_run_reads_from_the_clip():
    """The corrected schema matches the controller, which stays the judge of every field."""
    from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.capabilities import CAPABILITIES

    body = {
        "backend": "minimax_h3",
        "mode": "extend",
        "num_frames": 73,
        "source_width": 512,
        "source_height": 288,
        "source_frames": 73,
    }

    request = video_plan_request(body, "minimax_h3", CAPABILITIES)

    assert (request.width, request.height, request.num_frames) == (512, 288, 73)
    with pytest.raises(InvalidJob, match="width, height, frame_rate"):
        video_plan_request({**body, "width": 512, "height": 288, "frame_rate": 24}, "minimax_h3", CAPABILITIES)


def test_a_video_plan_schema_documents_the_source_a_plan_accepts():
    """The controller reads a described source medium for a mode that keeps a clip, so the
    schema documents the same field instead of leaving the caller to guess."""
    schema = openapi_document()["components"]["schemas"]["VideoPlanRequest"]
    source = schema["properties"]["source"]

    assert source["type"] == "object"
    assert {"name", "data", "result_id", "item", "bytes"} <= set(source["properties"])
    assert source["anyOf"] == [{"required": ["name"]}, {"required": ["result_id"]}, {"required": ["bytes"]}]
    assert "Extend" in source["description"] and "Video-to-audio" in source["description"]


def test_a_video_plan_schema_lists_every_reference_label_kind_the_controller_emits():
    """Enumerate the kinds from plans over the model's real modes, not from a copied list."""
    from studio.l1_entities.reference import AUDIO, KEYFRAME, PICTURE, REFERENCE, SOURCE, VIDEO
    from studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.capabilities import CAPABILITIES

    def plan_body(mode, capabilities):
        if mode.kind(SOURCE) is not None and not mode.sized_source:
            body = {"mode": mode.id, "source_width": 512, "source_height": 288, "source_frames": 73}
            if mode.adds_frames:
                body["num_frames"] = 73
            return body
        body = {
            "mode": mode.id,
            "width": 512,
            "height": 288,
            "num_frames": 73,
            "frame_rate": capabilities.frame_rate,
        }
        entries = []
        for kind in mode.references:
            if kind.kind == KEYFRAME:
                entries.append({"kind": KEYFRAME, "frame_index": 0, "strength": capabilities.max_reference_strength})
            elif kind.kind == PICTURE:
                entries.append({"kind": PICTURE, "width": 512, "height": 288})
            elif kind.kind == VIDEO:
                entries.append({"kind": VIDEO, "with_sound": False, "seconds": 1})
            elif kind.kind == AUDIO and kind.role == REFERENCE:
                entries.append({"kind": AUDIO, "seconds": 1})
        if entries:
            body["references"] = entries
        if mode.kind(AUDIO, REFERENCE) is not None:
            body.update(has_audio=True, audio_role=REFERENCE)
        return body

    emitted = set()
    for mode in CAPABILITIES.modes:
        request = video_plan_request(
            {**plan_body(mode, CAPABILITIES), "backend": CAPABILITIES.backend_id},
            CAPABILITIES.backend_id,
            CAPABILITIES,
        )
        emitted |= {label.kind for label in request.reference_labels}
    schema = openapi_document()["components"]["schemas"]["Plan"]["properties"]["reference_labels"]["items"]
    assert emitted == set(schema["properties"]["kind"]["enum"])
