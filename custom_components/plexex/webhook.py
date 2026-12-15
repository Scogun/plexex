"""Plex webhooks as a source of events."""
from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Mapping
from typing import Any

from aiohttp import web
from aiohttp.hdrs import METH_POST
from homeassistant.components.webhook import (
    async_generate_id,
    async_generate_path,
    async_generate_url,
    async_register,
    async_unregister,
)
from homeassistant.const import CONF_WEBHOOK_ID
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.network import NoURLAvailableError
from homeassistant.helpers.translation import async_get_exception_message
from homeassistant.util.hass_dict import HassKey

from .common import get_plex_entry, plex_connection
from .const import DOMAIN, EVENT_PREFIX, WEBHOOK_EVENTS
from .models import MediaItem, PlexExConfigEntry, WebhookEvent
from .plex_client import PlexError, set_webhook

_LOGGER = logging.getLogger(__name__)

# A Plex account keeps its webhooks as one list, which is read and written as
# a whole. Entries of the same account must not change it at the same time.
_ACCOUNT_LOCK: HassKey[asyncio.Lock] = HassKey(f"{DOMAIN}_webhook_account_lock")


def _section(payload: Mapping[str, Any], name: str) -> Mapping[str, Any]:
    """Return one object of the payload, empty if Plex sent none."""
    section = payload.get(name)
    return section if isinstance(section, Mapping) else {}


