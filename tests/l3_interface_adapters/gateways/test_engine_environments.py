"""Each model declares the uv environments its run starts, so readiness can see them."""

from pathlib import Path

import pytest

import studio
from studio.l3_interface_adapters.gateways.model_catalog.registry import BUILTIN_PROVIDERS

STUDIO = Path(studio.__file__).parent
RUNS_ON_312 = {"cuda"}


class Config:
    def __init__(self, sections=None):
        self._sections = sections or {}

    def backend(self, name):
        return dict(self._sections.get(name, {}))


EVERYTHING_ON = Config(
    {
        "minimax_h3_image": {"rewrite_model": "MiniMaxAI/MiniMax-H3-Image-PE", "rewrite_model_dir": "~/pe"},
    }
)
DECLARING = [provider for provider in BUILTIN_PROVIDERS if provider.environments is not None]


def declared(provider, config=EVERYTHING_ON):
    assert provider.environments is not None
    return provider.environments(config)


@pytest.mark.parametrize("provider", DECLARING, ids=lambda provider: f"{provider.backend_id}-{provider.engine}")
def test_each_declared_environment_is_a_script_with_a_header_and_the_run_s_python(provider):
    for asset in declared(provider):
        script = Path(asset.location)
        assert asset.kind == "environment"
        assert "# /// script\n" in script.read_text(), script
        # The CUDA children run on the Python their wheels are built for. AuK's child names
        # no Python, so uv picks it, and the check has to ask for the same.
        expected = "3.12" if provider.engine in RUNS_ON_312 and script.name != "auk_cuda_child.py" else ""
        assert asset.python == expected, script.name


def test_every_engine_script_belongs_to_a_model():
    scripts = {path.resolve() for path in STUDIO.rglob("*.py") if "\n# /// script\n" in f"\n{path.read_text()}"}
    covered = {Path(asset.location).resolve() for provider in DECLARING for asset in declared(provider)}

    assert scripts - covered == set()


def by_id(backend_id, engine):
    return next(p for p in DECLARING if p.backend_id == backend_id and p.engine == engine)


@pytest.mark.parametrize("engine", ["cuda", "mlx"])
def test_the_h3_image_rewriter_environment_follows_its_setting(engine):
    labels = [asset.label for asset in declared(by_id("minimax_h3_image", engine), Config())]

    assert labels == ["Engine"]
    assert [asset.label for asset in declared(by_id("minimax_h3_image", engine))] == ["Engine", "Rewriter engine"]


def test_an_installed_ltx_engine_leaves_only_the_enhancer():
    installed = Config({"mlx_video": {"cli_path": "/opt/ltx/bin/ltx-2-mlx"}})

    for backend_id in ("ltx_2_3", "ltx_2_5"):
        provider = by_id(backend_id, "mlx")
        assert [Path(a.location).name for a in declared(provider, installed)] == ["mlx_prompt_enhancement_child.py"]
        assert [Path(a.location).name for a in declared(provider, Config())] == [
            "ltx_engine.py",
            "mlx_prompt_enhancement_child.py",
        ]


def test_a_configured_child_script_or_python_changes_what_drama_and_auk_declare():
    drama = by_id("drama_3", "mlx")
    assert declared(drama, Config({"drama_3": {"python_path": "/venv/bin/python"}})) == ()
    assert declared(drama, Config({"drama_3": {"child_script": "/s/drama.py"}}))[0].location == "/s/drama.py"

    auk = by_id("auk_flash", "mlx")
    assert declared(auk, Config({"auk": {"child_script": "/s/auk.py"}}))[0].location == "/s/auk.py"
    assert declared(auk, Config({"auk_flash": {"child_script": "/s/flash.py"}}))[0].location == "/s/flash.py"
