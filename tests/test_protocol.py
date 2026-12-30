"""Self-contained unit tests for the Hamulight Apex L2446 protocol encoder and decoder."""

from __future__ import annotations

from pathlib import Path
import sys
import types
import unittest

REPO_ROOT = Path(__file__).resolve().parents[1]
COMP_DIR = REPO_ROOT / "custom_components"

# Register minimal package stub so protocol module imports cleanly without HA installed
sys.path.insert(0, str(COMP_DIR))
pkg = types.ModuleType("hamulight_l2446")
pkg.__path__ = [str(COMP_DIR / "hamulight_l2446")]
sys.modules.setdefault("hamulight_l2446", pkg)

from hamulight_l2446.const import HAMULIGHT_BASE_PULSE_US, HAMULIGHT_STEPS  # noqa: E402
from hamulight_l2446.protocol import (  # noqa: E402
    HamulightRawCommand,
    build_main_timings,
    build_wakeup_timings,
    compute_checksum,
    decode_hamulight_timings,
    format_rf_key,
    key_bytes_lsb,
    parse_rf_key,
    snap_brightness,
)

# Synthetic test key (LSB-first bytes): 0xA1, 0xB2, 0xC3 (sum = 0x16)
TEST_KEY_HEX = "A1B2C3"
TEST_KEY_BITS = "1,0,0,0,0,1,0,1,0,1,0,0,1,1,0,1,1,1,0,0,0,0,1,1"


class TestHamulightProtocol(unittest.TestCase):
    def test_key_parsing_and_checksum(self) -> None:
        bits = parse_rf_key(TEST_KEY_BITS)
        self.assertEqual(format_rf_key(bits), TEST_KEY_BITS)
        self.assertEqual(key_bytes_lsb(bits), (0xA1, 0xB2, 0xC3))
        self.assertEqual(parse_rf_key(TEST_KEY_HEX), bits)
        self.assertEqual(parse_rf_key(f"0x{TEST_KEY_HEX}"), bits)

        # (0xA1 + 0xB2 + 0xC3) & 0xFF == 0x16
        self.assertEqual(compute_checksum(bits, 0x01, 0x00), 0x17)
        self.assertEqual(compute_checksum(bits, 0x02, 0x00), 0x18)
        self.assertEqual(compute_checksum(bits, 0x02, 0xFF), 0x17)
        self.assertEqual(compute_checksum(bits, 0x03, 0x03), 0x1C)
        self.assertEqual(compute_checksum(bits, 0x03, 0xE3), 0xFC)

        with self.assertRaises(ValueError):
            parse_rf_key("")
        with self.assertRaises(ValueError):
            parse_rf_key("1,0,1")
        with self.assertRaises(ValueError):
            parse_rf_key("ZZZZZZ")

    def test_snap_brightness(self) -> None:
        self.assertEqual(snap_brightness(0), 0)
        self.assertEqual(snap_brightness(-5), 0)
        self.assertEqual(snap_brightness(1), 3)
        self.assertEqual(snap_brightness(8), 3)
        self.assertEqual(snap_brightness(64), 59)
        self.assertEqual(snap_brightness(89), 87)
        self.assertEqual(snap_brightness(250), 255)
        self.assertEqual(snap_brightness(255), 255)
        for step in HAMULIGHT_STEPS:
            self.assertEqual(snap_brightness(step), step)

    def test_main_burst_structure(self) -> None:
        t_unit = HAMULIGHT_BASE_PULSE_US
        bits = parse_rf_key(TEST_KEY_HEX)

        for bursts in (6, 16):
            timings = build_main_timings(bits, 0x02, 0xFF, bursts=bursts)
            self.assertEqual(timings[:3], [-28 * t_unit, 1 * t_unit, -32 * t_unit])
            # Clean trailer: no orphaned preamble pulse
            self.assertEqual(timings[-2:], [2 * t_unit, -79 * t_unit])
            # Preamble (3) + bursts * (48 bits * 2) + (bursts - 1) * inter-gap (4) + trailer (2)
            expected_len = 3 + bursts * 96 + (bursts - 1) * 4 + 2
            self.assertEqual(len(timings), expected_len)

        with self.assertRaises(ValueError):
            build_main_timings(bits, 0x02, 0xFF, bursts=0)

    def test_wakeup_burst_structure(self) -> None:
        t_unit = HAMULIGHT_BASE_PULSE_US
        bits = parse_rf_key(TEST_KEY_HEX)
        wakeup = build_wakeup_timings(bits, 87)
        self.assertEqual(wakeup[:3], [-28 * t_unit, t_unit, -32 * t_unit])
        self.assertEqual(wakeup[-2:], [2 * t_unit, -77 * t_unit])
        self.assertEqual(len(wakeup), 3 + 48 * 2 + 2)

    def test_decode_round_trip_glitches_and_invalid_checksum(self) -> None:
        bits = parse_rf_key(TEST_KEY_HEX)
        cases = [
            (0x01, 0x00, 16),
            (0x02, 0x00, 6),
            (0x02, 0xFF, 6),
            (0x03, 143, 6),
        ]
        for mode, state_val, bursts in cases:
            with self.subTest(mode=mode, state_val=state_val):
                timings = build_main_timings(bits, mode, state_val, bursts=bursts)
                decoded = decode_hamulight_timings(timings)
                self.assertIsNotNone(decoded)
                assert decoded is not None
                self.assertEqual(decoded.rf_key, TEST_KEY_BITS)
                self.assertEqual(decoded.key_bytes, (0xA1, 0xB2, 0xC3))
                self.assertEqual(decoded.mode, mode)
                self.assertEqual(decoded.state_val, state_val)
                self.assertEqual(decoded.checksum, compute_checksum(bits, mode, state_val))

        # Foreign key with injected short glitches (< 300 µs)
        foreign_bits = parse_rf_key("123456")
        raw = build_main_timings(foreign_bits, 0x02, 0xFF, bursts=6)
        noisy: list[int] = []
        for idx, val in enumerate(raw):
            noisy.append(val)
            if idx in (12, 40, 88) and val > 1000:
                noisy.extend([-150, 150])
        decoded_foreign = decode_hamulight_timings(noisy)
        self.assertIsNotNone(decoded_foreign)
        assert decoded_foreign is not None
        self.assertEqual(decoded_foreign.key_bytes, (0x12, 0x34, 0x56))
        self.assertEqual(decoded_foreign.mode, 0x02)
        self.assertEqual(decoded_foreign.state_val, 0xFF)

        # Corrupt the final payload byte (checksum) in a single burst
        corrupted = build_main_timings(bits, 0x02, 0xFF, bursts=1)
        corrupted[-4], corrupted[-3] = corrupted[-3] * -1, corrupted[-4] * -1
        self.assertIsNone(decode_hamulight_timings(corrupted))

    def test_air_time(self) -> None:
        t_unit = HAMULIGHT_BASE_PULSE_US
        bits = parse_rf_key(TEST_KEY_HEX)
        timings = build_main_timings(bits, 0x02, 0xFF, bursts=6)
        cmd = HamulightRawCommand(frequency=433_920_000, timings=timings)
        # Preamble (61 T) + 6*(48*4 T) + 5*(41 T) + trailer (81 T) = 1499 T
        self.assertAlmostEqual(
            cmd.air_time_seconds(), 1499 * t_unit / 1_000_000.0, places=6
        )


if __name__ == "__main__":
    unittest.main()
