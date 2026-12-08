from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import probatio
import pytest
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_mock_service,
)

from custom_components.plexex import services as services_module
from custom_components.plexex.const import (
    DOMAIN,
    SEARCH_TYPES,
    SERVICE_MARK,
    SERVICE_SEARCH,
    SERVICE_SKIP_MARKER,
)
from custom_components.plexex.models import Marker, PlexConnection
from custom_components.plexex.plex_client import (
    CannotConnect,
    InvalidAuth,
    ItemNotFound,
)

from tests.common import (
    add_plex_player,
    assert_error,
    async_set_playback,
    async_setup_plexex,
    media_markers,
)


@pytest.fixture
def plexex_entry(hass):
    entry = MockConfigEntry(domain=DOMAIN, unique_id="plex-server")
    entry.add_to_hass(hass)
    return entry


async def test_search_service_uses_selected_server_and_returns_results(
    hass, monkeypatch
):
    connection = PlexConnection("http://plex.example:32400", "token")
    results = {"media": [{"title": "Arrival"}]}
    resolve_connection = Mock(return_value=connection)
    executor = AsyncMock(return_value=results)
    monkeypatch.setattr(
        services_module, "resolve_plex_connection", resolve_connection
    )
    monkeypatch.setattr(hass, "async_add_executor_job", executor)
    services_module.async_register_services(hass)

    response = await hass.services.async_call(
        DOMAIN,
        SERVICE_SEARCH,
        {"type": "movie", "title": "  Arrival  ", "server": "plexex-entry-id"},
        blocking=True,
        return_response=True,
    )

    assert response == results
    resolve_connection.assert_called_once_with(hass, "plexex-entry-id")
    executor.assert_awaited_once_with(
        services_module.search, connection, "movie", "Arrival"
    )


async def test_mark_service_forwards_rating_key_status_and_server(
    hass, monkeypatch
):
    connection = PlexConnection("http://plex.example:32400", "token")
    resolve_connection = Mock(return_value=connection)
    executor = AsyncMock()
    monkeypatch.setattr(
        services_module, "resolve_plex_connection", resolve_connection
    )
    monkeypatch.setattr(hass, "async_add_executor_job", executor)
    services_module.async_register_services(hass)

    await hass.services.async_call(
        DOMAIN,
        SERVICE_MARK,
        {"rating_key": 1234, "status": "unwatched", "server": "plexex-entry-id"},
        blocking=True,
    )

    resolve_connection.assert_called_once_with(hass, "plexex-entry-id")
    executor.assert_awaited_once_with(
        services_module.mark, connection, 1234, "unwatched"
    )


async def test_skip_marker_seeks_to_current_marker_end(
    hass, monkeypatch, plexex_entry
):
    marker = Marker("intro", False, 10_000, 42_500)
    get_current_marker = Mock(return_value=marker)
    plexex_entry.runtime_data = SimpleNamespace(
        monitor=SimpleNamespace(async_get_current_marker=get_current_marker)
    )
    monkeypatch.setattr(
        hass.config_entries,
        "async_loaded_entries",
        lambda domain: [plexex_entry] if domain == DOMAIN else [],
    )
    seeks = []

    async def handle_media_seek(call):
        seeks.append(call.data)

    hass.services.async_register("media_player", "media_seek", handle_media_seek)
    services_module.async_register_services(hass)

    await hass.services.async_call(
        DOMAIN,
        SERVICE_SKIP_MARKER,
        {"entity_id": "media_player.living_room", "markers": ["intro"]},
        blocking=True,
    )

    get_current_marker.assert_called_once_with(
        "media_player.living_room", ["intro"]
    )
    assert seeks == [
        {"entity_id": "media_player.living_room", "seek_position": 42.5}
    ]


