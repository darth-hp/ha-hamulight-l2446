"""Config flow for Hamulight Apex L2446."""

from __future__ import annotations

import asyncio
from collections import Counter
from typing import Any

import voluptuous as vol

from homeassistant.components.radio_frequency import (
    RadioFrequencyReceivedSignal,
    async_subscribe_receiver,
)
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.helpers import selector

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
    SNIFF_TARGET_PACKETS,
    SNIFF_TIMEOUT_S,
)
from .protocol import decode_hamulight_timings, format_rf_key, parse_rf_key


def _validate_rf_key(raw: str) -> str:
    return format_rf_key(parse_rf_key(raw))


class HamulightConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Hamulight Apex L2446."""

    VERSION = 1

    def __init__(self) -> None:
        self._pending: dict[str, Any] = {}

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Return the options flow handler."""
        return HamulightOptionsFlow()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Configure a Hamulight Apex L2446 light."""
        errors: dict[str, str] = {}
        if user_input is not None:
            raw_key = (user_input.get(CONF_RF_KEY) or "").strip()
            rx_entity = user_input.get(CONF_RX_ENTITY)
            if not raw_key:
                if rx_entity:
                    self._pending = {
                        CONF_NAME: user_input[CONF_NAME].strip(),
                        CONF_TX_ENTITY: user_input[CONF_TX_ENTITY],
                        CONF_RX_ENTITY: rx_entity,
                        CONF_RX_SWITCH_ENTITY: user_input.get(CONF_RX_SWITCH_ENTITY),
                        CONF_FREQUENCY_HZ: int(user_input[CONF_FREQUENCY_HZ]),
                    }
                    return await self.async_step_sniff_key()
                errors[CONF_RF_KEY] = "rf_key_or_rx_required"
            else:
                try:
                    normalized_key = _validate_rf_key(raw_key)
                except ValueError:
                    errors[CONF_RF_KEY] = "invalid_rf_key"
                else:
                    data: dict[str, Any] = {
                        CONF_NAME: user_input[CONF_NAME].strip(),
                        CONF_TX_ENTITY: user_input[CONF_TX_ENTITY],
                        CONF_FREQUENCY_HZ: int(user_input[CONF_FREQUENCY_HZ]),
                        CONF_RF_KEY: normalized_key,
                    }
                    if rx_entity:
                        data[CONF_RX_ENTITY] = rx_entity
                    if user_input.get(CONF_RX_SWITCH_ENTITY):
                        data[CONF_RX_SWITCH_ENTITY] = user_input[CONF_RX_SWITCH_ENTITY]
                    return self.async_create_entry(title=data[CONF_NAME], data=data)

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_NAME, default=DEFAULT_NAME): str,
                    vol.Required(CONF_TX_ENTITY): selector.EntitySelector(
                        selector.EntitySelectorConfig(domain="radio_frequency")
                    ),
                    vol.Optional(CONF_RX_ENTITY): selector.EntitySelector(
                        selector.EntitySelectorConfig(domain="radio_frequency")
                    ),
                    vol.Optional(CONF_RX_SWITCH_ENTITY): selector.EntitySelector(
                        selector.EntitySelectorConfig(domain="switch")
                    ),
                    vol.Required(
                        CONF_FREQUENCY_HZ, default=DEFAULT_FREQUENCY_HZ
                    ): selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=300_000_000,
                            max=928_000_000,
                            step=1000,
                            unit_of_measurement="Hz",
                            mode=selector.NumberSelectorMode.BOX,
                        )
                    ),
                    vol.Optional(CONF_RF_KEY, default=""): str,
                }
            ),
            errors=errors,
        )

    async def async_step_sniff_key(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Listen on the configured receiver entity to detect the 24-bit L2446 key."""
        errors: dict[str, str] = {}
        if user_input is not None:
            detected: Counter[str] = Counter()
            done_event = asyncio.Event()
            rx_entity = self._pending[CONF_RX_ENTITY]
            rx_switch = self._pending.get(CONF_RX_SWITCH_ENTITY)

            @callback
            def _on_signal(signal: RadioFrequencyReceivedSignal) -> bool:
                packet = decode_hamulight_timings(signal.timings)
                if packet is None:
                    return False
                detected[packet.rf_key] += 1
                if detected[packet.rf_key] >= SNIFF_TARGET_PACKETS:
                    done_event.set()
                return True

            unsub = async_subscribe_receiver(self.hass, rx_entity, _on_signal)
            try:
                if rx_switch:
                    await self.hass.services.async_call(
                        "switch",
                        "turn_on",
                        {"entity_id": rx_switch},
                        blocking=True,
                    )
                try:
                    await asyncio.wait_for(done_event.wait(), timeout=SNIFF_TIMEOUT_S)
                except TimeoutError:
                    pass
            finally:
                unsub()
                if rx_switch:
                    await self.hass.services.async_call(
                        "switch",
                        "turn_off",
                        {"entity_id": rx_switch},
                        blocking=False,
                    )

            if detected:
                best_key, _ = detected.most_common(1)[0]
                data: dict[str, Any] = {
                    CONF_NAME: self._pending[CONF_NAME],
                    CONF_TX_ENTITY: self._pending[CONF_TX_ENTITY],
                    CONF_RX_ENTITY: rx_entity,
                    CONF_FREQUENCY_HZ: self._pending[CONF_FREQUENCY_HZ],
                    CONF_RF_KEY: best_key,
                }
                if rx_switch:
                    data[CONF_RX_SWITCH_ENTITY] = rx_switch
                return self.async_create_entry(title=data[CONF_NAME], data=data)

            errors["base"] = "no_key_detected"

        return self.async_show_form(
            step_id="sniff_key",
            data_schema=vol.Schema({}),
            errors=errors,
        )


