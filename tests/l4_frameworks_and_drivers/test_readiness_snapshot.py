"""A hub asset whose snapshot directory holds no revision is missing."""

from studio.l1_entities.model_asset import ModelAsset
from studio.l4_frameworks_and_drivers.model_readiness_gateway import FileModelReadinessGateway


def test_a_hub_asset_without_a_snapshot_is_missing(tmp_path):
    snapshots = tmp_path / "models--org--model" / "snapshots"
    snapshots.mkdir(parents=True)
    gateway = FileModelReadinessGateway(
        {"sample": (ModelAsset("Weights", "org/model", source="hub"),)},
        tmp_path,
    )

    assert gateway.readiness("sample").missing == ("Weights",)


def test_a_hub_asset_with_a_snapshot_is_ready(tmp_path):
    snapshot = tmp_path / "models--org--model" / "snapshots" / "rev"
    snapshot.mkdir(parents=True)
    (snapshot / "config.json").write_text("{}")
    gateway = FileModelReadinessGateway(
        {"sample": (ModelAsset("Weights", "org/model", source="hub"),)},
        tmp_path,
    )

    assert gateway.readiness("sample").ready


def test_a_hub_asset_without_a_repository_is_missing(tmp_path):
    gateway = FileModelReadinessGateway(
        {"sample": (ModelAsset("Weights", "org/model", source="hub"),)},
        tmp_path,
    )

    assert gateway.readiness("sample").missing == ("Weights",)