async def test_skip_marker_fails_when_no_matching_marker_is_active(
    hass, monkeypatch, plexex_entry
):
    get_current_marker = Mock(return_value=None)
    plexex_entry.runtime_data = SimpleNamespace(
        monitor=SimpleNamespace(async_get_current_marker=get_current_marker)
    )
    monkeypatch.setattr(
        hass.config_entries,
        "async_loaded_entries",
        lambda domain: [plexex_entry] if domain == DOMAIN else [],
    )
    services_module.async_register_services(hass)

    with pytest.raises(ServiceValidationError) as raised:
        await hass.services.async_call(
            DOMAIN,
            SERVICE_SKIP_MARKER,
            {"entity_id": "media_player.living_room", "markers": ["intro"]},
            blocking=True,
        )

    assert_error(
        raised.value, "not_in_selected_marker", entity_id="media_player.living_room"
    )

    get_current_marker.assert_called_once_with(
        "media_player.living_room", ["intro"]
    )


@pytest.fixture
def plex_calls(hass, monkeypatch):
    """Register the actions with the Plex connection and its calls replaced."""
    connection = PlexConnection("http://plex.example:32400", "token")
    executor = AsyncMock()
    monkeypatch.setattr(
        services_module, "resolve_plex_connection", Mock(return_value=connection)
    )
    monkeypatch.setattr(hass, "async_add_executor_job", executor)
    services_module.async_register_services(hass)
    return executor


@pytest.mark.parametrize("media_type", SEARCH_TYPES)
async def test_search_service_searches_each_type(hass, plex_calls, media_type):
    plex_calls.return_value = {"media": [{"type": media_type, "title": "Pilot"}]}

    response = await hass.services.async_call(
        DOMAIN,
        SERVICE_SEARCH,
        {"type": media_type, "title": "Pilot"},
        blocking=True,
        return_response=True,
    )

    assert response == {"media": [{"type": media_type, "title": "Pilot"}]}
    assert plex_calls.await_args.args[2:] == (media_type, "Pilot")


async def test_search_service_rejects_unknown_type(hass, plex_calls):
    with pytest.raises(probatio.Invalid):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_SEARCH,
            {"type": "artist", "title": "Pilot"},
            blocking=True,
            return_response=True,
        )

    plex_calls.assert_not_awaited()


async def test_search_service_rejects_blank_title(hass, plex_calls):
    with pytest.raises(ServiceValidationError) as raised:
        await hass.services.async_call(
            DOMAIN,
            SERVICE_SEARCH,
            {"type": "movie", "title": "   "},
            blocking=True,
            return_response=True,
        )

    assert_error(raised.value, "empty_title", media_type="movie")
    plex_calls.assert_not_awaited()


PLEX_FAILURES = [
    (CannotConnect("secret-token in the message"), "cannot_connect"),
    (InvalidAuth("secret-token in the message"), "invalid_auth"),
]


@pytest.mark.parametrize(("error", "reason"), PLEX_FAILURES)
async def test_search_service_reports_why_plex_failed(
    hass, plex_calls, caplog, error, reason
):
    plex_calls.side_effect = error

    with pytest.raises(HomeAssistantError) as raised:
        await hass.services.async_call(
            DOMAIN,
            SERVICE_SEARCH,
            {"type": "movie", "title": "Arrival"},
            blocking=True,
            return_response=True,
        )

    # The reason is reported in PlexEx's own words, never as the error text.
    assert not isinstance(raised.value, ServiceValidationError)
    assert_error(raised.value, reason)
    assert "secret-token" not in str(raised.value)
    assert "secret-token" not in caplog.text


async def test_search_service_does_not_blame_plex_for_other_errors(hass, plex_calls):
    plex_calls.side_effect = KeyError("a bug, not a Plex failure")

    with pytest.raises(KeyError):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_SEARCH,
            {"type": "movie", "title": "Arrival"},
            blocking=True,
            return_response=True,
        )


async def test_mark_service_rejects_missing_rating_key(hass, plex_calls):
    with pytest.raises(ServiceValidationError) as raised:
        await hass.services.async_call(
            DOMAIN,
            SERVICE_MARK,
            {"rating_key": 0, "status": "unwatched"},
            blocking=True,
        )

    assert_error(raised.value, "empty_rating_key")
    plex_calls.assert_not_awaited()


