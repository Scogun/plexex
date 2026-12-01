from custom_components.plexex.const import MARKER_STARTED, MARKER_TYPE_CREDITS
from custom_components.plexex.models import Marker
from custom_components.plexex.playback import _crossed

def test_crossed():
    marker = Marker(MARKER_TYPE_CREDITS, False, 10000, 40000)
    assert _crossed(marker, MARKER_STARTED, 0.0, 9.9, 10.1)