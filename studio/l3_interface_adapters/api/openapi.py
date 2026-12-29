"""The OpenAPI document for the studio's JSON API.

Written as data, not generated: the routes are a handful and their shapes are the use
cases' own types, so a generator would add a dependency just to describe these routes.
A test walks the routes in http_server and the paths here, and fails when one is
missing from the other, which is the part a generator would otherwise guarantee.
"""

from copy import deepcopy
from typing import Any, cast

from studio.l3_interface_adapters.api.api_guidance import GUIDANCE
from studio.l3_interface_adapters.api.discovery_schemas import discovery_schemas
from studio.l3_interface_adapters.api.model_storage_paths import model_storage_paths
from studio.l3_interface_adapters.api.openapi_examples import (
    image_examples,
    music_examples,
    operation_examples,
    plan_examples,
    rewrite_examples,
    video_examples,
    voice_examples,
)
from studio.l3_interface_adapters.api.prompt_assistant_openapi import prompt_assistant_paths
from studio.l3_interface_adapters.api.settings_paths import settings_paths
from studio.l3_interface_adapters.api.visual_prompt_guides import IMAGE_PROMPT_REFERENCES, VIDEO_PROMPT_REFERENCES
from studio.l3_interface_adapters.api.voice_prompt_guides import (
    VOICE_API_CONTRACT,
    VOICE_PROMPT_GUIDES,
    VOICE_PROMPT_REFERENCES,
    VOICE_START_HERE,
)

DESCRIPTION = """Use the same model controls as the Open Imagine page through JSON.

1. Read `GET /api/v1/studio` for available model IDs and `GET /api/v1/state` for active work.
2. Inspect a candidate with `GET /api/v1/{images|videos|voice|music}/backends/{id}`. This does not load or select it.
   Read its modes, parameters, templates, and adapters before constructing a request. Do not guess IDs or ranges.
3. Choose a named request example below. Replace every angle-bracket media placeholder with actual file bytes encoded as base64.
4. Prefer `POST /api/v1/operations` for work that takes time. Save its `status_url` and poll it.
5. Wait for a terminal status. Fetch `result_url` before retained results expire. Fetch available partial results after cancellation or failure.

A sampler reaching its last step does not mean the output is ready. Decode and save can continue afterward.
Only one operation owns model memory. Send several independent jobs to `POST /api/v1/operations` without waiting: they run one after another, in order. Read `queue_position` on each one.
`429` means that the queue is full and the job was not accepted. Send it again after a job ends. A job that needs another job's result must wait until that job succeeds.
Synchronous generate routes are not queued and return `409` while the studio is busy.
Missing weights follow the same download policy and errors as the page. Acceptance does not guarantee later model loading succeeds.

Use structured `template` and `template_values` for an offered image or video template.
For example, select `Slow push-in` and fill its named fields instead of copying its text into `prompt`.
Field names preserve capitalization. `looks` maps exact row names to exact option labels.
For a video effect, select its adapter ID and follow its declared prompt, strength, dimensions, and frame count.
Effects use different recipes. The named effect examples show measured settings.

Image and video templates mark each blank as `{{field}}`. Voice templates use `{field}`.
Send the offered name as `template` and its field values as `template_values`.
Check `target`: Design templates fill `voice` and preserve spoken `text`; Edit and Drama delivery templates fill `text`.
AuK/AuK Flash offer Design, Clone, and Edit. Drama-3 offers Generate and Clone, with automatic duration.
Use AuK Design for a described speaker and Drama Generate for inline delivery cues.
Clone copies a WAV reference's voice. Drama Clone also needs `ref_text` matching that recording's exact words;
AuK does not need a transcript. Drama references are at most 15 seconds: trim with `/api/v1/audio/trim` first.
Drama `max_tokens` limits audio tokens per internal chunk, not words or final duration. A cap hit fails the job;
another seed or a clean reference can help a model that does not finish. Increasing the cap can prolong looping.

Images return JSON with base64 PNG. Videos return MP4. Voice returns WAV.
Music generate/cover return stereo WAV; plan/transcribe return JSON with score and metadata.
Music instrumentals require instrumental=true. Blank lyrics alone do not enable instrumental output.
Read Music examples for reference transcription, covers, supplied scores, and serial batches.
The retained result route uses the same media type as the synchronous route.
Image references accept bare base64 or data URLs. Video keyframes and other media require bare base64.
The one-pixel PNG examples test transport only. Replace them with useful scene images.
Media placeholders are deliberately invalid and must be replaced. Never send example placeholders to a model.

The page and API share operation status, cancellation, model choices, and retained results.
Keep settings and local gallery deletion remain browser preferences.
Public results expire after 10 minutes, 32 operations, or 256 MiB, whichever limit comes first.
A restart clears public results. Private results remain encrypted on disk for one hour and support repeated downloads.
"""

# A 1 x 1 PNG, so the reference examples in the schemas are real bytes a reader can send.
TINY_PNG = (
    "data:image/png;base64,"
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)

# A refusal names its rule by a stable code beside the English sentence, so a client can
# match on the code and write the rule in its own language.
REFUSAL_PROPERTIES = {
    "error_code": {
        "type": "string",
        "description": "Present on a refusal that has a stable code, such as setting.range, setting.choice "
        "or music.reference_missing. Match on the code, not on the English of error, which stays as it was.",
    },
    "error_values": {
        "type": "object",
        "description": "The values error_code names, as strings, such as the setting and its limits. A "
        "value past a voice model's noted maximum adds note, the model's English limit note, and "
        "note_key, its stable key: the backend and the setting, such as auk_base.seconds.",
        "additionalProperties": {"type": "string"},
    },
}


