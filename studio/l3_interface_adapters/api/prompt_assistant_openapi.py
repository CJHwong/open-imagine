"""The OpenAPI paths and guidance of the Prompt Assistant."""

from typing import Any

from studio.l2_use_cases.prompt_assistant_instructions import GENERATION_TASKS

GUIDANCE = {
    "describePromptAssistant": (
        "Read this first. It lists the language models (what each reads: text, or text and pictures; whether it is "
        "loaded) and the Prompt Profiles with their target models and modes. Read-only; it loads no model."
    ),
    "enhancePrompt": (
        "Write a prompt for a target generation model from a loose request, by that model's official prompting guide. "
        "Send profile from video capabilities (prompt_profile) or a legacy target_model. Without target_mode, the profile picks its text mode, or its "
        "reference mode when images are sent. Images go only to a model that lists image in its inputs; any other "
        "model answers 400 and the request is not run. Answers in the request; the first request loads the model. "
        "Send custom_instructions to add your own rules to each prompt."
    ),
    "refinePrompt": (
        "Change an existing prompt as an instruction says. Every part the instruction does not name stays word for "
        "word. Send prompt (the existing prompt), instruction and either profile or target_model."
    ),
    "selectLanguageModel": (
        "Select the language model for requests that name none. The previous one is freed; the new one loads on its "
        "first request. A busy server returns 409."
    ),
}

_ERROR = {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/Error"}}}}

_PICTURES = {
    "type": "array",
    "maxItems": 16,
    "items": {"type": "string", "description": "A picture as base64 or a data URL"},
    "description": "Pictures for the language model to read. Each is labelled <Picture N> in order.",
}

_PROPERTIES: dict[str, Any] = {
    "prompt": {"type": "string", "maxLength": 20000},
    "profile": {"type": "string", "minLength": 1},
    "target_model": {"type": "string", "examples": ["minimax_h3"]},
    "target_mode": {"type": "string", "examples": ["t2va", "i2va", "fl2va", "l2va", "ref2va", "extend"]},
    "model": {"type": "string", "description": "The language model. Default: the selected one."},
    "images": _PICTURES,
    "reference_labels": {
        "type": "array",
        "maxItems": 64,
        "description": (
            "The generation plan's reference_labels document. The prompt then names each reference by the "
            "label the run will read, such as <Picture 2> when a keyframe holds <Picture 1>. Media named here "
            "but not sent as an image is described to the writer as unreceived: it refers to it and does not "
            "describe its contents."
        ),
        "items": {
            "type": "object",
            "required": ["kind", "labels"],
            "additionalProperties": False,
            "properties": {
                "kind": {"type": "string", "examples": ["keyframe", "picture", "video", "audio"]},
                "labels": {"type": "array", "minItems": 1, "items": {"type": "string"}},
            },
        },
    },
    "image_labels": {
        "type": "array",
        "maxItems": 16,
        "items": {"type": "string"},
        "description": (
            "The plan's label for each attached image, in the order of images. Optional: without it, "
            "the images pair with the plan's picture labels in order. With it, a reordered or partly "
            "attached picture never pairs by position, and an inconsistent mapping is refused. Every "
            "label must name a picture or keyframe of reference_labels."
        ),
    },
    "generation_mode": {
        "type": "string",
        "enum": list(GENERATION_TASKS),
        "description": (
            "The generation workflow that will read the prompt, such as edit or extend. It is separate "
            "from the profile's writing grammar. Empty: the request names none."
        ),
    },
    "duration_seconds": {"type": "number", "minimum": 1, "maximum": 60},
    "custom_instructions": {
        "type": "string",
        "maxLength": 2000,
        "description": (
            "The caller's own rules for each prompt, such as a house style. They add to the rules of the "
            "operation. The guide's structure and the output format come first. The studio does not keep them."
        ),
    },
}

_REQUEST: dict[str, Any] = {
    "type": "object",
    "required": ["prompt"],
    "oneOf": [{"required": ["profile"]}, {"required": ["target_model"]}],
    "additionalProperties": False,
    "properties": _PROPERTIES,
}

_RESULT = {
    "type": "object",
    "properties": {
        "prompt": {"type": "string"},
        "note": {
            "type": "string",
            "description": "Refine: one sentence from the model about its change. Empty when the model wrote none",
        },
        "operation": {"enum": ["enhance", "refine"]},
        "model": {"type": "string"},
        "profile": {"type": "string"},
        "target_model": {"type": "string"},
        "target_mode": {"type": "string"},
        "images": {"type": "integer"},
        "cold_start": {"type": "boolean", "description": "True when this request loaded the model"},
        "timings": {
            "type": "object",
            "properties": {
                "load_seconds": {"type": "number"},
                "prefill_seconds": {"type": "number", "description": "Time to the first token"},
                "generate_seconds": {"type": "number"},
                "total_seconds": {"type": "number"},
            },
        },
        "tokens": {
            "type": "object",
            "properties": {
                "prompt": {"type": "integer"},
                "cached_prompt": {"type": "integer"},
                "generated": {"type": "integer"},
            },
        },
        "peak_memory_gib": {"type": ["number", "null"]},
        "max_peak_memory_gib": {
            "type": ["number", "null"],
            "description": "The largest peak memory over every attempt, including a retry that was not selected.",
        },
        "warning": {
            "type": "string",
            "description": "Empty unless a quoted line of the request is not inside a <d> tag, a <d> tag is "
            "mismatched, or a sectioned Refine changed a section the instruction did not name. The prompt is still "
            "returned, and the warning names the text, the tag or the section.",
        },
        "changed_sections": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Refine of a sectioned prompt: the names of the sections the merged result changed.",
        },
        "diff": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "before": {"type": "string"},
                    "after": {"type": "string"},
                },
            },
            "description": "Refine of a sectioned prompt: each changed section, before and after the merge.",
        },
        "attempts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "index": {"type": "integer"},
                    "selected": {"type": "boolean"},
                    "prompt_tokens": {"type": "integer"},
                    "cached_prompt_tokens": {"type": "integer"},
                    "generated_tokens": {"type": "integer"},
                    "load_seconds": {"type": "number"},
                    "prefill_seconds": {"type": "number"},
                    "generate_seconds": {"type": "number"},
                    "peak_memory_gib": {"type": ["number", "null"]},
                    "truncated": {"type": "boolean"},
                },
            },
            "description": "Every inference that returned text, with its own cost and the selected one marked.",
        },
        "selected_attempt": {
            "type": "integer",
            "description": "The index in attempts of the reply that the returned prompt came from.",
        },
    },
}


