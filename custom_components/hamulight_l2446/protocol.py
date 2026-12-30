"""Hamulight Apex L2446 (BC2102 2-FSK) protocol encoder and decoder."""

from __future__ import annotations

from dataclasses import dataclass
import re

from .const import HAMULIGHT_BASE_PULSE_US, HAMULIGHT_STEPS

try:
    from rf_protocols import ModulationType, RadioFrequencyCommand
except ImportError:  # pragma: no cover - fallback for local unit tests outside HA
    from enum import StrEnum

    class ModulationType(StrEnum):
        OOK = "OOK"

    class RadioFrequencyCommand:
        def __init__(
            self,
            *,
            frequency: int,
            modulation: ModulationType,
            repeat_count: int = 0,
            symbol_rate: int | None = None,
            output_power: float | None = None,
        ) -> None:
            self.frequency = frequency
            self.modulation = modulation
            self.repeat_count = repeat_count
            self.symbol_rate = symbol_rate
            self.output_power = output_power


@dataclass(frozen=True, slots=True)
class DecodedHamulightPacket:
    """Decoded 48-bit Hamulight Apex L2446 packet."""

    key_bits: tuple[int, ...]
    key_bytes: tuple[int, int, int]
    mode: int
    state_val: int
    checksum: int

    @property
    def rf_key(self) -> str:
        """Return YAML-compatible 24-bit comma-separated key."""
        return format_rf_key(list(self.key_bits))


def parse_rf_key(key_str: str) -> list[int]:
    """Parse a 24-bit rf_key from comma-separated bits or 6-char hex LSB bytes."""
    cleaned = key_str.strip()
    if not cleaned:
        raise ValueError("rf_key must not be empty")

    # 24 comma-separated (or whitespace-separated) bits
    if "," in cleaned or set(cleaned) <= {"0", "1", " "}:
        tokens = [t for t in re.split(r"[\s,]+", cleaned) if t]
        if len(tokens) != 24 or any(t not in ("0", "1") for t in tokens):
            raise ValueError(
                f"Expected exactly 24 binary digits for rf_key, got {len(tokens)}"
            )
        return [int(t) for t in tokens]

    # Optional 6-hex-char notation (e.g. 'A1B2C3' or '0xA1B2C3'), LSB-first per byte
    hex_str = (
        cleaned.removeprefix("0x").removeprefix("0X").replace(":", "").replace(" ", "")
    )
    if len(hex_str) == 6 and re.fullmatch(r"[0-9a-fA-F]{6}", hex_str):
        raw_bytes = bytes.fromhex(hex_str)
        bits: list[int] = []
        for byte_val in raw_bytes:
            for bit_idx in range(8):
                bits.append((byte_val >> bit_idx) & 1)
        return bits

    raise ValueError(
        "rf_key must be 24 comma-separated bits (e.g. '1,1,1,...') or 6 hex chars (e.g. 'A1B2C3')"
    )


def format_rf_key(bits: list[int] | tuple[int, ...]) -> str:
    """Format 24 bits as YAML-compatible comma-separated string."""
    if len(bits) != 24:
        raise ValueError(f"Expected 24 bits, got {len(bits)}")
    return ",".join("1" if b else "0" for b in bits)


def key_bytes_lsb(bits: list[int] | tuple[int, ...]) -> tuple[int, int, int]:
    """Convert 24 bits to 3 LSB-first bytes."""
    if len(bits) != 24:
        raise ValueError(f"Expected 24 bits, got {len(bits)}")
    out: list[int] = []
    for byte_idx in range(3):
        val = 0
        for bit_idx in range(8):
            if bits[byte_idx * 8 + bit_idx]:
                val |= 1 << bit_idx
        out.append(val)
    return (out[0], out[1], out[2])


def compute_checksum(
    key_bits: list[int] | tuple[int, ...], mode: int, state_val: int
) -> int:
    """Compute universal Hamulight L2446 checksum: (k0 + k1 + k2 + mode + state) & 0xFF."""
    k0, k1, k2 = key_bytes_lsb(key_bits)
    return (k0 + k1 + k2 + (mode & 0xFF) + (state_val & 0xFF)) & 0xFF


def snap_brightness(raw_val: int) -> int:
    """Map 0..255 brightness to 0 (off) or the nearest of the 10 remote steps."""
    if raw_val <= 0:
        return 0
    if raw_val >= 255:
        return 255
    return min(HAMULIGHT_STEPS, key=lambda step: abs(raw_val - step))


def _append_bit(timings: list[int], bit: int, base_us: int) -> None:
    if bit:
        timings.append(3 * base_us)
        timings.append(-1 * base_us)
    else:
        timings.append(1 * base_us)
        timings.append(-3 * base_us)


def _append_byte_lsb(timings: list[int], value: int, base_us: int) -> None:
    for bit_idx in range(8):
        _append_bit(timings, (value >> bit_idx) & 1, base_us)