def openapi_document() -> dict[str, Any]:
    document: dict[str, Any] = {
        "openapi": "3.1.0",
        "info": {
            "title": "Open Imagine",
            "version": "1.0.0",
            "description": DESCRIPTION + "\n" + VOICE_START_HERE,
        },
        "x-voice-prompt-guides": deepcopy(VOICE_PROMPT_GUIDES),
        "servers": [{"url": "/", "description": "This studio"}],
        "tags": [
            {"name": "studio", "description": "What this server can run"},
            {"name": "music", "description": "Stereo songs from style and sectioned lyrics, with optional ABC scores"},
            {"name": "images", "description": "Stills: generate, edit, rewrite\n\n" + IMAGE_PROMPT_REFERENCES},
            {"name": "videos", "description": "Clips: generate, edit, rewrite\n\n" + VIDEO_PROMPT_REFERENCES},
            {
                "name": "voice",
                "description": VOICE_API_CONTRACT + "\n" + VOICE_PROMPT_REFERENCES,
            },
        ],
        "paths": {
            **settings_paths(),
            **model_storage_paths(),
            **operation_paths(),
            **voice_paths(),
            **music_paths(),
            **audio_paths(),
            **batch_paths(),
            **discovery_paths(),
            **plan_paths(),
            "/api/v1/openapi.json": {
                "get": {
                    "tags": ["studio"],
                    "operationId": "readOpenApi",
                    "summary": "This document",
                    "responses": {
                        "200": {
                            "description": "The OpenAPI document",
                            "content": {"application/json": {"schema": {"type": "object"}}},
                        }
                    },
                }
            },
            "/api/v1/studio": {
                "get": {
                    "tags": ["studio"],
                    "operationId": "readStudio",
                    "summary": "Models, modes, sizes, Looks and templates",
                    "responses": {
                        "200": {
                            "description": "Open Imagine's current models and their capabilities, including installed and enabled model plugins. Use the selected model's declared modes, parameters and limits rather than assuming a built-in model recipe.",
                            "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Studio"}}},
                        }
                    },
                }
            },
            "/api/v1/health": {
                "get": {
                    "tags": ["studio"],
                    "operationId": "readHealth",
                    "summary": "Whether the studio answers, and this computer's host name",
                    "responses": {
                        "200": {
                            "description": "The studio answers. `host` is this computer's host name, which a phone shows "
                            "to tell saved studios apart.",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "required": ["ok", "host"],
                                        "properties": {"ok": {"type": "boolean"}, "host": {"type": "string"}},
                                    }
                                }
                            },
                        }
                    },
                }
            },
            "/api/v1/progress": {
                "get": {
                    "tags": ["studio"],
                    "operationId": "readProgress",
                    "summary": "Current sampler progress across media modes",
                    "responses": {
                        "200": {
                            "description": "What the run is doing",
                            "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Progress"}}},
                        }
                    },
                }
            },
            "/api/v1/images/generate": {"post": _image_run("generateImage", "Draw stills from a prompt")},
            "/api/v1/images/edit": {"post": _image_run("editImage", "Change a still you already have")},
            "/api/v1/images/rewrite": {
                "post": _rewrite("rewriteImagePrompt", "Rewrite an image prompt into a longer one", "image")
            },
            "/api/v1/images/cancel": {
                "post": {
                    "tags": ["images"],
                    "operationId": "cancelImage",
                    "summary": "Stop the image run in flight",
                    "responses": {"204": {"description": "The stop was asked for"}},
                }
            },
            "/api/v1/videos/generate": {
                "post": _video_run(
                    "generateVideo", "Draw a clip from a prompt, an optional image and an optional track"
                )
            },
            "/api/v1/videos/edit": {"post": _video_run("editVideo", "Change a clip with one adapter")},
            "/api/v1/videos/rewrite": {
                "post": _rewrite("rewriteVideoPrompt", "Rewrite a video prompt into a longer one", "video")
            },
            "/api/v1/videos/cancel": {
                "post": {
                    "tags": ["videos"],
                    "operationId": "cancelVideo",
                    "summary": "Stop the video run in flight",
                    "requestBody": {
                        "required": True,
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": {
                                        "request_id": {
                                            "type": "string",
                                            "description": "Omit to stop the render in flight",
                                        }
                                    },
                                }
                            }
                        },
                    },
                    "responses": {
                        "204": {"description": "The render stopped"},
                        "400": _error("The request id is missing"),
                        "409": _error("The render is no longer active"),
                    },
                }
            },
            "/api/v1/rewrite/cancel": {
                "post": {
                    "tags": ["studio"],
                    "operationId": "cancelRewrite",
                    "summary": "Stop the rewrite in flight",
                    "responses": {"204": {"description": "The stop was asked for"}},
                }
            },
        },
        "components": {
            "schemas": {
                **operation_schemas(),
                **discovery_schemas(),
                **voice_schemas(),
                **music_schemas(),
                **batch_schemas(),
                **plan_schemas(),
                "Error": {
                    "type": "object",
                    "required": ["error"],
                    "properties": {"error": {"type": "string"}, **REFUSAL_PROPERTIES},
                    "examples": [{"error": "size must be one of 1024x1024, 768x768, match"}],
                },
                "ImageRequest": {
                    "type": "object",
                    "anyOf": [{"required": ["prompt"]}, {"required": ["template"]}],
                    "properties": {
                        **prompt_aid_properties(),
                        "prompt": {"type": "string", "minLength": 1},
                        "backend": {"type": "string", "description": "A still model id from /api/v1/studio"},
                        "size": {
                            "type": "string",
                            "examples": ["1024x1024"],
                            "description": "One of the mode's size choices, from /api/v1/studio",
                        },
                        "seed": IMAGE_SEED,
                        "steps": {"type": "integer"},
                        "guidance": {
                            "type": "number",
                            "description": "Qwen-Image-2.1-Turbo Edit on CUDA takes cfg. It reads guidance as cfg "
                            "when a request sends no cfg, and a value below 1 as 1. Its errors name cfg.",
                        },
                        "cfg": {"type": "number"},
                        "negative": {"type": "string"},
                        "count": {
                            "type": "integer",
                            "minimum": 1,
                            "maximum": 16,
                            "description": "Up to the model's own batch limit, which is never more than 16",
                        },
                        "references": {
                            "type": "array",
                            "description": "Images as base64, with or without a data URL prefix",
                            "items": {"$ref": "#/components/schemas/ImageReference"},
                        },
                        "each_reference": {
                            "type": "boolean",
                            "description": "One image per reference instead of one image from all of them",
                        },
                        "mask": {"type": "boolean", "description": "The last reference is the region mask"},
                        "loras": LORA_PICKS,
                    },
                    "additionalProperties": True,
                    "examples": [
                        {"prompt": "a red pear on a table", "size": "1024x1024", "seed": 7},
                        {"prompt": "a cat asleep in a sunbeam", "size": "768x768", "count": 2},
                        {
                            "prompt": "a red pear on the same table, at dusk",
                            "references": [TINY_PNG],
                            "size": "1024x1024",
                            "seed": 7,
                        },
                    ],
                },
                "ImageEditRequest": {
                    "type": "object",
                    "required": ["references"],
                    "anyOf": [{"required": ["prompt"]}, {"required": ["template"]}],
                    "properties": {
                        **prompt_aid_properties(),
                        "prompt": {"type": "string", "minLength": 1},
                        "backend": {"type": "string"},
                        "size": {"type": "string"},
                        "seed": IMAGE_SEED,
                        "steps": {"type": "integer"},
                        "guidance": {
                            "type": "number",
                            "description": "Qwen-Image-2.1-Turbo Edit on CUDA takes cfg. It reads guidance as cfg "
                            "when a request sends no cfg, and a value below 1 as 1. Its errors name cfg.",
                        },
                        "cfg": {"type": "number"},
                        "negative": {"type": "string"},
                        "strength": {"type": "number", "minimum": 0.05, "maximum": 1},
                        "count": {"type": "integer", "minimum": 1, "maximum": 16},
                        "references": {
                            "type": "array",
                            "minItems": 1,
                            "items": {"$ref": "#/components/schemas/ImageReference"},
                        },
                        "each_reference": {"type": "boolean"},
                        "mask": {"type": "boolean"},
                        "loras": LORA_PICKS,
                    },
                    "additionalProperties": True,
                    "examples": [
                        {
                            "prompt": "Turn the sky to dusk and keep the house as it is",
                            "references": [TINY_PNG],
                            "size": "match",
                        }
                    ],
                },
                "Image": {
                    "type": "object",
                    "required": [
                        "png_base64",
                        "width",
                        "height",
                        "seed",
                        "steps",
                        "elapsed",
                        "position",
                        "mode",
                        "prompt",
                    ],
                    "properties": {
                        "completed_at": {"type": "number", "description": "Unix time when this image completed"},
                        "png_base64": {"type": "string", "contentEncoding": "base64"},
                        "width": {"type": "integer"},
                        "height": {"type": "integer"},
                        "seed": {"type": "integer"},
                        "steps": {"type": "integer"},
                        "elapsed": {"type": "number", "description": "Seconds, model load included"},
                        "position": {"type": "string", "examples": ["2 of 4"]},
                        "mode": {"type": "string"},
                        "prompt": {"type": "string"},
                        "reference": {"type": "integer", "description": "Which reference this edited, or -1"},
                        "loras": LORAS_USED,
                    },
                },
                "ImageRun": {
                    "type": "object",
                    "required": ["images"],
                    "properties": {"images": {"type": "array", "items": {"$ref": "#/components/schemas/Image"}}},
                },
                "RewriteRequest": {
                    "type": "object",
                    "required": ["prompt"],
                    "properties": {
                        "prompt": {"type": "string"},
                        "mode": {"type": "string", "default": "generate"},
                        "references": {
                            "type": "array",
                            "description": "The pictures the words are about, as base64",
                            "items": {"$ref": "#/components/schemas/ImageReference"},
                        },
                    },
                    "additionalProperties": False,
                },
                "Rewrite": {
                    "type": "object",
                    "properties": {
                        "prompt": {"type": "string"},
                        "size": {"type": ["string", "null"], "description": "A size the rewriter suggests, or null"},
                        "elapsed": {"type": "number"},
                        "cancelled": {"type": "boolean"},
                    },
                },
                "VideoRequest": {
                    "type": "object",
                    "anyOf": [{"required": ["prompt"]}, {"required": ["template"]}],
                    "properties": {
                        **prompt_aid_properties(),
                        "prompt": {"type": "string", "minLength": 1},
                        "backend": {"type": "string"},
                        "width": {
                            "type": "integer",
                            "description": "Any ratio. Each side is on the model's dimension_step grid, from "
                            "min_dimension to max_dimension, with no more pixels than its largest shape",
                        },
                        "height": {"type": "integer"},
                        "num_frames": {"type": "integer", "description": "On the model's frame grid"},
                        "frame_rate": {"type": "integer"},
                        "seed": {"type": "integer"},
                        "references": {
                            "type": "array",
                            "description": "Stills placed at a frame of the clip (kind keyframe, the default), and, on a "
                            "mode that lists media, pictures, reference clips and audio references in the order the "
                            "model reads them. Each entry carries its bytes, or names an earlier result with result_id",
                            "items": {
                                "type": "object",
                                "anyOf": [
                                    {"required": ["name", "image"]},
                                    {"required": ["name", "data"]},
                                    {"required": ["result_id"]},
                                ],
                                "properties": {
                                    "kind": {"enum": ["keyframe", "picture", "video", "audio"], "default": "keyframe"},
                                    "name": {"type": "string"},
                                    "image": {"type": "string", "contentEncoding": "base64"},
                                    "data": {"type": "string", "contentEncoding": "base64"},
                                    "frame_index": {"type": "integer"},
                                    "strength": {"type": "number"},
                                    "with_sound": {"type": "boolean", "default": False},
                                    **RESULT_MEDIA,
                                },
                            },
                        },
                        "pictures": {
                            "type": "array",
                            "description": "Pictures of who or what to show, on no frame. The prompt names each as <Picture n>, in this order. Read the mode's max_pictures and pictures_with_keyframes from discovery.",
                            "items": {
                                "type": "object",
                                "anyOf": [{"required": ["name", "image"]}, {"required": ["result_id"]}],
                                "properties": {
                                    "name": {"type": "string"},
                                    "image": {"type": "string", "contentEncoding": "base64"},
                                    **RESULT_MEDIA,
                                },
                            },
                        },
                        "audio": {
                            "type": "object",
                            "description": "A track the clip follows. Open Imagine pads a shorter track with silence and limits it to the output duration.",
                            "anyOf": [{"required": ["name", "data"]}, {"required": ["result_id"]}],
                            "properties": {
                                "name": {"type": "string"},
                                "data": {"type": "string", "contentEncoding": "base64"},
                                "role": {"enum": ["drive", "reference"]},
                                "start_seconds": {"type": "number", "minimum": 0},
                                **RESULT_MEDIA,
                            },
                        },
                        "source": {
                            "type": "object",
                            "description": "The clip an extend, a video-to-audio run or an H3 edit keeps. It carries its "
                            "bytes, or names an earlier video result",
                            "anyOf": [{"required": ["name", "data"]}, {"required": ["result_id"]}],
                            "properties": {
                                "name": {"type": "string"},
                                "data": {"type": "string", "contentEncoding": "base64"},
                                **RESULT_MEDIA,
                            },
                        },
                        "fast_mode": {
                            "type": "boolean",
                            "default": False,
                            "description": "Fast mode: an optional faster render path. On LTX-2.5 it is float16 transformer computation with unchanged q8 weights. A backend that sends fast_mode_note does it another way, which the note describes; on MiniMax H3 it runs half the denoise steps. May change generated details and motion even with the same seed; speed varies by geometry and conditioning. Off preserves default computation. Check the backend capability fast_mode before enabling. Applies to Generate, image/audio-conditioned Generate, and Edit; use one value for the whole batch. Set on each request; no server restart is needed. Not the Rewrite or prompt-enhancement switch.",
                        },
                        "include_audio": {
                            "type": "boolean",
                            "default": True,
                            "description": "Write the audio the model generated with the video. False writes a silent MP4 and skips the audio decode and mux, which is faster; the model still generates the audio latents. Only in a mode whose can_skip_audio is true. A run that takes audio, a track or an audio reference, keeps its sound and refuses false.",
                        },
                        "enhance": {
                            "type": "boolean",
                            "default": True,
                            "description": "LTX Generate runs the pipeline's Gemma-3 prompt enhancer unless this is false. Send false for a prompt that must reach the engine as written. Edit is never enhanced, whatever this says. This is separate from the Rewrite API; LTX-2.5 still encodes the enhanced text with its Gemma-4 tower. Edit adapter prompts are not enhanced. Eligible Generate batches enhance their prompts in one model load, release that process, then render. Auto keeps the per-item path for measured regressions. Eligible LTX-2.5 text batches reuse the video pipeline within the measured geometry/memory limits; other Generate batches render clips sequentially. A batch remains one operation and samples one clip at a time.",
                        },
                        "request_id": {"type": "string", "description": "Name this render, so it can be stopped"},
                        "loras": LORA_PICKS,
                    },
                    "additionalProperties": True,
                    "examples": [
                        {
                            "prompt": "A slow push-in on a woman speaking to camera, soft window light, one continuous shot.",
                            "width": 768,
                            "height": 448,
                            "num_frames": 121,
                            "seed": 7,
                        },
                        {
                            "prompt": "The empty room, then the chandeliers come up and the dancers arrive.",
                            "width": 384,
                            "height": 384,
                            "num_frames": 121,
                            "seed": 7,
                            "references": [
                                {
                                    "name": "start.png",
                                    "image": TINY_PNG.split("base64,", 1)[1],
                                    "frame_index": 0,
                                    "strength": 1.0,
                                },
                                {
                                    "name": "end.png",
                                    "image": TINY_PNG.split("base64,", 1)[1],
                                    "frame_index": 120,
                                    "strength": 1.0,
                                },
                            ],
                        },
                        {
                            "prompt": "The same woman speaks the line on camera, one continuous shot.",
                            "width": 384,
                            "height": 384,
                            "num_frames": 121,
                            "seed": 7,
                            "references": [
                                {
                                    "name": "face.png",
                                    "image": TINY_PNG.split("base64,", 1)[1],
                                    "frame_index": 0,
                                    "strength": 1.0,
                                }
                            ],
                            "audio": {"name": "line.wav", "data": "<base64 of a stereo WAV file>"},
                        },
                    ],
                },
                "VideoEditRequest": {
                    "type": "object",
                    "required": ["prompt", "adapter", "clip"],
                    "properties": {
                        "prompt": {"type": "string", "minLength": 1},
                        "backend": {"type": "string"},
                        "adapter": {
                            "type": "string",
                            "description": "An adapter id from discovery. Choose custom for experimental clip conditioning without loading or downloading any task LoRA, and write your own change in prompt. Source fidelity and edit adherence are not yet validated. Other ids select specialized LoRA effects.",
                        },
                        "references": {
                            "type": "array",
                            "description": "layout-to-render requires exactly one art-directed image made from the layout's first frame, frame_index 0 and strength 1 recommended. Open Imagine forwards it at virtual time -1 in both stages. Other shipped Edit effects accept no images. Read adapter min_references and max_references from discovery.",
                            "items": {
                                "type": "object",
                                "required": ["name", "image", "frame_index", "strength"],
                                "properties": {
                                    "name": {"type": "string"},
                                    "image": {"type": "string", "contentEncoding": "base64"},
                                    "frame_index": {"type": "integer"},
                                    "strength": {"type": "number"},
                                },
                            },
                        },
                        "adapter_strength": {"type": "number"},
                        "width": {"type": "integer", "description": "Read the adapter's measured width"},
                        "height": {"type": "integer", "description": "Read the adapter's measured height"},
                        "num_frames": {"type": "integer", "description": "Read the adapter's frame count"},
                        "frame_rate": {"type": "integer"},
                        "seed": {"type": "integer"},
                        "clip": {
                            "type": "object",
                            "required": ["name", "data"],
                            "properties": {
                                "name": {"type": "string"},
                                "data": {"type": "string", "contentEncoding": "base64"},
                            },
                        },
                        "request_id": {"type": "string"},
                        "loras": LORA_PICKS,
                    },
                    "additionalProperties": True,
                    "examples": [
                        {
                            "prompt": "The same shot at night: deep blue moonlight and warm street lamps. One continuous shot.",
                            "adapter": "day-to-night",
                            "clip": {"name": "street.mp4", "data": "<base64 mp4>"},
                        }
                    ],
                },
                "VideoStub": {
                    "type": "object",
                    "description": "A stub server answers with this instead of an MP4",
                    "properties": {
                        "stub": {"type": "boolean"},
                        "width": {"type": "integer"},
                        "height": {"type": "integer"},
                        "num_frames": {"type": "integer"},
                        "frame_rate": {"type": "integer"},
                        "seed": {"type": "integer"},
                        "loras": LORAS_USED,
                    },
                },
                "Progress": {
                    "type": "object",
                    "properties": {
                        "running": {"type": "boolean"},
                        "stage": {"type": "string", "examples": ["preparing", "running"]},
                        "step": {"type": "integer"},
                        "total": {"type": "integer"},
                        "phase": {"type": "integer"},
                        "label": {"type": "string"},
                        "kind": {"type": "string"},
                        "stopping": {"type": "boolean"},
                        "request_id": {"type": ["string", "null"]},
                    },
                },
                "Studio": {
                    "type": "object",
                    "properties": {
                        "settings": {
                            "type": "object",
                            "required": ["require_memory_estimate"],
                            "properties": {"require_memory_estimate": {"type": "boolean", "default": False}},
                        },
                        "private_operations": {
                            "type": "boolean",
                            "description": "The studio honors X-Studio-Private-Key on POST /api/v1/operations.",
                        },
                        "image": {
                            "type": "object",
                            "properties": {
                                "active": {"type": "string"},
                                "backends": {"type": "array", "items": {"$ref": "#/components/schemas/Backend"}},
                                "capabilities": {"$ref": "#/components/schemas/ImageCapabilities"},
                            },
                        },
                        "video": {
                            "type": ["object", "null"],
                            "properties": {
                                "active": {"type": "string"},
                                "backends": {"type": "array", "items": {"$ref": "#/components/schemas/Backend"}},
                                "capabilities": {"$ref": "#/components/schemas/VideoCapabilities"},
                                "rewrite_modes": {
                                    "type": "array",
                                    "items": {"type": "string"},
                                    "description": "Video-specific rewrite modes, independent of the Image model.",
                                },
                            },
                        },
                        "music": {
                            "type": ["object", "null"],
                            "properties": {
                                "active": {"type": "string"},
                                "backends": {"type": "array", "items": {"$ref": "#/components/schemas/Backend"}},
                                "capabilities": {"$ref": "#/components/schemas/MusicCapabilities"},
                            },
                        },
                        "voice": {
                            "type": ["object", "null"],
                            "properties": {
                                "active": {"type": "string"},
                                "backends": {"type": "array", "items": {"$ref": "#/components/schemas/Backend"}},
                                "capabilities": {"$ref": "#/components/schemas/VoiceCapabilities"},
                            },
                        },
                        "rewrite_modes": {"type": "array", "items": {"type": "string"}},
                    },
                },
                "Backend": {
                    "type": "object",
                    "required": ["id", "name", "description"],
                    "properties": {
                        "id": {"type": "string"},
                        "name": {"type": "string"},
                        "description": {"type": "string"},
                        "engine": {"type": "string"},
                    },
                },
            }
        },
    }
    paths = cast(dict[str, dict[str, dict[str, Any]]], document["paths"])
    for methods in paths.values():
        for operation in methods.values():
            operation["description"] = GUIDANCE[operation["operationId"]]
    # The Prompt Assistant's routes carry their own guidance.
    document["paths"].update(prompt_assistant_paths())
    document["tags"].append({"name": "prompts", "description": "Enhance and refine prompts with a language model"})
    return document


