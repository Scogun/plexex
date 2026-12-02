from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from homeassistant.exceptions import ServiceValidationError
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.plexex import services as services_module
from custom_components.plexex.const import (
    DOMAIN,
    SERVICE_MARK_UNWATCHED,
    SERVICE_SEARCH,
    SERVICE_SKIP_MARKER,
)
from custom_components.plexex.models import Marker, PlexConnection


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


async def test_mark_unwatched_service_forwards_rating_key_and_server(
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
        SERVICE_MARK_UNWATCHED,
        {"rating_key": 1234, "server": "plexex-entry-id"},
        blocking=True,
    )

    resolve_connection.assert_called_once_with(hass, "plexex-entry-id")
    executor.assert_awaited_once_with(
        services_module.mark_unwatched, connection, 1234
    )


async def test_skip_marker_seeks_to_current_marker_end(
    hass, monkeypatch, plexex_entry
):
    marker = Marker("intro", False, 10_000, 42_500)
    get_current_marker = Mock(return_value=marker)
    plexex_entry.runtime_data = SimpleNamespace(
        async_get_current_marker=get_current_marker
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
        async_get_current_marker=get_current_marker
    )
    monkeypatch.setattr(
        hass.config_entries,
        "async_loaded_entries",
        lambda domain: [plexex_entry] if domain == DOMAIN else [],
    )
    services_module.async_register_services(hass)

    with pytest.raises(ServiceValidationError, match="not playing inside"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_SKIP_MARKER,
            {"entity_id": "media_player.living_room", "markers": ["intro"]},
            blocking=True,
        )

    get_current_marker.assert_called_once_with(
        "media_player.living_room", ["intro"]
    )
