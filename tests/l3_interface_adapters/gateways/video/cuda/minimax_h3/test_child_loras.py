"""The child's runtime LoRAs: a hook per module, accounted for, routed by partition."""

import sys
import types

import pytest

torch = pytest.importorskip("torch")
nn = torch.nn

from studio.l3_interface_adapters.gateways.video.cuda.minimax_h3 import minimax_h3_cuda_child as child  # noqa: E402


class DroppedBlock(nn.Module):
    def forward(self, hidden_states):
        return hidden_states


class Attention(nn.Module):
    def __init__(self):
        super().__init__()
        self.to_q: nn.Module = nn.Linear(4, 4, bias=False)


class Block(nn.Module):
    def __init__(self):
        super().__init__()
        self.attn = Attention()


class LowRank(nn.Module):
    """Flash's low-rank pair: same in and out features as the dense linear it replaced."""

    def __init__(self):
        super().__init__()
        self.down = nn.Linear(4, 2, bias=False)
        self.up = nn.Linear(2, 4, bias=False)
        self.in_features = 4
        self.out_features = 4

    def forward(self, hidden):
        return self.up(self.down(hidden))


class NormOut(nn.Module):
    def __init__(self):
        super().__init__()
        self.linear = nn.Linear(4, 4)


class Transformer(nn.Module):
    def __init__(self, dropped=()):
        super().__init__()
        self.transformer_blocks = nn.ModuleList([DroppedBlock() if index in dropped else Block() for index in range(3)])
        self.norm_out = NormOut()


class Pipe:
    def __init__(self, dropped=()):
        self.transformer = Transformer(dropped)
        self.transformer_ref = Transformer()


def pair(rank=2):
    return {"A.weight": torch.ones(rank, 4), "B.weight": torch.full((4, rank), 0.5)}


def pairs(partition="transformer", blocks=(0, 1, 2)):
    found = {f"{partition}.transformer_blocks.{index}.attn.to_q": pair() for index in blocks}
    found[f"{partition}.norm_out.linear"] = pair()
    return found


@pytest.fixture(autouse=True)
def clean():
    child.remove_loras()
    yield
    child.remove_loras()


@pytest.fixture
def files(monkeypatch):
    table = {}
    monkeypatch.setattr(child, "lora_pairs", lambda path: table[path])
    return table


def pick(name="old_film", path="old_film.safetensors", scale=1.0):
    return {"id": name, "path": path, "scale": scale}


def outputs(module, hidden):
    with torch.no_grad():
        return module(hidden)


def test_the_hook_adds_the_scaled_low_rank_product_to_any_module_output():
    dense, low = nn.Linear(4, 4, bias=False), LowRank()
    hidden = torch.randn(3, 4)
    for module in (dense, low):
        plain = outputs(module, hidden)
        down, up = torch.randn(2, 4), torch.randn(4, 2)
        handle = module.register_forward_hook(child.lora_hook(down, up, 0.5))
        expected = plain + 0.5 * (hidden @ down.T @ up.T)
        assert torch.allclose(outputs(module, hidden), expected, atol=1e-5)
        handle.remove()
        assert torch.equal(outputs(module, hidden), plain)


def test_every_part_lands_on_its_module_and_removal_restores_the_model(files):
    pipe = Pipe()
    files["old_film.safetensors"] = pairs()
    hidden = torch.randn(1, 4)
    plain = outputs(pipe.transformer.norm_out.linear, hidden)

    report = child.apply_loras(pipe, [pick()], "transformer")

    assert report == [{"id": "old_film", "skipped": 0, "total": 4, "blocks": []}]
    assert not torch.equal(outputs(pipe.transformer.norm_out.linear, hidden), plain)
    assert len(child.ADAPTERS["handles"]) == 4
    child.apply_loras(pipe, [], "transformer")
    assert child.ADAPTERS["handles"] == []
    assert torch.equal(outputs(pipe.transformer.norm_out.linear, hidden), plain)