def _image_run(operation_id: str, summary: str) -> dict[str, Any]:
    edit = operation_id == "editImage"
    schema = "#/components/schemas/ImageEditRequest" if edit else "#/components/schemas/ImageRequest"
    return {
        "tags": ["images"],
        "operationId": operation_id,
        "summary": summary,
        "requestBody": {
            "required": True,
            "content": {"application/json": {"schema": {"$ref": schema}, "examples": image_examples(edit)}},
        },
        "responses": {
            "200": {
                "description": "Every image of the batch",
                "content": {"application/json": {"schema": {"$ref": "#/components/schemas/ImageRun"}}},
            },
            "400": _error("A value the model refuses"),
            "409": _error("Another run holds the GPU, or this run was stopped"),
            "503": _error("The model or the pipeline is not available"),
        },
    }


def _video_run(operation_id: str, summary: str) -> dict[str, Any]:
    edit = operation_id == "editVideo"
    schema = "#/components/schemas/VideoEditRequest" if edit else "#/components/schemas/VideoRequest"
    return {
        "tags": ["videos"],
        "operationId": operation_id,
        "summary": summary,
        "requestBody": {
            "required": True,
            "content": {"application/json": {"schema": {"$ref": schema}, "examples": video_examples(edit)}},
        },
        "responses": {
            "200": {
                "description": "The clip, as the MP4 itself. The seed is in X-Studio-Seed, and the LoRAs it used, as a "
                "JSON list, in X-Studio-Loras. A stub server answers JSON.",
                "content": {
                    "video/mp4": {"schema": {"type": "string", "contentMediaType": "video/mp4"}},
                    "application/json": {"schema": {"$ref": "#/components/schemas/VideoStub"}},
                },
            },
            "400": _error("A value the model refuses"),
            "409": _error("Another run holds the GPU, or this run was stopped"),
            "503": _error("The model or the pipeline is not available"),
        },
    }


def _rewrite(operation_id: str, summary: str, workspace: str) -> dict[str, Any]:
    description = (
        "Use LTX's native Gemma 3 prompt enhancer, independently of the Image model. "
        "The first attached reference is read by Gemma vision tower with native LTX image-to-video instructions. "
        "Later keyframes remain generator inputs; the enhancer does not read audio. "
        "Use the returned prompt unchanged in Generate to avoid a second enhancement in this server session. "
        "Changing the prompt or the first reference image, or adding/removing that reference, runs enhancement again. "
        "Generate still enhances unless its request sends enhance=false. Rewrite shares the GPU lock and supports cancellation."
        if workspace == "video"
        else "Rewrite using the selected Image model's prompt rewriter."
    )
    return {
        "tags": ["images" if workspace == "image" else "videos"],
        "operationId": operation_id,
        "summary": summary,
        "description": description,
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": {"$ref": "#/components/schemas/RewriteRequest"},
                    "examples": rewrite_examples(workspace),
                }
            },
        },
        "responses": {
            "200": {
                "description": "The longer prompt, and the size it suggests when it read a picture",
                "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Rewrite"}}},
            },
            "400": _error("A value the model refuses"),
            "503": _error("The rewriter or the model is not available"),
        },
    }


def _error(description: str) -> dict[str, Any]:
    return {
        "description": description,
        "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Error"}}},
    }


PRIVATE_KEY = {
    "name": "X-Studio-Private-Key",
    "in": "header",
    "required": False,
    "description": "Optional. 32 to 512 visible ASCII characters. An operation started with this key is private: "
    "its record keeps no prompt or settings, only the same key can read it, and each result or batch item "
    "stays encrypted on disk for one hour and supports repeated downloads. Other callers see only that Open Imagine is busy. "
    "A write accepts it on POST /api/v1/operations, its cancel route, and DELETE /api/v1/operations/{id}. Any other write, and any route "
    "outside /api/v1/, answers 400 with this header.",
    "schema": {"type": "string", "minLength": 32, "maxLength": 512},
}


def operation_paths() -> dict[str, Any]:
    reads = {
        "/api/v1/state": ("readState", "Active work, recent results, and selected models", "State"),
        "/api/v1/rewrite/state": ("readRewriteState", "The current rewrite phase", "RewriteState"),
        "/api/v1/operations/{id}": ("readOperation", "Read one operation", "Operation"),
        "/api/v1/operations/{id}/result": ("readOperationResult", "Read a retained result", "ImageRun"),
    }
    paths: dict[str, Any] = {}
    identifier = [{"name": "id", "in": "path", "required": True, "schema": {"type": "string"}}]
    for path, (name, summary, schema) in reads.items():
        content: dict[str, Any] = {"application/json": {"schema": {"$ref": "#/components/schemas/" + schema}}}
        if path.endswith("/result"):
            content["application/json"] = {
                "schema": {
                    "oneOf": [
                        {"$ref": "#/components/schemas/" + name}
                        for name in ("ImageRun", "VideoStub", "Rewrite", "BatchResult", "MusicScoreResult")
                    ]
                }
            }
            content["video/mp4"] = {"schema": {"type": "string", "format": "binary"}}
            content["audio/wav"] = {"schema": {"type": "string", "format": "binary"}}
        response = {"description": summary, "content": content}
        paths[path] = {
            "get": {
                "operationId": name,
                "summary": summary,
                "tags": ["studio"],
                "responses": {
                    "200": response,
                    "404": _error("The operation expired or does not exist"),
                    "409": _error(
                        "A single operation has not finished; batch manifests remain readable while items run"
                    ),
                },
            }
        }
        if "{id}" in path:
            paths[path]["get"]["parameters"] = identifier
        if path != "/api/v1/rewrite/state":
            paths[path]["get"]["parameters"] = [*paths[path]["get"].get("parameters", []), PRIVATE_KEY]
    paths["/api/v1/state"]["get"]["parameters"].append(
        {
            "name": "studio",
            "in": "query",
            "required": False,
            "description": "The studio_revision this caller holds. The answer leaves out studio while it is current.",
            "schema": {"type": "string"},
        }
    )
    paths["/api/v1/operations"] = {
        "post": {
            "operationId": "startOperation",
            "parameters": [PRIVATE_KEY],
            "tags": ["studio"],
            "summary": "Start work and return immediately",
            "description": "One operation runs at a time. Asynchronous operations queue up to the configured `queue.max_size` (8 in the shipped configs) and answer 429 when full; synchronous generate routes are not queued and return 409 while the studio is busy. The API checks the request's memory estimate against current host headroom when the operation's turn comes. A measured requirement that exceeds the headroom then ends the operation as failed, and its error names the required and available memory. A synchronous route returns 503 instead. Workflows without a calibrated estimate are allowed; acceptance does not guarantee enough memory. Poll an accepted operation's URL or /api/v1/state. Public results remain in memory for at most 10 minutes, 32 operations, or 256 MiB, whichever limit comes first. A restart clears public results. Private results remain encrypted on disk for one hour after completion, survive restart, and support repeated downloads until deletion or expiry. A legacy page batch keeps its reservation for 30 seconds between image requests. Closing that tab cancels the unfinished batch after this interval. API batches run entirely on the server and use no continuation timeout. A missing result returns 404. A run never downloads or packs a model: a run for a model that is not prepared answers 409 and names the way to prepare it. Kind prepare downloads, packs and loads one model's whole selection, its prompt rewriter included, then frees it; a model whose declared files are on disk is ready with no prepare; it takes no private key, and a cancel lands between its engine and its rewriter. A worker failure appears in status and error.",
            "requestBody": {
                "required": True,
                "content": {
                    "application/json": {
                        "schema": {"$ref": "#/components/schemas/OperationRequest"},
                        "examples": operation_examples(),
                    }
                },
            },
            "responses": {
                "202": {
                    "description": "Operation accepted",
                    "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Operation"}}},
                },
                "400": _error("Invalid operation"),
                "409": _error("The studio is busy, or the model is not prepared"),
                "503": _error("The measured memory requirement exceeds current headroom"),
            },
        }
    }
    paths["/api/v1/operations/{id}"]["delete"] = {
        "operationId": "deletePrivateOperation",
        "tags": ["studio"],
        "parameters": [*identifier, PRIVATE_KEY],
        "summary": "Delete a private operation and all its results",
        "responses": {
            "204": {"description": "The private operation and results were deleted"},
            "400": _error("Public operations do not support deletion"),
            "404": _error("The operation is missing or belongs to another key"),
            "409": _error("Cancel the active operation before deleting it"),
        },
    }
    paths["/api/v1/operations/{id}/cancel"] = {
        "post": {
            "operationId": "cancelOperation",
            "tags": ["studio"],
            "parameters": [*identifier, PRIVATE_KEY],
            "summary": "Stop this active operation",
            "responses": {
                "204": {"description": "The stop was requested"},
                "404": _error("Unknown operation"),
                "409": _error("The operation already finished"),
            },
        }
    }
    for workspace in ("images", "videos", "voice"):
        paths[f"/api/v1/{workspace}/backend"] = {
            "post": {
                "operationId": "select" + workspace.title() + "Backend",
                "tags": ["studio"],
                "summary": "Select a model without loading its weights",
                "requestBody": {
                    "required": True,
                    "content": {
                        "application/json": {
                            "schema": {
                                "type": "object",
                                "required": ["backend"],
                                "properties": {"backend": {"type": "string"}},
                            },
                            **(
                                {
                                    "examples": {
                                        "auk_flash": {
                                            "summary": "Select AuK Flash without loading it",
                                            "value": {"backend": "auk_flash"},
                                        },
                                        "auk_base": {
                                            "summary": "Select AuK without loading it",
                                            "value": {"backend": "auk_base"},
                                        },
                                    }
                                }
                                if workspace == "voice"
                                else {}
                            ),
                        }
                    },
                },
                "responses": {
                    "204": {"description": "Model selected"},
                    "409": _error("The studio is busy"),
                    "503": _error("The model is not available"),
                },
            }
        }
    paths["/api/v1/memory/release"] = {
        "post": {
            "operationId": "releaseModelMemory",
            "tags": ["studio"],
            "summary": "Release the current model from memory",
            "responses": {"204": {"description": "Model released"}, "409": _error("The studio is busy")},
        }
    }
    return paths