def _assist(operation_id: str, summary: str, request: dict[str, Any], example: dict[str, Any]) -> dict[str, Any]:
    return {
        "post": {
            "tags": ["prompts"],
            "operationId": operation_id,
            "summary": summary,
            "description": GUIDANCE[operation_id],
            "requestBody": {
                "required": True,
                "content": {"application/json": {"schema": request, "examples": {"basic": {"value": example}}}},
            },
            "responses": {
                "200": {"description": "The prompt", "content": {"application/json": {"schema": _RESULT}}},
                "400": {"description": "A refused request, such as pictures for a text-only model", **_ERROR},
                "409": {"description": "The studio is busy", **_ERROR},
                "503": {
                    "description": "No language model is offered, or the profile guide cannot be fetched",
                    **_ERROR,
                },
            },
        }
    }


def prompt_assistant_paths() -> dict[str, Any]:
    refine = {
        **_REQUEST,
        "required": ["prompt", "instruction"],
        "properties": {**_PROPERTIES, "instruction": {"type": "string", "maxLength": 20000}},
    }
    return {
        "/api/v1/prompts": {
            "get": {
                "tags": ["prompts"],
                "operationId": "describePromptAssistant",
                "summary": "List the language models and the Prompt Profiles",
                "description": GUIDANCE["describePromptAssistant"],
                "responses": {
                    "200": {"description": "Models and profiles"},
                    "503": {"description": "Not offered", **_ERROR},
                },
            }
        },
        "/api/v1/prompts/enhance": _assist(
            "enhancePrompt",
            "Enhance a prompt for a target model",
            _REQUEST,
            {"prompt": "A fox runs through snow at dawn.", "target_model": "minimax_h3", "duration_seconds": 6},
        ),
        "/api/v1/prompts/refine": _assist(
            "refinePrompt",
            "Refine an existing prompt with an instruction",
            refine,
            {"prompt": "<an existing H3 prompt>", "instruction": "Make it dusk.", "target_model": "minimax_h3"},
        ),
        "/api/v1/prompts/model": {
            "post": {
                "tags": ["prompts"],
                "operationId": "selectLanguageModel",
                "summary": "Select the language model",
                "description": GUIDANCE["selectLanguageModel"],
                "requestBody": {
                    "required": True,
                    "content": {
                        "application/json": {
                            "schema": {
                                "type": "object",
                                "required": ["model"],
                                "properties": {"model": {"type": "string"}},
                            }
                        }
                    },
                },
                "responses": {
                    "200": {"description": "Models and profiles, with the new selection"},
                    "400": {"description": "No such model", **_ERROR},
                    "409": {"description": "The studio is busy", **_ERROR},
                    "503": {"description": "The studio offers no prompt assistant", **_ERROR},
                },
            }
        },
    }
