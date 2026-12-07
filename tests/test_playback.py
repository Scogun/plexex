from datetime import datetime, timedelta, timezone
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from homeassistant.core import State
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util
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
from custom_components.plexex import playback as playback_module
from custom_components.plexex.plex_client import CannotConnect, ItemNotFound


@pytest.fixture
def marker():
    return Marker(MARKER_TYPE_CREDITS, False, 10_000, 40_000)


@pytest.fixture
def monitor(hass):
    entry = MockConfigEntry(domain=DOMAIN, unique_id="plex-server")
    return PlexPlaybackMonitor(hass, entry)


def _player_state(state, rating_key=123, position=12.5, **attributes):
    return State(
        "media_player.living_room",
        state,
        {
            "media_content_id": rating_key,
            "media_position": position,
            "media_position_updated_at": datetime(2026, 1, 1, tzinfo=timezone.utc),
            **attributes,
        },
    )


def _media_markers(rating_key, markers=()):
    return MediaMarkers(
        rating_key=rating_key,
        media_type="movie",
        title=f"Movie {rating_key}",
        show_title=None,
        season=None,
        episode=None,
        markers=tuple(markers),
    )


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


async def test_update_player_records_playback_and_metadata(monitor, monkeypatch):
    load_markers = AsyncMock()
    check_positions = Mock()
    monkeypatch.setattr(monitor, "_async_load_markers", load_markers)
    monkeypatch.setattr(monitor, "_async_check_positions", check_positions)
    state = _player_state(
        "playing",
        rating_key=456,
        position=17,
        username="alice",
        friendly_name="Living Room",
    )

    await monitor._async_update_player("media_player.living_room", state)

    playback = monitor._playbacks["media_player.living_room"]
    assert playback.rating_key == 456
    assert playback.playing is True
    assert playback.position == 17
    assert playback.updated_at == state.attributes["media_position_updated_at"]
    assert playback.user == "alice"
    assert playback.player_name == "Living Room"
    load_markers.assert_awaited_once_with(456)
    check_positions.assert_called_once()


async def test_update_player_dates_a_position_without_a_timestamp_as_now(
    monitor, monkeypatch
):
    now = datetime(2026, 1, 2, tzinfo=timezone.utc)
    monkeypatch.setattr(playback_module.dt_util, "utcnow", lambda: now)
    monkeypatch.setattr(monitor, "_async_load_markers", AsyncMock())
    monkeypatch.setattr(monitor, "_async_check_positions", Mock())
    state = _player_state("playing", media_position_updated_at=None)

    await monitor._async_update_player("media_player.living_room", state)

    assert monitor._playbacks["media_player.living_room"].updated_at == now


@pytest.mark.parametrize("state", [None, State("media_player.living_room", "idle")])
async def test_update_player_removes_stopped_playback(monitor, state):
    monitor._playbacks["media_player.living_room"] = Playback(
        rating_key=123,
        playing=True,
        position=10,
        updated_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        user=None,
        player_name=None,
    )

    await monitor._async_update_player("media_player.living_room", state)

    assert "media_player.living_room" not in monitor._playbacks


async def test_update_player_ignores_state_without_required_position(monitor):
    previous = Playback(
        rating_key=123,
        playing=True,
        position=10,
        updated_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        user=None,
        player_name=None,
    )
    monitor._playbacks["media_player.living_room"] = previous
    state = State(
        "media_player.living_room",
        "playing",
        {"media_content_id": 123},
    )

    await monitor._async_update_player("media_player.living_room", state)

    assert monitor._playbacks["media_player.living_room"] is previous


@pytest.mark.parametrize(
    ("was_playing", "new_state", "expected_baseline"),
    [
        (True, "paused", 8),
        (False, "playing", 8),
        (False, "paused", 15),
    ],
)
async def test_update_player_preserves_or_moves_baseline_while_paused(
    monitor, monkeypatch, was_playing, new_state, expected_baseline
):
    monitor._playbacks["media_player.living_room"] = Playback(
        rating_key=123,
        playing=was_playing,
        position=8,
        updated_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        user=None,
        player_name=None,
        checked_position=8,
    )
    monkeypatch.setattr(monitor, "_async_load_markers", AsyncMock())
    monkeypatch.setattr(monitor, "_async_check_positions", Mock())

    await monitor._async_update_player(
        "media_player.living_room",
        _player_state(new_state, position=15),
    )

    assert monitor._playbacks["media_player.living_room"].checked_position == (
        expected_baseline
    )