def test_a_part_in_a_block_the_model_removed_is_counted_not_hidden(files):
    files["old_film.safetensors"] = pairs()
    report = child.apply_loras(Pipe(dropped=(1, 2)), [pick()], "transformer")
    assert report == [{"id": "old_film", "skipped": 2, "total": 4, "blocks": [1, 2]}]


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        ({"transformer.transformer_blocks.0.attn.to_z": pair()}, "1, 5"),
        ({"transformer.transformer_blocks.9.attn.to_q": pair()}, "1, 5"),
        ({"vae.decoder.conv": pair()}, "1, 5"),
        ({"transformer.transformer_blocks.0.attn.to_k": {"A.weight": torch.ones(2, 4)}}, "1, 5"),
        (
            {"transformer.x.to_q": pair(), "transformer.transformer_blocks.zero.to_q": pair()},
            "2, 6",
        ),
    ],
)
def test_a_part_with_no_matching_layer_refuses_the_job_and_leaves_no_hook(files, extra, message):
    pipe = Pipe()
    files["old_film.safetensors"] = {**pairs(), **extra}
    with pytest.raises(child.Rejected, match=rf'"lora_unfit": \["old_film", {message}\]'):
        child.apply_loras(pipe, [pick()], "transformer")
    assert child.ADAPTERS["handles"] == []
    assert not pipe.transformer.norm_out.linear._forward_hooks


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        ({"transformer.norm_out.linear": {"A.weight": torch.ones(2, 16), "B.weight": torch.ones(4, 2)}}, "1, 4"),
        (
            {
                "transformer.norm_out.linear": {"A.weight": torch.ones(2, 4), "B.weight": torch.ones(8, 2)},
                "transformer.transformer_blocks.0.attn": {"A.weight": torch.ones(2, 4), "B.weight": torch.ones(4, 2)},
            },
            "2, 5",
        ),
    ],
)
def test_a_part_whose_layer_has_another_shape_refuses_the_job(files, extra, message):
    """Flash keeps the AdaLN name with a 16-wide input; a part without widths does not fit either."""
    pipe = Pipe()
    files["old_film.safetensors"] = {**pairs(), **extra}
    with pytest.raises(child.Rejected, match=rf'"lora_unfit": \["old_film", {message}\]'):
        child.apply_loras(pipe, [pick()], "transformer")
    assert child.ADAPTERS["handles"] == []


def test_a_low_rank_pair_takes_a_part_of_its_dense_width(files):
    pipe = Pipe()
    block = pipe.transformer.transformer_blocks[0]
    assert isinstance(block, Block)
    block.attn.to_q = LowRank()
    files["old_film.safetensors"] = pairs()
    assert child.apply_loras(pipe, [pick()], "transformer")[0]["total"] == 4


def test_a_file_with_no_lora_layer_is_refused(files):
    files["old_film.safetensors"] = {"transformer.norm_out.linear": {"alpha": torch.ones(1)}}
    with pytest.raises(child.Rejected, match="holds no layer that H3 can load"):
        child.apply_loras(Pipe(), [pick()], "transformer")


def test_a_second_lora_that_fails_takes_the_first_ones_hooks_off_too(files):
    pipe = Pipe()
    files["old_film.safetensors"] = pairs()
    files["broken.safetensors"] = {"transformer.nowhere": pair()}
    with pytest.raises(child.Rejected, match=r'"lora_unfit": \["broken", 1, 1\]'):
        child.apply_loras(pipe, [pick(), pick("broken", "broken.safetensors")], "transformer")
    assert not pipe.transformer.norm_out.linear._forward_hooks
    assert child.ADAPTERS["key"] == ()


def test_the_same_picks_keep_their_hooks_and_new_picks_replace_them(files):
    pipe = Pipe()
    files["old_film.safetensors"] = pairs()
    files["warm.safetensors"] = pairs(blocks=(0,))
    child.apply_loras(pipe, [pick()], "transformer")
    kept = list(child.ADAPTERS["handles"])
    child.apply_loras(pipe, [pick()], "transformer")
    assert child.ADAPTERS["handles"] == kept

    report = child.apply_loras(pipe, [pick(scale=0.5), pick("warm", "warm.safetensors")], "transformer")

    assert [item["total"] for item in report] == [4, 2]
    assert len(pipe.transformer.norm_out.linear._forward_hooks) == 2


