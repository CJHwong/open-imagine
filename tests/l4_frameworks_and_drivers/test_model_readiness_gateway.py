import json

from studio.l1_entities.model_asset import ModelAsset
from studio.l1_entities.model_readiness import MISSING, READY, ModelReadiness
from studio.l4_frameworks_and_drivers.model_readiness_gateway import (
    STALE,
    UNFINISHED,
    FileModelReadinessGateway,
    model_bundles,
)


def hub_repo(cache, repository, size):
    folder = cache / f"models--{repository.replace('/', '--')}"
    (folder / "blobs").mkdir(parents=True)
    (folder / "blobs" / "abc").write_bytes(b"x" * size)
    snapshot = folder / "snapshots" / "rev"
    snapshot.mkdir(parents=True)
    (snapshot / "model.safetensors").symlink_to(folder / "blobs" / "abc")


def gateway(tmp_path, bundles):
    return FileModelReadinessGateway(bundles, tmp_path / "hub")


def test_a_model_carries_the_setup_its_provider_declares(tmp_path):
    readiness = FileModelReadinessGateway(
        {"h3": (ModelAsset("Weights", str(tmp_path / "absent")),)}, tmp_path / "hub", setups={"h3": "Install it."}
    )

    assert readiness.readiness("h3") == ModelReadiness("h3", MISSING, missing=("Weights",), setup="Install it.")
    assert readiness.readiness("other").setup == ""


def test_a_model_that_declares_nothing_is_ready(tmp_path):
    assert gateway(tmp_path, {}).readiness("plugin") == ModelReadiness("plugin", READY)


def test_a_model_whose_files_are_all_present_is_ready_with_no_prepare(tmp_path):
    hub_repo(tmp_path / "hub", "me/model", 5)
    pack = tmp_path / "pack"
    pack.mkdir()
    (pack / "pack.json").write_text("{}")
    bundles = {
        "h3": (
            ModelAsset("Weights", "me/model", source="hub"),
            ModelAsset("Pack", str(pack), "pack"),
            ModelAsset("Runtime", str(tmp_path / "nowhere"), "runtime"),
        )
    }

    assert gateway(tmp_path, bundles).readiness("h3") == ModelReadiness("h3", READY, 7)


def test_a_missing_file_makes_the_model_missing_and_names_it(tmp_path):
    folder = tmp_path / "weights"
    folder.mkdir()
    (folder / "a").write_bytes(b"xyz")
    bundles = {"mlx": (ModelAsset("Weights", str(folder)), ModelAsset("Encoder", str(tmp_path / "e")))}

    assert gateway(tmp_path, bundles).readiness("mlx") == ModelReadiness("mlx", MISSING, 3, ("Encoder",))


def test_a_folder_that_lacks_a_file_counts_what_a_download_wrote_so_far(tmp_path):
    folder = tmp_path / "weights"
    folder.mkdir()
    (folder / "part-1").write_bytes(b"xyz")
    bundles = {"h3": (ModelAsset("Weights", str(folder), required=("part-1", "part-2")),)}

    assert gateway(tmp_path, bundles).readiness("h3") == ModelReadiness("h3", MISSING, 3, ("Weights",))


def test_a_single_file_counts_its_own_size(tmp_path):
    (tmp_path / "lora.safetensors").write_bytes(b"12345")
    bundles = {"a": (ModelAsset("Adapter", str(tmp_path / "lora.safetensors")),)}

    assert gateway(tmp_path, bundles).readiness("a") == ModelReadiness("a", READY, 5)


def test_a_pack_without_its_manifest_is_missing(tmp_path):
    pack = tmp_path / "pack"
    pack.mkdir()
    (pack / "transformer.safetensors").write_bytes(b"half written")

    assert gateway(tmp_path, {"h3": (ModelAsset("Pack", str(pack), "pack"),)}).readiness("h3").missing == ("Pack",)


VERSIONS = {"torch": "2.15.0+cu132", "torchao": "0.18.0"}
WANTED = {"format": 1, "versions": VERSIONS, "source": "abc"}


def pack_with(tmp_path, manifest):
    pack = tmp_path / "pack"
    pack.mkdir(parents=True)
    (pack / "pack.json").write_text(manifest if isinstance(manifest, str) else json.dumps(manifest))
    (pack / "weights.safetensors").write_bytes(b"x" * 10)
    return ModelAsset("Pack", str(pack), "pack", expected=lambda: WANTED)


def test_a_pack_whose_manifest_holds_what_the_engine_checks_is_ready(tmp_path):
    asset = pack_with(tmp_path, {**WANTED, "files": {"weights.safetensors": 10}})

    readiness = gateway(tmp_path, {"h3": (asset,)}).readiness("h3")

    assert readiness.ready and readiness.missing == ()


def test_a_pack_from_another_torch_is_missing_and_says_which_version(tmp_path):
    asset = pack_with(tmp_path, {**WANTED, "versions": {"torch": "2.14.1+cu130", "torchao": "0.18.0"}})

    readiness = gateway(tmp_path, {"h3": (asset,)}).readiness("h3")

    assert readiness.state == MISSING
    assert readiness.missing == ("Pack out of date (versions.torch is 2.14.1+cu130, this build needs 2.15.0+cu132)",)
    # The files are still on disk, and the page says how much a prepare replaces.
    assert readiness.bytes_on_disk > 0


