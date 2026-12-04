"""PlexEx service actions."""
import logging
from typing import Any
import probatio
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from .common import resolve_plex_connection
from .const import (
    CONF_SERVER, DOMAIN, MARKER_KINDS, MARK_STATUSES, SEARCH_TYPES,
    SERVICE_MARK, SERVICE_MARK_UNWATCHED, SERVICE_SEARCH,
    SERVICE_SKIP_MARKER,
)
from .plex_client import mark, search

_LOGGER = logging.getLogger(__name__)

SEARCH_SCHEMA = probatio.Schema({
    probatio.Required("type"): probatio.In(SEARCH_TYPES),
    probatio.Required("title"): probatio.All(cv.string, probatio.Length(min=1)),
    probatio.Optional(CONF_SERVER): cv.string,
})
MARK_SCHEMA = probatio.Schema({
    probatio.Required("rating_key"): cv.positive_int,
    probatio.Required("status"): probatio.In(MARK_STATUSES),
    probatio.Optional(CONF_SERVER): cv.string,
})
MARK_UNWATCHED_SCHEMA = probatio.Schema({
    probatio.Required("rating_key"): cv.positive_int,
    probatio.Optional(CONF_SERVER): cv.string,
})
SKIP_MARKER_SCHEMA = probatio.Schema({
    probatio.Required("entity_id"): cv.entity_id,
    probatio.Optional("markers", default=[]): probatio.All(
        cv.ensure_list, [probatio.In(MARKER_KINDS)]
    ),
})

def async_register_services(hass: HomeAssistant) -> None:
    """Register PlexEx actions."""
    async def handle_search(call: ServiceCall) -> dict[str, Any]:
        media_type = call.data["type"]
        title = call.data["title"].strip()
        if not title:
            raise ServiceValidationError(f"The {media_type} title cannot be empty.")
        connection = resolve_plex_connection(hass, call.data.get(CONF_SERVER))
        try:
            return await hass.async_add_executor_job(
                search, connection, media_type, title
            )
        except Exception as err:
            _LOGGER.error("PlexEx %s search failed (%s)", media_type, type(err).__name__)
            raise HomeAssistantError(
                f"Plex {media_type} search failed ({type(err).__name__})."
            ) from err

    async def handle_mark(call: ServiceCall, status: str | None = None) -> None:
        rating_key = call.data["rating_key"]
        if not rating_key:
            raise ServiceValidationError("The rating_key cannot be empty.")
        status = status or call.data["status"]
        connection = resolve_plex_connection(hass, call.data.get(CONF_SERVER))
        try:
            await hass.async_add_executor_job(mark, connection, rating_key, status)
        except Exception as err:
            _LOGGER.error("PlexEx mark %s failed (%s)", status, type(err).__name__)
            raise HomeAssistantError(
                f"Could not mark Plex item as {status} ({type(err).__name__})."
            ) from err

    async def handle_mark_unwatched(call: ServiceCall) -> None:
        _LOGGER.warning(
            "The plexex.mark_unwatched action is deprecated and will be removed in "
            "PlexEx 0.11.0. Use plexex.mark with status 'unwatched' instead"
        )
        await handle_mark(call, "unwatched")

    async def handle_skip_marker(call: ServiceCall) -> None:
        entity_id = call.data["entity_id"]
        kinds = call.data["markers"]
        # A media player belongs to one server, so at most one monitor knows it.
        marker = next(
            (
                marker
                for entry in hass.config_entries.async_loaded_entries(DOMAIN)
                if (
                    marker := entry.runtime_data.monitor.async_get_current_marker(
                        entity_id, kinds
                    )
                )
            ),
            None,
        )
        if marker is None:
            raise ServiceValidationError(
                f"{entity_id} is not playing inside "
                f"{'one of the selected markers' if kinds else 'a marker'}."
            )
        # The official Plex integration owns the player, so let it seek.
        await hass.services.async_call(
            "media_player",
            "media_seek",
            {"entity_id": entity_id, "seek_position": marker.end / 1000},
            blocking=True,
            context=call.context,
        )

    hass.services.async_register(
        DOMAIN, SERVICE_SEARCH, handle_search,
        schema=SEARCH_SCHEMA, supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN, SERVICE_MARK, handle_mark, schema=MARK_SCHEMA,
    )
    hass.services.async_register(
        DOMAIN, SERVICE_MARK_UNWATCHED, handle_mark_unwatched,
        schema=MARK_UNWATCHED_SCHEMA,
    )
    hass.services.async_register(
        DOMAIN, SERVICE_SKIP_MARKER, handle_skip_marker,
        schema=SKIP_MARKER_SCHEMA,
    )