def test_two_loras_on_one_module_add_both_deltas(files):
    pipe = Pipe()
    files["a.safetensors"] = {"transformer.norm_out.linear": pair()}
    files["b.safetensors"] = {"transformer.norm_out.linear": pair()}
    hidden = torch.ones(1, 4)
    plain = outputs(pipe.transformer.norm_out.linear, hidden)
    child.apply_loras(pipe, [pick("a", "a.safetensors", 1.0)], "transformer")
    one = outputs(pipe.transformer.norm_out.linear, hidden) - plain
    child.apply_loras(pipe, [pick("a", "a.safetensors", 1.0), pick("b", "b.safetensors", 1.0)], "transformer")
    assert torch.allclose(outputs(pipe.transformer.norm_out.linear, hidden) - plain, 2 * one)


@pytest.mark.parametrize(
    ("trained", "partition", "message"),
    [
        ("transformer", "transformer_ref", "not trained for a clip with pictures"),
        ("transformer_ref", "transformer", "not trained for a clip without pictures"),
    ],
)
def test_a_lora_runs_only_on_the_partition_its_file_targets(files, trained, partition, message):
    files["old_film.safetensors"] = pairs(trained)
    with pytest.raises(child.Rejected, match=f"LoRA old_film was {message}"):
        child.apply_loras(Pipe(), [pick()], partition)
    assert child.apply_loras(Pipe(), [pick()], trained)[0]["total"] == 4


def test_lora_pairs_reads_the_file_through_diffusers_conversion(monkeypatch):
    state = {"transformer.norm_out.linear.lora_A.weight": 1, "transformer.norm_out.linear.lora_B.weight": 2}

    class Mixin:
        @staticmethod
        def lora_state_dict(path):
            return (state, None) if path == "tuple" else state

    lora_pipeline = types.ModuleType("diffusers.loaders.lora_pipeline")
    monkeypatch.setattr(lora_pipeline, "MiniMaxH3LoraLoaderMixin", Mixin, raising=False)
    monkeypatch.setitem(sys.modules, "diffusers.loaders.lora_pipeline", lora_pipeline)

    for path in ("tuple", "dict"):
        assert child.lora_pairs(path) == {"transformer.norm_out.linear": {"A.weight": 1, "B.weight": 2}}


def test_a_file_in_diffusers_names_without_a_partition_lands_on_the_transformer(monkeypatch):
    # diffusers passes a file already in its own names through unprefixed, as Viggle's Remake ships.
    state = {
        "proj_in.lora_A.weight": 1,
        "proj_in.lora_B.weight": 2,
        "transformer_ref.proj_out.lora_A.weight": 3,
        "transformer_ref.proj_out.lora_B.weight": 4,
    }

    class Mixin:
        @staticmethod
        def lora_state_dict(path):
            return state

    lora_pipeline = types.ModuleType("diffusers.loaders.lora_pipeline")
    monkeypatch.setattr(lora_pipeline, "MiniMaxH3LoraLoaderMixin", Mixin, raising=False)
    monkeypatch.setitem(sys.modules, "diffusers.loaders.lora_pipeline", lora_pipeline)

    assert child.lora_pairs("remake") == {
        "transformer.proj_in": {"A.weight": 1, "B.weight": 2},
        "transformer_ref.proj_out": {"A.weight": 3, "B.weight": 4},
    }


def test_a_file_that_cannot_be_read_is_refused_by_its_id_without_its_path(monkeypatch):
    # A private pick's path must not reach the error a caller sees.
    def unreadable(path):
        raise FileNotFoundError(f"[Errno 2] No such file or directory: '{path}'")

    monkeypatch.setattr(child, "lora_pairs", unreadable)
    with pytest.raises(child.Rejected) as refused:
        child.apply_loras(Pipe(), [pick(path="/private/old_film.safetensors")], "transformer")
    assert str(refused.value) == "LoRA old_film could not be read. No clip was made."
    assert refused.value.__cause__ is None
    assert refused.value.__suppress_context__


def test_a_file_replaced_at_the_same_path_is_read_again(monkeypatch, tmp_path):
    path = tmp_path / "old_film.safetensors"
    path.write_bytes(b"first")
    reads = []

    def read(file):
        reads.append(file)
        return pairs()

    monkeypatch.setattr(child, "lora_pairs", read)
    pipe = Pipe()
    child.apply_loras(pipe, [pick(path=str(path))], "transformer")
    child.apply_loras(pipe, [pick(path=str(path))], "transformer")
    assert len(reads) == 1

    path.write_bytes(b"retrained")
    child.apply_loras(pipe, [pick(path=str(path))], "transformer")
    assert len(reads) == 2
    assert len(pipe.transformer.norm_out.linear._forward_hooks) == 1


