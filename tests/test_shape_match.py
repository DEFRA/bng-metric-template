"""Matching a part's recorded parent shape with a baseline geometry.

The export uses this to tell apart baseline features that share a
feature_uuid. A part's parent_geom can be spelled in any way QGIS or the
converters write WKT, so the comparison is of the numbers alone.
"""

import unittest

from tests import support  # noqa: F401  (puts the plugin on sys.path)

import gpkg_common
import gpkg_write

RING = [(455900.0, 285300.0), (455920.0, 285300.0),
        (455920.0, 285320.0), (455900.0, 285300.0)]


def ring_text(ring, shift=0.0):
    return ", ".join(f"{x + shift} {y}" for x, y in ring)


def matches(wkt, ring=RING):
    return gpkg_common.same_numbers(
        gpkg_common.wkt_numbers(wkt),
        gpkg_common.blob_numbers(gpkg_write.polygon_blob(ring)))


class ShapeMatchTest(unittest.TestCase):

    def test_the_shape_as_the_template_writes_it_matches(self):
        self.assertTrue(matches(f"Polygon (({ring_text(RING)}))"))

    def test_case_and_multi_polygon_do_not_matter(self):
        self.assertTrue(matches(f"mULTIpOLYGON ((({ring_text(RING)})))"))

    def test_trailing_zeros_do_not_matter(self):
        text = ", ".join(f"{x:.6f} {y:.1f}" for x, y in RING)
        self.assertTrue(matches(f"POLYGON (({text}))"))

    def test_a_coordinate_within_a_millimetre_matches(self):
        self.assertTrue(matches(f"POLYGON (({ring_text(RING, 0.0009)}))"))

    def test_a_coordinate_more_than_a_millimetre_away_does_not(self):
        self.assertFalse(matches(f"POLYGON (({ring_text(RING, 0.0011)}))"))

    def test_a_different_number_of_vertices_does_not_match(self):
        self.assertFalse(matches(f"POLYGON (({ring_text(RING[1:])}))"))

    def test_no_recorded_shape_matches_nothing(self):
        for wkt in (None, "", "POLYGON EMPTY"):
            with self.subTest(wkt=wkt):
                self.assertFalse(matches(wkt))

    def test_numbers_in_every_spelling_are_read(self):
        self.assertEqual([0.5, 1000.0, -2.0, 3.0],
                         gpkg_common.wkt_numbers("POINT (.5 1e3 -2 +3.)"))


if __name__ == "__main__":
    unittest.main()
