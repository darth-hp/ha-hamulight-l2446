"""Button platform for Hamulight Apex L2446 pairing and on-demand key sniffing."""

from __future__ import annotations

import asyncio
from collections import Counter
import logging
from typing import override

from homeassistant.components.button import ButtonEntity
from homeassistant.components.radio_frequency import (
    RadioFrequencyReceivedSignal,
    RadioFrequencyTransmitterConsumerEntity,
    async_subscribe_receiver,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import async_transmit_sequence
from .const import (
    CONF_FREQUENCY_HZ,
    CONF_NAME,
    CONF_RF_KEY,
    CONF_RX_ENTITY,
    CONF_RX_SWITCH_ENTITY,
    CONF_TX_ENTITY,
    DEFAULT_FREQUENCY_HZ,
    DEFAULT_NAME,
    DOMAIN,
    HAMULIGHT_MODE_PAIR,
    HAMULIGHT_PAIR_BURSTS,
    HAMULIGHT_PAIR_POST_TX_GAP_S,
    SNIFF_TARGET_PACKETS,
    SNIFF_TIMEOUT_S,
)
from .protocol import (
    HamulightRawCommand,
    build_main_timings,
    decode_hamulight_timings,
    parse_rf_key,
)

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up Hamulight Apex L2446 button entities."""
    cfg = {**entry.data, **entry.options}
    entities: list[ButtonEntity] = [HamulightPairingButton(entry)]
    if cfg.get(CONF_RX_ENTITY):
        entities.append(HamulightKeySniffButton(entry))
    async_add_entities(entities)


class HamulightPairingButton(RadioFrequencyTransmitterConsumerEntity, ButtonEntity):
    """Send the 16-burst Hamulight L2446 pairing command."""

    _attr_has_entity_name = True
    _attr_translation_key = "pairing"
    _attr_icon = "mdi:link-plus"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, entry: ConfigEntry) -> None:
        cfg = {**entry.data, **entry.options}
        self._rf_transmitter_entity_id = cfg[CONF_TX_ENTITY]
        self._frequency_hz = int(cfg.get(CONF_FREQUENCY_HZ, DEFAULT_FREQUENCY_HZ))
        self._key_bits = parse_rf_key(cfg[CONF_RF_KEY])
        self._attr_unique_id = f"{entry.entry_id}_pairing"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=cfg.get(CONF_NAME, DEFAULT_NAME),
            manufacturer="Hamulight",
            model="Apex L2446",
        )

    @override
    async def async_press(self) -> None:
        cmd = HamulightRawCommand(
            frequency=self._frequency_hz,
            timings=build_main_timings(
                self._key_bits,
                HAMULIGHT_MODE_PAIR,
                0x00,
                HAMULIGHT_PAIR_BURSTS,
            ),
        )
        await async_transmit_sequence(
            self.hass,
            self._rf_transmitter_entity_id,
            [(cmd, HAMULIGHT_PAIR_POST_TX_GAP_S)],
            context=self._context,
        )


class HamulightKeySniffButton(ButtonEntity):
    """Enable the RX sniffer briefly and report the detected L2446 rf_key."""

    _attr_has_entity_name = True
    _attr_translation_key = "detect_key"
    _attr_icon = "mdi:key-search"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, entry: ConfigEntry) -> None:
        cfg = {**entry.data, **entry.options}
        self._entry = entry
        self._rx_entity: str = cfg[CONF_RX_ENTITY]
        self._rx_switch_entity: str | None = cfg.get(CONF_RX_SWITCH_ENTITY) or None
        self._attr_unique_id = f"{entry.entry_id}_sniff_key"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=cfg.get(CONF_NAME, DEFAULT_NAME),
            manufacturer="Hamulight",
            model="Apex L2446",
        )

    @override
    async def async_press(self) -> None:
        detected: Counter[str] = Counter()
        done_event = asyncio.Event()

        @callback
        def _on_signal(signal: RadioFrequencyReceivedSignal) -> bool:
            packet = decode_hamulight_timings(signal.timings)
            if packet is None:
                return False
            detected[packet.rf_key] += 1
            _LOGGER.info(
                "Hamulight key candidate detected: %s (mode=0x%02X, state=%d, count=%d)",
                packet.rf_key,
                packet.mode,
                packet.state_val,
                detected[packet.rf_key],
            )
            if detected[packet.rf_key] >= SNIFF_TARGET_PACKETS:
                done_event.set()
            return True

        unsub = async_subscribe_receiver(self.hass, self._rx_entity, _on_signal)
        try:
            if self._rx_switch_entity:
                await self.hass.services.async_call(
                    "switch",
                    "turn_on",
                    {"entity_id": self._rx_switch_entity},
                    blocking=True,
                )
            try:
                await asyncio.wait_for(done_event.wait(), timeout=SNIFF_TIMEOUT_S)
            except TimeoutError:
                pass
        finally:
            unsub()
            if self._rx_switch_entity:
                await self.hass.services.async_call(
                    "switch",
                    "turn_off",
                    {"entity_id": self._rx_switch_entity},
                    blocking=False,
                )

        if detected:
            best_key, count = detected.most_common(1)[0]
            k0, k1, k2 = (
                f"{b:02X}"
                for b in (
                    sum((bit << i) for i, bit in enumerate(parse_rf_key(best_key)[0:8])),
                    sum((bit << i) for i, bit in enumerate(parse_rf_key(best_key)[8:16])),
                    sum((bit << i) for i, bit in enumerate(parse_rf_key(best_key)[16:24])),
                )
            )
            message = (
                f"Detected **Hamulight L2446 key** (received {count}×):\n\n"
                f"- `rf_key`: `{best_key}`\n"
                f"- Hex (LSB): `{k0} {k1} {k2}`"
            )
            title = "Hamulight L2446: Key detected"
        else:
            message = (
                f"No valid Hamulight L2446 signal received within {int(SNIFF_TIMEOUT_S)} s. "
                "Please press the button again while pressing any button on the original remote."
            )
            title = "Hamulight L2446: No key detected"

        await self.hass.services.async_call(
            "persistent_notification",
            "create",
            {
                "title": title,
                "message": message,
                "notification_id": f"{DOMAIN}_sniff_{self._entry.entry_id}",
            },
        )