def operation_schemas() -> dict[str, Any]:
    operation = {
        "type": "object",
        "properties": {
            "id": {"type": "string"},
            "status_url": {"type": "string"},
            "source": {"enum": ["ui", "api"]},
            "client_id": {"type": "string"},
            "library_id": {
                "type": "string",
                "description": "Browser library identity from X-Studio-Library when present",
            },
            "kind": {"enum": ["image", "video", "voice", "music", "rewrite", "prepare"]},
            "workspace": {"enum": ["image", "video", "voice", "music"]},
            "mode": {"enum": ["generate", "edit", "clone", "design", "plan", "transcribe", "cover", "prepare"]},
            "status": {"enum": ["queued", "running", "stopping", "succeeded", "failed", "cancelled"]},
            "queue_position": {
                "type": "integer",
                "minimum": 1,
                "description": "1 is next. Absent when the operation is not queued.",
            },
            "started_at": {"type": "number", "description": "Unix seconds"},
            "finished_at": {"type": ["number", "null"]},
            **REFUSAL_PROPERTIES,
            "backend": {"type": "string"},
            "model": {"type": "string"},
            "prompt": {"type": "string"},
            "width": {"type": ["integer", "null"]},
            "height": {"type": ["integer", "null"]},
            "num_frames": {"type": ["integer", "null"]},
            "frame_rate": {
                "type": ["integer", "null"],
                "description": "The clip's rate, rounded to a whole number. A source run's rate may vary, so read duration for its length.",
            },
            "duration": {
                "type": ["number", "null"],
                "description": "A finished video's length in seconds, as the studio measured it. Read it rather than dividing num_frames by frame_rate.",
            },
            "references": {
                "type": "array",
                "description": "The media a video run reads, so a client can build the request again. Absent "
                "on a run with none, and on every private operation. It holds no bytes, names or paths.",
                "items": {"$ref": "#/components/schemas/ReferenceRecord"},
            },
            "lora_skips": {
                "type": "array",
                "description": "The LoRAs a finished video applied only in part, because the model removed blocks they reach. skipped and total count layers as this engine loads them, so do not compare them across platforms. A layer that fails for any other reason refuses the run instead.",
                "items": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string"},
                        "skipped": {"type": "integer"},
                        "total": {"type": "integer"},
                        "blocks": {"type": "array", "items": {"type": "integer"}},
                    },
                },
            },
            "settings": {"type": "object", "description": "Request settings without image, clip, or audio bytes"},
            "progress": {
                "allOf": [{"$ref": "#/components/schemas/Progress"}],
                "description": "Live sampler or rewrite progress. total=0 means indeterminate, so show elapsed time instead of a percentage. Sampler completion does not mean the result is ready; wait for a terminal operation status.",
            },
            "error": {"type": ["string", "null"]},
            "private": {
                "type": "boolean",
                "description": "Present and true only when started with X-Studio-Private-Key. Its prompt and settings are empty.",
            },
            "result_url": {"type": ["string", "null"]},
            "memory_check": {
                "enum": ["measured", "bounded", "unmeasured"],
                "description": "Present only while the memory check is on. measured: measured rows cover every "
                "item. bounded: an item's figure is a bound inferred from other setups, not a measured "
                "peak; it is checked like a measured one. unmeasured: an item has no figure and runs "
                "unchecked.",
            },
            "batch_index": {"type": "integer", "minimum": 1},
            "batch_total": {"type": "integer", "minimum": 1, "maximum": 16},
            "batch_completed": {
                "type": "integer",
                "minimum": 0,
                "maximum": 16,
                "description": "Number of retained completed batch items.",
            },
        },
    }
    return {
        "Operation": operation,
        "ReferenceRecord": REFERENCE_RECORD,
        "OperationRequest": {
            "type": "object",
            "required": ["kind"],
            "oneOf": [
                {
                    "properties": {"kind": {"const": kind}},
                    "anyOf": [{"$ref": "#/components/schemas/" + name} for name in names],
                }
                for kind, names in (
                    ("image", ("ImageRequest", "ImageEditRequest", "BatchRequest")),
                    ("video", ("VideoRequest", "VideoEditRequest", "BatchRequest")),
                    ("voice", ("VoiceRequest", "BatchRequest")),
                    ("music", ("MusicRequest", "BatchRequest")),
                    ("rewrite", ("OperationRewriteRequest",)),
                    ("prepare", ("OperationPrepareRequest",)),
                )
            ],
            "description": "Use the request schema for the selected kind, or BatchRequest for ordered items. Add kind and optionally workspace, mode, client_id. Each accepted operation owns its whole batch.",
            "properties": {
                "kind": {"enum": ["image", "video", "voice", "music", "rewrite", "prepare"]},
                "workspace": {"enum": ["image", "video", "voice", "music"]},
                "mode": {"enum": ["generate", "edit", "clone", "design", "plan", "transcribe", "cover", "prepare"]},
                "client_id": {"type": "string"},
            },
        },
        "State": {
            "type": "object",
            "properties": {
                "active": {"oneOf": [{"$ref": "#/components/schemas/Operation"}, {"type": "null"}]},
                "busy": {
                    "type": "boolean",
                    "description": "An operation runs, including a private one that this caller cannot see.",
                },
                "operations": {"type": "array", "items": {"$ref": "#/components/schemas/Operation"}},
                "studio": {
                    "allOf": [{"$ref": "#/components/schemas/Studio"}],
                    "description": "Left out when the studio query parameter names the current studio_revision.",
                },
                "studio_revision": {"type": "string", "description": "A digest of the studio block."},
            },
        },
        "RewriteState": {
            "type": "object",
            "properties": {
                "running": {"type": "boolean"},
                "stopping": {"type": "boolean"},
                "stage": {"enum": ["idle", "preparing", "writing"]},
            },
        },
    }


LORAS_USED: dict[str, Any] = {
    "type": "array",
    "description": "The LoRAs the run used, each at the strength it got. A pick at 0 is left out.",
    "items": {
        "type": "object",
        "required": ["id", "strength"],
        "properties": {"id": {"type": "string"}, "strength": {"type": "number"}},
    },
}


RESULT_MEDIA = {
    "result_id": {
        "type": "string",
        "description": "An earlier operation whose result is this medium, read with the caller's key: a video result "
        "for a clip, an image result for a still, a voice or music result for audio. A private result answers "
        "only its owner; any other caller gets 404, as for an id that never existed. Send no name or bytes with it. "
        "One body names at most 24 results, which add up to at most 64 MB.",
    },
    "item": {
        "type": "integer",
        "minimum": 1,
        "description": "Which medium of a result that holds several, such as a batch or a chain of images",
    },
}
REFERENCE_RECORD = {
    "type": "object",
    "required": ["field", "kind", "origin"],
    "properties": {
        "field": {"enum": ["pictures", "references", "audio", "source", "clip"]},
        "position": {"type": "integer", "minimum": 0, "description": "The entry's place in its field's array"},
        "kind": {"enum": ["keyframe", "picture", "video", "audio", "source", "clip"]},
        "origin": {"enum": ["result", "upload"]},
        "id": {
            "type": "string",
            "description": "The result_id the run named. An upload has no id.",
        },
        "item": {"type": "integer", "minimum": 1},
        "frame_index": {"type": "integer"},
        "strength": {"type": "number"},
        "with_sound": {"type": "boolean"},
        "role": {"enum": ["drive", "reference", ""]},
        "start_seconds": {"type": "number"},
    },
}
DECLARED_MEDIUM = {
    "type": "object",
    "description": "A medium a plan counts and checks without its bytes. A run refuses it.",
    "properties": {
        "kind": {"enum": ["keyframe", "picture", "video", "audio"], "default": "keyframe"},
        "seconds": {"type": "number", "minimum": 0, "description": "Checked against the kind's lengths"},
        "width": {"type": "integer", "minimum": 0},
        "height": {"type": "integer", "minimum": 0},
        "bytes": {
            "type": "integer",
            "minimum": 0,
            "description": "Counted against max_media_megabytes on a mode that lists media or takes a source",
        },
        "with_sound": {"type": "boolean"},
        "has_audio": {"type": "boolean", "description": "Whether the clip carries sound. False refuses with_sound"},
        "frame_index": {"type": "integer"},
        "strength": {"type": "number"},
        "result_id": {"type": "string"},
    },
}

LORA_PICKS: dict[str, Any] = {
    "type": "array",
    "description": "LoRAs to apply, by id, from the model's loras in /api/v1/studio. At most max_loras. "
    "A missing strength takes the LoRA's own. A strength of 0 is off. Each id once. "
    "A video batch uses one set for every item.",
    "items": {
        "type": "object",
        "required": ["id"],
        "properties": {"id": {"type": "string"}, "strength": {"type": "number"}},
    },
    "examples": [[{"id": "example_warm", "strength": 0.8}]],
}

IMAGE_SEED: dict[str, Any] = {
    "anyOf": [{"type": "integer"}, {"type": "string", "pattern": "^[0-9]+$"}],
    "description": "Omit to draw one; the answer names it. A string of digits is accepted, so a seed above "
    "2^53 keeps every digit instead of the rounding a JSON number would take.",
}


def prompt_aid_properties() -> dict[str, Any]:
    return {
        "looks": {
            "type": "object",
            "description": "Choose rows and option labels from the selected mode capabilities. Each row takes one option.",
            "additionalProperties": {
                "oneOf": [{"type": "string"}, {"type": "array", "maxItems": 1, "items": {"type": "string"}}]
            },
        },
        "template": {"type": "string", "description": "A template name from this model capabilities"},
        "template_locale": {
            "type": "string",
            "default": "en",
            "description": "Template content language, for example zh-TW. Keep canonical template names and field IDs. Unknown languages fall back to English.",
        },
        "template_values": {
            "type": "object",
            "additionalProperties": {"type": "string"},
            "description": "Fill each {{blank}} in the template text, keyed by its name without the braces",
        },
        "per_reference_prompts": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Image batches only. One instruction per reference. Requires each_reference. The master prompt leads each instruction, with Looks last.",
        },
    }


