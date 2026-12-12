"""Providers declare only their own configured assets, including hidden models."""

from types import SimpleNamespace

from studio.l3_interface_adapters.gateways.model_catalog.registry import BUILTIN_PROVIDERS as ALL_PROVIDERS
from studio.l3_interface_adapters.gateways.model_catalog.storage_definitions import storage_definitions
from studio.l3_interface_adapters.gateways.model_configuration.storage_assets import configured_asset, runtime_asset
from studio.l3_interface_adapters.gateways.video.mlx.ltx_2_3.storage_assets import storage_assets

# The page lists and stores the generation models. A language model serves the Prompt
# Assistant's API and declares neither a page description nor storage in this version.
BUILTIN_PROVIDERS = tuple(provider for provider in ALL_PROVIDERS if provider.kind != "language")


def config(sections):
    return SimpleNamespace(backend=lambda name: sections.get(name, {}))


def test_configured_defaults_and_runtime():
    empty = config({})
    assert configured_asset(empty, "model", "path", "Weights") == ()
    assert configured_asset(empty, "model", "path", "Weights", "/weights")[0].location == "/weights"
    assert runtime_asset(empty, "model") == ()
    full = config({"model": {"python_path": "/runtime/bin/python"}})
    assert runtime_asset(full, "model")[0].location == "/runtime"


def test_every_builtin_declares_storage_without_loading_an_engine():
    settings = {
        name: {
            "model_dir": "/weights/" + name,
            "engine_dir": "/engines/" + name,
            "python_path": "/engines/" + name + "/bin/python",
            "lora_path": "/weights/distill",
            "vae_dir": "/weights/vae",
            "transcription_cache_dir": "/weights/transcription",
            "model_ltx25": "/weights/ltx25",
            "model_ltx23": "org/checkpoint",
        }
        for name in (
            "qwen_image_2_1_turbo",
            "flux_2_klein",
            "flux_3_klein",
            "krea_2",
            "minimax_h3_image",
            "viggle_turbo",
            "yue_2",
            "drama_3",
            "minimax_h3",
            "mlx_video",
        )
    }
    for provider in BUILTIN_PROVIDERS:
        assert provider.storage_assets is not None
        provider.storage_assets(config({}))
        assert provider.storage_assets(config(settings))
    assert storage_assets(config({"mlx_video": {"model_ltx23": "~/weights"}}))[0].source == "directory"
    assert storage_assets(config({"mlx_video": {"model_ltx23": "custom/repo"}}))[0].location == "custom/repo"


def test_installed_checkpoint_paths_are_protected_without_importing_plugins():
    plugins = SimpleNamespace(ids=lambda kind: ("custom",) if kind == "image" else ())
    providers = [
        SimpleNamespace(
            backend_id="builtin", storage_name="", kind="image", storage_assets=lambda cfg: (), ready_assets=None
        ),
        SimpleNamespace(storage_assets=None),
    ]
    definitions = storage_definitions(providers, plugins, config({"custom": {"model_dir": "/weights", "pack_dir": ""}}))
    assert definitions[0] == ("builtin", "builtin", "image", ())
    assert definitions[1][3][0].kind == "protected"


def test_configured_lora_paths_are_protected_without_parsing_engine_options():
    from studio.l3_interface_adapters.gateways.model_catalog.storage_definitions import protected_model_paths

    providers = [SimpleNamespace(backend_id="a"), SimpleNamespace(backend_id="b")]
    plugins = SimpleNamespace(ids=lambda kind: ("plugin",) if kind == "image" else ())
    settings = config(
        {
            "a": {"loras": [{"path": "/user/lora"}, {"path": ""}, {"path": 1}, {}, 42]},
            "b": {"loras": "invalid"},
            "plugin": {"loras": [{"path": "/user/custom"}]},
        }
    )
    assert protected_model_paths(providers, plugins, settings) == ("/user/lora", "/user/custom")


def test_a_pack_a_prepare_builds_is_listed_and_removable_with_its_model():
    """The storage list showed two rows named YuE2 at the same size: the NVFP4 entry was named
    like the bf16 one, and neither row counted a pack, so the 1.8 GB YuE2 pack and the 59 GB H3
    pack were missing from the list and could not be removed from it."""
    import os

    rows = {
        model_id: (name, assets)
        for model_id, name, _, assets in storage_definitions(
            BUILTIN_PROVIDERS, SimpleNamespace(ids=lambda kind: ()), config({})
        )
    }
    roots = {os.path.expanduser(root) for provider in BUILTIN_PROVIDERS for root in provider.storage_roots}

    assert rows["yue_2"][0] == "YuE2" and rows["yue_2_nvfp4"][0] == "YuE2 NVFP4"
    # A row reads as the picker does.
    assert rows["minimax_h3_image"][0] == "MiniMax H3-Image"
    for model_id, folder in (
        ("yue_2_nvfp4", "~/.cache/open-imagine/yue2-nvfp4"),
        ("minimax_h3_image", "~/.cache/open-imagine/h3-pack"),
    ):
        packs = [asset for asset in rows[model_id][1] if asset.kind == "pack"]
        assert [asset.location for asset in packs] == [
            os.path.join(os.path.expanduser(folder), asset.location.rsplit("/", 1)[-1]) for asset in packs
        ] and packs
        assert os.path.expanduser(folder) in roots
    # The bf16 entry reads no pack, so its row keeps only the shared downloads.
    assert {asset.kind for asset in rows["yue_2"][1]} == {"weights"}


