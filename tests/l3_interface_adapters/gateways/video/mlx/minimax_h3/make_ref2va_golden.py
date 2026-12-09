# /// script
# requires-python = ">=3.11,<3.13"
# dependencies = [
#   "diffusers @ git+https://github.com/huggingface/diffusers@e502c0c5da3d25121e17942b795197dcfdb10bad",
#   "torch", "torchvision", "transformers==5.27.0", "numpy", "pillow", "av",
# ]
# ///
"""Write ref2va_golden.json: what diffusers e502c0c5 makes of the cases `test_references.py` checks.

Run it from this folder with `uv run --script make_ref2va_golden.py ref2va_golden.json`. It
installs torch, so it stays out of the suite.
"""

import base64
import importlib.metadata
import json
import sys
from typing import ClassVar

import numpy as np
import torch
from diffusers.modular_pipelines.minimax_h3.before_denoise import MiniMaxH3Ref2VAPrepareLayoutStep as Layout
from diffusers.modular_pipelines.minimax_h3.before_denoise import resolve_canvas_size
from diffusers.modular_pipelines.minimax_h3.before_encoder import MiniMaxH3Ref2VASetupStep as Setup
from diffusers.modular_pipelines.minimax_h3.encoders import MiniMaxH3Ref2VATextEncoderStep as Text
from diffusers.modular_pipelines.minimax_h3.references import (
    MiniMaxH3AudioReference,
    MiniMaxH3ImageReference,
    MiniMaxH3VideoReference,
)
from transformers import Qwen2VLImageProcessorFast, Qwen3VLVideoProcessor

out = {
    "source": "diffusers e502c0c5da3d25121e17942b795197dcfdb10bad",
    "transformers": importlib.metadata.version("transformers"),
}

# 1. Layouts. Each entry: ["picture", lh, lw] | ["clip", latent_frames, lh, lw, audio_latents] | ["sound", latents].
CASES = [
    {"text": 7, "target": [7, 6, 10, 120], "entries": [["picture", 8, 8]]},
    {"text": 9, "target": [7, 6, 10, 120], "entries": [["clip", 7, 8, 12, 37]]},
    {"text": 9, "target": [7, 6, 10, 120], "entries": [["clip", 12, 6, 10, 0]]},
    {"text": 11, "target": [12, 6, 10, 207], "entries": [["picture", 8, 6], ["sound", 50], ["clip", 22, 4, 6, 120]]},
    {
        "text": 5,
        "target": [17, 6, 4, 292],
        "entries": [["clip", 22, 6, 4, 292], ["sound", 31], ["picture", 8, 8], ["clip", 17, 4, 6, 0]],
    },
    # A long silent clip: its span is a sum in order, whose last bit differs from a pairwise sum.
    {"text": 3, "target": [7, 6, 10, 120], "entries": [["clip", 22, 4, 6, 0], ["picture", 8, 8]]},
]
layouts = []
for case in CASES:
    refs, cond, audio = [], [], []
    for entry in case["entries"]:
        if entry[0] == "picture":
            refs.append(MiniMaxH3ImageReference(image=np.zeros((8, 8, 3), np.uint8)))
            cond.append(torch.zeros(1, 24, 1, entry[1], entry[2]))
        elif entry[0] == "sound":
            refs.append(MiniMaxH3AudioReference(audio=torch.zeros(2, 10)))
            audio.append(torch.zeros(entry[1] * 2, 32))
        else:
            refs.append(
                MiniMaxH3VideoReference(
                    frames=np.zeros((1, 8, 8, 3), np.uint8), audio=torch.zeros(2, 10) if entry[4] else None
                )
            )
            cond.append(torch.zeros(1, 24, entry[1], entry[2], entry[3]))
            if entry[4]:
                audio.append(torch.zeros(entry[4] * 2, 32))
    tags = torch.tensor([1, 0, 0, 1, 1, 0, 1, 1, 1, 1, 1][: case["text"]])
    f, lh, lw, al = case["target"]
    pos, ttags, vi, ai, ti, ncv, nca = Layout.build_ref2va_packed_sequence(
        tags, refs, cond, audio, f, lh, lw, al, (1, 2, 2), 2, 2, 0
    )
    layouts.append(
        {
            **case,
            "tags_in": tags.tolist(),
            "positions": pos.tolist(),
            "tags": ttags.tolist(),
            "video_indices": vi.tolist(),
            "audio_indices": ai.tolist(),
            "condition_video_rows": ncv,
            "condition_audio_rows": nca,
        }
    )
out["layouts"] = layouts

# 2. Frames the conditioner reads.
out["vision_frames"] = []
for count in (13, 22, 39, 73, 124, 175):
    frames = np.arange(count).reshape(count, 1, 1, 1).repeat(3, axis=3).astype(np.uint8)
    picked, times = Text._sample_video_condition_frames(frames, 24.0, 2.0, 2)
    out["vision_frames"].append({"count": count, "picked": [int(p[0, 0, 0]) for p in picked], "times": times})


