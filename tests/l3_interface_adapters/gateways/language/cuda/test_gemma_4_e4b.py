from pathlib import Path

import pytest

from studio.l1_entities.model_asset import ModelAsset
from studio.l3_interface_adapters.gateways.language.cuda import (
    construction,
    gemma_4_e4b,
)


class Config:
    def __init__(self, section):
        self._section = section

    def backend(self, backend_id):
        return self._section

    def required(self, backend_id, key):
        return None


def test_gemma_4_e4b_wires_the_cuda_engine_with_vision_and_thoughts(monkeypatch):
    monkeypatch.setattr(construction, "uv_launcher", lambda: "/bin/uv")

    gateway = gemma_4_e4b.gemma4_e4b_language_model(Config({}))

    assert gemma_4_e4b.PROVIDER.backend_id == "gemma_4_e4b"
    assert gemma_4_e4b.PROVIDER.kind == "language"
    assert gemma_4_e4b.PROVIDER.engine == "cuda"
    assert gateway.capabilities().engine == "cuda"
    command = gateway._child._command
    assert command[:5] == ["/bin/uv", "run", "--python", "3.12", "--script"]
    assert command[-4:] == ["--model", "google/gemma-4-E4B-it", "--vision", "--thoughts"]
    # A run child reads the local snapshot; only the prepare child may download.
    assert "--allow-download" not in command
    assert gateway._prepare_child is not None
    assert gateway._prepare_child._command == [*command, "--allow-download"]


def test_a_section_overrides_the_repo_and_the_answer_budget(monkeypatch):
    monkeypatch.setattr(construction, "uv_launcher", lambda: "/bin/uv")

    gateway = gemma_4_e4b.gemma4_e4b_language_model(Config({"repo": "~/weights", "max_tokens": 640}))

    assert gateway._repo == "~/weights"
    assert gateway.capabilities().max_output_tokens == 640
    command = gateway._child._command
    assert command[command.index("--model") + 1] == "~/weights"


def test_the_provider_reads_nine_pictures_at_bf16_on_cuda():
    capabilities = gemma_4_e4b.CAPABILITIES

    assert capabilities.reads_images
    assert capabilities.max_images == 9
    assert capabilities.inputs == ("text", "image")
    assert capabilities.engine == "cuda"
    assert capabilities.max_output_tokens == 1_536
    assert gemma_4_e4b.SAMPLING == {"temperature": 1.0, "top_p": 0.95, "top_k": 64}


def test_the_weights_are_a_hub_asset_or_a_local_folder():
    assets = gemma_4_e4b.PROVIDER.storage_assets
    assert assets is not None

    assert assets(Config({})) == (ModelAsset("Weights", "google/gemma-4-E4B-it", source="hub"),)
    assert assets(Config({"repo": "/weights/model"})) == (ModelAsset("Weights", "/weights/model"),)


@pytest.mark.parametrize(
    "settings, expected",
    [
        pytest.param({}, (20.0, 14.9), id="implicit-default"),
        pytest.param({"repo": "google/gemma-4-E4B-it"}, (20.0, 14.9), id="explicit-default"),
        pytest.param({"repo": "/weights/model"}, (None, None), id="overridden-repo"),
    ],
)
def test_only_the_default_repo_keeps_the_budget_and_the_weight_credit(settings, expected):
    provider = gemma_4_e4b.PROVIDER
    assert provider.resident_gib_for_config is not None
    assert provider.resident_credit_gib_for_config is not None
    config = Config(settings)

    assert (
        provider.resident_gib_for_config(config),
        provider.resident_credit_gib_for_config(config),
    ) == expected


def test_the_unmeasured_idle_figure_is_a_budget_and_the_credit_is_only_the_weights():
    """No CUDA run measured E4B's idle peak, so the credit cannot exceed the weights."""
    assert gemma_4_e4b.RESIDENT_CREDIT_GIB == 14.9
    assert gemma_4_e4b.RESIDENT_CREDIT_GIB < gemma_4_e4b.RESIDENT_GIB


def test_the_provider_declares_the_one_child_environment():
    provider = gemma_4_e4b.PROVIDER
    assert provider.environments is not None
    assets = provider.environments(Config({}))
    assert [(asset.label, Path(asset.location).name, asset.python) for asset in assets] == [
        ("Engine", "language_cuda_child.py", "3.12")
    ]


def test_only_a_thought_model_takes_the_thoughts_flag(monkeypatch):
    monkeypatch.setattr(construction, "uv_launcher", lambda: "/bin/uv")

    plain = construction.language_child_command("owner/model", vision=True)
    thinking = construction.language_child_command("owner/model", vision=True, thoughts=True)

    assert plain[-3:] == ["--model", "owner/model", "--vision"]
    assert "--thoughts" not in plain
    assert thinking == [*plain, "--thoughts"]


def test_the_config_table_names_its_two_keys():
    assert gemma_4_e4b.PROVIDER.settings == (("gemma_4_e4b", frozenset({"repo", "max_tokens"})),)
