"""The MLX AuK child command, shared by the Drama-3 and AuK providers."""

from unittest.mock import Mock

from studio.l3_interface_adapters.gateways.voice.auk_runtime.construction import _auk_child


def test_the_child_runs_the_script_with_its_variant():
    config = Mock()
    config.backend.return_value = {}
    command = _auk_child(config, "auk_flash", "flash")._command
    assert command[:3] == ["uv", "run", "--script"]
    assert command[3].endswith("auk_child.py")
    assert command[-2:] == ["--variant", "flash"]


def test_a_configured_child_script_wins():
    config = Mock()
    config.backend.side_effect = lambda backend_id: {"child_script": "/opt/auk.py"} if backend_id == "auk_flash" else {}
    command = _auk_child(config, "auk_flash", "base")._command
    assert command[3] == "/opt/auk.py"
    assert command[-2:] == ["--variant", "base"]
