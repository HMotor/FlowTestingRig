import unittest

from ui.fine_adjuster import closeness_colour, gauge_position


class GaugeScaleTests(unittest.TestCase):
    def test_centre_edges_and_off_scale(self) -> None:
        self.assertEqual(gauge_position(0.0, 0.1), (0.0, False))
        self.assertEqual(gauge_position(0.1, 0.1), (1.0, False))
        self.assertEqual(gauge_position(-0.1, 0.1), (-1.0, False))
        self.assertEqual(gauge_position(-0.5, 0.1), (-1.0, True))
        self.assertEqual(gauge_position(0.5, 0.1), (1.0, True))

    def test_middle_is_magnified(self) -> None:
        position, off_scale = gauge_position(0.001, 0.1)  # 1 % of the band
        self.assertAlmostEqual(position, 0.1)            # 10 % of the half-width
        self.assertFalse(off_scale)

    def test_colour_green_at_target_red_at_edge(self) -> None:
        self.assertAlmostEqual(closeness_colour(0.0).hueF() * 360, 120, delta=1)
        self.assertAlmostEqual(closeness_colour(1.0).hueF() * 360, 0, delta=1)
        self.assertAlmostEqual(closeness_colour(-1.0).hueF() * 360, 0, delta=1)


if __name__ == "__main__":
    unittest.main()