def voice_paths() -> dict[str, Any]:
    return {
        "/api/v1/voice/capabilities": {
            "get": {
                "tags": ["voice"],
                "operationId": "readVoiceCapabilities",
                "summary": "Voice modes, settings, and templates",
                "responses": {
                    "200": {
                        "description": "Active Voice model capabilities",
                        "content": {"application/json": {"schema": {"$ref": "#/components/schemas/VoiceCapabilities"}}},
                    }
                },
            }
        },
        "/api/v1/voice/generate": {
            "post": {
                "tags": ["voice"],
                "operationId": "generateVoice",
                "summary": "Generate, design, clone, or edit speech with the selected model",
                "requestBody": {
                    "required": True,
                    "content": {
                        "application/json": {
                            "schema": {"$ref": "#/components/schemas/VoiceRequest"},
                            "examples": voice_examples(),
                        }
                    },
                },
                "responses": {
                    "200": {
                        "description": "WAV audio. Headers identify the operation, seed, and completion time.",
                        "content": {"audio/wav": {"schema": {"type": "string", "format": "binary"}}},
                    },
                    "400": _error("The request is invalid"),
                    "409": _error("The studio is busy or the operation stopped"),
                },
            }
        },
    }


def voice_schemas() -> dict[str, Any]:
    return {
        "VoiceRequest": {
            "type": "object",
            "description": VOICE_API_CONTRACT + "\n" + VOICE_START_HERE,
            "additionalProperties": True,
            "anyOf": [{"required": ["text"]}, {"required": ["template"]}],
            "properties": {
                "backend": {
                    "enum": ["auk_flash", "auk_base", "drama_3"],
                    "description": "AuK Flash (auk_flash) is the shipped default. Drama-3 (drama_3) remains available, and base AuK (auk_base) is optional. Omitted backend uses the server's current Voice selection; send an explicit ID for reproducible behavior. Read that model's capabilities before choosing a mode or parameters. Installed Voice plugins can add other backend IDs through the same API.",
                },
                "template": {
                    "type": "string",
                    "description": "Exact template name from the selected Voice mode. Template.target declares the destination. AuK Design fills voice; Edit and Drama delivery templates fill text. Unknown names reject the request.",
                },
                "template_locale": {
                    "type": "string",
                    "default": "en",
                    "description": "Language of template text and text-field defaults. Keep canonical template names and choice values; unknown languages fall back to English.",
                },
                "template_values": {
                    "type": "object",
                    "additionalProperties": {"type": ["string", "number"]},
                    "description": "Named field values from the template. Fields use their declared defaults when omitted. Blank text defaults must be filled. Unknown fields and invalid values reject the request.",
                },
                "mode": {
                    "enum": ["generate", "clone", "design", "edit"],
                    "description": "AuK/AuK Flash allow design, clone and edit; Drama-3 allows generate and clone. Omitted mode uses the model default: design for AuK, generate for Drama-3. Unsupported modes reject the request.",
                },
                "text": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": 20000,
                    "description": "Words to speak for generate/clone/design; an edit instruction for edit. Drama accepts inline [delivery cues] and paired delivery tags.",
                },
                "voice": {
                    "description": "AuK Design only; ignored in other modes. Required for custom design without a template. Describe speaker attributes here and keep spoken words in text. A Design template supplies this description.",
                },
                "seconds": {
                    "default": 0,
                    "description": "AuK only; ignored by Drama-3, whose duration follows its script. Zero chooses duration from text for clone/design, or from the reference for edit. Templates with length_by divide reference duration by that field. Positive seconds overrides this rule. The mode's seconds parameter sets the limit for each of these: AuK Base on CUDA runs clone and edit calls of at most 60 seconds, and its limit_note names AuK Flash for longer calls.",
                },
                "convert": {
                    "default": "tw2s",
                    "description": "AuK only; ignored by Drama-3. tw2s converts Traditional Chinese characters before synthesis. Vocabulary stays unchanged. Drama preserves the script as written.",
                },
                "ref_text": {
                    "description": "Required for Drama-3 Clone: exact words spoken in the supplied WAV excerpt, not the new script. Transcribe only the retained audio after trimming to 15 seconds. The API does not run speech recognition. AuK Clone does not need this field.",
                },
                "temperature": {
                    "default": 0.7,
                    "description": "Drama-3 sampling temperature; ignored by AuK/AuK Flash.",
                },
                "top_p": {
                    "default": 0.7,
                    "description": "Drama-3 nucleus sampling; ignored by AuK/AuK Flash.",
                },
                "top_k": {
                    "default": 30,
                    "description": "Drama-3 candidate count; ignored by AuK/AuK Flash.",
                },
                "max_tokens": {
                    "default": 2048,
                    "description": "Drama-3 only; ignored by AuK/AuK Flash. Audio-token safety limit per internal text chunk, not words, duration, or percent complete. A cap hit fails instead of publishing partial audio. Try another seed, simpler cues, or Clone with a clean reference if the model does not finish; a higher cap can prolong looping.",
                },
                "seed": {"type": "integer", "minimum": 0, "maximum": 4294967295},
                "reference": {
                    "type": "object",
                    "required": ["wav_base64"],
                    "properties": {
                        "name": {"type": "string"},
                        "wav_base64": {"type": "string", "contentEncoding": "base64"},
                    },
                    "description": "Required for clone/edit. WAV bytes only, at most 32 MiB. AuK allows 120 seconds, except Base on CUDA, which allows 64.5; Drama-3 allows 15 seconds. Read max_reference_seconds from model discovery. Use raw base64 without a data URL.",
                },
            },
            "allOf": [
                {
                    "if": {
                        "anyOf": [
                            {"required": ["mode"], "properties": {"mode": {"const": "design"}}},
                            {
                                "not": {"required": ["mode"]},
                                "required": ["backend"],
                                "properties": {"backend": {"enum": ["auk_flash", "auk_base"]}},
                            },
                        ]
                    },
                    "then": {
                        "required": ["text"],
                        "anyOf": [{"required": ["voice"]}, {"required": ["template"]}],
                        "properties": {"voice": {"type": "string"}},
                    },
                },
                {
                    "if": {"required": ["mode"], "properties": {"mode": {"enum": ["clone", "edit"]}}},
                    "then": {"required": ["reference"]},
                },
                {
                    "if": {"required": ["backend"], "properties": {"backend": {"const": "drama_3"}}},
                    "then": {
                        "properties": {
                            "mode": {"enum": ["generate", "clone"]},
                            "temperature": {"type": "number", "minimum": 0.1, "maximum": 1.5},
                            "top_p": {"type": "number", "minimum": 0.1, "maximum": 1},
                            "top_k": {"type": "integer", "minimum": 1, "maximum": 100},
                            "max_tokens": {"type": "integer", "minimum": 64, "maximum": 2048},
                        }
                    },
                },
                {
                    "if": {
                        "required": ["backend", "mode"],
                        "properties": {"backend": {"const": "drama_3"}, "mode": {"const": "clone"}},
                    },
                    "then": {"required": ["ref_text"], "properties": {"ref_text": {"type": "string", "minLength": 1}}},
                },
                {
                    "if": {
                        "required": ["backend"],
                        "properties": {"backend": {"enum": ["auk_flash", "auk_base"]}},
                    },
                    "then": {
                        "properties": {
                            "mode": {"enum": ["design", "clone", "edit"]},
                            "seconds": {"type": "number", "minimum": 0, "maximum": 120},
                            "convert": {"enum": ["tw2s", "off"]},
                        }
                    },
                },
                {
                    "if": {
                        "anyOf": [
                            {"required": ["mode"], "properties": {"mode": {"enum": ["generate", "design"]}}},
                            {
                                "not": {"required": ["mode"]},
                                "required": ["backend"],
                                "properties": {"backend": {"enum": ["auk_flash", "auk_base", "drama_3"]}},
                            },
                        ]
                    },
                    "then": {"properties": {"reference": False}},
                },
            ],
        }
    }


def batch_paths() -> dict[str, Any]:
    return {
        "/api/v1/operations/{id}/items/{index}/result": {
            "get": {
                "tags": ["studio"],
                "operationId": "readBatchItemResult",
                "summary": "Read one completed batch item",
                "parameters": [
                    {"name": "id", "in": "path", "required": True, "schema": {"type": "string"}},
                    {
                        "name": "index",
                        "in": "path",
                        "required": True,
                        "schema": {"type": "integer", "minimum": 1, "maximum": 16},
                    },
                    PRIVATE_KEY,
                ],
                "responses": {
                    "200": {
                        "description": "The item's original media response",
                        "content": {
                            "application/json": {
                                "schema": {
                                    "oneOf": [
                                        {"$ref": "#/components/schemas/ImageRun"},
                                        {"$ref": "#/components/schemas/VideoStub"},
                                        {"$ref": "#/components/schemas/MusicScoreResult"},
                                    ]
                                }
                            },
                            "video/mp4": {"schema": {"type": "string", "format": "binary"}},
                            "audio/wav": {"schema": {"type": "string", "format": "binary"}},
                        },
                    },
                    "404": _error("The item has no retained result"),
                },
            }
        }
    }


def batch_schemas() -> dict[str, Any]:
    return {
        "OperationPrepareRequest": {
            "type": "object",
            "description": "Download, pack and load one model's whole selection once, so its runs fetch nothing.",
            "properties": {
                "workspace": {"enum": ["image", "video", "voice", "music"], "default": "image"},
                "backend": {
                    "type": "string",
                    "description": "A model id from /api/v1/models; the active one if absent",
                },
            },
        },
        "OperationRewriteRequest": {
            "type": "object",
            "required": ["prompt"],
            "properties": {
                "prompt": {"type": "string"},
                "workspace": {"enum": ["image", "video"]},
                "references": {"type": "array", "items": {"$ref": "#/components/schemas/ImageReference"}},
            },
        },
        "BatchRequest": {
            "type": "object",
            "required": ["kind", "items"],
            "description": "Top-level fields are defaults for every item. Items override defaults. Use one backend and kind for the entire batch. Video items must also share the top-level fast_mode boolean (default false); it cannot change between items. Each item yields one result: count must be one and each_reference must be false. Items run in order; completed outputs survive later failure or cancellation. Indices start at one.",
            "properties": {
                "kind": {"enum": ["image", "video", "voice", "music"]},
                "backend": {"type": "string"},
                "mode": {"type": "string"},
                "seed": {"type": "integer"},
                "items": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 16,
                    "items": {
                        "type": "object",
                        "description": "A partial ImageRequest, VideoRequest, VoiceRequest, or MusicRequest. Inherits missing fields from the batch. Nested items and backend/kind/workspace changes are forbidden.",
                        "properties": {
                            "prompt": {"type": "string"},
                            "text": {"type": "string"},
                            "seed": {"type": "integer"},
                            "template": {"type": "string"},
                            "template_values": {
                                "type": "object",
                                "additionalProperties": {"type": ["string", "number"]},
                            },
                        },
                    },
                },
            },
        },
        "BatchResult": {
            "type": "object",
            "required": ["items", "completed", "batch_total"],
            "description": "Readable while a batch runs. Items appear after retention; fetch each result_url immediately. Later cancellation or failure preserves completed items.",
            "properties": {
                "completed": {"type": "integer"},
                "batch_total": {"type": "integer"},
                "items": {"type": "array", "items": {"$ref": "#/components/schemas/BatchItemResult"}},
            },
        },
        "BatchItemResult": {
            "type": "object",
            "properties": {
                "index": {"type": "integer", "minimum": 1},
                "kind": {"enum": ["image", "video", "voice", "music"]},
                "status": {"const": "succeeded"},
                "result_url": {"type": "string"},
                "prompt": {"type": "string"},
                "settings": {"type": "object"},
                "completed_at": {"type": "number"},
                "seconds": {"type": "number"},
                "sample_rate": {"type": "integer"},
                "seed": {"type": "integer"},
            },
        },
    }


