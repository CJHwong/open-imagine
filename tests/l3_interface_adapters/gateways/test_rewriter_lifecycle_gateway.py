from unittest.mock import Mock

from studio.l3_interface_adapters.gateways.rewriter_lifecycle_gateway import RewriterLifecycle


def test_releasing_the_slot_releases_the_rewriter_and_loading_it_does_nothing():
    rewriter = Mock()
    slot = RewriterLifecycle(rewriter)

    slot.load()
    slot.release()

    rewriter.release.assert_called_once_with()
    assert rewriter.method_calls == [("release", (), {})]