async def test_seeded_playback_starts_at_current_estimated_position(
    monitor, monkeypatch
):
    updated_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
    now = updated_at + timedelta(seconds=5)
    monkeypatch.setattr(playback_module.dt_util, "utcnow", lambda: now)
    monkeypatch.setattr(monitor, "_async_load_markers", AsyncMock())
    monkeypatch.setattr(monitor, "_async_check_positions", Mock())

    await monitor._async_update_player(
        "media_player.living_room",
        State(
            "media_player.living_room",
            "playing",
            {
                "media_content_id": 123,
                "media_position": 10,
                "media_position_updated_at": updated_at,
            },
        ),
        seed=True,
    )

    assert monitor._playbacks["media_player.living_room"].checked_position == 15


async def test_new_playback_clears_cached_empty_markers(monitor, monkeypatch):
    monitor._playbacks["media_player.living_room"] = Playback(
        rating_key=111,
        playing=True,
        position=10,
        updated_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        user=None,
        player_name=None,
    )
    monitor._markers[222] = _media_markers(222)
    monkeypatch.setattr(monitor, "_async_load_markers", AsyncMock())
    monkeypatch.setattr(monitor, "_async_check_positions", Mock())

    await monitor._async_update_player(
        "media_player.living_room", _player_state("playing", rating_key=222)
    )

    assert 222 not in monitor._markers


async def test_start_does_nothing_without_the_plex_entry(hass, monitor, caplog):
    """Setup tests the connection first, so it takes a race to get here."""
    listeners = hass.bus.async_listeners()

    monitor.start()

    assert "linked Plex entry is missing" in caplog.text
    assert hass.bus.async_listeners() == listeners


async def test_load_markers_forgets_the_item_used_longest_ago_when_full(
    hass, monitor, monkeypatch
):
    monkeypatch.setattr(playback_module, "MARKER_CACHE_SIZE", 2)
    monkeypatch.setattr(
        playback_module, "resolve_plex_connection", Mock(return_value=object())
    )
    monkeypatch.setattr(
        hass,
        "async_add_executor_job",
        AsyncMock(side_effect=lambda _, __, rating_key: _media_markers(rating_key)),
    )

    await monitor._async_load_markers(1)
    await monitor._async_load_markers(2)
    # Used again, so 2 is now the one used longest ago.
    await monitor._async_load_markers(1)
    await monitor._async_load_markers(3)

    assert list(monitor._markers) == [1, 3]


async def test_load_markers_fetches_once_and_refreshes_lru_position(
    hass, monitor, monkeypatch, marker
):
    connection = object()
    media = _media_markers(123, (marker,))
    resolve = Mock(return_value=connection)
    executor = AsyncMock(return_value=media)
    monkeypatch.setattr(playback_module, "resolve_plex_connection", resolve)
    monkeypatch.setattr(hass, "async_add_executor_job", executor)
    monitor._markers[456] = _media_markers(456)

    await monitor._async_load_markers(123)
    await monitor._async_load_markers(123)

    resolve.assert_called_once_with(hass, monitor._entry.entry_id)
    executor.assert_awaited_once_with(playback_module.get_markers, connection, 123)
    assert monitor._markers[123] is media
    assert list(monitor._markers) == [456, 123]