@pytest.mark.parametrize(("error", "reason"), PLEX_FAILURES)
async def test_mark_service_reports_why_plex_failed(hass, plex_calls, error, reason):
    plex_calls.side_effect = error

    with pytest.raises(HomeAssistantError) as raised:
        await hass.services.async_call(
            DOMAIN,
            SERVICE_MARK,
            {"rating_key": 1234, "status": "watched"},
            blocking=True,
        )

    assert not isinstance(raised.value, ServiceValidationError)
    assert_error(raised.value, reason)
    assert "secret-token" not in str(raised.value)


async def test_mark_service_rejects_a_rating_key_plex_does_not_know(hass, plex_calls):
    plex_calls.side_effect = ItemNotFound("secret-token in the message")

    with pytest.raises(ServiceValidationError) as raised:
        await hass.services.async_call(
            DOMAIN,
            SERVICE_MARK,
            {"rating_key": 1234, "status": "watched"},
            blocking=True,
        )

    assert_error(raised.value, "item_not_found", rating_key="1234")
    assert "secret-token" not in str(raised.value)


async def test_mark_service_does_not_blame_plex_for_other_errors(hass, plex_calls):
    plex_calls.side_effect = KeyError("a bug, not a Plex failure")

    with pytest.raises(KeyError):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_MARK,
            {"rating_key": 1234, "status": "watched"},
            blocking=True,
        )


async def test_failed_action_shows_the_translated_message(
    hass, plex_entry, fake_plex
):
    """With PlexEx set up for real, an error shows its English text."""
    await async_setup_plexex(hass, plex_entry)

    with (
        patch(
            "custom_components.plexex.services.search",
            side_effect=InvalidAuth("secret-token in the message"),
        ),
        pytest.raises(HomeAssistantError) as raised,
    ):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_SEARCH,
            {"type": "movie", "title": "Arrival"},
            blocking=True,
            return_response=True,
        )

    assert str(raised.value) == (
        "The Plex server rejected the token stored by the official Plex integration"
    )


async def test_skip_marker_without_markers_looks_for_any_marker(
    hass, monkeypatch, plexex_entry
):
    get_current_marker = Mock(return_value=None)
    plexex_entry.runtime_data = SimpleNamespace(
        monitor=SimpleNamespace(async_get_current_marker=get_current_marker)
    )
    monkeypatch.setattr(
        hass.config_entries,
        "async_loaded_entries",
        lambda domain: [plexex_entry] if domain == DOMAIN else [],
    )
    services_module.async_register_services(hass)

    with pytest.raises(ServiceValidationError) as raised:
        await hass.services.async_call(
            DOMAIN,
            SERVICE_SKIP_MARKER,
            {"entity_id": "media_player.living_room"},
            blocking=True,
        )

    assert_error(raised.value, "not_in_marker", entity_id="media_player.living_room")
    get_current_marker.assert_called_once_with("media_player.living_room", [])


async def test_skip_marker_finds_the_marker_a_player_is_really_in(
    hass, plex_entry, fake_plex
):
    """Run the action against the real playback monitor, not a stand-in.

    With PlexEx set up for real, the errors also show their English text.
    """
    fake_plex.markers[123] = media_markers(123)  # An intro from 0:10 to 0:40.
    player = add_plex_player(hass, plex_entry, "living_room")
    await async_setup_plexex(hass, plex_entry)
    seeks = async_mock_service(hass, "media_player", "media_seek")

    async def skip(**data):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_SKIP_MARKER,
            {"entity_id": player.entity_id, **data},
            blocking=True,
        )

    # Paused, so the position does not move while the test runs.
    await async_set_playback(hass, player.entity_id, 20, state="paused")
    with pytest.raises(ServiceValidationError, match="selected markers"):
        await skip(markers=["credits"])
    assert not seeks

    await skip()
    assert [call.data for call in seeks] == [
        {"entity_id": player.entity_id, "seek_position": 40.0}
    ]

    await async_set_playback(hass, player.entity_id, 100, state="paused")
    with pytest.raises(ServiceValidationError, match="not playing inside a marker"):
        await skip()
    assert len(seeks) == 1