def test_a_pack_from_another_snapshot_names_the_field(tmp_path):
    asset = pack_with(tmp_path, {**WANTED, "source": "old"})

    assert gateway(tmp_path, {"h3": (asset,)}).readiness("h3").missing == (
        "Pack out of date (source is old, this build needs abc)",
    )


def test_a_nested_field_with_an_extra_entry_still_differs_and_is_named_whole(tmp_path):
    versions = {**VERSIONS, "mslk": "1.4.0"}
    asset = pack_with(tmp_path, {**WANTED, "versions": versions})

    assert gateway(tmp_path, {"h3": (asset,)}).readiness("h3").missing == (
        f"Pack out of date (versions is {versions}, this build needs {VERSIONS})",
    )


def test_a_pack_manifest_that_cannot_be_read_or_is_not_a_manifest_is_missing(tmp_path):
    unreadable = gateway(tmp_path / "a", {"h3": (pack_with(tmp_path / "a", "{half"),)}).readiness("h3")
    listed = gateway(tmp_path / "b", {"h3": (pack_with(tmp_path / "b", "[]"),)}).readiness("h3")

    assert unreadable.missing == ("Pack out of date (its pack.json cannot be read)",)
    assert listed.missing == ("Pack out of date (its pack.json is not a manifest)",)


def test_a_link_inside_a_folder_is_not_counted_twice(tmp_path):
    folder = tmp_path / "weights"
    folder.mkdir()
    (folder / "a").write_bytes(b"xyz")
    (folder / "b").symlink_to(folder / "a")

    assert gateway(tmp_path, {"mlx": (ModelAsset("Weights", str(folder)),)}).readiness("mlx").bytes_on_disk == 3


def test_a_hub_entry_whose_blobs_link_into_a_shared_store_counts_the_linked_files(tmp_path):
    """A deduplicating cache keeps each blob once under `hub/blobs/<xx>/` and links the repo's
    blobs to it. Skipping links read Drama-3's 39 GB as 0.0 GiB on both Macs."""
    hub = tmp_path / "hub"
    hub_repo(hub, "me/model", 2)
    shared = hub / "blobs" / "7c"
    shared.mkdir(parents=True)
    (shared / "big").write_bytes(b"x" * 40)
    blob = hub / "models--me--model" / "blobs" / "def"
    blob.symlink_to(shared / "big")
    (hub / "models--me--model" / "snapshots" / "rev" / "codec.safetensors").symlink_to(blob)
    (hub / "models--me--model" / "blobs" / "broken").symlink_to(shared / "gone")

    readiness = gateway(tmp_path, {"a": (ModelAsset("Weights", "me/model", source="hub"),)}).readiness("a")

    assert readiness.bytes_on_disk == 42


def test_an_empty_folder_or_an_empty_hub_entry_is_not_present(tmp_path):
    (tmp_path / "empty").mkdir()
    (tmp_path / "hub" / "models--me--model" / "snapshots").mkdir(parents=True)
    bundles = {"a": (ModelAsset("Weights", str(tmp_path / "empty")), ModelAsset("Hub", "me/model", source="hub"))}

    assert gateway(tmp_path, bundles).readiness("a").missing == ("Weights", "Hub")


def test_a_pack_a_run_found_out_of_date_is_missing_until_a_prepare(tmp_path):
    readiness = gateway(tmp_path, {})

    readiness.mark_unprepared("h3")
    assert readiness.readiness("h3") == ModelReadiness("h3", MISSING, 0, (STALE,))

    readiness.mark_prepared("h3")
    assert readiness.readiness("h3").ready


class Config:
    def __init__(self, sections):
        self._sections = sections

    def backend(self, backend_id):
        return dict(self._sections.get(backend_id, {}))


class Provider:
    def __init__(self, backend_id, assets=None, built=None, environments=None):
        self.backend_id = backend_id
        self.storage_assets = assets
        self.ready_assets = built
        self.environments = environments


def test_a_bundle_holds_the_declared_downloads_and_what_a_prepare_builds():
    weights = (ModelAsset("Weights", "me/model", source="hub"),)
    pack = (ModelAsset("Pack", "/packs/me--model", "pack"),)
    engine = (ModelAsset("Engine", "/s/child.py", "environment", python="3.12"),)
    providers = [
        Provider("a", lambda config: weights, lambda config: pack, lambda config: engine),
        Provider("plugin"),
        Provider("hidden", lambda config: weights),
    ]

    bundles = model_bundles(providers, Config({}), {"a", "plugin"})

    assert bundles == {"a": (*weights, *pack, *engine), "plugin": ()}


def test_a_snapshot_link_to_a_removed_blob_makes_the_model_missing(tmp_path):
    cache = tmp_path / "hub"
    hub_repo(cache, "me/model", 5)
    (cache / "models--me--model" / "blobs" / "abc").unlink()
    bundles = {"a": (ModelAsset("Weights", "me/model", source="hub"),)}

    assert gateway(tmp_path, bundles).readiness("a") == ModelReadiness("a", MISSING, 0, ("Weights",))


