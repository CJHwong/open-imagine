import os
from pathlib import Path

import pytest

from studio.l1_entities.model_asset import ModelAsset
from studio.l1_entities.model_configuration_error import ModelConfigurationError
from studio.l3_interface_adapters.gateways.language.cuda import construction, gemma_3_12b, qwen3_4b_instruct


class Config:
    def __init__(self, section):
        self._section = section

    def backend(self, backend_id):
        return self._section


@pytest.mark.parametrize(
    "module, backend_id, default_repo, vision",
    [
        (qwen3_4b_instruct, "qwen3_4b_instruct", "Qwen/Qwen3-4B-Instruct-2507", False),
        (gemma_3_12b, "gemma_3_12b", "google/gemma-3-12b-it", True),
    ],
)
def test_each_provider_names_the_cuda_engine_and_its_own_defaults(
    monkeypatch, module, backend_id, default_repo, vision
):
    monkeypatch.setattr(construction, "uv_launcher", lambda: "/bin/uv")
    factory = getattr(module, "qwen3_4b_language_model" if backend_id.startswith("qwen") else "gemma3_language_model")

    gateway = factory(Config({}))

    assert module.PROVIDER.backend_id == backend_id
    assert module.PROVIDER.kind == "language"
    assert module.PROVIDER.engine == "cuda"
    assert gateway.capabilities().engine == "cuda"
    command = gateway._child._command
    assert command[:5] == ["/bin/uv", "run", "--python", "3.12", "--script"]
    tail = ["--model", default_repo, "--vision"] if vision else ["--model", default_repo]
    assert command[-len(tail) :] == tail
    assert ("--vision" in command) is vision
    # A run child reads the local snapshot; only the prepare child may download.
    assert "--allow-download" not in command
    assert gateway._prepare_child._command == [*command, "--allow-download"]


@pytest.mark.parametrize(
    "module, factory_name",
    [
        (qwen3_4b_instruct, "qwen3_4b_language_model"),
        (gemma_3_12b, "gemma3_language_model"),
    ],
)
def test_a_section_overrides_the_repo_and_the_answer_budget(monkeypatch, module, factory_name):
    monkeypatch.setattr(construction, "uv_launcher", lambda: "/bin/uv")

    gateway = getattr(module, factory_name)(Config({"repo": "~/weights", "max_tokens": 640}))

    assert gateway._repo == "~/weights"
    assert gateway.capabilities().max_output_tokens == 640
    command = gateway._child._command
    start = command.index("--model")
    assert command[start + 1] == "~/weights"


def test_the_text_model_reads_no_pictures_and_the_vision_model_reads_four():
    assert not qwen3_4b_instruct.CAPABILITIES.reads_images
    assert qwen3_4b_instruct.CAPABILITIES.max_images == 0
    assert gemma_3_12b.CAPABILITIES.reads_images
    assert gemma_3_12b.CAPABILITIES.max_images == 4


@pytest.mark.parametrize(
    "module, backend_id, default_repo",
    [
        (qwen3_4b_instruct, "qwen3_4b_instruct", "Qwen/Qwen3-4B-Instruct-2507"),
        (gemma_3_12b, "gemma_3_12b", "google/gemma-3-12b-it"),
    ],
)
def test_the_weights_are_a_hub_asset_or_a_local_folder(module, backend_id, default_repo):
    assets = module.PROVIDER.storage_assets
    assert assets is not None

    assert assets(Config({})) == (ModelAsset("Weights", default_repo, source="hub"),)
    assert assets(Config({"repo": "/weights/model"})) == (ModelAsset("Weights", "/weights/model"),)


@pytest.mark.parametrize(
    "module, backend_id, default_repo",
    [
        (qwen3_4b_instruct, "qwen3_4b_instruct", "Qwen/Qwen3-4B-Instruct-2507"),
        (gemma_3_12b, "gemma_3_12b", "google/gemma-3-12b-it"),
    ],
)
def test_only_the_default_repo_keeps_the_declared_budget_and_credit(module, backend_id, default_repo):
    assert module.PROVIDER.resident_gib_for_config is not None
    assert module.PROVIDER.resident_credit_gib_for_config is not None
    assert module.PROVIDER.resident_gib_for_config(Config({})) == module.RESIDENT_GIB
    assert module.PROVIDER.resident_gib_for_config(Config({"repo": default_repo})) == module.RESIDENT_GIB
    assert module.PROVIDER.resident_gib_for_config(Config({"repo": "/weights/model"})) is None
    assert module.PROVIDER.resident_credit_gib_for_config(Config({})) == module.RESIDENT_CREDIT_GIB
    assert module.PROVIDER.resident_credit_gib_for_config(Config({"repo": "/weights/model"})) is None


def test_the_unmeasured_gemma_credit_is_only_the_weights():
    """No CUDA run measured Gemma's idle peak, so the credit cannot exceed the weights."""
    assert gemma_3_12b.RESIDENT_CREDIT_GIB == 22.7
    assert gemma_3_12b.RESIDENT_CREDIT_GIB < gemma_3_12b.RESIDENT_GIB


def test_each_provider_declares_the_one_child_environment():
    for provider in (qwen3_4b_instruct.PROVIDER, gemma_3_12b.PROVIDER):
        assert provider.environments is not None
        assets = provider.environments(Config({}))  # ty: ignore[invalid-argument-type]
        assert [(asset.label, Path(asset.location).name, asset.python) for asset in assets] == [
            ("Engine", "language_cuda_child.py", "3.12")
        ]


def test_a_host_without_uv_gets_a_named_refusal(monkeypatch):
    monkeypatch.setattr(construction.shutil, "which", lambda name: None)
    monkeypatch.delenv("UV", raising=False)

    with pytest.raises(ModelConfigurationError, match="needs uv on PATH"):
        construction.language_child_command("owner/model", vision=False)


def test_uv_from_the_parent_wins_over_path(monkeypatch):
    monkeypatch.setenv("UV", "/parent/uv")
    monkeypatch.setattr(construction.shutil, "which", lambda name: "/path/uv")

    assert construction.language_child_command("owner/model", vision=True)[:3] == [
        "/parent/uv",
        "run",
        "--python",
    ]


def test_a_local_repo_is_not_mistaken_for_a_hub_id():
    assert not construction.is_hub_repository(os.path.expanduser("~/weights"))
    assert construction.is_hub_repository("owner/model")
