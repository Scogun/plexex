
"""PlexEx binary sensors."""
from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .coordinator import PlexCapabilitiesCoordinator
from .entity import PlexExEntity
from .models import PlexExConfigEntry

PARALLEL_UPDATES = 0


async def async_setup_entry(
        hass: HomeAssistant,
        entry: PlexExConfigEntry,
        async_add_entities,
) -> None:
    """Set up PlexEx binary sensors."""
    async_add_entities([
        PlexPassBinarySensor(entry.runtime_data.coordinator, entry),
    ])


class PlexPassBinarySensor(
    PlexExEntity,
    CoordinatorEntity[PlexCapabilitiesCoordinator],
    BinarySensorEntity,
):
    """Represent Plex Pass subscription status."""

    _attr_name = "Plex Pass"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_icon = "mdi:account-check"

    def __init__(
            self,
            coordinator: PlexCapabilitiesCoordinator,
            entry: PlexExConfigEntry,
    ) -> None:
        """Initialize the sensor."""
        CoordinatorEntity.__init__(self, coordinator)
        PlexExEntity.__init__(self, entry)

        self._attr_unique_id = f"{entry.entry_id}_plex_pass"

    @property
    def is_on(self) -> bool | None:
        """Return whether Plex Pass is active."""
        if self.coordinator.data is None:
            return None

        return self.coordinator.data.plex_pass_active

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        """Return Plex account details."""
        data = self.coordinator.data

        if data is None:
            return {}

        return {
            "username": data.username,
            "subscription_plan": data.subscription_plan,
            "subscription_features": list(data.subscription_features),
        }
