from __future__ import annotations

import unittest

from shufflecut.domain.frame_math import parse_frame_rate, timecode_to_frames


class FrameMathTests(unittest.TestCase):
    def test_fractional_rate_with_trailing_zero_is_normalized(self) -> None:
        rate = parse_frame_rate("29.970")
        self.assertEqual((rate.numerator, rate.denominator), (30000, 1001))

    def test_fractional_rate_is_exact(self) -> None:
        rate = parse_frame_rate("29.97 DF")
        self.assertEqual((rate.numerator, rate.denominator), (30000, 1001))
        self.assertTrue(rate.drop_frame)
        self.assertEqual(rate.frames_for_seconds(1), 30)

    def test_rational_rate_is_exact(self) -> None:
        rate = parse_frame_rate("30000/1001")
        self.assertEqual((rate.numerator, rate.denominator), (30000, 1001))

    def test_decimal_comma_rate_is_supported(self) -> None:
        rate = parse_frame_rate("29,970")
        self.assertEqual((rate.numerator, rate.denominator), (30000, 1001))

    def test_non_drop_label_is_not_read_as_drop_frame(self) -> None:
        self.assertFalse(parse_frame_rate("29.97 NDF").drop_frame)
        self.assertFalse(parse_frame_rate("24 NDF").drop_frame)
        self.assertTrue(parse_frame_rate("59.94DF").drop_frame)

    def test_negative_rate_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            parse_frame_rate("-24")

    def test_drop_frame_minute_and_tenth_minute(self) -> None:
        rate = parse_frame_rate("29.97 DF")
        self.assertEqual(timecode_to_frames("00:01:00;02", rate), 1800)
        self.assertEqual(timecode_to_frames("00:10:00;00", rate), 17982)

    def test_invalid_drop_frame_rate_rejected(self) -> None:
        with self.assertRaises(ValueError):
            parse_frame_rate("24 DF")


if __name__ == "__main__":
    unittest.main()