def _int(value: Any) -> int | None:
    """Return a number Plex may send as text, such as a rating key."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _media_item(metadata: Mapping[str, Any]) -> MediaItem | None:
    """Return the library item of a webhook, if the metadata describes one."""
    rating_key = _int(metadata.get("ratingKey"))
    media_type = metadata.get("type")
    title = metadata.get("title")
    if (
        rating_key is None
        or not isinstance(media_type, str)
        or not isinstance(title, str)
    ):
        return None

    show_title = season = episode = None
    if media_type == "season":
        show_title = metadata.get("parentTitle")
        season = _int(metadata.get("index"))
    elif media_type == "episode":
        show_title = metadata.get("grandparentTitle")
        season = _int(metadata.get("parentIndex"))
        episode = _int(metadata.get("index"))
    return MediaItem(
        rating_key=rating_key,
        media_type=media_type,
        title=title,
        show_title=show_title,
        season=season,
        episode=episode,
    )


def parse_webhook(payload: Any) -> WebhookEvent | None:
    """Turn the payload of a Plex webhook into the event PlexEx reports.

    Returns nothing for an event PlexEx does not report, and for anything
    that is not a Plex payload: the address accepts requests from anyone.
    """
    if not isinstance(payload, Mapping):
        return None
    plex_event = payload.get("event")
    if not isinstance(plex_event, str) or plex_event not in WEBHOOK_EVENTS:
        return None

    data: dict[str, Any] = {}
    if metadata := _section(payload, "Metadata"):
        if (item := _media_item(metadata)) is None:
            return None
        data.update(item.event_data())
        data["library"] = metadata.get("librarySectionTitle")
    if plex_event == "media.rate":
        data["rating"] = payload.get("rating")
    # Missing on the events of the server itself, such as a backup.
    if (user := _section(payload, "Account").get("title")) is not None:
        data["user"] = user
    if (player_name := _section(payload, "Player").get("title")) is not None:
        data["player_name"] = player_name

    server_id = _section(payload, "Server").get("uuid")
    return WebhookEvent(
        type=WEBHOOK_EVENTS[plex_event],
        server_id=str(server_id) if server_id is not None else None,
        data=data,
    )


@callback
def async_webhook_obstacle(
    hass: HomeAssistant, entry: PlexExConfigEntry
) -> str | None:
    """Say why Plex sends no webhooks for a loaded entry, if it is known why."""
    if entry.runtime_data.coordinator.data.plex_pass_active is False:
        return "Plex sends webhooks only with a Plex Pass"
    plex_entry = get_plex_entry(hass, entry)
    if (
        plex_entry is not None
        and (plex_entry.data.get("server_config") or {}).get("token") is None
    ):
        return (
            "the official Plex integration has no token to sign in to the "
            "Plex account with"
        )
    return None


async def _async_set_plex_webhook(
    hass: HomeAssistant, entry: PlexExConfigEntry, url: str | None
) -> bool:
    """Add the webhook address of an entry to its Plex account, or remove it.

    Returns whether there is an account to change: without a token, PlexEx
    cannot sign in to one.
    """
    plex_entry = get_plex_entry(hass, entry)
    if plex_entry is None:
        raise HomeAssistantError(
            translation_domain=DOMAIN, translation_key="plex_server_missing"
        )
    connection = plex_connection(plex_entry)
    if connection.token is None:
        return False

    path = async_generate_path(entry.data[CONF_WEBHOOK_ID])
    async with hass.data.setdefault(_ACCOUNT_LOCK, asyncio.Lock()):
        await hass.async_add_executor_job(set_webhook, connection, path, url)
    return True


def _reason(err: Exception) -> str:
    """Say why the Plex account could not be changed, without its secrets."""
    if isinstance(err, PlexError):
        # Logged in English, like every exception message.
        return async_get_exception_message(DOMAIN, err.translation_key)
    return str(err)


async def async_remove_plex_webhook(
    hass: HomeAssistant, entry: PlexExConfigEntry
) -> None:
    """Take the webhook address of a removed entry off its Plex account."""
    if CONF_WEBHOOK_ID not in entry.data:
        return
    if get_plex_entry(hass, entry) is None:
        # The token went with the server.
        reason = "The Plex server is missing from the official Plex integration"
    else:
        try:
            await _async_set_plex_webhook(hass, entry, None)
        except (PlexError, HomeAssistantError) as err:
            reason = _reason(err)
        else:
            return
    _LOGGER.warning(
        "The webhook of %s may be left on the Plex account: %s. "
        "Remove it in the settings of Plex, under Webhooks",
        entry.title,
        reason,
    )


@callback
def async_setup_webhook(hass: HomeAssistant, entry: PlexExConfigEntry) -> None:
    """Receive the webhooks of the Plex server of an entry, until it unloads."""
    if CONF_WEBHOOK_ID not in entry.data:
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_WEBHOOK_ID: async_generate_id()}
        )
    webhook_id: str = entry.data[CONF_WEBHOOK_ID]

    async def async_handle_webhook(
        hass: HomeAssistant, webhook_id: str, request: web.Request
    ) -> None:
        """Fire the event of a webhook sent by the Plex server of the entry."""
        try:
            # Plex sends a form: the payload as JSON, at times with a poster.
            payload = json.loads((await request.post())["payload"])
        except (KeyError, TypeError, ValueError):
            _LOGGER.debug("Ignoring a webhook request without a Plex payload")
            return

        event = parse_webhook(payload)
        if event is None:
            _LOGGER.debug("Ignoring a Plex webhook PlexEx does not report")
            return
        if event.server_id != entry.unique_id:
            _LOGGER.debug("Ignoring the webhook %s of another server", event.type)
            return
        hass.bus.async_fire(
            f"{EVENT_PREFIX}{event.type}", {"server": entry.entry_id, **event.data}
        )

    async_register(
        hass,
        DOMAIN,
        entry.title,
        webhook_id,
        async_handle_webhook,
        allowed_methods=[METH_POST],
    )
    entry.async_on_unload(lambda: async_unregister(hass, webhook_id))

    coordinator = entry.runtime_data.coordinator
    status = entry.runtime_data.webhook
    obstacle: str | None = None

    async def async_add_to_plex_account() -> None:
        """Add the address to the Plex account, so that Plex sends webhooks."""
        try:
            # Plex sends from the server itself, which is at home most often.
            url = async_generate_url(hass, webhook_id, prefer_external=False)
            status.added = await _async_set_plex_webhook(hass, entry, url)
        except NoURLAvailableError:
            reason = "Home Assistant has no address that Plex could use"
        except (PlexError, HomeAssistantError) as err:
            reason = _reason(err)
        else:
            if status.failure is not None:
                status.failure = None
                _LOGGER.info(
                    "The webhook of %s can be added to the Plex account again",
                    entry.title,
                )
            return
        if status.failure is None:
            _LOGGER.warning(
                "The webhook of %s cannot be added to the Plex account: %s",
                entry.title,
                reason,
            )
        status.failure = reason

    @callback
    def async_add_when_plex_answers() -> None:
        """Try at every poll of the server, until the address is added."""
        nonlocal obstacle
        if not coordinator.last_update_success:
            return
        previous, obstacle = obstacle, async_webhook_obstacle(hass, entry)
        if obstacle is not None:
            if obstacle != previous:
                _LOGGER.info("Webhooks of %s are off: %s", entry.title, obstacle)
            return
        if previous is not None:
            _LOGGER.info("Webhooks of %s are on again", entry.title)
        if not status.added:
            entry.async_create_background_task(
                hass,
                async_add_to_plex_account(),
                name=f"{DOMAIN}_add_webhook_{entry.entry_id}",
            )

    entry.async_on_unload(coordinator.async_add_listener(async_add_when_plex_answers))
    async_add_when_plex_answers()