def plan_paths() -> dict[str, Any]:
    """The plan routes: a run's body in, its checked settings and its time out, and no run."""
    return {
        f"/api/v1/{workspace}/plan": {
            "post": {
                "tags": [workspace],
                "operationId": operation_id,
                "summary": summary,
                "requestBody": {
                    "required": True,
                    "content": {
                        "application/json": {
                            "schema": {"$ref": "#/components/schemas/" + schema},
                            "examples": plan_examples(workspace),
                        }
                    },
                },
                "responses": {
                    "200": {
                        "description": "The settings that the run would take, and its time",
                        "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Plan"}}},
                    },
                    "400": _error("A value or a mode that the run would refuse, or a model that is not offered"),
                    **unconfigured,
                },
            }
        }
        for workspace, schema, operation_id, summary, unconfigured in (
            ("images", "ImagePlanRequest", "planImage", "Check an image request and estimate its time", {}),
            (
                "videos",
                "VideoPlanRequest",
                "planVideo",
                "Check a video request and estimate its time",
                {"503": _error("The studio serves no video model")},
            ),
            (
                "voice",
                "VoiceRequest",
                "planVoice",
                "Check a voice request and estimate its time",
                {"503": _error("The studio serves no voice model")},
            ),
            (
                "music",
                "MusicRequest",
                "planMusic",
                "Check a music request and estimate its time",
                {"503": _error("The studio serves no music model")},
            ),
        )
    }


def plan_schemas() -> dict[str, Any]:
    seconds = {"type": ["number", "null"]}
    return {
        "ImagePlanRequest": {
            "type": "object",
            "description": "The body of a generate or edit run, with its mode. No prompt is needed. Send "
            "reference_sizes in place of references when the pictures are not at hand.",
            "properties": {
                "mode": {"type": "string", "default": "generate", "description": "Send edit to plan an edit"},
                "backend": {"type": "string", "description": "Blank plans on the active model and switches nothing"},
                "count": {"type": "integer", "minimum": 1},
                "references": {"type": "array", "items": {"$ref": "#/components/schemas/ImageReference"}},
                "reference_sizes": {
                    "type": "array",
                    "description": "The [width, height] of each picture, in the order of references",
                    "items": {
                        "type": "array",
                        "items": {"type": "integer", "minimum": 1},
                        "minItems": 2,
                        "maxItems": 2,
                    },
                },
                "each_reference": {"type": "boolean"},
                "mask": {"type": "boolean"},
                "seed": IMAGE_SEED,
                "loras": LORA_PICKS,
            },
            "additionalProperties": True,
        },
        "VideoPlanRequest": {
            "type": "object",
            "description": "The body of a video run, with its mode. No prompt, request id or media is needed: "
            "reference_count stands in for references, picture_count for pictures, has_audio for audio, and an edit "
            "needs no clip. A run refuses has_audio with 400: send the audio itself. An entry of references or "
            "pictures, or the audio track, may describe a medium instead of carrying it: an entry with no image and "
            "no data counts by its kind, and the plan checks the facts it declares. A result_id is counted, not read. "
            "A run never takes a described medium. The mode decides the fields: a plan that renders at its own size, "
            "such as Generate or Edit, sends width, height, num_frames and frame_rate. A plan that keeps the source's "
            "size, such as extend or video to audio, must omit width, height and frame_rate. An extend sends "
            "num_frames, the frames it adds; a video to audio plan must omit num_frames. The server checks every "
            "field.",
            "allOf": [
                {
                    "if": {
                        "required": ["mode"],
                        "properties": {"mode": {"enum": ["extend", "video_to_audio"]}},
                    },
                    "then": {
                        "not": {
                            "anyOf": [
                                {"required": ["width"]},
                                {"required": ["height"]},
                                {"required": ["frame_rate"]},
                            ]
                        }
                    },
                },
                {
                    "if": {"required": ["mode"], "properties": {"mode": {"const": "extend"}}},
                    "then": {"required": ["num_frames"]},
                },
                {
                    "if": {"required": ["mode"], "properties": {"mode": {"const": "video_to_audio"}}},
                    "then": {"not": {"required": ["num_frames"]}},
                },
                {
                    "if": {
                        "anyOf": [
                            {"not": {"required": ["mode"]}},
                            {
                                "required": ["mode"],
                                "properties": {"mode": {"enum": ["generate", "edit"]}},
                            },
                        ]
                    },
                    "then": {"required": ["width", "height", "num_frames", "frame_rate"]},
                },
            ],
            "properties": {
                "mode": {
                    "type": "string",
                    "default": "generate",
                    "description": "Send edit to plan an effect. A body with an adapter and no mode answers 400",
                },
                "backend": {"type": "string", "description": "Blank plans on the active model and switches nothing"},
                "adapter": {"type": "string"},
                "adapter_strength": {"type": "number"},
                "width": {
                    "type": "integer",
                    "description": "A plan that renders at its own size sends this. A source mode takes it from the clip.",
                },
                "height": {
                    "type": "integer",
                    "description": "A plan that renders at its own size sends this. A source mode takes it from the clip.",
                },
                "num_frames": {
                    "type": "integer",
                    "description": "A plan that renders at its own size sends this. An extend sends the frames it adds; "
                    "a video to audio plan omits it.",
                },
                "frame_rate": {
                    "type": "integer",
                    "description": "A plan that renders at its own size sends this. A source mode takes it from the clip.",
                },
                "seed": {"type": "integer"},
                "reference_count": {"type": "integer", "minimum": 0},
                "picture_count": {"type": "integer", "minimum": 0},
                "has_audio": {"type": "boolean"},
                "references": {
                    "type": "array",
                    "description": "As in a run, or entries that describe a medium without its bytes",
                    "items": {"$ref": "#/components/schemas/DeclaredMedium"},
                },
                "source": {
                    "type": "object",
                    "description": "The source clip, on a mode that keeps one: Extend, Video-to-audio, or an edit that "
                    "keeps a clip. It carries its bytes as {name, data}, or a plan describes it without them: "
                    "{result_id} names an earlier result and {bytes} counts its size. A plan counts the result, it does "
                    "not read it. Send source_width, source_height and source_frames beside it to price the source. A "
                    "mode that keeps no source refuses it, and a run never takes a described medium.",
                    "anyOf": [{"required": ["name"]}, {"required": ["result_id"]}, {"required": ["bytes"]}],
                    "properties": {
                        "name": {"type": "string"},
                        "data": {"type": "string", "contentEncoding": "base64"},
                        **RESULT_MEDIA,
                        "bytes": {
                            "type": "integer",
                            "minimum": 0,
                            "description": "The clip's size, counted against max_media_megabytes",
                        },
                    },
                    "additionalProperties": True,
                },
                "source_width": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "The source clip's width, read off the clip by the client, for a mode that keeps the "
                    "source's size: extend or video to audio. Sent with source_height and source_frames, it prices the "
                    "source on the canvas the model reads it on. Without them the plan names Source clip. A plan only: "
                    "a run answers 400",
                },
                "source_height": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "The source clip's height. See source_width",
                },
                "source_frames": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "The source clip's frames at the model's frame_rate. See source_width",
                },
                "source_has_audio": {
                    "type": "boolean",
                    "description": "Whether the source clip carries sound, read off the clip by the client, for a "
                    "mode that names its source. On a model that names the source's sound only when it has one, "
                    "it decides whether the source takes <Audio 1>. A plan only: a run answers 400",
                },
                "audio_role": {
                    "type": "string",
                    "enum": ["drive", "reference"],
                    "description": "The track's role, beside has_audio: true. Without it the track keeps the "
                    "role it has on this model",
                },
                "enhance": {"type": "boolean", "default": True},
                "fast_mode": {"type": "boolean", "default": False},
                "include_audio": {"type": "boolean", "default": True},
                "loras": LORA_PICKS,
            },
            "additionalProperties": True,
        },
        "DeclaredMedium": DECLARED_MEDIUM,
        "Plan": {
            "type": "object",
            "required": ["backend", "mode", "count", "effective_options", "estimate"],
            "properties": {
                "backend": {"type": "string"},
                "mode": {"type": "string"},
                "count": {"type": "integer", "description": "The images, clips or sounds that the request makes"},
                "effective_options": {
                    "type": "object",
                    "additionalProperties": True,
                    "description": "Every setting that the run would take, with each default filled in. loras is "
                    "present when the model offers LoRAs.",
                },
                "estimate": {"$ref": "#/components/schemas/PlanEstimate"},
                "reference_labels": {
                    "type": "array",
                    "description": "Video only. The prompt's name for each reference, in the order the model reads "
                    "them. A source clip that the prompt names comes first, as kind source. A clip with its own sound "
                    "takes an <Audio n> before its <Video n>",
                    "items": {
                        "type": "object",
                        "required": ["kind", "labels"],
                        "properties": {
                            "kind": {
                                "type": "string",
                                "enum": ["source", "keyframe", "picture", "video", "audio", "track"],
                            },
                            "labels": {"type": "array", "items": {"type": "string"}},
                        },
                    },
                },
                "notes": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Video only, and present only when the plan assumed what it could not read: "
                    "the sound of an edit's source, planned without source_has_audio, which the labels then "
                    "assume; or the size of a picture_count picture, which the reference budget counts at 4:1",
                },
                "reference_rows": {
                    "type": "object",
                    "description": "Video only. The packed rows the plan's listed references take, against the "
                    "mode's max_reference_rows, counted as the run counts them. The plan reads both numbers from "
                    "the arithmetic it checks, so the answer reports the budget without raising any limit. A mode "
                    "that sets no cap reports basis unavailable, with used and limit null.",
                    "required": ["basis", "used", "limit"],
                    "properties": {
                        "basis": {
                            "type": "string",
                            "enum": ["computed", "unavailable"],
                            "description": "computed: the mode caps the rows and the plan counted them. "
                            "unavailable: the mode sets no cap.",
                        },
                        "used": {"type": ["integer", "null"]},
                        "limit": {"type": ["integer", "null"]},
                    },
                    "examples": [{"basis": "computed", "used": 6560, "limit": 21438}],
                },
            },
        },
        "PlanEstimate": {
            "type": "object",
            "description": "steps, width and height come with an image or a clip, and audio_seconds with voice.",
            "required": ["basis", "reference_count", "total_seconds", "excludes", "stages", "with_load_seconds"],
            "properties": {
                "basis": {
                    "type": "string",
                    "enum": ["constants", "provisional", "unavailable"],
                    "description": "constants: the page's own figure. provisional: a video fit from a few runs, "
                    "about 10 to 40% off. unavailable: the model declares no constants, and the seconds are null.",
                },
                "steps": {"type": "integer"},
                "width": {"type": "integer"},
                "height": {"type": "integer"},
                "reference_count": {"type": "integer"},
                "per_item_seconds": seconds,
                "setup_seconds": seconds,
                "total_seconds": seconds,
                "excludes": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "The time that the figure does not hold",
                },
                "audio_seconds": {**seconds, "description": "The length of speech that a voice figure reads"},
                "stages": {
                    "type": "array",
                    "items": {"$ref": "#/components/schemas/Stage"},
                    "description": "total_seconds in named parts that add up to it: the fixed cost, by the parts "
                    "the model declares or as one fixed stage, then steps or generation",
                },
                "load_seconds": {**seconds, "description": "The model's declared cold load, or null when unmeasured"},
                "resident": {
                    "type": ["boolean", "null"],
                    "description": "Whether the studio holds the model now, as GET /api/v1/state lists it",
                },
                "with_load_seconds": {
                    **seconds,
                    "description": "total_seconds with the load when the model is not held and the figure excludes "
                    "the load. Null when that load is unmeasured",
                },
                "may_add": {
                    "type": "array",
                    "items": {"$ref": "#/components/schemas/Stage"},
                    "description": "A cost that a first run may add, such as a compile. No total holds it",
                },
            },
        },
    }


