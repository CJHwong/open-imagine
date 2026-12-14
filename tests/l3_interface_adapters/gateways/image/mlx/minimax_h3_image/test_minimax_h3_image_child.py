import io
import json
import os
import runpy
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import mlx.core as mx
import numpy as np
import pytest
from PIL import Image

from studio.l3_interface_adapters.gateways.image.mlx.minimax_h3_image import minimax_h3_image_child as child
from studio.l3_interface_adapters.gateways.image.mlx.minimax_h3_image.minimax_h3_image_backend_gateway import (
    stage_frame,
)

PICTURE = b"a reference picture"


def tensors():
    return {
        "embedding": mx.array(np.linspace(-3, 3, 24, dtype=np.float32).reshape(6, 4)).astype(mx.bfloat16),
        "tags": mx.arange(6, dtype=mx.int32),
    }


def same(left, right):
    return left.dtype == right.dtype and left.shape == right.shape and bool(mx.all(left == right))


def engine(monkeypatch, tmp_path, memory=64 * 1024**3, device="Apple M5 Pro"):
    """The engine's modules, faked at the functions the child calls. mlx and numpy are real."""
    calls: dict = {"opened": []}

    def module(name, **members):
        value = ModuleType(name)
        value.__dict__.update(members)
        monkeypatch.setitem(sys.modules, name, value)
        return value

    def encode(path, tokenizer, prompt, refs=()):
        calls["encode"] = (path, tokenizer, prompt, [ref.read() for ref in refs])
        return (*tensors().values(), 0)

    def encode_reference(weights, reference, stats):
        calls["opened"].append((weights, reference.read(), stats))
        return mx.full((24, 8, 8), len(calls["opened"]), dtype=mx.float16)

    def denoise(path, text, width, height, seed, resident, refs, tags, progress):
        calls["denoise"] = (path, text, width, height, seed, resident, refs, tags)
        progress(1, 0.5)
        progress(2, 0.4)
        return mx.ones((24, 4, 4)), None

    def decode(path, latent, stats):
        calls["decode"] = (path, latent, stats)
        return Image.new("RGB", (64, 32), "red")

    models = tmp_path / "models"
    models.mkdir(exist_ok=True)
    (models / "vae.json").write_text('{"mean": 1}')
    backend = SimpleNamespace(set=lambda name: calls.update(backend=name))
    core = module("h3_image_mlx.core", backend=backend, Weights=lambda path, resident: ("weights", path, resident))
    module("h3_image_mlx", core=core)
    module("h3_image_mlx._stage", select_backend=lambda requested, name: "w8a8" if "M5" in name else "portable")
    module(
        "h3_image_mlx.models", DIT="dit.st", TEXT="text.st", TOKENIZER="tok.json", VAE="vae.st", VAE_CONFIG="vae.json"
    )
    module("h3_image_mlx.text", encode=encode)
    module("h3_image_mlx.ref_vae", encode_reference=encode_reference)
    module("h3_image_mlx.dit", denoise=denoise)
    module("h3_image_mlx.vae", decode=decode)
    monkeypatch.setattr(mx, "device_info", lambda: {"device_name": device, "memory_size": memory})
    monkeypatch.setattr(mx, "set_cache_limit", lambda limit: calls.update(cache_limit=limit))
    monkeypatch.setattr(mx, "get_peak_memory", lambda: 123)
    return calls, models


def request(models, **changes):
    values = {"prompt": "A sign that reads OPEN", "models": str(models), "width": 1024, "height": 576, "seed": 7}
    return {**values, "backend": "auto", "dit_mode": "auto", **changes}


def test_tensors_cross_the_pipe_bit_for_bit_in_every_type_the_engine_uses():
    sent = {
        **tensors(),
        "half": mx.array(np.linspace(-1, 1, 30, dtype=np.float32).reshape(2, 3, 5)).astype(mx.float16),
        "single": mx.array(np.linspace(-1, 1, 8, dtype=np.float32)),
        "rows": mx.arange(5),
    }
    received = child.unpack_tensors(mx, np, child.pack_tensors(mx, np, sent))
    assert list(received) == list(sent)
    assert all(same(received[name], value) for name, value in sent.items())


def test_the_child_reads_the_frame_the_gateway_writes():
    frame = stage_frame({"prompt": "OPEN"}, {"reference-0": b"first", "reference-1": b"", "embedding": b"\x00\x01"})
    assert frame == child.write_frame(
        {"prompt": "OPEN"}, {"reference-0": b"first", "reference-1": b"", "embedding": b"\x00\x01"}
    )
    assert child.read_frame(frame) == (
        {"prompt": "OPEN"},
        {"reference-0": b"first", "reference-1": b"", "embedding": b"\x00\x01"},
    )


def test_the_text_stage_encodes_the_prompt_with_the_references_from_memory(monkeypatch, tmp_path, capsys):
    calls, models = engine(monkeypatch, tmp_path)
    output = child.run_stage("text", request(models), {"reference-0": PICTURE, "reference-1": b"second"})
    assert calls["encode"] == (models / "text.st", models / "tok.json", "A sign that reads OPEN", [PICTURE, b"second"])
    assert (calls["backend"], calls["cache_limit"]) == ("w8a8", 96 << 20)
    received = child.unpack_tensors(mx, np, output)
    assert all(same(received[name], value) for name, value in tensors().items())
    events = capsys.readouterr().err
    assert '"type": "result", "stage": "text"' in events and '"type": "step"' not in events
    assert '"engine_seconds":' in events and '"peak_memory_bytes": 123' in events


