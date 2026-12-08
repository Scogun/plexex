"""Repair issues for problems only the user can solve."""
from __future__ import annotations

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import issue_registry

from .const import DOMAIN
from .models import PlexExConfigEntry

# The Plex server rejects the token the official Plex integration stores.
ISSUE_INVALID_AUTH = "invalid_auth"
# The server of a PlexEx entry is gone from the official Plex integration.
ISSUE_PLEX_SERVER_MISSING = "plex_server_missing"
ISSUES = (ISSUE_INVALID_AUTH, ISSUE_PLEX_SERVER_MISSING)


def _issue_id(entry: PlexExConfigEntry, issue: str) -> str:
    """Return the ID of an issue of one PlexEx entry."""
    return f"{issue}_{entry.entry_id}"


@callback
def async_create_issue(hass: HomeAssistant, entry: PlexExConfigEntry, issue: str) -> None:
    """Tell the user about a problem of a PlexEx entry."""
    issue_registry.async_create_issue(
        hass,
        DOMAIN,
        _issue_id(entry, issue),
        is_fixable=False,
        severity=issue_registry.IssueSeverity.ERROR,
        translation_key=issue,
        translation_placeholders={"name": entry.title},
    )


@callback
def async_delete_issue(hass: HomeAssistant, entry: PlexExConfigEntry, issue: str) -> None:
    """Withdraw an issue, if there is one, now that the problem is gone."""
    issue_registry.async_delete_issue(hass, DOMAIN, _issue_id(entry, issue))


@callback
def async_delete_issues(hass: HomeAssistant, entry: PlexExConfigEntry) -> None:
    """Withdraw every issue of a PlexEx entry."""
    for issue in ISSUES:
        async_delete_issue(hass, entry, issue)