# 3. Presentation, with a tokenizer that spells each character as its code point.
class Spell:
    SPECIAL: ClassVar = {
        "<|vision_start|>": 151652,
        "<|vision_end|>": 151653,
        "<|image_pad|>": 151655,
        "<|video_pad|>": 151656,
    }

    def __call__(self, value, add_special_tokens=False):
        return {"input_ids": [ord(c) for c in value]}

    def convert_tokens_to_ids(self, token):
        return self.SPECIAL[token]


def presentation_case(kinds):
    refs, image_counts, block_counts, block_times = [], [], [], []
    for kind in kinds:
        if kind == "picture":
            refs.append(MiniMaxH3ImageReference(image=np.zeros((8, 8, 3), np.uint8)))
            image_counts.append(4)
        elif kind == "sound":
            refs.append(MiniMaxH3AudioReference(audio=torch.zeros(2, 10)))
        else:
            voiced = kind == "clip+sound"
            refs.append(
                MiniMaxH3VideoReference(
                    frames=np.zeros((1, 8, 8, 3), np.uint8), audio=torch.zeros(2, 10) if voiced else None
                )
            )
            block_counts.append(3)
            block_times.append([0.2, 1.2, 2.2])
    ids, tags = Text._build_presentation(Spell(), "a cat runs", refs, image_counts, block_counts, block_times)
    return {"kinds": kinds, "ids": ids, "tags": tags}


out["presentations"] = [
    presentation_case(k)
    for k in (["picture"], ["clip"], ["clip+sound"], ["picture", "sound", "clip+sound", "clip", "picture", "sound"])
]

# 4. The released video processor on two small frames.
rng = np.random.default_rng(0)
frames = rng.integers(0, 256, size=(2, 32, 64, 3), dtype=np.uint8)
processor = Qwen3VLVideoProcessor(
    size={"shortest_edge": 4096, "longest_edge": 25165824},
    patch_size=16,
    temporal_patch_size=2,
    merge_size=2,
    image_mean=[0.5] * 3,
    image_std=[0.5] * 3,
)
found = processor(videos=[frames], do_sample_frames=False, return_tensors="np")
out["video_processor"] = {
    "frames": base64.b64encode(frames.tobytes()).decode(),
    "shape": list(frames.shape),
    "grid": np.asarray(found["video_grid_thw"]).tolist(),
    "pixels": np.round(np.asarray(found["pixel_values_videos"], dtype=np.float64), 6).tolist(),
}

# 5. The 24 fps frame choice for other rates.
out["resample"] = []
for fps, count in ((30.0, 91), (23.976, 73), (25.0, 60), (60.0, 120)):
    frames = (np.arange(count) % 256).astype(np.uint8).reshape(count, 1, 1, 1).repeat(32, 1).repeat(32, 2).repeat(3, 3)
    normal = Setup._normalize_video_condition(frames, fps, 10**6, 32, 768, 768 * 1344, 24.0)
    out["resample"].append({"fps": fps, "count": count, "picked": [int(f[0, 0, 0]) for f in normal]})

# 7. The released image processor on one picture, as a projection of each patch row, so the file
# stays small and a change of order or value still shows.
height, width = 256, 320
y, x, c = np.meshgrid(np.arange(height), np.arange(width), np.arange(3), indexing="ij")
picture = ((x * 7 + y * 13 + c * 50) % 256).astype(np.uint8)
images = Qwen2VLImageProcessorFast(
    size={"shortest_edge": 65536, "longest_edge": 16777216},
    patch_size=16,
    temporal_patch_size=2,
    merge_size=2,
    image_mean=[0.5] * 3,
    image_std=[0.5] * 3,
)
found = images(images=[picture], return_tensors="np")
projection = np.random.default_rng(0).standard_normal((1536, 4))
out["picture_processor"] = {
    "shape": [height, width],
    "grid": np.asarray(found["image_grid_thw"]).tolist(),
    "projection": np.round(np.asarray(found["pixel_values"], dtype=np.float64) @ projection, 5).tolist(),
}

# 6. The canvas a clip is put on: H3's own rule, 768 on the short side.

out["canvas"] = [
    {"size": [w, h], "canvas": list(resolve_canvas_size(w, h, 32, 768, 768 * 1344))[::-1]}
    for w, h in ((1920, 1080), (1080, 1920), (640, 480), (4000, 1000), (1000, 4000), (1280, 720), (720, 720))
]

with open(sys.argv[1], "w") as target:
    json.dump(out, target)
    target.write("\n")
print("ok", len(json.dumps(out)))
