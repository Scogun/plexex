"""PlexEx automation triggers."""
from __future__ import annotations

from datetime import timedelta
from typing import Any

import probatio
from homeassistant.const import (
    ATTR_ENTITY_ID,
    CONF_FOR,
    CONF_OFFSET,
    CONF_OPTIONS,
    CONF_TARGET,
)
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.target import (
    TargetSelection,
    async_extract_referenced_entity_ids,
)
from homeassistant.helpers.trigger import (
    Trigger,
    TriggerActionRunner,
    TriggerConfig,
    TriggerNotTriggeredReporter,
)
from homeassistant.helpers.typing import ConfigType

from .const import (
    CONF_SERVER,
    DOMAIN,
    EVENT_PREFIX,
    MARKER_ENDED,
    MARKER_KINDS,
    MARKER_STARTED,
    PLAYBACK_KIND,
    PLAYBACK_STARTED,
    PLAYBACK_STOPPED,
    WEBHOOK_EVENT_TYPES,
)
from .playback import MarkerListener, async_listen_marker

_MAX_OFFSET = timedelta(minutes=5)


def _validate_offset(value: Any) -> timedelta:
    """Validate that the marker offset is within five minutes."""
    offset = cv.time_period(value)
    if abs(offset) > _MAX_OFFSET:
        raise probatio.Invalid("Offset must be between -5 minutes and 5 minutes")
    return offset


_TRIGGER_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_OPTIONS, default={}): {
            # Negative is before the marker boundary, positive after it.
            probatio.Required(CONF_OFFSET, default=timedelta(0)): _validate_offset,
        },
        # Without a target the trigger follows every Plex player.
        probatio.Optional(CONF_TARGET): cv.TARGET_FIELDS,
    }
)
_PLAYBACK_TRIGGER_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_OPTIONS, default={}): {
            # How long the player has to keep playing, or to stay stopped.
            probatio.Required(CONF_FOR, default=timedelta(0)): cv.positive_time_period,
        },
        probatio.Optional(CONF_TARGET): cv.TARGET_FIELDS,
    }
)
_WEBHOOK_TRIGGER_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_OPTIONS, default={}): {
            # The PlexEx entry to follow. Without one, every Plex server.
            probatio.Optional(CONF_SERVER): cv.string,
        },
    }
)


class MarkerTrigger(Trigger):
    """Trigger when playback moves into or out of one kind of Plex marker."""

    _kind: str
    _phase: str
    _schema = _TRIGGER_SCHEMA

    def _is_player_selected(self, player_id: str, selected_ids: set[str]) -> bool:
        """Return whether a target includes the player or its playback event entity."""
        if player_id in selected_ids:
            return True

        registry = entity_registry.async_get(self._hass)
        player = registry.async_get(player_id)
        if player is None:
            return False

        return any(
            (event := registry.async_get(entity_id)) is not None
            and event.domain == "event"
            and event.platform == DOMAIN
            and event.unique_id
            == f"{event.config_entry_id}_{player.unique_id}_playback_event"
            for entity_id in selected_ids
        )

    @callback
    def _follows(self, player_id: str) -> bool:
        """Return whether the trigger follows a player."""
        if self._selection is None:
            return True
        # Resolved on every event, so that players added to a targeted
        # device, area or label later are followed too.
        selected = async_extract_referenced_entity_ids(
            self._hass, self._selection, expand_group=False
        )
        return self._is_player_selected(
            player_id, selected.referenced | selected.indirectly_referenced
        )

    @classmethod
    async def async_validate_config(
        cls, hass: HomeAssistant, config: ConfigType
    ) -> ConfigType:
        """Validate config."""
        return cls._schema(config)

    def __init__(self, hass: HomeAssistant, config: TriggerConfig) -> None:
        """Initialize trigger."""
        super().__init__(hass, config)
        self._offset: timedelta = (config.options or {}).get(
            CONF_OFFSET, timedelta(0)
        )
        selection = TargetSelection(config.target) if config.target else None
        self._selection = (
            selection if selection is not None and selection.has_any_target else None
        )

    async def async_attach_runner(
        self,
        run_action: TriggerActionRunner,
        did_not_trigger: TriggerNotTriggeredReporter | None = None,
    ) -> CALLBACK_TYPE:
        """Attach a trigger."""
        event = f"{self._kind}_{self._phase}"

        @callback
        def notify(data: dict[str, Any]) -> None:
            """Run the action if the marker belongs to a targeted player."""
            player_id = data["player_id"]
            if not self._follows(player_id):
                return
            run_action(
                {
                    **data,
                    ATTR_ENTITY_ID: player_id,
                    "event": event,
                    "offset": self._offset,
                },
                f"{event.replace('_', ' ')} on {data['player_name'] or player_id}",
            )

        return async_listen_marker(
            self._hass,
            MarkerListener(
                self._kind, self._phase, self._offset.total_seconds(), notify
            ),
        )


