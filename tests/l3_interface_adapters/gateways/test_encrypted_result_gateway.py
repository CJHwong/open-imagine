import hashlib

import pytest

from studio.l1_entities.errors import OperationMissing
from studio.l1_entities.lora import LoraSkip, LoraUse
from studio.l1_entities.music_job import MusicResult
from studio.l1_entities.video_job import VideoResult
from studio.l1_entities.voice_job import SpeechResult
from studio.l3_interface_adapters.gateways.encrypted_result_gateway import EncryptedResultGateway, encryption_key

KEY = "a private random caller key of at least 32 characters"


def test_private_disk_records_keep_only_lifecycle_metadata(tmp_path):
    record = {
        "id": "operation",
        "owner": "digest",
        "status": "running",
        "started_at": 1,
        "finished_at": None,
        "error": None,
        "result_retained": False,
        "kind": "video",
        "workspace": "video",
        "source": "api",
        "prompt": "secret prompt",
        "settings": {"seed": 7},
        "width": 1234567,
        "height": 7654321,
        "seed": 9234567,
        "model": "secret model",
        "backend": "secret backend",
        "mode": "secret mode",
        "client_id": "secret client",
        "library_id": "secret library",
        "unexpected": "secret future result field",
    }
    vault = EncryptedResultGateway(tmp_path)
    vault.save_record(record)
    restored = vault.records()[0]
    assert restored["id"] == "operation" and restored["owner"] == "digest"
    assert restored["prompt"] == "" and restored["settings"] == {}
    assert not {"width", "height", "seed", "unexpected"} & restored.keys()
    assert all(b"secret" not in path.read_bytes() for path in tmp_path.iterdir())
    vault.close()


def test_reopening_scrubs_old_plaintext_settings_from_disk(tmp_path):
    import json

    vault = EncryptedResultGateway(tmp_path)
    with vault._connection:
        vault._connection.execute(
            "INSERT INTO operations VALUES (?, ?)",
            (
                "old",
                json.dumps(
                    {
                        "id": "old",
                        "owner": "digest",
                        "prompt": "secret legacy prompt",
                        "seed": "secret legacy seed",
                        "error": "secret engine failure",
                        "unexpected": "secret future field",
                    }
                ),
            ),
        )
    vault.close()
    assert b"secret" in (tmp_path / "private-results.sqlite3").read_bytes()
    restored = EncryptedResultGateway(tmp_path)
    record = restored.records()[0]
    assert record["prompt"] == "" and record["settings"] == {}
    assert record["error"] == "The private operation failed."
    restored.close()
    assert all(b"secret" not in path.read_bytes() for path in tmp_path.iterdir())


def test_a_private_coded_failure_keeps_no_code_or_values_on_disk(tmp_path):
    """The values of a refusal can name what the caller sent, such as a file name, so a private
    record keeps them off disk with the error. The stored error is the generic sentence, so a
    stored code would promise a sentence the record cannot fill."""
    vault = EncryptedResultGateway(tmp_path)
    vault.save_record(
        {
            "id": "coded",
            "owner": "digest",
            "status": "failed",
            "error": "secret.wav is longer than 60 seconds",
            "error_code": "setting.max",
            "error_values": {"setting": "secret.wav", "high": "60"},
        }
    )
    record = vault.records()[0]
    vault.close()
    assert record["error"] == "The private operation failed."
    assert "error_code" not in record and "error_values" not in record
    assert all(b"secret" not in path.read_bytes() for path in tmp_path.iterdir())


@pytest.mark.parametrize(
    "result",
    [
        {"images": [{"png_base64": "secret picture", "prompt": "secret prompt"}]},
        VideoResult(b"secret movie", 64, 64, 9, 24, 7, loras=(LoraUse("style", 0.5),)),
        VideoResult(b"clip", 64, 64, 9, 24, 7, lora_skips=(LoraSkip("remake", 12, 208, (6, 21, 22)),)),
        VideoResult(None, 64, 64, 9, 24, None, stub=True),
        MusicResult(b"secret song", 2.5, 48000, 7, "secret score", {"lyrics": "secret lyrics"}),
        MusicResult(b"", 0, 48000, 8, "secret score", {"mode": "plan"}, stub=True),
        SpeechResult(b"secret audio", 1.0, 24000, 7, 4, text="secret words"),
    ],
)
def test_results_remain_encrypted_and_survive_reopening(tmp_path, result):
    vault = EncryptedResultGateway(tmp_path)
    secret = encryption_key(KEY, "operation")
    vault.save_record({"id": "operation", "owner": "digest", "finished_at": 0})
    vault.write("operation", 0, result, secret)
    vault.close()

    restored = EncryptedResultGateway(tmp_path)
    assert restored.read("operation", 0, secret) == result
    assert restored.read("operation", 0, secret) == result
    assert restored.records()[0]["id"] == "operation"
    assert restored.size("operation") > 0
    assert all(b"secret" not in path.read_bytes() for path in tmp_path.iterdir())
    assert (tmp_path / "private-results.sqlite3").stat().st_mode & 0o777 == 0o600
    restored.close()