def discovery_paths() -> dict[str, Any]:
    return {
        f"/api/v1/{workspace}/backends/{{id}}": {
            "get": {
                "tags": ["studio"],
                "operationId": operation_id,
                "summary": "Read a model without selecting or loading it",
                "parameters": [{"name": "id", "in": "path", "required": True, "schema": {"type": "string"}}],
                "responses": {
                    "200": {
                        "description": "The model's complete capabilities",
                        "content": {"application/json": {"schema": {"$ref": "#/components/schemas/" + schema}}},
                    },
                    "404": _error("The backend is unknown"),
                },
            }
        }
        for workspace, schema, operation_id in (
            ("images", "ImageCapabilities", "readImageBackend"),
            ("videos", "VideoCapabilities", "readVideoBackend"),
            ("voice", "VoiceCapabilities", "readVoiceBackend"),
            ("music", "MusicCapabilities", "readMusicBackend"),
        )
    }


def audio_paths() -> dict[str, Any]:
    return {
        "/api/v1/audio/trim": {
            "post": {
                "tags": ["voice"],
                "operationId": "trimAudio",
                "summary": "Cut a WAV selection without a model",
                "description": "Returns the selected PCM samples with the original sample rate, channels, and sample width. This CPU request runs while a generation operation is active. It reserves no operation and starts no generation. Limits: 32 MiB decoded WAV, 120 seconds, uncompressed PCM with 1 to 4 bytes per sample. Bounds must be finite numbers. Frame cuts use round(seconds * sample_rate); the selection must include at least one frame.",
                "requestBody": {
                    "required": True,
                    "content": {
                        "application/json": {
                            "schema": {
                                "type": "object",
                                "required": ["audio", "start_seconds", "end_seconds"],
                                "properties": {
                                    "audio": {
                                        "type": "object",
                                        "required": ["data"],
                                        "properties": {
                                            "name": {"type": "string"},
                                            "data": {
                                                "type": "string",
                                                "contentEncoding": "base64",
                                                "description": "Bare base64 of a PCM WAV file. Data URLs are rejected.",
                                            },
                                        },
                                    },
                                    "start_seconds": {"type": "number", "minimum": 0, "maximum": 120},
                                    "end_seconds": {
                                        "type": "number",
                                        "exclusiveMinimum": 0,
                                        "maximum": 120,
                                        "description": "After start_seconds and at most the decoded WAV duration.",
                                    },
                                },
                            },
                            "examples": {
                                "middle_second": {
                                    "summary": "Keep 0.25 to 1.25 seconds of a WAV",
                                    "description": "This complete request includes a tiny two-second transport-test WAV at 8 Hz. Replace audio.data with your recording. The selected eight stereo frames preserve their original PCM bytes.",
                                    "value": {
                                        "audio": {
                                            "name": "transport-test.wav",
                                            "data": "UklGRmQAAABXQVZFZm10IBAAAAABAAIACAAAACAAAAAEABAAZGF0YUAAAAAAAQIDBAUGBwgJCgsMDQ4PEBESExQVFhcYGRobHB0eHyAhIiMkJSYnKCkqKywtLi8wMTIzNDU2Nzg5Ojs8PT4/",
                                        },
                                        "start_seconds": 0.25,
                                        "end_seconds": 1.25,
                                    },
                                }
                            },
                        }
                    },
                },
                "responses": {
                    "200": {
                        "description": "The selected WAV. X-Studio-Duration reports its exact duration after sample rounding.",
                        "headers": {
                            "X-Studio-Duration": {
                                "schema": {"type": "number"},
                                "description": "Selected frames divided by the original sample rate.",
                            }
                        },
                        "content": {"audio/wav": {"schema": {"type": "string", "format": "binary"}}},
                    },
                    "400": _error("Invalid media, range, or request"),
                },
            }
        }
    }


def music_paths() -> dict[str, Any]:
    return {
        "/api/v1/music/capabilities": {
            "get": {
                "operationId": "readMusicCapabilities",
                "tags": ["music"],
                "responses": {
                    "200": {
                        "description": "Music controls",
                        "content": {"application/json": {"schema": {"$ref": "#/components/schemas/MusicCapabilities"}}},
                    }
                },
            }
        },
        "/api/v1/music/backend": {
            "post": {
                "operationId": "selectMusicBackend",
                "tags": ["music"],
                "requestBody": {
                    "required": True,
                    "content": {
                        "application/json": {
                            "schema": {
                                "type": "object",
                                "required": ["backend"],
                                "properties": {"backend": {"type": "string"}},
                            }
                        }
                    },
                },
                "responses": {"204": {"description": "Selected"}, "409": _error("Model busy")},
            }
        },
        "/api/v1/music/generate": {
            "post": {
                "operationId": "generateMusic",
                "tags": ["music"],
                "summary": "Create songs, compose scores, transcribe audio or cover a reference; prefer asynchronous operations",
                "requestBody": {
                    "required": True,
                    "content": {
                        "application/json": {
                            "schema": {"$ref": "#/components/schemas/MusicRequest"},
                            "examples": music_examples(),
                        }
                    },
                },
                "responses": {
                    "200": {
                        "description": "48 kHz stereo recording, or a JSON score-only result for plan/transcribe",
                        "headers": {
                            "X-Studio-Operation": {
                                "description": "Operation ID for polling and /api/v1/operations/{id}/metadata.",
                                "schema": {"type": "string"},
                            },
                            "X-Studio-Completed": {
                                "description": "Completion time in Unix seconds.",
                                "schema": {"type": "number"},
                            },
                            "X-Studio-Seed": {
                                "description": "Actual seed; WAV responses only. JSON results contain seed in the body.",
                                "schema": {"type": "integer"},
                            },
                            "X-Studio-Duration": {
                                "description": "Audio duration in seconds; WAV responses only, not processing duration.",
                                "schema": {"type": "number"},
                            },
                            "X-Studio-Sample-Rate": {
                                "description": "Sample rate; WAV responses only.",
                                "schema": {"const": 48000},
                            },
                            "X-Studio-Stub": {
                                "description": "Whether this WAV is a silent test preview.",
                                "schema": {"enum": ["true", "false"]},
                            },
                        },
                        "content": {
                            "audio/wav": {"schema": {"type": "string", "format": "binary"}},
                            "application/json": {"schema": {"$ref": "#/components/schemas/MusicScoreResult"}},
                        },
                    },
                    "400": _error("Invalid composition"),
                    "409": _error("Model busy or cancelled"),
                    "503": _error("Music unavailable"),
                },
            }
        },
        "/api/v1/operations/{id}/metadata": {
            "get": {
                "operationId": "readMusicMetadata",
                "tags": ["music"],
                "parameters": [
                    {"name": "id", "in": "path", "required": True, "schema": {"type": "string"}},
                    PRIVATE_KEY,
                ],
                "responses": {
                    "200": {
                        "description": "Score, runtime settings, timings and model identities",
                        "content": {
                            "application/json": {"schema": {"$ref": "#/components/schemas/MusicMetadataResult"}}
                        },
                    },
                    "400": _error("This result is not a single Music result"),
                    "404": _error("Missing or expired operation"),
                    "409": _error("The operation has no completed result"),
                },
            }
        },
        "/api/v1/operations/{id}/items/{index}/metadata": {
            "get": {
                "operationId": "readMusicItemMetadata",
                "tags": ["music"],
                "parameters": [
                    {"name": "id", "in": "path", "required": True, "schema": {"type": "string"}},
                    {"name": "index", "in": "path", "required": True, "schema": {"type": "integer", "minimum": 1}},
                    PRIVATE_KEY,
                ],
                "responses": {
                    "200": {
                        "description": "One completed Music item's details",
                        "content": {
                            "application/json": {"schema": {"$ref": "#/components/schemas/MusicMetadataResult"}}
                        },
                    },
                    "400": _error("Invalid index or result is not Music"),
                    "404": _error("Missing, unfinished or expired item"),
                    "409": _error("Operation result is unavailable"),
                },
            }
        },
        "/api/v1/music/examples": {
            "get": {
                "operationId": "listMusicExamples",
                "tags": ["music"],
                "parameters": [
                    {"name": "language", "in": "query", "schema": {"type": "string"}},
                    {"name": "family", "in": "query", "schema": {"type": "string"}},
                    {"name": "style", "in": "query", "schema": {"type": "string"}},
                    {"name": "query", "in": "query", "schema": {"type": "string"}},
                    {"name": "source", "in": "query", "schema": {"type": "string"}},
                ],
                "responses": {
                    "200": {"description": "The pinned 200-prompt ACE example library"},
                    "400": _error("Unknown or invalid filter"),
                },
            }
        },
        "/api/v1/music/score/transform": {
            "post": {
                "operationId": "transformMusicScore",
                "tags": ["music"],
                "requestBody": {
                    "required": True,
                    "content": {
                        "application/json": {
                            "schema": {
                                "type": "object",
                                "required": ["abc"],
                                "properties": {
                                    "abc": {"type": "string", "maxLength": 100000},
                                    "score_semitones": {"type": "integer", "minimum": -12, "maximum": 12},
                                    "score_octaves": {"type": "integer", "minimum": -2, "maximum": 2},
                                },
                            }
                        }
                    },
                },
                "responses": {"200": {"description": "Transformed ABC score"}, "400": _error("Invalid score or shift")},
            }
        },
        "/api/v1/music/score/mashup": {
            "post": {
                "operationId": "mashupMusicScores",
                "tags": ["music"],
                "requestBody": {
                    "required": True,
                    "content": {
                        "application/json": {
                            "schema": {
                                "type": "object",
                                "required": ["melody_abc", "accompaniment_abc"],
                                "properties": {
                                    "melody_abc": {"type": "string", "maxLength": 100000},
                                    "accompaniment_abc": {"type": "string", "maxLength": 100000},
                                },
                            }
                        }
                    },
                },
                "responses": {"200": {"description": "Two-voice ABC mashup"}, "400": _error("Incompatible scores")},
            }
        },
        "/api/v1/operations/{id}/stream": {
            "get": {
                "operationId": "streamMusicAudio",
                "tags": ["music"],
                "parameters": [
                    {"name": "id", "in": "path", "required": True, "schema": {"type": "string"}},
                    {"name": "after", "in": "query", "schema": {"type": "integer", "minimum": 0}},
                    PRIVATE_KEY,
                ],
                "responses": {
                    "200": {"description": "NDJSON audio chunks and an end line"},
                    "400": _error("Invalid after value"),
                    "404": _error("Missing or not visible operation"),
                },
            }
        },
        "/api/v1/operations/{id}/flac": {
            "get": {
                "operationId": "exportMusicFlac",
                "tags": ["music"],
                "parameters": [
                    {"name": "id", "in": "path", "required": True, "schema": {"type": "string"}},
                    PRIVATE_KEY,
                ],
                "responses": {
                    "200": {"description": "24-bit FLAC export"},
                    "400": _error("No Music audio"),
                    "404": _error("Missing or not visible operation"),
                },
            }
        },
        "/api/v1/operations/{id}/plan": {
            "get": {
                "operationId": "readMusicPlan",
                "tags": ["music"],
                "parameters": [
                    {"name": "id", "in": "path", "required": True, "schema": {"type": "string"}},
                    PRIVATE_KEY,
                ],
                "responses": {
                    "200": {"description": "Versioned Music plan JSON"},
                    "400": _error("Not Music"),
                    "404": _error("Missing or not visible operation"),
                },
            }
        },
    }


