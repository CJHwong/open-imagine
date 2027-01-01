"""The discovery shapes agents need before selecting model-specific controls."""

from typing import Any


def discovery_schemas() -> dict[str, Any]:
    string = {"type": "string"}
    integer = {"type": "integer"}
    number = {"type": "number"}
    boolean = {"type": "boolean"}
    nullable_number = {"type": ["number", "null"]}
    pairs = {"type": "array", "items": {"type": "array", "prefixItems": [string, string], "minItems": 2, "maxItems": 2}}
    stages = {"type": "array", "items": {"$ref": "#/components/schemas/Stage"}}
    fixed_parts = {**stages, "description": "The named pieces of the fixed cost, in seconds that add up to it."}
    load = {
        "load_seconds": {
            **nullable_number,
            "description": "The seconds a cold load of the model takes, which the time figure excludes, or null when unmeasured.",
        },
        "may_add": {**stages, "description": "A cost that a first run may add and no figure holds, such as a compile."},
    }
    return {
        "Stage": {
            "type": "object",
            "required": ["name", "seconds"],
            "properties": {"name": string, "seconds": number},
        },
        "TemplateFieldTranslation": {
            "type": "object",
            "properties": {"id": string, "label": string, "default": {"type": ["string", "null"]}, "choices": pairs},
        },
        "TemplateTranslation": {
            "type": "object",
            "required": ["locale", "name", "hint", "text"],
            "properties": {
                "locale": string,
                "name": string,
                "hint": string,
                "text": string,
                "placeholders": pairs,
                "fields": {"type": "array", "items": {"$ref": "#/components/schemas/TemplateFieldTranslation"}},
            },
            "description": "Localized content; text retains canonical field IDs. placeholders pairs each field occurrence with its display label.",
        },
        "Template": {
            "type": "object",
            "required": ["name", "hint", "text"],
            "properties": {
                "name": {"type": "string", "description": "Send this exact name as template"},
                "hint": string,
                "translations": {"type": "array", "items": {"$ref": "#/components/schemas/TemplateTranslation"}},
                "min_references": {"type": "integer", "minimum": 0, "default": 0},
                "text": {
                    "type": "string",
                    "description": "Every {{field}} needs a template_values entry, keyed by its name without the braces. Square brackets are the model's words, except [the region you marked], which is filled under that name. Preserve capitalization. Use template and template_values instead of copying this text into prompt.",
                },
            },
        },
        "LookRow": {
            "type": "object",
            "properties": {"name": string, "options": pairs, "avoids": pairs},
            "description": "Each option is [label, appended prompt text]. Send the label in looks, keyed by row name. Avoid entries add image negative text.",
        },
        "Parameter": {
            "type": "object",
            "properties": {
                "id": string,
                "kind": {"enum": ["number", "choice", "text"]},
                "default": {"type": ["string", "integer", "number", "boolean", "null"]},
                "minimum": nullable_number,
                "maximum": nullable_number,
                "integer": boolean,
                "step": nullable_number,
                "choices": {
                    "type": "array",
                    "items": {"type": "object", "properties": {"value": string, "label": string}},
                },
                "with_negative": nullable_number,
                "match_first_reference_dimensions": boolean,
                "former_id": {
                    "type": "string",
                    "description": "An older name this setting still reads when id is absent. Empty when none.",
                },
            },
            "description": "Send id as a request field. Choice requests use value, not label. Omitted values use default. Respect model-specific ranges.",
        },
        "Lora": {
            "type": "object",
            "properties": {
                "id": string,
                "label": string,
                "strength": {"type": "number", "description": "The strength of a pick that names none."},
                "min_strength": {"type": "number", "description": "At most 0. A strength of 0 is off."},
                "max_strength": {"type": "number", "description": "Above 0."},
                "strength_step": number,
                "recommended": {
                    "type": ["array", "null"],
                    "items": number,
                    "minItems": 2,
                    "maxItems": 2,
                    "description": "The author's suggested [low, high] range, inside the accepted range.",
                },
                "trigger": {
                    "type": "string",
                    "description": "Words the server adds after the prompt when it does not already hold them.",
                },
                "hint": string,
                "modes": {
                    "type": "array",
                    "items": string,
                    "description": "The mode ids the LoRA runs in. Empty means every mode; a pick in another mode is refused.",
                },
                "credit": {
                    "type": "string",
                    "description": "Optional text shown beside the LoRA and each clip it made.",
                },
                "keyframes": {
                    "type": "array",
                    "items": {"type": "integer"},
                    "minItems": 2,
                    "maxItems": 2,
                    "description": "[fewest, most] keyframes the LoRA adds to its modes, in place of their own. [0, 0] adds none.",
                },
                "pictures": {
                    "type": "boolean",
                    "description": "False when the LoRA takes its modes' plain pictures away, with their reference clips, and their audio references on a mode with no drive.",
                },
                "forwards": {
                    "type": "integer",
                    "description": "The transformer calls a run with this LoRA takes. 0 keeps the model's.",
                },
                "keyframes_as_pictures": {
                    "type": "boolean",
                    "description": "True when a run with this LoRA also names each keyframe as <Picture n>, after the source clip, in frame order.",
                },
            },
            "description": 'A LoRA the model offers. Send it as {"id": id, "strength": number} in loras.',
        },
        "Estimate": {
            "type": ["object", "null"],
            "properties": {
                "step_cost": number,
                "exponent": number,
                "overhead": number,
                "overhead_per_image": boolean,
                "match_cap": {"type": ["integer", "null"]},
                "two_pass": boolean,
                "per_reference": number,
                "strength_scales_steps": boolean,
                "per_reference_ratio": number,
                "fixed_parts": fixed_parts,
                "reference_short_edge": {
                    "type": ["array", "null"],
                    "items": integer,
                    "minItems": 2,
                    "maxItems": 2,
                    "description": "The low and high bound an engine resizes each reference's short edge into.",
                },
                "per_reference_seconds": number,
            },
        },
        "VideoEstimate": {
            "type": ["object", "null"],
            "properties": {
                "load": {"type": "array", "items": number},
                "stage_1": {"type": "array", "items": number},
                "stage_2": {"type": "array", "items": number},
                "decode": {"type": "array", "items": number},
                "scale": number,
                "pack_factor": number,
                "fixed_seconds": number,
                "enhance_seconds": number,
                "lora_seconds": number,
                "guided_factor": number,
                "guided_with_references": boolean,
                "picture_tokens": {
                    "type": "number",
                    "description": "Thousands of tokens one picture adds to each step of a clip without a track, or of any clip when track_adds_no_time is set.",
                },
                "edit": {"type": "array", "items": number},
                "edit_setup_seconds": {
                    "type": ["number", "null"],
                    "description": "An Edit's floor and reported setup. Null takes fixed_seconds less enhance_seconds.",
                },
                "excludes": {"type": "array", "items": string},
                "forwards": {
                    "type": "integer",
                    "description": "The steps of a model with one stage. 0 means two stages. A number above 0 means the run has no stage 1: it takes that many steps of stage_2 on all the tokens.",
                },
                "fast_forwards": {
                    "type": "integer",
                    "description": "The transformer calls of a Fast-mode plan. 0 means the model has no Fast estimate.",
                },
                "mux_seconds": {
                    "type": "number",
                    "description": "The seconds per second of clip that the audio mux and encode take.",
                },
                "drive_adds_no_time": {
                    "type": "boolean",
                    "description": "True when a drive track costs what the clip without a track costs.",
                },
                "track_adds_no_time": {
                    "type": "boolean",
                    "description": "True when a track of either role costs what the clip without a track costs, pictures included.",
                },
                "source_edge": {
                    "type": "integer",
                    "description": "The short edge a sized source, such as the clip an edit remakes, goes on. 0 means the model prices no source, and a plan names it in its excludes.",
                },
                "source_rows": {
                    "type": "array",
                    "items": number,
                    "description": "Thousands of rows a source adds to each step: per latent frame of the clip, and per thousand tokens of the source on source_edge.",
                },
                "source_seconds": {
                    "type": "array",
                    "items": number,
                    "description": "A source's cost paid once per clip: a constant and a slope over its thousands of tokens.",
                },
                "source_area": {
                    "type": "number",
                    "description": "The longest side a source keeps per pixel of its short side. 0 keeps the clip's own shape.",
                },
                "source_frames": {
                    "type": "integer",
                    "description": "The most frames of the source a step reads, such as an extend's history. 0 reads every frame.",
                },
                "large_canvas": {
                    "type": "array",
                    "items": number,
                    "description": "A pixel count and a factor: a canvas of more pixels multiplies each forward by the factor. 0 pixels means no step.",
                },
                "fixed_parts": {
                    **stages,
                    "description": "The named pieces of fixed_seconds less enhance_seconds, in seconds that add up to it.",
                },
            },
            "description": "The constants behind a clip's time. POST /api/v1/videos/plan applies them to one clip; a client can apply them to every size and length at once.",
        },
        "ReferenceStrength": {
            "type": "object",
            "properties": {
                "minimum": number,
                "maximum": number,
                "default": number,
                "step": number,
            },
            "description": "The range a reference's strength takes, and the value it opens on.",
        },
        "ReferenceRows": {
            "type": "object",
            "required": ["rows", "clip_edge", "picture_edge", "sound_rows_per_second"],
            "properties": {
                "rows": {"type": "integer", "description": "The most packed rows the listed references take together."},
                "clip_edge": {
                    "type": "integer",
                    "description": "The short edge, in pixels, a reference clip is read at.",
                },
                "picture_edge": {"type": "integer", "description": "The short edge, in pixels, a picture is read at."},
                "sound_rows_per_second": {"type": "integer", "description": "The rows a second of sound takes."},
            },
            "description": "The budget of a mode's references: clips, pictures, sounds and a track in the reference role. It is not the whole conditioning: the source clip of an edit, the keyframes and a drive track keep their own limits.",
        },
        "ReferenceKind": {
            "type": "object",
            "properties": {
                "kind": {"enum": ["image", "keyframe", "picture", "clip", "audio", "video", "source"]},
                "minimum": integer,
                "maximum": integer,
                "positions": {
                    "oneOf": [{"type": "array", "items": integer}, {"type": "null"}],
                    "description": "None for a kind that may sit anywhere. Otherwise frame indices, where -1 is the last frame: (0, -1) is the two ends and (0,) is the first frame.",
                },
                "strength": {
                    "oneOf": [{"$ref": "#/components/schemas/ReferenceStrength"}, {"type": "null"}],
                },
                "label": string,
                "requires": {
                    "type": "array",
                    "items": string,
                    "description": "Kinds that must all be present with this one.",
                },
                "requires_any": {
                    "type": "array",
                    "items": string,
                    "description": "Kinds of which at least one must be present with this one.",
                },
                "role": {
                    "enum": ["", "drive", "reference"],
                    "description": "An audio kind's role. drive: the clip follows the track and keeps it. reference: the model reads the track and writes a new soundtrack. A mode that takes both lists one audio kind per role. Empty for every other kind.",
                },
                "max_seconds": {
                    "type": ["number", "null"],
                    "description": "The longest clip or track this kind takes, or null when it has no length.",
                },
                "min_seconds": {
                    "type": ["number", "null"],
                    "description": "The shortest clip this kind takes, or null when it has no shortest length. A shorter clip is refused by name.",
                },
                "start_offset": {
                    "type": "boolean",
                    "description": "True when a drive track can start part way in: send `start_seconds` on the `audio` object. The clip's sound starts there too.",
                },
                "with_sound": {
                    "type": "boolean",
                    "description": "Video kinds only. True when a reference clip may bring its own soundtrack with `with_sound: true`. False refuses that with 400.",
                },
            },
            "description": "One kind of reference a mode takes, with its count, its allowed positions and its strength range.",
        },
        "ImageMode": {
            "type": "object",
            "properties": {
                "id": string,
                "label": string,
                "params": {"type": "array", "items": {"$ref": "#/components/schemas/Parameter"}},
                "min_references": integer,
                "max_references": integer,
                "references": {
                    "type": "array",
                    "items": {"$ref": "#/components/schemas/ReferenceKind"},
                    "description": "The reference contract of this mode. The counts above mirror the image kind.",
                },
                "prompt_hint": string,
                "prompt_required": string,
                "looks": {"type": "array", "items": {"$ref": "#/components/schemas/LookRow"}},
                "templates": {"type": "array", "items": {"$ref": "#/components/schemas/Template"}},
                "estimate": {"$ref": "#/components/schemas/Estimate"},
                "reference_estimate": {"$ref": "#/components/schemas/Estimate"},
                "region_marking": boolean,
                "each_reference": boolean,
                "avoid_reference_seed": {
                    "type": "boolean",
                    "description": "Prefer fresh noise when editing a result. An explicit seed is still accepted.",
                },
                "loras": {"type": "array", "items": {"$ref": "#/components/schemas/Lora"}},
                "max_loras": {"type": "integer", "description": "How many LoRAs one request can pick."},
            },
        },
        "ImageCapabilities": {
            "type": "object",
            "properties": {
                "backend_id": string,
                "name": string,
                "badge": string,
                "description": string,
                "engine": string,
                "max_batch": integer,
                "modes": {"type": "array", "items": {"$ref": "#/components/schemas/ImageMode"}},
                "private_operations": {
                    "type": "boolean",
                    "description": "False when this model refuses a request that sends X-Studio-Private-Key. Its engine reads the prompt and the references from plaintext files.",
                },
                **load,
            },
        },
        "VideoMode": {
            "type": "object",
            "properties": {
                "id": string,
                "label": string,
                "needs_clip": boolean,
                "accepts_audio": boolean,
                "looks": {"type": "array", "items": {"$ref": "#/components/schemas/LookRow"}},
                "min_references": integer,
                "max_references": integer,
                "references": {
                    "type": "array",
                    "items": {"$ref": "#/components/schemas/ReferenceKind"},
                    "description": "The reference contract of this mode: keyframes, pictures, the clip, and the track. The flags below mirror it.",
                },
                "prompt_label": string,
                "placeholder": string,
                "run_label": string,
                "max_pictures": {
                    "type": "integer",
                    "description": "How many `pictures` a clip takes: who or what to show, on no frame. The prompt names each as <Picture n>, in the order sent.",
                },
                "pictures_with_keyframes": {
                    "type": "boolean",
                    "description": "False when a clip takes pictures or keyframes, not both.",
                },
                "clips_with_keyframes": {
                    "type": "boolean",
                    "description": "False when a clip takes reference clips or keyframes, not both.",
                },
                "keyframes_at_ends": {
                    "type": "boolean",
                    "description": "True when a keyframe goes only on the first or the last frame.",
                },
                "numbered_keyframes": {
                    "type": "boolean",
                    "description": "True when the prompt names the keyframes first as <Picture n>, so the pictures start after them.",
                },
                "numbered_keyframes_beside_pictures": {
                    "type": "boolean",
                    "description": "False when numbered keyframes lose their numbers in a run that also takes pictures, reference clips or audio references: then only the listed media take labels, in their listed order.",
                },
                "reference_audio": {
                    "type": "boolean",
                    "description": "True when an audio track is a reference: it needs a picture, the prompt names it as <Audio 1>, and it follows the pictures' rule for keyframes.",
                },
                "default_audio_role": {
                    "type": "string",
                    "enum": ["", "drive", "reference"],
                    "description": "The role of a track sent without one. Empty when the mode takes no track. A mode that takes both roles names it; the order of `references` never decides it.",
                },
                "derived_default_audio_role": {
                    "type": "boolean",
                    "description": "True when default_audio_role was filled from the mode's one audio role rather than named by the mode.",
                },
                "audio_role_required": {
                    "type": "boolean",
                    "description": "True when a track must name its role in this mode. A track sent without one gets 400.",
                },
                "lists_media": {
                    "type": "boolean",
                    "description": "True when `references` takes this mode's reference clips (kind video) and audio references (kind audio), in the order the model reads them.",
                },
                "derived_references": {
                    "type": "boolean",
                    "description": "True when Open Imagine built `references` from the flags of this mode; false when the model declared it.",
                },
                "max_media_references": {
                    "type": ["integer", "null"],
                    "description": "The most pictures, reference clips and audio references one run takes together. Null when each kind's own maximum is the only limit.",
                },
                "page_form": {
                    "type": "boolean",
                    "description": "True when the page's form draws this mode. False for a mode that only the API runs.",
                },
                "can_skip_audio": {
                    "type": "boolean",
                    "description": "True when a run in this mode can send include_audio: false. A mode that reads a clip keeps its sound.",
                },
                "derived_can_skip_audio": {
                    "type": "boolean",
                    "description": "True when can_skip_audio was filled from the model's own can_skip_audio rather than declared by the mode.",
                },
                "loras_with_audio": {
                    "type": "boolean",
                    "description": "Whether a run in this mode that follows an audio track can also apply LoRAs. Filled from the model's loras_with_audio unless the mode declares its own.",
                },
                "derived_loras_with_audio": {
                    "type": "boolean",
                    "description": "True when loras_with_audio was filled from the model's own loras_with_audio rather than declared by the mode.",
                },
                "takes_loras": {
                    "type": "boolean",
                    "description": "False when a run in this mode applies no LoRA: the mode offers none and refuses a pick.",
                },
                "source_label": {
                    "type": "boolean",
                    "description": "True when the prompt names the source clip as <Video 1>, ahead of the pictures, which follow as <Picture n>.",
                },
                "max_reference_rows": {
                    "oneOf": [{"$ref": "#/components/schemas/ReferenceRows"}, {"type": "null"}],
                    "description": "The rows the clips, pictures, sounds and reference track of a run may take together, or null for no budget. A plan or a run past it gets 400.",
                },
                "source_sound_label": {
                    "type": "string",
                    "enum": ["never", "when_present", "always"],
                    "description": "When the prompt names the source clip's sound as <Audio 1>, ahead of its <Video 1>: never, when the source carries sound, or always.",
                },
                "adds_frames": {
                    "type": "boolean",
                    "description": "True when a source mode makes new frames after its clip, so `num_frames` counts the new frames. False when the run keeps the clip's length and refuses `num_frames`.",
                },
                "sized_source": {
                    "type": "boolean",
                    "description": "True when a source mode makes a clip of the `width`, `height` and `num_frames` the request names, as a generate run does. False when the run keeps the source's size and refuses `width` and `height`.",
                },
                "max_frames": {
                    "type": ["integer", "null"],
                    "description": "The most `num_frames` a run in this mode takes, below the model's own `max_frames`. Null keeps the model's limit.",
                },
                "estimate": {
                    "$ref": "#/components/schemas/VideoEstimate",
                    "description": "This mode's own time constants, on the same formula as the model's. Null takes the model's.",
                },
                "lora_estimate": {
                    "$ref": "#/components/schemas/VideoEstimate",
                    "description": "The time constants of a run in this mode whose picked LoRA carries its own `forwards`, such as Remake. Null leaves that run without a figure.",
                },
                "no_fast": {
                    "type": "string",
                    "description": "Why a run in this mode has no Fast mode, in the words its refusal uses. Empty when the mode takes Fast mode wherever the model does.",
                },
            },
        },
        "VideoAdapter": {
            "type": "object",
            "properties": {
                "id": string,
                "label": string,
                "hint": string,
                "mode": string,
                "file": {
                    "type": "string",
                    "description": "LoRA filename. Empty for Custom: no task LoRA is loaded or downloaded.",
                },
                "prompt": {
                    "type": "string",
                    "description": "Use this measured trigger or scene instruction when selecting an effect. Custom has no preset: write your own desired change.",
                },
                "prompt_mode": {"enum": ["text", "optional", "empty"]},
                "strength": number,
                "min_strength": number,
                "max_strength": number,
                "strength_step": number,
                "stage_2_conditioning": boolean,
                "min_references": integer,
                "max_references": integer,
                "reference_frame_index": {"type": ["integer", "null"]},
                "doubles_output": boolean,
                "width": integer,
                "height": integer,
                "num_frames": integer,
                "card": string,
                "cost_factor": {
                    "type": "number",
                    "description": "How this effect's time compares with the edit fit of the model's estimate.",
                },
                "seconds": {
                    "type": ["array", "null"],
                    "items": number,
                    "description": "This effect's own time fit, [overhead, step_cost, exponent] over thousands of output tokens, or null for the edit fit.",
                },
            },
            "description": "Send id as adapter and strength as adapter_strength. Use the declared width, height and num_frames, including portrait swaps where supported. Zero width, height or num_frames means the effect fixes no size or length of its own. Open Imagine does not read them from the input clip: send a width and height that the model's VideoCapabilities accept, each side from min_dimension to max_dimension on the dimension_step grid, and a frame count on its frame grid. A clip with a side under min_dimension needs a larger output size. doubles_output means the width and height name the output, twice a size that fits; the clip enters at half of them. On CUDA LTX-2.5 the clip is scaled to cover the size, cropped at the center and cut at num_frames. On the Mac the runner hands the clip to the engine as it is.",
        },
        "VideoCapabilities": {
            "type": "object",
            "properties": {
                "backend_id": string,
                "name": string,
                "badge": string,
                "description": string,
                "engine": string,
                "shapes": {
                    "type": "array",
                    "items": {"type": "object", "properties": {"ratio": string, "width": integer, "height": integer}},
                },
                "default_shape_ratio": string,
                "min_frames": integer,
                "max_frames": integer,
                "frame_step": integer,
                "duration_presets": {"type": "array", "items": integer},
                "default_frames": integer,
                "frame_rate": integer,
                "max_references": integer,
                "min_reference_strength": number,
                "max_reference_strength": number,
                "reference_strength_step": number,
                "default_reference_strength": number,
                "min_seed": {"type": ["integer", "null"]},
                "max_seed": {"type": ["integer", "null"]},
                "min_dimension": integer,
                "max_dimension": integer,
                "dimension_step": integer,
                "most_pixels": {
                    "type": "integer",
                    "description": "The most pixels of the canvas a source clip is read on. 0 takes the largest size the model makes.",
                },
                "templates": {"type": "array", "items": {"$ref": "#/components/schemas/Template"}},
                "modes": {"type": "array", "items": {"$ref": "#/components/schemas/VideoMode"}},
                "adapters": {"type": "array", "items": {"$ref": "#/components/schemas/VideoAdapter"}},
                "max_clip_megabytes": number,
                "max_media_megabytes": {
                    "type": "number",
                    "description": "The most media one run takes, on a mode that lists media or takes a source, summed over the bytes sent in every field: stills, pictures, track, clips and source. A plan checks the same sum, with the bytes a described medium declares. A run that carries a reference clip, an audio reference or a source clip checks its stills again as decoded. Other modes have no media budget; the request body cap bounds them.",
                },
                "private_media_reviewed": {
                    "type": "boolean",
                    "description": "False refuses a private run that carries a reference clip, an audio reference or a source clip.",
                },
                "precision": string,
                "fast_mode": {
                    "type": "boolean",
                    "description": "Supports optional Fast mode, which can change generated details and motion.",
                },
                "prompt_profile": {"type": "string", "description": "Prompt profile ID, or empty when unavailable."},
                "fast_mode_note": {
                    "type": "string",
                    "description": "What Fast mode changes on this backend. Empty means the LTX-2.5 float16 path.",
                },
                "can_skip_audio": {
                    "type": "boolean",
                    "description": "A Generate run can write a silent clip and skip the audio decode and mux.",
                },
                "audio_track_note": {
                    "type": "string",
                    "description": "What an audio track does on this backend. Empty means the clip keeps the track.",
                },
                "max_audio_megabytes": number,
                "loras": {"type": "array", "items": {"$ref": "#/components/schemas/Lora"}},
                "max_loras": {"type": "integer", "description": "How many LoRAs one request can pick."},
                "loras_with_audio": {
                    "type": "boolean",
                    "description": "Whether a clip that follows an audio track can also pick LoRAs.",
                },
                "estimate": {"$ref": "#/components/schemas/VideoEstimate"},
                **load,
            },
            "description": "The shapes are a menu: a size can keep any ratio, with each side on the dimension_step grid from min_dimension to max_dimension and no more pixels than the largest shape. Frame counts follow min_frames plus whole multiples of frame_step. Generation templates live here; Looks live inside each mode.",
        },
        "MediaInput": {
            "type": "object",
            "required": ["name", "data"],
            "properties": {
                "name": string,
                "data": {
                    "type": "string",
                    "contentEncoding": "base64",
                    "description": "Raw base64 of the actual media bytes, without a data URL prefix. Angle-bracket example values must be replaced.",
                },
            },
        },
        "ImageReference": {
            "oneOf": [string, {"type": "object", "required": ["png_base64"], "properties": {"png_base64": string}}],
            "description": "An image as bare base64, a data URL, or an object with png_base64. JPEG inputs also work; the server converts them to PNG.",
        },
        "LoadingPolicy": {
            "type": "object",
            "properties": {
                "policy": {"type": "string", "examples": ["download_on_prepare"]},
                "repository": string,
                "revision": string,
                "note": string,
            },
        },
        "VoiceCapabilities": {
            "type": "object",
            "properties": {
                "backend_id": string,
                "name": string,
                "badge": string,
                "description": string,
                "engine": string,
                "max_batch": integer,
                "modes": {"type": "array", "items": {"$ref": "#/components/schemas/VoiceMode"}},
                "default_mode": {
                    "type": "string",
                    "description": "Mode used when omitted; AuK uses design, Drama-3 uses generate.",
                },
                "reference_sample_rate": {
                    "type": "integer",
                    "description": "Preferred reference normalization rate; API WAV inputs are resampled by the engine adapter.",
                },
                "max_reference_seconds": {
                    "type": "number",
                    "description": "Model-specific reference duration limit, checked before loading weights.",
                },
                "reference_limit_note": {
                    "type": "string",
                    "description": "Said after the reference limit when a reference is too long: where a longer one fits. Empty when there is nothing to add.",
                },
                "max_reference_megabytes": number,
                "max_seconds": number,
                "max_batch_items": integer,
                "loading": {"$ref": "#/components/schemas/LoadingPolicy"},
                **load,
            },
        },
        "VoiceMode": {
            "type": "object",
            "properties": {
                "id": string,
                "label": string,
                "min_references": integer,
                "max_references": integer,
                "text_hint": string,
                "text_required": string,
                "params": {"type": "array", "items": {"$ref": "#/components/schemas/VoiceParameter"}},
                "templates": {"type": "array", "items": {"$ref": "#/components/schemas/VoiceTemplate"}},
                "estimate": {
                    "type": ["object", "null"],
                    "properties": {"rtf": number, "overhead": number, "fixed_parts": fixed_parts},
                },
            },
        },
        "VoiceParameter": {
            "type": "object",
            "properties": {
                "id": string,
                "kind": string,
                "default": {},
                "minimum": {"type": ["number", "null"]},
                "maximum": {"type": ["number", "null"]},
                "integer": boolean,
                "step": {"type": ["number", "null"]},
                "hint": string,
                "required": boolean,
                "limit_note": {
                    "type": "string",
                    "description": "Said after the range when a value passes the maximum: where a larger one fits. Empty when there is nothing to add.",
                },
                "choices": {
                    "type": "array",
                    "items": {"type": "object", "properties": {"value": string, "label": string}},
                },
            },
        },
        "VoiceTemplate": {
            "type": "object",
            "properties": {
                "translations": {"type": "array", "items": {"$ref": "#/components/schemas/TemplateTranslation"}},
                "name": string,
                "hint": string,
                "text": string,
                "group": string,
                "length_by": string,
                "target": {
                    "enum": ["voice", "text"],
                    "description": "Whether this template fills the voice description or the spoken script/edit instruction.",
                },
                "fields": {"type": "array", "items": {"$ref": "#/components/schemas/VoiceParameter"}},
            },
            "description": "Send the exact name as template and field values as template_values. The server fills {field} placeholders. length_by divides the reference duration by the named field when seconds is zero or absent.",
        },
    }