def labelled(assets):
    return [(asset.label, asset.location, asset.source) for asset in assets]


GEMMA = ("Rewriter", "mlx-community/gemma-3-12b-it-4bit", "hub")


def test_ltx_on_mlx_declares_the_gemma_its_rewrite_and_enhanced_clips_read():
    from studio.l3_interface_adapters.gateways.video.mlx.ltx_2_5.storage_assets import storage_assets as ltx25

    assert labelled(ltx25(config({"mlx_video": {"model_ltx25": "/weights/ltx25"}}))) == [
        ("Weights", "/weights/ltx25", "directory"),
        GEMMA,
    ]
    assert labelled(ltx25(config({}))) == [GEMMA]
    assert storage_assets(config({})) == ()
    assert labelled(storage_assets(config({"mlx_video": {"model_ltx23": "~/weights"}}))) == [
        ("Weights", "~/weights", "directory"),
        GEMMA,
    ]
    assert labelled(storage_assets(config({"mlx_video": {"model_ltx23": "custom/repo"}}))) == [
        ("Weights", "custom/repo", "hub"),
        GEMMA,
    ]


def test_h3_image_on_mlx_declares_a_named_enhancer_pack():
    from studio.l3_interface_adapters.gateways.image.mlx.minimax_h3_image.storage_assets import (
        storage_assets as h3_image,
    )

    assert labelled(h3_image(config({"minimax_h3_image": {"model_dir": "/w"}}))) == [("Weights", "/w", "directory")]
    assert labelled(h3_image(config({"minimax_h3_image": {"model_dir": "/w", "rewrite_model_dir": "/pe"}}))) == [
        ("Weights", "/w", "directory"),
        ("Rewriter", "/pe", "directory"),
    ]


def test_h3_image_on_cuda_declares_a_named_enhancer_from_the_hub_or_a_folder():
    from studio.l3_interface_adapters.gateways.image.cuda.minimax_h3_image.storage_assets import (
        storage_assets as h3_image,
    )

    model = ("Weights", "MiniMaxAI/MiniMax-H3-Image", "hub")
    assert labelled(h3_image(config({}))) == [model]
    assert labelled(h3_image(config({"minimax_h3_image": {"rewrite_model": "MiniMaxAI/MiniMax-H3-Image-PE"}}))) == [
        model,
        ("Rewriter", "MiniMaxAI/MiniMax-H3-Image-PE", "hub"),
    ]
    assert labelled(h3_image(config({"minimax_h3_image": {"rewrite_model": "/models/pe"}}))) == [
        model,
        ("Rewriter", "/models/pe", "directory"),
    ]


def test_ltx_on_cuda_declares_every_edit_adapter_and_the_upsampler_at_their_pins():
    from studio.l3_interface_adapters.gateways.video.cuda.ltx_2_5.layout import UPSAMPLER_REVISION
    from studio.l3_interface_adapters.gateways.video.cuda.ltx_2_5.ltx25_cuda_child import EDIT_EFFECTS
    from studio.l3_interface_adapters.gateways.video.cuda.ltx_2_5.storage_assets import storage_assets as ltx25

    assets = ltx25(config({}))

    assert (assets[0].location, assets[0].revision) == (
        "Lightricks/LTX-2.5-Diffusers",
        "4791a1100e0cf97f7ed5c55c12dd71dce13f9dd3",
    )
    adapters = assets[1:-1]
    assert [(asset.label, asset.revision) for asset in adapters] == [
        (label, revision) for _, _, revision, label in EDIT_EFFECTS.values()
    ]
    assert len(adapters) == 8
    assert adapters[0].location == "Lightricks/LTX-2.5-22b-IC-LoRA-Day-To-Night"
    assert adapters[0].required == ("ltx-2.5-22b-ic-lora-day-to-night-0.9.safetensors",)
    upscale = next(asset for asset in adapters if asset.label == "Upscale 2x")
    assert upscale.required == ("ltx-2.5-22b-ic-lora-pixel-spatial-upscaler-x2-1.0.safetensors",)
    upsampler = assets[-1]
    assert (upsampler.location, upsampler.required, upsampler.revision) == (
        "Lightricks/LTX-2.5-Diffusers",
        ("latent_upsampler/config.json",),
        UPSAMPLER_REVISION,
    )
    assert ltx25(config({"ltx_2_5": {"model": "org/ltx"}}))[0].location == "org/ltx"


