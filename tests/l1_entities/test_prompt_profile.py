from dataclasses import replace

import pytest

from studio.l3_interface_adapters.gateways.prompt_profiles.minimax_h3 import PROFILE


@pytest.mark.parametrize(
    "changes, message",
    [
        ({"modes": ()}, "needs modes with unique ids"),
        ({"modes": (PROFILE.modes[0],) * 2}, "needs modes with unique ids"),
        ({"default_mode": "missing"}, "default modes must be among its modes"),
        ({"image_mode": "missing"}, "default modes must be among its modes"),
    ],
)
def test_a_profile_requires_unique_modes_and_valid_defaults(changes, message):
    with pytest.raises(ValueError, match=message):
        replace(PROFILE, **changes)