@pytest.mark.parametrize(
    "error",
    [
        CannotConnect("offline"),
        ItemNotFound("not analyzed yet"),
        HomeAssistantError("The Plex server is not configured."),
        RuntimeError("a bug"),
    ],
)
async def test_load_markers_retries_after_temporary_failure(
    hass, monitor, monkeypatch, error
):
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    times = [now]
    monkeypatch.setattr(playback_module.dt_util, "utcnow", lambda: times[0])
    monkeypatch.setattr(
        playback_module, "resolve_plex_connection", Mock(return_value=object())
    )
    media = _media_markers(123)
    executor = AsyncMock(side_effect=[error, media])
    monkeypatch.setattr(hass, "async_add_executor_job", executor)

    await monitor._async_load_markers(123)
    assert 123 not in monitor._markers
    assert monitor._retry_at[123] == now + timedelta(minutes=1)

    await monitor._async_load_markers(123)
    executor.assert_awaited_once()

    times[0] += timedelta(minutes=1, seconds=1)
    await monitor._async_load_markers(123)

    assert executor.await_count == 2
    assert monitor._markers[123] is media
    assert monitor._loading == set()


@pytest.fixture
def failing_plex(hass, monkeypatch):
    """Let each read of markers end the way the test lists."""
    monkeypatch.setattr(
        playback_module, "resolve_plex_connection", Mock(return_value=object())
    )
    executor = AsyncMock()
    monkeypatch.setattr(hass, "async_add_executor_job", executor)
    return executor


async def test_load_markers_does_not_take_a_missing_item_for_plex_being_down(
    monitor, failing_plex, caplog
):
    caplog.set_level(logging.INFO, logger="custom_components.plexex")
    failing_plex.side_effect = [
        ItemNotFound("no such item"),
        CannotConnect("offline"),
        ItemNotFound("no such item"),
    ]

    await monitor._async_load_markers(1)
    assert "Markers cannot be read from" not in caplog.text

    await monitor._async_load_markers(2)
    assert caplog.text.count("Markers cannot be read from") == 1

    # Plex answered again, even though it does not have the item.
    await monitor._async_load_markers(3)
    assert caplog.text.count("Markers can be read from") == 1


async def test_load_markers_logs_why_the_plex_server_cannot_be_used(
    hass, monitor, monkeypatch, caplog
):
    caplog.set_level(logging.INFO, logger="custom_components.plexex")
    monkeypatch.setattr(
        playback_module,
        "resolve_plex_connection",
        Mock(side_effect=HomeAssistantError("The Plex server is not configured.")),
    )

    await monitor._async_load_markers(123)
    await monitor._async_load_markers(456)

    assert caplog.text.count("Markers cannot be read from") == 1
    assert "The Plex server is not configured." in caplog.text


async def test_load_markers_does_not_blame_plex_for_other_errors(
    monitor, failing_plex, caplog
):
    caplog.set_level(logging.INFO, logger="custom_components.plexex")
    failing_plex.side_effect = RuntimeError("a bug, not a Plex failure")

    await monitor._async_load_markers(123)

    assert "Markers cannot be read from" not in caplog.text
    assert "Unexpected error reading markers of 123" in caplog.text
    assert "RuntimeError: a bug, not a Plex failure" in caplog.text



async def test_state_changed_only_updates_players_owned_by_linked_plex(
    hass, monitor, monkeypatch
):
    monitor._plex_entry_id = "official-plex-entry"
    update_player = AsyncMock()
    monkeypatch.setattr(monitor, "_async_update_player", update_player)
    registry_entries = {
        "media_player.other_server": SimpleNamespace(
            config_entry_id="another-plex-entry"
        ),
        "media_player.living_room": SimpleNamespace(
            config_entry_id="official-plex-entry"
        ),
        "light.living_room": SimpleNamespace(config_entry_id="official-plex-entry"),
    }
    registry = SimpleNamespace(
        async_get=lambda entity_id: registry_entries.get(entity_id)
    )
    monkeypatch.setattr(
        playback_module.entity_registry, "async_get", lambda _: registry
    )

    for entity_id in (
        "light.living_room",
        "media_player.missing",
        "media_player.other_server",
    ):
        await monitor._async_state_changed(
            SimpleNamespace(data={"entity_id": entity_id, "new_state": object()})
        )
    await monitor._async_state_changed(
        SimpleNamespace(
            data={"entity_id": "media_player.living_room", "new_state": "state"}
        )
    )

    update_player.assert_awaited_once_with("media_player.living_room", "state")