def test_yue2_on_cuda_declares_the_transcriber_at_its_pins():
    from studio.l3_interface_adapters.gateways.music.cuda.yue_2.storage_assets import storage_assets as yue2

    assets = yue2(config({}))

    assert [(asset.label, asset.location, asset.required, asset.revision) for asset in assets] == [
        ("Weights", "m-a-p/YuE2-3B", (), ""),
        ("Transcription", "m-a-p/SheetSage2", ("config.json",), "eab522a8168e8b8b8c4856bf8609cd86198f01fe"),
        (
            "Transcription encoder",
            "m-a-p/MERT-v2-FullSong",
            ("config.json",),
            "d8ba1c745e733b3908ce6ad16ebeb17ac7600a42",
        ),
    ]


def test_a_configured_ltx_mirror_still_waits_for_the_official_upsampler():
    """Layout to Render reads the official repository whatever model is configured, so readiness
    looks there and not in the mirror, which may not hold that revision."""
    from studio.l3_interface_adapters.gateways.video.cuda.ltx_2_5.storage_assets import storage_assets as ltx25

    assets = ltx25(config({"ltx_2_5": {"model": "mirror/ltx"}}))

    assert assets[0].location == "mirror/ltx"
    assert assets[-1].location == "Lightricks/LTX-2.5-Diffusers"


def test_ltx23_reads_a_folder_by_the_rule_the_runner_fetches_by():
    from studio.l3_interface_adapters.gateways.video.mlx.ltx_2_3.storage_assets import storage_assets

    for folder in ("models/ltx23/q8", "relative/deep/path"):
        assert storage_assets(config({"mlx_video": {"model_ltx23": folder}}))[0].source == "directory"


def test_ltx23_requires_every_file_its_prepare_fetches(tmp_path):
    """A snapshot with the small files but not the 20.6 GB transformer is not a model."""
    from studio.l3_interface_adapters.gateways.video.mlx.ltx_2_3.storage_assets import HUB_FILES, storage_assets
    from studio.l4_frameworks_and_drivers.model_readiness_gateway import FileModelReadinessGateway

    weights = storage_assets(config({"mlx_video": {"model_ltx23": "dgrauet/ltx-2.3-mlx-q8"}}))[0]
    assert weights.required == HUB_FILES
    assert "transformer-distilled-1.1.safetensors" in HUB_FILES
    assert "transformer-distilled.safetensors" not in HUB_FILES

    snapshot = tmp_path / "hub" / "models--dgrauet--ltx-2.3-mlx-q8" / "snapshots" / "abc"
    snapshot.mkdir(parents=True)
    small = [name for name in HUB_FILES if "transformer" not in name]
    for name in [*small, "config.json"]:
        (snapshot / name.replace("*", "config")).write_bytes(b"x")
    readiness = FileModelReadinessGateway({"ltx_2_3": (weights,)}, tmp_path / "hub")
    assert readiness.readiness("ltx_2_3").missing == ("Weights",)
    for name in HUB_FILES:
        if "transformer" in name:
            (snapshot / name).write_bytes(b"x")
    assert readiness.readiness("ltx_2_3").missing == ()


def test_ltx25_reads_a_pack_folder_present_only_with_every_file_its_prepare_fetches(tmp_path):
    """A download cut short leaves the folder with a file out. Read as present, the page
    never prepares it, and the run fails on the file it cannot open."""
    from studio.l3_interface_adapters.gateways.video.mlx.ltx_2_5.storage_assets import PACK, storage_assets
    from studio.l4_frameworks_and_drivers.model_readiness_gateway import FileModelReadinessGateway

    folder = tmp_path / "ltx-2.5-q8"
    weights = storage_assets(config({"mlx_video": {"model_ltx25": str(folder)}}))[0]
    assert weights.required == PACK.required
    # A pack without transformer-dev runs a text-only clip, so it reads present without it.
    assert "transformer-dev.safetensors" in PACK.files
    assert "transformer-dev.safetensors" not in PACK.required
    folder.mkdir()
    for name in PACK.required[:-1]:
        (folder / name).write_bytes(b"x")
    readiness = FileModelReadinessGateway({"ltx_2_5": (weights,)}, tmp_path / "hub")
    assert readiness.readiness("ltx_2_5").missing == ("Weights",)
    (folder / PACK.required[-1]).write_bytes(b"x")
    assert readiness.readiness("ltx_2_5").missing == ()