class PlaybackTrigger(MarkerTrigger):
    """Trigger when a Plex player starts or stops a movie or an episode.

    It follows players the way a marker trigger does. In place of an offset it
    can wait: a start for the player to keep playing, a stop for the player to
    stay stopped. A stop followed by the next episode then never fires.
    """

    _kind = PLAYBACK_KIND
    _schema = _PLAYBACK_TRIGGER_SCHEMA

    def __init__(self, hass: HomeAssistant, config: TriggerConfig) -> None:
        """Initialize trigger."""
        super().__init__(hass, config)
        self._for: timedelta = (config.options or {}).get(CONF_FOR, timedelta(0))

    async def async_attach_runner(
        self,
        run_action: TriggerActionRunner,
        did_not_trigger: TriggerNotTriggeredReporter | None = None,
    ) -> CALLBACK_TYPE:
        """Attach a trigger."""
        event = f"{self._kind}_{self._phase}"
        opposite = (
            PLAYBACK_STOPPED if self._phase == PLAYBACK_STARTED else PLAYBACK_STARTED
        )
        # The players whose start or stop still has to last, with what
        # cancels the wait.
        waiting: dict[str, CALLBACK_TYPE] = {}

        @callback
        def cancel(player_id: str) -> None:
            """Stop waiting for a player."""
            if (cancel_wait := waiting.pop(player_id, None)) is not None:
                cancel_wait()

        @callback
        def run(data: dict[str, Any]) -> None:
            """Run the action for a playback event."""
            player_id = data["player_id"]
            run_action(
                {**data, ATTR_ENTITY_ID: player_id, "event": event, "for": self._for},
                f"{event.replace('_', ' ')} on {data['player_name'] or player_id}",
            )

        @callback
        def notify(data: dict[str, Any]) -> None:
            """Run the action, at once or when the event has lasted."""
            player_id = data["player_id"]
            cancel(player_id)
            if not self._follows(player_id):
                return
            if not self._for:
                run(data)
                return

            @callback
            def lasted(now: Any) -> None:
                waiting.pop(player_id, None)
                run(data)

            waiting[player_id] = async_call_later(self._hass, self._for, lasted)

        @callback
        def notify_opposite(data: dict[str, Any]) -> None:
            """Forget an event that did not last."""
            cancel(data["player_id"])

        removers = [
            async_listen_marker(
                self._hass, MarkerListener(self._kind, self._phase, 0, notify)
            ),
            async_listen_marker(
                self._hass, MarkerListener(self._kind, opposite, 0, notify_opposite)
            ),
        ]

        @callback
        def detach() -> None:
            for remove in removers:
                remove()
            for player_id in tuple(waiting):
                cancel(player_id)

        return detach


class WebhookTrigger(Trigger):
    """Trigger when a Plex server reports one kind of webhook."""

    _event_type: str

    @classmethod
    async def async_validate_config(
        cls, hass: HomeAssistant, config: ConfigType
    ) -> ConfigType:
        """Validate config."""
        return _WEBHOOK_TRIGGER_SCHEMA(config)

    def __init__(self, hass: HomeAssistant, config: TriggerConfig) -> None:
        """Initialize trigger."""
        super().__init__(hass, config)
        self._server: str | None = (config.options or {}).get(CONF_SERVER) or None

    async def async_attach_runner(
        self,
        run_action: TriggerActionRunner,
        did_not_trigger: TriggerNotTriggeredReporter | None = None,
    ) -> CALLBACK_TYPE:
        """Attach a trigger."""
        event_type = self._event_type

        @callback
        def notify(event: Event) -> None:
            """Run the action if the webhook came from a followed server."""
            server = event.data.get("server")
            if self._server is not None and server != self._server:
                return
            entry = self._hass.config_entries.async_get_entry(server) if server else None
            run_action(
                {**event.data, "event": event_type},
                f"{event_type.replace('_', ' ')} on {entry.title if entry else server}",
            )

        return self._hass.bus.async_listen(f"{EVENT_PREFIX}{event_type}", notify)


def _marker_trigger(kind: str, phase: str) -> type[MarkerTrigger]:
    """Create the trigger of one kind of marker event."""
    return type(
        f"{kind.title().replace('_', '')}{phase.title()}Trigger",
        (MarkerTrigger,),
        {"_kind": kind, "_phase": phase},
    )


TRIGGERS: dict[str, type[Trigger]] = {
    **{
        f"{kind}_{phase}": _marker_trigger(kind, phase)
        for kind in MARKER_KINDS
        for phase in (MARKER_STARTED, MARKER_ENDED)
    },
    **{
        f"{PLAYBACK_KIND}_{phase}": type(
            f"Playback{phase.title()}Trigger", (PlaybackTrigger,), {"_phase": phase}
        )
        for phase in (PLAYBACK_STARTED, PLAYBACK_STOPPED)
    },
    **{
        event_type: type(
            f"{event_type.title().replace('_', '')}Trigger",
            (WebhookTrigger,),
            {"_event_type": event_type},
        )
        for event_type in WEBHOOK_EVENT_TYPES
    },
}


async def async_get_triggers(hass: HomeAssistant) -> dict[str, type[Trigger]]:
    """Return the triggers PlexEx provides."""
    return TRIGGERS