async def test_seed_active_players_only_seeds_media_players(
    hass, monitor, monkeypatch
):
    entities = [
        SimpleNamespace(domain="media_player", entity_id="media_player.living_room"),
        SimpleNamespace(domain="sensor", entity_id="sensor.server"),
    ]
    registry = object()
    monkeypatch.setattr(
        playback_module.entity_registry, "async_get", lambda _: registry
    )
    monkeypatch.setattr(
        playback_module.entity_registry,
        "async_entries_for_config_entry",
        lambda got_registry, entry_id: entities,
    )
    state = State("media_player.living_room", "playing", {})
    hass.states.async_set("media_player.living_room", "playing")
    update_player = AsyncMock()
    monkeypatch.setattr(monitor, "_async_update_player", update_player)

    await monitor._async_seed_active_players("official-plex-entry")

    update_player.assert_awaited_once()
    args, kwargs = update_player.await_args
    assert args[0] == "media_player.living_room"
    assert args[1].state == state.state
    assert kwargs == {"seed": True}


INTRO = Marker("intro", False, 10_000, 40_000)
FINAL_CREDITS = Marker(MARKER_TYPE_CREDITS, True, 600_000, 700_000)


def _paused_at(position, rating_key=123):
    """Return a paused playback, whose position does not move with the clock."""
    return Playback(
        rating_key=rating_key,
        playing=False,
        position=position,
        updated_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        user=None,
        player_name=None,
    )


@pytest.fixture
def playing_monitor(monitor):
    """Return a monitor that knows a movie with an intro and final credits."""
    monitor._markers[123] = _media_markers(123, (INTRO, FINAL_CREDITS))
    return monitor


@pytest.mark.parametrize(
    ("position", "expected"),
    [
        (9.9, None),
        (10, INTRO),
        (39.9, INTRO),
        # The end of a marker is no longer inside it.
        (40, None),
        (300, None),
        (600, FINAL_CREDITS),
        (700, None),
    ],
)
def test_current_marker_is_the_one_around_the_position(
    playing_monitor, position, expected
):
    playing_monitor._playbacks["media_player.living_room"] = _paused_at(position)

    assert (
        playing_monitor.async_get_current_marker("media_player.living_room")
        is expected
    )


@pytest.mark.parametrize(
    ("position", "kinds", "expected"),
    [
        (20, ["intro"], INTRO),
        (20, ["credits", "final_credits"], None),
        (20, ["credits", "intro"], INTRO),
        (650, ["final_credits"], FINAL_CREDITS),
        # Final credits are their own kind, not plain credits.
        (650, ["credits"], None),
        (650, [], FINAL_CREDITS),
    ],
)
def test_current_marker_can_be_limited_to_kinds(
    playing_monitor, position, kinds, expected
):
    playing_monitor._playbacks["media_player.living_room"] = _paused_at(position)

    assert (
        playing_monitor.async_get_current_marker("media_player.living_room", kinds)
        is expected
    )


def test_current_marker_follows_the_estimated_position(playing_monitor, freezer):
    """A playing item has moved on since Plex last reported its position."""
    playback = _paused_at(8)
    playback.playing = True
    playback.updated_at = dt_util.utcnow() - timedelta(seconds=5)
    playing_monitor._playbacks["media_player.living_room"] = playback

    assert playing_monitor.async_get_current_marker("media_player.living_room") is INTRO


def test_no_current_marker_without_a_known_playback(playing_monitor):
    # A player that is not playing.
    assert playing_monitor.async_get_current_marker("media_player.bedroom") is None

    # An item whose markers were not read yet, and one that is not a video.
    playing_monitor._playbacks["media_player.living_room"] = _paused_at(20, 456)
    assert playing_monitor.async_get_current_marker("media_player.living_room") is None
    playing_monitor._markers[456] = None
    assert playing_monitor.async_get_current_marker("media_player.living_room") is None
