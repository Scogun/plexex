from homeassistant.core import HomeAssistant

async def test_init_hass(hass: HomeAssistant):
    assert hass.states.async_all() == []