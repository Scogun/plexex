"""Diagnostics of a PlexEx config entry."""
from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .common import get_plex_entry
from .models import PlexExConfigEntry
from .webhook import async_webhook_obstacle

# What identifies the Plex server, its account and the media it holds, and
# the secret of the webhook address.
TO_REDACT = {
    "file",
    "show_title",
    "title",
    "token",
    "unique_id",
    "url",
    "user",
    "username",
    "webhook_id",
}


def _plex_entry_diagnostics(plex_entry: ConfigEntry | None) -> dict[str, Any] | None:
    """Describe the connection the official Plex integration keeps."""
    if plex_entry is None:
        return None
    server_config = plex_entry.data.get("server_config") or {}
    url = server_config.get("url")
    return {
        "state": plex_entry.state.value,
        "source": plex_entry.source,
        "url": url,
        # Kept apart, as the address itself is redacted.
        "https": str(url).startswith("https") if url else None,
        "token": server_config.get("token"),
        "verify_ssl": server_config.get("verify_ssl"),
    }


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: PlexExConfigEntry
) -> dict[str, Any]:
    """Return what PlexEx knows about one Plex server."""
    diagnostics: dict[str, Any] = {
        "entry": entry.as_dict(),
        "state": entry.state.value,
        "plex_entry": _plex_entry_diagnostics(get_plex_entry(hass, entry)),
    }
    # Missing while the entry is not loaded, such as during a setup retry.
    if (runtime_data := getattr(entry, "runtime_data", None)) is not None:
        coordinator = runtime_data.coordinator
        diagnostics["plex_pass"] = {
            "last_update_success": coordinator.last_update_success,
            **asdict(coordinator.data),
        }
        diagnostics["playback"] = runtime_data.monitor.async_get_diagnostics()
        diagnostics["webhook"] = {
            # Why Plex sends no webhooks, such as a missing Plex Pass.
            "obstacle": async_webhook_obstacle(hass, entry),
            **asdict(runtime_data.webhook),
        }
    return async_redact_data(diagnostics, TO_REDACT)
