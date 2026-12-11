"""What the CUDA child keeps of a run's media: every decode and every mux reads and writes memory,
never a file, and nothing it prints carries the prompt or the media. The one file a run writes is
the finished clip, inside SPEECH_GEN_SCRATCH (test_child.py pins where)."""

import ast
import inspect

import pytest

from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3 import minimax_h3_cuda_child as child


def _opens(tree: ast.AST):
    """Every `av.open(...)` and `Image.open(...)` call, with the function it sits in."""
    for function in ast.walk(tree):
        if not isinstance(function, ast.FunctionDef):
            continue
        for node in ast.walk(function):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "open"
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id in ("av", "Image")
            ):
                yield function, node


def _is_buffer(expression: ast.expr) -> bool:
    return (
        isinstance(expression, ast.Call)
        and isinstance(expression.func, ast.Attribute)
        and expression.func.attr == "BytesIO"
    )


def _buffers(function: ast.FunctionDef) -> set[str]:
    """The names a function binds to an `io.BytesIO(...)`, alone or in a tuple."""
    names = set()
    for node in ast.walk(function):
        if not isinstance(node, ast.Assign):
            continue
        for target in node.targets:
            pairs = (
                zip(target.elts, node.value.elts, strict=False)
                if isinstance(target, ast.Tuple) and isinstance(node.value, ast.Tuple)
                else [(target, node.value)]
            )
            names |= {name.id for name, value in pairs if isinstance(name, ast.Name) and _is_buffer(value)}
    return names


def test_every_media_open_in_the_child_reads_or_writes_a_memory_buffer_never_a_path():
    tree = ast.parse(inspect.getsource(child))
    opens = list(_opens(tree))

    # Each decoder and muxer: picture, track, reference clip, clip count, source, extend, mux.
    assert len(opens) >= 10
    for function, call in opens:
        first = call.args[0]
        assert _is_buffer(first) or (isinstance(first, ast.Name) and first.id in _buffers(function)), (
            f"{function.name} line {call.lineno} opens something other than a memory buffer"
        )


def test_a_run_prints_its_steps_and_never_its_prompt_or_its_media(monkeypatch, capsys):
    """The child's stderr is the studio's failure message for a run. It holds step counts and a
    fixed sentence, so a private prompt or a private clip never reaches it."""
    # The child's run() imports torch, which lives in the child's environment, so the CUDA
    # host's studio environment skips this, as test_child_remake.py does; the Mac suite runs it.
    pytest.importorskip("torch")
    secret = "a heron named Quillon-7731 over the marsh"

    class Frame:
        size = (32, 18)

    class Pipe:
        audio_sampling_rate = 32000
        transformer_ref = "ref2va"
        # A warm child holds its encoder, so a run lands none.
        text_encoder = "resident encoder"

        def __call__(self, **arguments):
            child.count_step()
            return {"videos": [[Frame()]], "audio": [None], "sampling_rate": 32000}

        def update_components(self, **_):
            pass

    monkeypatch.setattr(child, "media_references", lambda pipe, listed, frames: [entry["kind"] for entry in listed])
    monkeypatch.setattr(child, "apply_loras", lambda pipe, picks, partition: [])
    monkeypatch.setattr(child, "encode", lambda frames, audio, rate: b"mp4")
    job = {
        "prompt": secret,
        "width": 32,
        "height": 18,
        "frames": 73,
        "steps": 2,
        "forwards": 1,
        "seed": 0,
        "include_audio": False,
        "references": [{"kind": "video", "data": "U0VDUkVUQ0xJUA==", "sound": False}],
        "reference_edge": 288,
        "picture_edge": 512,
    }

    child.run(Pipe(), job)

    said = capsys.readouterr()
    assert "step 1/1" in said.err
    for private in (secret, "Quillon", "U0VDUkVUQ0xJUA=="):
        assert private not in said.err and private not in said.out