def test_a_full_precision_layer_takes_its_lora_in_full_precision():
    # H3 keeps proj_in and proj_out in float32, and Remake's file trains them in float32.
    assert child.lora_dtype(nn.Linear(4, 4).float()) == torch.float32
    assert child.lora_dtype(nn.Linear(4, 4).to(torch.bfloat16)) == torch.bfloat16
    assert child.lora_dtype(nn.Module()) == torch.bfloat16


class RunPipe(Pipe):
    """A pipe that records the LoRA hooks on its transformers when it runs."""

    def __init__(self):
        super().__init__()
        self.hooks_at_run = []
        # A warm child holds its encoder, so a run lands none.
        self.text_encoder = "resident encoder"

    def __call__(self, **arguments):
        from PIL import Image

        self.hooks_at_run.append(("pipe", hooks_on(self)))
        return {"videos": [[Image.new("RGB", (8, 8))]], "audio": [None], "sampling_rate": 48000}


def hooks_on(pipe) -> int:
    # During Remake both names point at one transformer, so each module counts once.
    modules = {
        id(module): module for name in ("transformer", "transformer_ref") for module in getattr(pipe, name).modules()
    }
    return sum(len(module._forward_hooks) for module in modules.values())


def clip_job(**fields) -> dict:
    job = {"prompt": "a fox", "width": 8, "height": 8, "frames": 1, "steps": 2, "forwards": 1, "seed": 1}
    return {**job, "include_audio": False, **fields}


PICTURE_JOB = {"references": [{"kind": "picture"}], "reference_edge": 8, "picture_edge": 8}


@pytest.fixture
def runnable(files, monkeypatch):
    monkeypatch.setattr(child, "encode", lambda frames, audio, rate: b"mp4")
    monkeypatch.setattr(child, "media_references", lambda pipe, listed, frames: [])
    monkeypatch.setattr(child, "set_reference_edge", lambda pipe, edge, pixels: None)
    monkeypatch.setattr(child, "set_picture_edge", lambda pipe, edge: None)
    files["old_film.safetensors"] = pairs()
    return RunPipe()


@pytest.mark.parametrize(
    "lora_job",
    [
        pytest.param(clip_job(loras=[pick()]), id="text"),
        # Remake swaps the FL2VA transformer into the picture slot and restores it after.
        pytest.param(clip_job(loras=[pick()], ref_transformer="fl2va", **PICTURE_JOB), id="remake"),
    ],
)
@pytest.mark.parametrize(
    ("entry", "follow"),
    [
        ("pipe", clip_job()),
        ("pipe", clip_job(**PICTURE_JOB)),
        ("extend", clip_job(source="clip", extend_frames=24)),
        ("score", clip_job(source="clip")),
    ],
    ids=["text", "pictures", "extend", "video_to_audio"],
)
def test_a_job_without_loras_runs_with_none_of_the_last_jobs_hooks(runnable, monkeypatch, lora_job, entry, follow):
    pipe = runnable
    for name in ("extend", "score"):
        # Each entry names itself, so a case shows the follow-up reached the run it names.
        monkeypatch.setattr(child, name, lambda pipe, job, name=name: pipe.hooks_at_run.append((name, hooks_on(pipe))))
    child.run(pipe, lora_job)
    assert pipe.hooks_at_run == [("pipe", 4)] and pipe.transformer_ref is not pipe.transformer

    child.run(pipe, follow)

    assert pipe.hooks_at_run == [("pipe", 4), (entry, 0)] and child.ADAPTERS["handles"] == []


def test_a_source_run_refuses_a_lora_before_it_touches_the_hooks(runnable):
    child.run(runnable, clip_job(loras=[pick()]))

    with pytest.raises(child.Rejected, match=r"^An H3 extend or video-to-audio run takes no LoRAs\.$"):
        child.run(runnable, clip_job(source="clip", loras=[pick()]))
    assert hooks_on(runnable) == 4
