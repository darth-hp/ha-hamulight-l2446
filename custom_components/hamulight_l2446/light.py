"""Light platform for Hamulight Apex L2446 fixtures."""

from __future__ import annotations

from typing import Any, override

from homeassistant.components.light import ATTR_BRIGHTNESS, ColorMode, LightEntity
from homeassistant.components.radio_frequency import (
    RadioFrequencyTransmitterConsumerEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_ON
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import async_transmit_sequence
from .const import (
    CONF_FREQUENCY_HZ,
    CONF_NAME,
    CONF_RF_KEY,
    CONF_TX_ENTITY,
    DEFAULT_FREQUENCY_HZ,
    DEFAULT_NAME,
    DOMAIN,
    HAMULIGHT_DEFAULT_BURSTS,
    HAMULIGHT_DIM_WAKEUP_GAP_S,
    HAMULIGHT_MODE_DIM,
    HAMULIGHT_MODE_SWITCH,
    HAMULIGHT_POST_TX_GAP_S,
)
from .protocol import (
    HamulightRawCommand,
    build_main_timings,
    build_wakeup_timings,
    parse_rf_key,
    snap_brightness,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up Hamulight Apex L2446 light entity."""
    async_add_entities([HamulightLight(entry)])


class HamulightLight(
    RadioFrequencyTransmitterConsumerEntity, RestoreEntity, LightEntity
):
    """Hamulight Apex L2446 light controlled over a native radio_frequency transmitter."""

    _attr_has_entity_name = True
    _attr_name = None
    _attr_color_mode = ColorMode.BRIGHTNESS
    _attr_supported_color_modes = {ColorMode.BRIGHTNESS}
    _attr_assumed_state = True

    def __init__(self, entry: ConfigEntry) -> None:
        self._entry = entry
        cfg = {**entry.data, **entry.options}
        self._rf_transmitter_entity_id = cfg[CONF_TX_ENTITY]
        self._frequency_hz = int(cfg.get(CONF_FREQUENCY_HZ, DEFAULT_FREQUENCY_HZ))
        self._key_bits = parse_rf_key(cfg[CONF_RF_KEY])
        self._device_name = cfg.get(CONF_NAME, DEFAULT_NAME)

        self._attr_unique_id = f"{entry.entry_id}_light"
        self._attr_is_on = False
        self._attr_brightness = 255
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=self._device_name,
            manufacturer="Hamulight",
            model="Apex L2446",
        )

    @override
    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last_state = await self.async_get_last_state()
        if last_state is not None:
            self._attr_is_on = last_state.state == STATE_ON
            last_brightness = last_state.attributes.get(ATTR_BRIGHTNESS)
            if isinstance(last_brightness, int) and 1 <= last_brightness <= 255:
                self._attr_brightness = last_brightness

    @override
    async def async_turn_on(self, **kwargs: Any) -> None:
        requested = kwargs.get(ATTR_BRIGHTNESS, self._attr_brightness or 255)
        target = snap_brightness(int(requested))
        if target <= 0:
            await self.async_turn_off()
            return

        if target == 255:
            steps = [
                (
                    HamulightRawCommand(
                        frequency=self._frequency_hz,
                        timings=build_main_timings(
                            self._key_bits,
                            HAMULIGHT_MODE_SWITCH,
                            0xFF,
                            HAMULIGHT_DEFAULT_BURSTS,
                        ),
                    ),
                    HAMULIGHT_POST_TX_GAP_S,
                )
            ]
        else:
            steps = [
                (
                    HamulightRawCommand(
                        frequency=self._frequency_hz,
                        timings=build_wakeup_timings(self._key_bits, target),
                    ),
                    HAMULIGHT_DIM_WAKEUP_GAP_S,
                ),
                (
                    HamulightRawCommand(
                        frequency=self._frequency_hz,
                        timings=build_main_timings(
                            self._key_bits,
                            HAMULIGHT_MODE_DIM,
                            target,
                            HAMULIGHT_DEFAULT_BURSTS,
                        ),
                    ),
                    HAMULIGHT_POST_TX_GAP_S,
                ),
            ]

        await async_transmit_sequence(
            self.hass,
            self._rf_transmitter_entity_id,
            steps,
            context=self._context,
        )
        self._attr_is_on = True
        self._attr_brightness = target
        self.async_write_ha_state()

    @override
    async def async_turn_off(self, **kwargs: Any) -> None:
        cmd = HamulightRawCommand(
            frequency=self._frequency_hz,
            timings=build_main_timings(
                self._key_bits,
                HAMULIGHT_MODE_SWITCH,
                0x00,
                HAMULIGHT_DEFAULT_BURSTS,
            ),
        )
        await async_transmit_sequence(
            self.hass,
            self._rf_transmitter_entity_id,
            [(cmd, HAMULIGHT_POST_TX_GAP_S)],
            context=self._context,
        )
        self._attr_is_on = False
        self.async_write_ha_state()