def test_wrong_keys_and_changed_ciphertext_do_not_return_plaintext(tmp_path):
    vault = EncryptedResultGateway(tmp_path)
    secret = encryption_key(KEY, "operation")
    vault.save_record({"id": "operation"})
    vault.write("operation", 0, {"prompt": "secret"}, secret)
    with pytest.raises(OperationMissing):
        vault.read("operation", 0, encryption_key("wrong key", "operation"))
    with vault._connection:
        vault._connection.execute("UPDATE results SET ciphertext = ?", (b"changed",))
    with pytest.raises(OperationMissing):
        vault.read("operation", 0, secret)
    vault.close()


def test_delete_removes_the_record_and_every_batch_item(tmp_path):
    vault = EncryptedResultGateway(tmp_path)
    vault.save_record({"id": "operation"})
    vault.write("operation", 1, {"images": []}, encryption_key(KEY, "operation"))
    vault.delete("operation")
    assert vault.records() == []
    assert vault.size("operation") == 0
    with pytest.raises(OperationMissing):
        vault.read("operation", 1, encryption_key(KEY, "operation"))
    vault.close()


def test_stored_authentication_hash_cannot_decrypt_results():
    digest = hashlib.sha256(KEY.encode()).hexdigest()
    assert encryption_key(KEY, "operation") != encryption_key(digest, "operation")


def test_a_second_server_cannot_open_the_same_private_storage(tmp_path):
    from studio.l1_entities.errors import StudioError

    first = EncryptedResultGateway(tmp_path)
    with pytest.raises(StudioError, match="already in use"):
        EncryptedResultGateway(tmp_path)
    first.close()
    second = EncryptedResultGateway(tmp_path)
    second.close()


def test_a_database_path_failure_releases_storage_ownership(tmp_path):
    path = tmp_path / "private-results.sqlite3"
    path.mkdir()
    with pytest.raises(IsADirectoryError):
        EncryptedResultGateway(tmp_path)
    path.rmdir()
    recovered = EncryptedResultGateway(tmp_path)
    recovered.close()


@pytest.mark.parametrize("persistent", [False, True])
def test_a_connection_failure_releases_storage_ownership(tmp_path, monkeypatch, persistent):
    import sqlite3

    directory = tmp_path if persistent else None

    def fail_connect(*args, **kwargs):
        raise sqlite3.OperationalError("cannot open database")

    with monkeypatch.context() as scoped:
        scoped.setattr(sqlite3, "connect", fail_connect)
        with pytest.raises(sqlite3.OperationalError, match="cannot open"):
            EncryptedResultGateway(directory)
    recovered = EncryptedResultGateway(directory)
    recovered.close()


def test_private_results_evict_the_oldest_when_the_byte_budget_passes(tmp_path):
    """Private results are age-pruned, and the oldest goes first when the disk budget
    is passed, so one caller cannot fill the disk before the hour is up."""
    vault = EncryptedResultGateway(tmp_path, max_bytes=4096)
    for index, name in enumerate(("one", "two", "three")):
        vault.save_record(
            {
                "id": name,
                "owner": "digest",
                "status": "succeeded",
                "started_at": index,
                "finished_at": index,
                "error": None,
                "result_retained": True,
            }
        )
        vault.write(
            name,
            0,
            SpeechResult(wav=b"x" * 1600, seconds=1.0, sample_rate=16000, seed=1, steps=1),
            encryption_key(KEY, name),
        )

    assert vault.total_size() <= 4096
    assert vault.records()[0]["id"] == "one"  # the lifecycle record stays
    with pytest.raises(OperationMissing):
        vault.read("one", 0, encryption_key(KEY, "one"))
    assert vault.read("three", 0, encryption_key(KEY, "three")).wav
    vault.close()


def test_the_private_result_just_written_stays_when_it_alone_passes_the_budget(tmp_path):
    """The studio already told its caller the operation succeeded. Retention may not
    contradict that, the same rule the public store keeps for its newest result."""
    vault = EncryptedResultGateway(tmp_path, max_bytes=64)
    vault.save_record(
        {
            "id": "large",
            "owner": "digest",
            "status": "succeeded",
            "started_at": 1,
            "finished_at": 1,
            "error": None,
            "result_retained": True,
        }
    )
    vault.write(
        "large",
        0,
        SpeechResult(wav=b"x" * 4096, seconds=1.0, sample_rate=16000, seed=1, steps=1),
        encryption_key(KEY, "large"),
    )

    assert vault.read("large", 0, encryption_key(KEY, "large")).wav == b"x" * 4096
    assert vault.total_size() > 64
    vault.close()


def test_a_video_result_written_before_skips_were_reported_still_opens():
    import json

    from studio.l3_interface_adapters.gateways.encrypted_result_gateway import decode_result

    old = {"mp4": None, "width": 8, "height": 8, "num_frames": 9, "frame_rate": 24, "seed": 7, "stub": True}
    result = decode_result(json.dumps({"type": "video", "value": {**old, "loras": []}}).encode())

    assert result.lora_skips == () and result.duration is None
