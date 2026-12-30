# Hamulight Apex L2446 for Home Assistant

[![Validate](https://img.shields.io/github/actions/workflow/status/darth-hp/ha-hamulight-l2446/validate.yml?branch=main&label=Validate)](https://github.com/darth-hp/ha-hamulight-l2446/actions/workflows/validate.yml)
[![Home Assistant Marketplace](https://img.shields.io/badge/HA%20Marketplace-Custom-41BDF5.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=darth-hp&repository=ha-hamulight-l2446&category=integration)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-blue.svg)](LICENSE)

[![Open your Home Assistant instance and open a repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=darth-hp&repository=ha-hamulight-l2446&category=integration)

Control **Hamulight Apex L2446** 433 MHz **2-FSK** garden and pergola lighting in Home Assistant through any compatible `radio_frequency` transmitter entity.

> **Looking for the RF protocol analysis or an all-in-one standalone ESPHome firmware?** See [`darth-hp/Hamulight-L2446-Emulator-ESPhome`](https://github.com/darth-hp/Hamulight-L2446-Emulator-ESPhome).

## Features

* **On/Off & 10 fixed dimming levels** (`D1`–`D9` + `ON`), snapping any brightness slider value to the nearest hardware step.
* **Hardware-accurate dimming sequence:** sends the wake-up burst followed by the required **63 ms carrier-off gap** before the main 6-burst dimming block.
* **16-burst Pairing button** (`config` entity) to pair directly with your L2446 receiver.
* **Automatic 24-bit key detection:** leave `rf_key` blank during setup (with an RX sniffer configured) to sniff your original remote's key, or use the diagnostic **Detect key** button later.
* **Per-device TX crystal offset calibration:** adjust the exact TX frequency in Hz directly from the integration's **Configure** dialog without reflashing your radio bridge.
* **Cross-integration TX lock:** synchronizes transmissions per physical transceiver via `hass.data["radio_frequency_tx_locks"]`, so sibling integrations sharing the same CC1101 never collide.

## Prerequisites

You need a **2-FSK-capable** Home Assistant `radio_frequency` transmitter entity (e.g. `CC1101 2-FSK 25kHz TX`).

* **Recommended hardware bridge:** [`darth-hp/esphome-cc1101-rf-proxy`](https://github.com/darth-hp/esphome-cc1101-rf-proxy) (ESP32 + CC1101, silent `IDLE` by default, on-demand `RX Sniffer (30s)`).

## Installation

### Via Home Assistant Marketplace (recommended)

1. Click the **Open in Marketplace** badge above, or go to **Settings → Marketplace → ⋮ → Custom repositories**, add `https://github.com/darth-hp/ha-hamulight-l2446` as **Integration**, and install **Hamulight Apex L2446**.
2. Restart Home Assistant.

*(Manual install: copy `custom_components/hamulight_l2446/` into `/config/custom_components/hamulight_l2446/` and restart Home Assistant.)*

## Configuration

Go to **Settings → Devices & Services → Add Integration → Hamulight Apex L2446**:

1. Enter a **Name** for the light.
2. Select your **2-FSK transmitter** entity (e.g. `CC1101 2-FSK 25kHz TX`).
3. *(Optional)* Select your **RX sniffer** `radio_frequency` entity and diagnostic **RX sniffer switch** (e.g. `RX Sniffer (30s)`) for automatic key detection.
4. Enter the **TX frequency in Hz** (default `433920000`; compensate CC1101 crystal offset if needed, e.g. `433935000` for `-15 kHz`).
5. Enter your 24-bit **`rf_key`** (24 comma-separated bits or 6 hex characters, LSB-first per byte) — or leave it blank to automatically sniff the key from your original remote.

## Running Tests

The protocol unit tests are self-contained and require no Home Assistant installation:

```bash
python3 -m unittest discover -s tests -v
```

## License

Licensed under the [Apache License 2.0](LICENSE).
