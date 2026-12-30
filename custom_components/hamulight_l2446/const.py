"""Constants for the Hamulight Apex L2446 integration."""

from __future__ import annotations

DOMAIN = "hamulight_l2446"
SHARED_TX_LOCKS_KEY = "radio_frequency_tx_locks"

CONF_NAME = "name"
CONF_TX_ENTITY = "tx_entity"
CONF_RX_ENTITY = "rx_entity"
CONF_RX_SWITCH_ENTITY = "rx_switch_entity"
CONF_FREQUENCY_HZ = "frequency_hz"
CONF_RF_KEY = "rf_key"

DEFAULT_NAME = "Hamulight L2446"
DEFAULT_FREQUENCY_HZ = 433_920_000

# Fixed dimming levels of the original Hamulight Apex L2446 remote (D1..D9 + ON)
HAMULIGHT_STEPS: tuple[int, ...] = (3, 31, 59, 87, 115, 143, 171, 199, 227, 255)
HAMULIGHT_BASE_PULSE_US = 415
HAMULIGHT_MODE_PAIR = 0x01
HAMULIGHT_MODE_SWITCH = 0x02
HAMULIGHT_MODE_DIM = 0x03
HAMULIGHT_DIM_WAKEUP_GAP_S = 0.063
HAMULIGHT_POST_TX_GAP_S = 0.050
HAMULIGHT_PAIR_BURSTS = 16
HAMULIGHT_DEFAULT_BURSTS = 6
HAMULIGHT_PAIR_POST_TX_GAP_S = 0.100

SNIFF_TIMEOUT_S = 15.0
SNIFF_TARGET_PACKETS = 4