class HamulightOptionsFlow(OptionsFlow):
    """Allow tuning frequency, key, and entity bindings without re-adding the device."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        cfg = {**self.config_entry.data, **self.config_entry.options}

        if user_input is not None:
            try:
                normalized_key = _validate_rf_key(user_input[CONF_RF_KEY])
            except ValueError:
                errors[CONF_RF_KEY] = "invalid_rf_key"
            else:
                options: dict[str, Any] = {
                    CONF_FREQUENCY_HZ: int(user_input[CONF_FREQUENCY_HZ]),
                    CONF_TX_ENTITY: user_input[CONF_TX_ENTITY],
                    CONF_RF_KEY: normalized_key,
                }
                if user_input.get(CONF_RX_ENTITY):
                    options[CONF_RX_ENTITY] = user_input[CONF_RX_ENTITY]
                if user_input.get(CONF_RX_SWITCH_ENTITY):
                    options[CONF_RX_SWITCH_ENTITY] = user_input[CONF_RX_SWITCH_ENTITY]
                return self.async_create_entry(data=options)

        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_TX_ENTITY, default=cfg.get(CONF_TX_ENTITY)
                    ): selector.EntitySelector(
                        selector.EntitySelectorConfig(domain="radio_frequency")
                    ),
                    vol.Optional(
                        CONF_RX_ENTITY,
                        description={"suggested_value": cfg.get(CONF_RX_ENTITY)},
                    ): selector.EntitySelector(
                        selector.EntitySelectorConfig(domain="radio_frequency")
                    ),
                    vol.Optional(
                        CONF_RX_SWITCH_ENTITY,
                        description={"suggested_value": cfg.get(CONF_RX_SWITCH_ENTITY)},
                    ): selector.EntitySelector(
                        selector.EntitySelectorConfig(domain="switch")
                    ),
                    vol.Required(
                        CONF_FREQUENCY_HZ,
                        default=cfg.get(CONF_FREQUENCY_HZ, DEFAULT_FREQUENCY_HZ),
                    ): selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=300_000_000,
                            max=928_000_000,
                            step=1000,
                            unit_of_measurement="Hz",
                            mode=selector.NumberSelectorMode.BOX,
                        )
                    ),
                    vol.Required(CONF_RF_KEY, default=cfg.get(CONF_RF_KEY, "")): str,
                }
            ),
            errors=errors,
        )