def music_schemas() -> dict[str, Any]:
    return {
        "MusicRequest": {
            "type": "object",
            "allOf": [
                {
                    "if": {"not": {"required": ["mode"], "properties": {"mode": {"const": "transcribe"}}}},
                    "then": {"required": ["style"], "properties": {"style": {"pattern": r"\S"}}},
                },
                {
                    "if": {
                        "not": {
                            "anyOf": [
                                {"required": ["mode"], "properties": {"mode": {"const": "transcribe"}}},
                                {"required": ["instrumental"], "properties": {"instrumental": {"const": True}}},
                            ]
                        }
                    },
                    "then": {"required": ["lyrics"], "properties": {"lyrics": {"pattern": r"\S"}}},
                },
                {
                    "if": {"required": ["mode"], "properties": {"mode": {"enum": ["cover", "transcribe"]}}},
                    "then": {
                        "required": ["reference_audio"],
                        "properties": {"reference_audio": {"minLength": 4}, "abc": {"pattern": r"^\s*$"}},
                    },
                    "else": {"properties": {"reference_audio": {"const": ""}}},
                },
                {
                    "if": {
                        "anyOf": [
                            {"required": ["mode"], "properties": {"mode": {"const": "plan"}}},
                            {"required": ["instrumental"], "properties": {"instrumental": {"const": True}}},
                            {"required": ["abc"], "properties": {"abc": {"pattern": r"\S"}}},
                        ]
                    },
                    "then": {"properties": {"cot": {"enum": ["full", "melody"]}}},
                },
            ],
            "properties": {
                "style": {
                    "type": "string",
                    "maxLength": 4000,
                    "description": "Arrangement, mood, instruments, vocal character, language and intended tempo. Required except for transcribe. The API takes the full text; the page's Genre and Style presets only write it.",
                },
                "lyrics": {
                    "type": "string",
                    "maxLength": 20000,
                    "description": "Sectioned words. Required except for transcribe or instrumental output. Keep arrangement notes out of the words.",
                },
                "abc": {
                    "type": "string",
                    "maxLength": 100000,
                    "description": "A complete ABC score to render. Generate only; cover and transcribe reject it. Requires full or melody planning. Non-instrumental rendering preserves the text; instrumental rendering can move vocal melody.",
                },
                "cot": {
                    "enum": ["full", "melody", "off"],
                    "default": "full",
                    "description": "How much is planned before synthesis: full plans melody and chords, melody plans the melody, off skips symbolic planning and returns no useful score.",
                },
                "backend": {
                    "type": "string",
                    "minLength": 1,
                    "description": "An offered Music backend ID. Omit to use the active Music backend.",
                },
                "mode": {
                    "enum": ["generate", "plan", "transcribe", "cover", "retake"],
                    "default": "generate",
                    "description": "generate makes a song, plan returns a score only, transcribe reads a score from reference audio, cover makes a new performance from reference audio, retake keeps a cut point or score prefix and regenerates the rest.",
                },
                "instrumental": {
                    "type": "boolean",
                    "default": False,
                    "description": "True for an instrumental. Required when lyrics are blank. Instrumentals require full or melody planning.",
                },
                "steps": {
                    "enum": [8, 16, 32],
                    "default": 32,
                    "description": "Synthesis steps. More steps take longer and can follow detail further.",
                },
                "cfg_scale": {
                    "type": "number",
                    "minimum": 0,
                    "maximum": 5,
                    "default": 1,
                    "description": "Style guidance. Higher values follow the style more closely. 1 is the model default.",
                },
                "sampling": {
                    "type": "object",
                    "additionalProperties": False,
                    "description": "Engine sampling overrides. The same values reach score planning and synthesis, and a field left out keeps that stage's own default.",
                    "properties": {
                        "temperature": {"type": "number", "minimum": 0, "maximum": 5},
                        "top_p": {"type": "number", "minimum": 0.01, "maximum": 1},
                        "top_k": {"type": "integer", "minimum": 1, "maximum": 1000},
                        "repetition_penalty": {"type": "number", "minimum": 0.01, "maximum": 10},
                        "penalty_window": {"type": "integer", "minimum": 1, "maximum": 100},
                        "max_tokens": {
                            "type": "integer",
                            "minimum": 1,
                            "maximum": 16000,
                            "description": "The most tokens one stage may write. A song that reaches it is kept, and metadata.cut_short names the stage.",
                        },
                    },
                },
                "transcription_task": {
                    "enum": ["full", "melody-full", "melody-vocal"],
                    "default": "melody-full",
                    "description": "What to keep from the reference: full is melody and chords, melody-full is vocal and instrumental melody, melody-vocal is the vocal line alone.",
                },
                "loop_depth": {
                    "type": "integer",
                    "enum": [1, 2, 3],
                    "description": "ACE Music core-layer loop depth. Default 2. Changing depth reloads the language model.",
                },
                "score_semitones": {
                    "type": "integer",
                    "minimum": -12,
                    "maximum": 12,
                    "description": "Transpose a supplied ABC score by semitones. Requires abc.",
                },
                "score_octaves": {
                    "type": "integer",
                    "minimum": -2,
                    "maximum": 2,
                    "description": "Move the vocal voice of a supplied ABC score by octaves. Requires abc.",
                },
                "retake_of": {
                    "type": "string",
                    "maxLength": 128,
                    "pattern": r"^[A-Za-z0-9_-]{1,128}$",
                    "description": "ACE Music retake: session_id from a completed warm song.",
                },
                "retake_seconds": {
                    "type": "number",
                    "minimum": 0,
                    "maximum": 600,
                    "description": "ACE Music retake: keep audio before this time and regenerate the rest.",
                },
                "retake_abc_prefix": {
                    "type": "string",
                    "maxLength": 100000,
                    "description": "ACE Music retake: a complete bar prefix of the original score.",
                },
                "reference_audio": {
                    "type": "string",
                    "contentEncoding": "base64",
                    "pattern": r"^(?:[A-Za-z0-9+/]{4})*(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?$",
                    "maxLength": 44739244,
                    "description": "Reference audio bytes, at most 32 MiB; required for cover/transcribe and excluded from public operation metadata.",
                },
                "reference_name": {
                    "type": "string",
                    "maxLength": 255,
                    "pattern": r"^[^\u0000]*$",
                    "description": "A label for the reference recording. Not a path and not a URL.",
                },
                "seed": {
                    "anyOf": [{"type": ["integer", "null"], "minimum": 0, "maximum": 4294967295}, {"const": ""}],
                    "description": "Omit, null, or an empty string chooses a random seed. The same seed makes a comparison easier to trace; it does not hold every acoustic detail fixed.",
                },
            },
            "description": "Style is required except for transcribe. Lyrics are required except for transcribe or instrumental output. Cover/transcribe require reference_audio and reject supplied ABC. Plan returns a score without synthesis. Supplied ABC requires full or melody planning. Non-instrumental rendering preserves supplied ABC exactly. Instrumental output transforms the score by transferring vocal melody to the instrumental voice. Duration is generated, not fixed; capped generations fail rather than publishing incomplete outputs. One request makes one song; for several, POST a BatchRequest with an items array to /api/v1/operations, up to the advertised max_batch.",
        },
        "MusicMetadataResult": {
            "type": "object",
            "required": ["score", "metadata", "seed", "seconds", "sample_rate", "stub"],
            "properties": {
                "score": {"type": "string", "description": "ABC score. Direct generation may return an empty score."},
                "metadata": {"$ref": "#/components/schemas/MusicRuntimeMetadata"},
                "seed": {"type": "integer", "minimum": 0, "maximum": 4294967295},
                "seconds": {
                    "type": "number",
                    "minimum": 0,
                    "description": "Audio duration, not processing time. Score-only results use zero.",
                },
                "sample_rate": {"const": 48000},
                "stub": {"type": "boolean"},
            },
        },
        "MusicRuntimeMetadata": {
            "type": "object",
            "description": "Mode-dependent engine details. Fields can be absent for score-only results or test previews. Additional engine fields remain available.",
            "properties": {
                "engine": {"type": "string"},
                "config": {"type": "object", "description": "Effective engine configuration."},
                "weights": {"type": "object", "description": "Loaded model identities."},
                "timing": {
                    "type": "object",
                    "description": "Engine phase timings. Use operation started_at/finished_at for total processing duration.",
                },
                "transcription": {
                    "type": "object",
                    "description": "Reference transcription report. elapsed_seconds describes the original transcription on cache hits.",
                },
                "transcription_cache_hit": {"type": "boolean"},
                "cut_short": {
                    "type": "array",
                    "items": {"enum": ["score", "singing"]},
                    "description": "The YuE2 stages that reached their token limit. The end of the song or score may be missing. Absent when the run finished.",
                },
                "artifacts": {"type": "array", "items": {"$ref": "#/components/schemas/MusicArtifact"}},
            },
        },
        "MusicArtifact": {
            "type": "object",
            "required": ["name", "content_type", "base64"],
            "properties": {
                "name": {"type": "string"},
                "content_type": {"enum": ["audio/midi", "text/plain"]},
                "base64": {"type": "string", "contentEncoding": "base64"},
            },
        },
        "MusicScoreResult": {
            "type": "object",
            "required": ["score", "metadata", "seed", "seconds", "stub", "sample_rate"],
            "properties": {
                "score": {"type": "string"},
                "metadata": {"$ref": "#/components/schemas/MusicRuntimeMetadata"},
                "seed": {"type": "integer"},
                "seconds": {"const": 0},
                "stub": {"type": "boolean"},
                "sample_rate": {"const": 48000},
            },
        },
        "MusicCapabilities": {
            "type": "object",
            "description": "Everything this Music backend accepts. Read it before composing; the form draws its limits and defaults from it.",
            "required": [
                "backend_id",
                "name",
                "badge",
                "modes",
                "synthesis_steps",
                "default_steps",
                "max_reference_bytes",
                "transcription_tasks",
                "planning_modes",
                "default_planning",
                "sample_rate",
                "channels",
                "max_style_characters",
                "max_lyrics_characters",
                "max_score_characters",
                "max_batch",
                "description",
                "loading_note",
                "templates",
            ],
            "properties": {
                "backend_id": {"type": "string"},
                "name": {"type": "string", "description": "Display name, such as YuE2"},
                "badge": {"type": "string", "description": "Short note on precision, shown beside the name"},
                "modes": {
                    "type": "array",
                    "items": {"enum": ["generate", "plan", "transcribe", "cover"]},
                    "description": "Workflows this backend offers: a song, a score alone, a score from a recording, or a cover of a recording",
                },
                "synthesis_steps": {"type": "array", "items": {"type": "integer"}},
                "default_steps": {"type": "integer"},
                "max_reference_bytes": {"type": "integer"},
                "transcription_tasks": {
                    "type": "array",
                    "items": {"enum": ["full", "melody-full", "melody-vocal"]},
                },
                "planning_modes": {"type": "array", "items": {"enum": ["full", "melody", "off"]}},
                "default_planning": {"enum": ["full", "melody", "off"]},
                "sample_rate": {"const": 48000},
                "channels": {"const": 2},
                "max_style_characters": {"type": "integer"},
                "max_lyrics_characters": {"type": "integer"},
                "max_dense_lyrics_characters": {
                    "type": ["integer", "null"],
                    "description": "The lyric limit for Chinese, Japanese and Korean, or null when max_lyrics_characters serves every script. A mixed lyric counts each script by its own limit.",
                },
                "max_score_characters": {"type": "integer"},
                "max_batch": {"type": "integer", "description": "Most songs one BatchRequest may ask for"},
                "templates": {
                    "type": "array",
                    "maxItems": 0,
                    "description": "Music uses style, lyrics and scores in place of named templates.",
                },
                "description": {"type": "string"},
                "engine": {"type": "string", "description": "The engine this build runs on: mlx or cuda."},
                "loading_note": {"type": "string", "description": "What to install before the first generation"},
                "load_seconds": {
                    "type": ["number", "null"],
                    "description": "The seconds a cold load of the model takes, or null when unmeasured",
                },
                "may_add": {"type": "array", "items": {"$ref": "#/components/schemas/Stage"}},
                "streaming": {"type": "boolean", "description": "Whether the engine emits live PCM chunks."},
                "retake": {"type": "boolean", "description": "Whether time and score-prefix retake are supported."},
                "loop_depths": {"type": "array", "items": {"type": "integer"}},
                "default_loop_depth": {"type": ["integer", "null"]},
                "score_tools": {"type": "boolean", "description": "Whether score transforms and mashup are offered."},
                "prompt_examples": {
                    "type": "boolean",
                    "description": "Whether the pinned example prompt library is offered.",
                },
            },
        },
    }