def test_the_references_stage_encodes_each_picture_in_order(monkeypatch, tmp_path):
    calls, models = engine(monkeypatch, tmp_path)
    output = child.run_stage("references", request(models), {"reference-0": PICTURE, "reference-1": b"second"})
    weights = ("weights", models / "vae.st", True)
    assert calls["opened"] == [(weights, PICTURE, {"mean": 1}), (weights, b"second", {"mean": 1})]
    received = child.unpack_tensors(mx, np, output)
    assert list(received) == ["0", "1"]
    assert all(same(received[str(index)], mx.full((24, 8, 8), index + 1, dtype=mx.float16)) for index in range(2))


@pytest.mark.parametrize(
    "references,changes,memory,device,resident",
    [
        (0, {}, 64 * 1024**3, "Apple M5 Pro", True),
        (2, {}, 64 * 1024**3, "Apple M5 Pro", True),
        # The engine's own rule: it holds the transformer on the native kernel with 32 GiB
        # and 8192 rows at most, and streams it past any one of the three.
        (0, {"width": 4096, "height": 4096}, 64 * 1024**3, "Apple M5 Pro", False),
        (0, {}, 16 * 1024**3, "Apple M5 Pro", False),
        (0, {}, 64 * 1024**3, "Apple M3 Max", False),
        (0, {"dit_mode": "streaming"}, 64 * 1024**3, "Apple M5 Pro", False),
        (0, {"dit_mode": "resident"}, 16 * 1024**3, "Apple M3 Max", True),
    ],
)
def test_the_dit_stage_denoises_from_the_earlier_stages_and_reports_each_step(
    monkeypatch, tmp_path, capsys, references, changes, memory, device, resident
):
    calls, models = engine(monkeypatch, tmp_path, memory, device)
    latents = {str(index): mx.full((24, 8, 8), index + 1, dtype=mx.float16) for index in range(references)}
    blobs = {"embedding": child.pack_tensors(mx, np, tensors())}
    if references:
        blobs["references"] = child.pack_tensors(mx, np, latents)
    wanted = request(models, **changes)
    output = child.run_stage("dit", wanted, blobs)
    path, text, width, height, seed, held, refs, tags = calls["denoise"]
    assert (path, width, height, seed, held) == (models / "dit.st", wanted["width"], wanted["height"], 7, resident)
    assert same(text, tensors()["embedding"]) and same(tags, tensors()["tags"])
    assert len(refs) == references and all(same(ref, latents[str(index)]) for index, ref in enumerate(refs))
    assert same(child.unpack_tensors(mx, np, output)["latent"], mx.ones((24, 4, 4)))
    events = capsys.readouterr().err
    assert events.count('"type": "step"') == 2
    assert 'H3_IMAGE_EVENT {"type": "step", "step": 1}' in events
    assert 'H3_IMAGE_EVENT {"type": "step", "step": 2}' in events


def test_the_vae_stage_answers_the_picture_as_png_bytes(monkeypatch, tmp_path):
    calls, models = engine(monkeypatch, tmp_path)
    latent = mx.ones((24, 4, 4))
    output = child.run_stage("vae", request(models), {"latent": child.pack_tensors(mx, np, {"latent": latent})})
    path, decoded, stats = calls["decode"]
    assert (path, stats) == (models / "vae.st", {"mean": 1}) and same(decoded, latent)
    with Image.open(io.BytesIO(output)) as picture:
        assert (picture.format, picture.size) == ("PNG", (64, 32))


def test_an_unknown_stage_is_refused(monkeypatch, tmp_path):
    _, models = engine(monkeypatch, tmp_path)
    with pytest.raises(ValueError, match="Unknown stage: paint"):
        child.run_stage("paint", request(models), {})


@pytest.mark.parametrize("as_script", [False, True])
def test_a_stage_reads_stdin_writes_stdout_and_leaves_no_file(monkeypatch, tmp_path, capsys, as_script):
    calls, models = engine(monkeypatch, tmp_path)
    monkeypatch.setattr(sys.modules["h3_image_mlx.text"], "encode", noisy(sys.modules["h3_image_mlx.text"].encode))
    before = sorted(path.name for path in tmp_path.rglob("*"))
    stdin = io.BytesIO(stage_frame(request(models), {"reference-0": PICTURE}))
    stdout = io.BytesIO()
    if as_script:
        monkeypatch.setattr(sys, "argv", ["minimax_h3_image_child.py", "text"])
        monkeypatch.setattr(sys, "stdin", SimpleNamespace(buffer=stdin))
        # The script takes its output pipe from descriptor 1, so the test lends it one.
        saved, (reader, writer) = os.dup(1), os.pipe()
        os.dup2(writer, 1)
        try:
            runpy.run_path(child.__file__, run_name="__main__")
            os.write(1, b"a write from native code")
        finally:
            os.dup2(saved, 1)
            os.close(saved)
            os.close(writer)
        written = os.read(reader, 65536)
        os.close(reader)
    else:
        child.main("text", stdin, stdout)
        written = stdout.getvalue()
    assert calls["encode"][2:] == ("A sign that reads OPEN", [PICTURE])
    # The pipe holds the tensors and nothing else: the engine's print and a write to
    # descriptor 1 went to stderr.
    received = child.unpack_tensors(mx, np, written)
    assert all(same(received[name], value) for name, value in tensors().items())
    assert "engine says hello" in capsys.readouterr().err
    assert sorted(path.name for path in tmp_path.rglob("*")) == before
    assert not any(json.dumps("OPEN")[1:-1] in path.read_text() for path in Path(tmp_path).rglob("*") if path.is_file())


def noisy(function):
    def wrapped(*args, **kwargs):
        print("engine says hello")
        return function(*args, **kwargs)

    return wrapped
