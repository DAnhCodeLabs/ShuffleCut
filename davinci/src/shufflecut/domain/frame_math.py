"""Exact frame-rate and timecode conversion helpers."""

from __future__ import annotations

import re
from fractions import Fraction

from .models import RationalFrameRate

_KNOWN_RATES = {
    "23.976": Fraction(24000, 1001),
    "29.97": Fraction(30000, 1001),
    "47.952": Fraction(48000, 1001),
    "59.94": Fraction(60000, 1001),
    "119.88": Fraction(120000, 1001),
}


def parse_frame_rate(value: object) -> RationalFrameRate:
    if isinstance(value, bool):
        raise ValueError("Boolean is not a valid frame rate")
    text = str(value).strip()
    if not text:
        raise ValueError("Frame rate is empty")
    if re.search(r"-\s*\d", text):
        raise ValueError("Frame rate must be positive: %r" % text)
    upper = text.upper()
    drop_frame = re.search(r"(?<!N)DF\b", upper) is not None or ";" in upper
    fraction_match = re.search(r"(?<![\d-])(\d+)\s*/\s*(\d+)(?!\d)", text)
    numeric_match = re.search(r"(?<![\d-])\d+(?:[.,]\d+)?", text)
    if fraction_match is not None:
        numerator, denominator = (int(part) for part in fraction_match.groups())
        if denominator == 0:
            raise ValueError("Frame rate denominator cannot be zero")
        rate = Fraction(numerator, denominator)
    elif numeric_match is not None:
        numeric = numeric_match.group(0).replace(",", ".")
        if "." in numeric:
            numeric = numeric.rstrip("0").rstrip(".")
        rate = _KNOWN_RATES.get(numeric, Fraction(numeric))
    else:
        raise ValueError("Frame rate does not contain a numeric value: %r" % text)
    if rate <= 0:
        raise ValueError("Frame rate must be positive: %r" % text)
    nominal = int(rate + Fraction(1, 2))
    if drop_frame and rate not in (Fraction(30000, 1001), Fraction(60000, 1001)):
        raise ValueError("Drop-frame mode is only supported for 29.97 or 59.94 FPS")
    return RationalFrameRate(
        numerator=rate.numerator,
        denominator=rate.denominator,
        nominal_fps=nominal,
        drop_frame=drop_frame,
        source_text=text,
    )


def timecode_to_frames(timecode: str, rate: RationalFrameRate) -> int:
    match = re.fullmatch(r"\s*(\d{1,2}):(\d{2}):(\d{2})[:;](\d{2})\s*", timecode)
    if match is None:
        raise ValueError("Invalid SMPTE timecode: %r" % timecode)
    hours, minutes, seconds, frames = (int(part) for part in match.groups())
    if minutes >= 60 or seconds >= 60 or frames >= rate.nominal_fps:
        raise ValueError("Timecode field is out of range: %r" % timecode)
    total = ((hours * 3600 + minutes * 60 + seconds) * rate.nominal_fps) + frames
    if rate.drop_frame:
        drop_count = 2 if rate.nominal_fps == 30 else 4
        total_minutes = hours * 60 + minutes
        total -= drop_count * (total_minutes - total_minutes // 10)
    return total


def frames_to_seconds_text(frames: int, rate: RationalFrameRate, decimals: int = 3) -> str:
    if frames < 0:
        raise ValueError("Frame count cannot be negative")
    seconds = Fraction(frames, 1) / rate.fraction
    return ("%%.%df" % decimals) % float(seconds)