def _append_payload(
    timings: list[int],
    key_bits: list[int] | tuple[int, ...],
    mode: int,
    state_val: int,
    base_us: int,
) -> None:
    checksum = compute_checksum(key_bits, mode, state_val)
    for bit in key_bits:
        _append_bit(timings, bit, base_us)
    _append_byte_lsb(timings, mode & 0xFF, base_us)
    _append_byte_lsb(timings, state_val & 0xFF, base_us)
    _append_byte_lsb(timings, checksum, base_us)


def build_wakeup_timings(
    key_bits: list[int] | tuple[int, ...],
    state_val: int,
    base_us: int = HAMULIGHT_BASE_PULSE_US,
) -> list[int]:
    """Build the single wake-up burst sent before the 63 ms carrier-off gap when dimming."""
    if len(key_bits) != 24:
        raise ValueError(f"Expected 24 key bits, got {len(key_bits)}")
    timings: list[int] = [-28 * base_us, 1 * base_us, -32 * base_us]
    _append_payload(timings, key_bits, 0x03, state_val, base_us)
    timings.append(2 * base_us)
    timings.append(-77 * base_us)
    return timings


def build_main_timings(
    key_bits: list[int] | tuple[int, ...],
    mode: int,
    state_val: int,
    bursts: int = 6,
    base_us: int = HAMULIGHT_BASE_PULSE_US,
) -> list[int]:
    """Build the main burst block (6 bursts for ON/OFF/Dim, 16 bursts for Pairing)."""
    if len(key_bits) != 24:
        raise ValueError(f"Expected 24 key bits, got {len(key_bits)}")
    if bursts < 1:
        raise ValueError("bursts must be >= 1")

    timings: list[int] = [-28 * base_us, 1 * base_us, -32 * base_us]
    for rep in range(bursts):
        _append_payload(timings, key_bits, mode, state_val, base_us)
        if rep < bursts - 1:
            timings.append(2 * base_us)
            timings.append(-6 * base_us)
            timings.append(1 * base_us)
            timings.append(-32 * base_us)
        else:
            # Clean final trailer without an orphaned preamble pulse
            timings.append(2 * base_us)
            timings.append(-79 * base_us)
    return timings


class HamulightRawCommand(RadioFrequencyCommand):
    """Raw timing command carrying a single Hamulight L2446 burst block."""

    def __init__(self, *, frequency: int, timings: list[int]) -> None:
        super().__init__(
            frequency=frequency,
            modulation=ModulationType.OOK,
            repeat_count=0,
        )
        self._timings = timings

    def get_raw_timings(self) -> list[int]:
        return self._timings

    def air_time_seconds(self) -> float:
        return sum(abs(t) for t in self._timings) / 1_000_000.0


def decode_hamulight_timings(raw_timings: list[int]) -> DecodedHamulightPacket | None:
    """Decode a raw signed-microsecond pulse stream into a Hamulight packet.

    Mirrors the glitch cleaner, pulse classifier, and universal checksum validator
    verified against real CC1101 ASK/OOK captures of the Apex L2446 remote.
    """
    if len(raw_timings) < 96:
        return None

    # Signal cleaning (merge glitches shorter than 300 µs and combine same-sign runs)
    clean_x: list[int] = []
    current_val = raw_timings[0]
    for val in raw_timings[1:]:
        if abs(val) < 300:
            if (current_val > 0 and val < 0) or (current_val < 0 and val > 0):
                current_val += abs(val) if current_val > 0 else -abs(val)
            else:
                current_val += val
        elif (current_val > 0 and val > 0) or (current_val < 0 and val < 0):
            current_val += val
        else:
            clean_x.append(current_val)
            current_val = val
    clean_x.append(current_val)

    if len(clean_x) < 96:
        return None

    # Extract bits from positive mark durations (excluding the trailing entry)
    bits: list[int] = []
    for mark in clean_x[:-1]:
        if mark < 0:
            continue
        if mark > 600:
            bits.append(1)
        elif 200 < mark <= 600:
            bits.append(0)

    if len(bits) < 48:
        return None

    # Sliding window over 48-bit payloads (LSB-first)
    for start_bit in range(len(bits) - 48 + 1):
        k0 = k1 = k2 = mode = state_val = checksum = 0
        for i in range(8):
            if bits[start_bit + i]:
                k0 |= 1 << i
            if bits[start_bit + 8 + i]:
                k1 |= 1 << i
            if bits[start_bit + 16 + i]:
                k2 |= 1 << i
            if bits[start_bit + 24 + i]:
                mode |= 1 << i
            if bits[start_bit + 32 + i]:
                state_val |= 1 << i
            if bits[start_bit + 40 + i]:
                checksum |= 1 << i

        if (k0 | k1 | k2) == 0:
            continue

        valid_mode_state = (
            (mode == 0x01 and state_val == 0x00)
            or (mode == 0x02 and state_val in (0x00, 0xFF))
            or (mode == 0x03 and state_val > 0)
        )
        expected = (k0 + k1 + k2 + mode + state_val) & 0xFF
        if valid_mode_state and checksum == expected:
            return DecodedHamulightPacket(
                key_bits=tuple(bits[start_bit : start_bit + 24]),
                key_bytes=(k0, k1, k2),
                mode=mode,
                state_val=state_val,
                checksum=checksum,
            )

    return None