def test_a_snapshot_with_no_files_is_missing(tmp_path):
    repository = tmp_path / "hub" / "models--me--model"
    (repository / "blobs").mkdir(parents=True)
    (repository / "snapshots" / "rev").mkdir(parents=True)
    bundles = {"a": (ModelAsset("Weights", "me/model", source="hub"),)}

    assert gateway(tmp_path, bundles).readiness("a").missing == ("Weights",)


def test_a_required_pattern_and_a_pinned_revision_are_checked(tmp_path):
    hub_repo(tmp_path / "hub", "me/model", 5)
    snapshot = tmp_path / "hub" / "models--me--model" / "snapshots" / "rev"
    (snapshot / "transformer").mkdir()
    (snapshot / "transformer" / "model.safetensors").write_text("")
    complete = ModelAsset("Weights", "me/model", source="hub", required=("transformer/*.safetensors",), revision="rev")
    assert gateway(tmp_path, {"a": (complete,)}).readiness("a").ready

    missing = ModelAsset("Weights", "me/model", source="hub", required=("encoder/*.safetensors",), revision="rev")
    assert gateway(tmp_path, {"a": (missing,)}).readiness("a").missing == ("Weights",)

    other_revision = ModelAsset(
        "Weights", "me/model", source="hub", required=("transformer/*.safetensors",), revision="other"
    )
    assert gateway(tmp_path, {"a": (other_revision,)}).readiness("a").missing == ("Weights",)


class Gaps:
    """uv's answer for each script, and every question asked of it."""

    def __init__(self, gap=None):
        self.gap = gap
        self.asked: list[tuple[str, str]] = []

    def __call__(self, script, python):
        self.asked.append((script, python))
        return self.gap


def engine_gateway(tmp_path, gaps):
    script = tmp_path / "child.py"
    script.write_text("print(1)")
    asset = ModelAsset("Engine", str(script), "environment", python="3.12")
    return FileModelReadinessGateway({"m": (asset,)}, tmp_path / "hub", gaps), script


def test_a_built_environment_is_ready_and_counts_no_bytes(tmp_path):
    gaps = Gaps()
    readiness, script = engine_gateway(tmp_path, gaps)

    assert readiness.readiness("m") == ModelReadiness("m", READY, 0, ())
    assert gaps.asked == [(str(script), "3.12")]


def test_an_unbuilt_environment_makes_the_model_missing_with_uv_s_reason(tmp_path):
    readiness, _ = engine_gateway(tmp_path, Gaps("not built"))

    assert readiness.readiness("m") == ModelReadiness("m", MISSING, 0, ("Engine (not built)",))


def test_uv_is_asked_once_until_the_script_changes_or_a_prepare_finishes(tmp_path):
    import os

    gaps = Gaps("not built")
    readiness, script = engine_gateway(tmp_path, gaps)

    readiness.readiness("m")
    readiness.readiness("m")
    assert len(gaps.asked) == 1

    gaps.gap = None
    readiness.mark_prepared("m")
    assert readiness.readiness("m").ready
    assert len(gaps.asked) == 2

    readiness.mark_unprepared("other")
    readiness.readiness("m")
    assert len(gaps.asked) == 3

    stat = script.stat()
    os.utime(script, (stat.st_atime, stat.st_mtime + 5))
    readiness.readiness("m")
    assert len(gaps.asked) == 4


def test_an_environment_whose_script_is_gone_is_missing(tmp_path):
    gaps = Gaps()
    readiness, script = engine_gateway(tmp_path, gaps)
    script.unlink()

    assert readiness.readiness("m").missing == ("Engine (its script is missing)",)
    assert gaps.asked == []


def test_a_model_whose_prepare_has_not_finished_is_missing_until_one_does(tmp_path):
    """A stopped download can leave every file the check looks for."""
    readiness = gateway(tmp_path, {})

    readiness.mark_unfinished("qwen")
    assert readiness.readiness("qwen") == ModelReadiness("qwen", MISSING, 0, (UNFINISHED,))

    readiness.mark_prepared("qwen")
    assert readiness.readiness("qwen") == ModelReadiness("qwen", READY, 0, ())


def test_the_unfinished_mark_outlives_the_studio(tmp_path):
    """A restart, a crash or a second Ctrl-C must not turn a partial download into a ready model."""
    marks = tmp_path / "state" / "unfinished-prepares"
    FileModelReadinessGateway({}, tmp_path / "hub", unfinished_dir=marks).mark_unfinished("qwen")

    restarted = FileModelReadinessGateway({}, tmp_path / "hub", unfinished_dir=marks)
    assert restarted.readiness("qwen").missing == (UNFINISHED,)
    assert restarted.readiness("other").ready

    restarted.mark_prepared("qwen")
    assert FileModelReadinessGateway({}, tmp_path / "hub", unfinished_dir=marks).readiness("qwen").ready
    assert list(marks.iterdir()) == []
