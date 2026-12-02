from datetime import datetime, timedelta, timezone

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.plexex.const import (
    DOMAIN,
    EVENT_PREFIX,
    MARKER_ENDED,
    MARKER_STARTED,
    MARKER_TYPE_CREDITS,
)
from custom_components.plexex.models import Marker, MediaMarkers
from custom_components.plexex.playback import (
    MarkerListener,
    Playback,
    PlexPlaybackMonitor,
    _crossed,
    async_listen_marker,
)


@pytest.fixture
def marker():
    return Marker(MARKER_TYPE_CREDITS, False, 10_000, 40_000)


@pytest.mark.parametrize(
    ("phase", "offset", "checked", "position", "expected"),
    [
        (MARKER_STARTED, 0, 9.9, 10.1, True),
        (MARKER_STARTED, 0, 10.0, 10.1, False),
        (MARKER_STARTED, 0, 9.9, 40.0, False),
        (MARKER_STARTED, -2, 7.9, 8.0, True),
        (MARKER_ENDED, 0, 39.9, 40.0, True),
        (MARKER_ENDED, 0, 40.0, 40.1, False),
        (MARKER_ENDED, 2, 41.9, 42.0, True),
        # A seek over the whole marker or backwards into it is not a crossing.
        (MARKER_ENDED, 0, 9.0, 41.0, False),
        (MARKER_STARTED, 0, 11.0, 9.0, False),
    ],
)
def test_crossed(marker, phase, offset, checked, position, expected):
    assert _crossed(marker, phase, offset, checked, position) is expected


def test_crossed_start_offset_cannot_move_before_media_start(marker):
    assert _crossed(marker, MARKER_STARTED, -20, -1, 0)
    assert not _crossed(marker, MARKER_STARTED, -20, 0, 0.1)


def test_playback_position_at_estimates_playing_position():
    updated_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
    playback = Playback(
        rating_key=123,
        playing=True,
        position=20,
        updated_at=updated_at,
        user="alice",
        player_name="Living Room",
    )

    assert playback.position_at(updated_at + timedelta(seconds=3)) == 23


def test_playback_position_at_does_not_advance_paused_or_future_timestamp():
    updated_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
    paused_playback = Playback(
        rating_key=123,
        playing=False,
        position=20,
        updated_at=updated_at,
        user=None,
        player_name=None,
    )
    future_playback = Playback(
        rating_key=123,
        playing=True,
        position=20,
        updated_at=updated_at + timedelta(seconds=5),
        user=None,
        player_name=None,
    )

    assert paused_playback.position_at(updated_at + timedelta(seconds=3)) == 20
    assert future_playback.position_at(updated_at) == 20


async def test_position_check_fires_event_once_with_playback_data(hass, marker):
    entry = MockConfigEntry(domain=DOMAIN, unique_id="plex-server")
    monitor = PlexPlaybackMonitor(hass, entry)
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    media = MediaMarkers(
        rating_key=123,
        media_type="movie",
        title="Example Movie",
        show_title=None,
        season=None,
        episode=None,
        markers=(marker,),
    )
    monitor._markers[media.rating_key] = media
    monitor._playbacks["media_player.living_room"] = Playback(
        rating_key=media.rating_key,
        playing=True,
        position=10.1,
        updated_at=now,
        user="alice",
        player_name="Living Room",
        checked_position=9.9,
    )
    events = []
    hass.bus.async_listen(
        f"{EVENT_PREFIX}{marker.kind}_{MARKER_STARTED}",
        lambda event: events.append(event.data),
    )

    monitor._async_check_positions(now)
    monitor._async_check_positions(now)
    await hass.async_block_till_done()

    assert events == [
        {
            "server": entry.entry_id,
            "rating_key": 123,
            "media_type": "movie",
            "title": "Example Movie",
            "show_title": None,
            "season": None,
            "episode": None,
            "marker_type": MARKER_TYPE_CREDITS,
            "final": False,
            "view_offset": 10_100,
            "marker_start": 10_000,
            "marker_end": 40_000,
            "user": "alice",
            "player_name": "Living Room",
            "player_id": "media_player.living_room",
        }
    ]


async def test_position_check_notifies_offset_listener(hass, marker):
    entry = MockConfigEntry(domain=DOMAIN, unique_id="plex-server")
    monitor = PlexPlaybackMonitor(hass, entry)
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    media = MediaMarkers(
        rating_key=123,
        media_type="movie",
        title="Example Movie",
        show_title=None,
        season=None,
        episode=None,
        markers=(marker,),
    )
    monitor._markers[media.rating_key] = media
    monitor._playbacks["media_player.living_room"] = Playback(
        rating_key=media.rating_key,
        playing=True,
        position=8.1,
        updated_at=now,
        user=None,
        player_name=None,
        checked_position=7.9,
    )
    notified = []
    remove_listener = async_listen_marker(
        hass,
        MarkerListener(
            kind=marker.kind,
            phase=MARKER_STARTED,
            offset=-2,
            notify=notified.append,
        ),
    )
    try:
        monitor._async_check_positions(now)
    finally:
        remove_listener()

    assert len(notified) == 1
    assert notified[0]["view_offset"] == 8_100
