import unittest

from hosts_manager import theme


class RoundedPixelsTest(unittest.TestCase):
    def setUp(self):
        self.rows = theme.rounded_pixels(24, 8, "#ff0000", "#0000ff", "#ffffff")

    def test_square_of_requested_size(self):
        self.assertEqual((len(self.rows), len(self.rows[0])), (24, 24))

    def test_corner_shows_background_edge_shows_border_centre_shows_fill(self):
        self.assertEqual(self.rows[0][0], "#ffffff")
        self.assertEqual(self.rows[0][12], "#0000ff")
        self.assertEqual(self.rows[12][0], "#0000ff")
        self.assertEqual(self.rows[12][12], "#ff0000")

    def test_curve_is_smoothed(self):
        colours = {colour for row in self.rows for colour in row}
        self.assertGreater(len(colours), 3)


class ContrastTest(unittest.TestCase):
    def test_ratio_formula(self):
        self.assertAlmostEqual(theme.contrast("#000000", "#ffffff"), 21.0, places=1)
        self.assertAlmostEqual(theme.contrast("#777777", "#ffffff"), 4.48, places=2)

    def check(self, pairs, minimum, names):
        for name in names:
            colours = theme.PALETTES[name]
            for front, back in pairs:
                with self.subTest(theme=name, front=front, back=back):
                    ratio = theme.contrast(colours[front], colours[back])
                    self.assertGreaterEqual(round(ratio, 2), minimum)

    def test_every_theme_defines_the_same_colours(self):
        keys = {frozenset(p) for p in theme.PALETTES.values()}
        self.assertEqual((len(theme.PALETTES), len(keys)), (3, 1))

    def test_text_meets_wcag_aa(self):
        pairs = [
            *[(front, back) for front in ("text", "muted")
              for back in ("background", "surface", "stripe")],
            ("text", "selection"), ("text", "hover"),
            ("on_accent", "accent"), ("on_accent", "accent_hover"),
            ("on_accent", "accent_pressed"), ("soft_text", "soft"),
            ("danger", "surface"), ("danger", "stripe"), ("danger", "selection"),
            ("danger", "danger_soft"), ("on_danger", "danger"),
            ("warning", "surface"), ("success", "background"), ("warning", "background"),
            ("danger", "background"),
        ]
        self.check(pairs, 4.5, theme.PALETTES)

    def test_control_edges_and_focus_ring_are_visible(self):
        pairs = [
            *[("control", back) for back in ("background", "surface")],
            *[("focus", back) for back in ("background", "surface")],
            ("accent", "background"), ("accent", "surface"),
        ]
        self.check(pairs, 3.0, theme.PALETTES)

    def test_high_contrast_theme_meets_aaa_for_text(self):
        pairs = [("text", "background"), ("muted", "surface"), ("text", "selection"),
                 ("danger", "surface"), ("on_accent", "accent")]
        self.check(pairs, 7.0, ["contrast"])


if __name__ == "__main__":
    unittest.main()
