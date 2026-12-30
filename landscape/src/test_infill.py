"""Synthetic fixtures for street setbacks, traversable columns and protected lots."""
import unittest
from unittest.mock import patch

import numpy as np
import shapely as sh

from arcades import arcades
from infill import cut_overhangs, exclusions, ground_options, supported


def row(p, options=None):
    return (p, 'test', 'town', 9.75, 3, 42, 'estimated', [], options or {})


ROAD = (sh.LineString([(-50, 0), (100, 0)]), 'tertiary', 7, False, 0, 'frontage')


class InfillTests(unittest.TestCase):
    def test_setback(self):
        polygon = sh.box(1, 2, 14, 17)
        buildings = [row(polygon, ground_options([sh.box(1, 3.65, 14, 17)], 3.25))]
        original = ROAD[0].wkb
        self.assertEqual(cut_overhangs(buildings, [ROAD]), 1)
        self.assertGreater(buildings[0][0].distance(ROAD[0]), ROAD[2] / 2)
        self.assertTrue(polygon.covers(buildings[0][0]))
        self.assertEqual(ROAD[0].wkb, original)

    def test_walkway_and_boundary(self):
        buildings = [row(sh.box(i*10, 5, i*10+9.95, 18)) for i in range(6)]
        with patch('arcades.REG', sh.box(2, -20, 80, 80)):
            arcades(buildings, [ROAD])
        self.assertNotIn('arcade', buildings[0][-1])
        for *_, opt in buildings[1:]:
            self.assertGreaterEqual(opt['arcade'][2], 2)
            for ring in opt['ground']:
                self.assertFalse(sh.Polygon(ring).intersects(sh.box(0, 5.95, 70, 7.15)))

    def test_no_grade_excavation(self):
        with patch.multiple('infill', E=0, N=0):
            steep = np.tile(np.arange(6)*30, (6, 1))
            shell = row(sh.box(1, 1, 19, 11))
            self.assertFalse(supported(shell, steep))
            self.assertTrue(supported(shell, np.zeros_like(steep)))

    def test_court_with_address_support(self):
        from infill import screening
        lot = row(sh.box(4, 6, 10, 16), dict(bay=6, interior=False))
        campus = (sh.box(0, 18, 60, 44), 'civic', 'public', 10, 3, 0, 'osm_lv', [], {})
        sites = sh.STRtree([sh.Point(6, 10), sh.Point(8, 10)])
        with patch('infill.sites', return_value=sites):
            self.assertIsNone(screening([lot], [ROAD], [], [], [])(lot))
            reject = screening([lot,campus], [ROAD], [], [], [])
            self.assertEqual(reject(lot), 'large_neighbour')
            self.assertIsNone(reject(campus))
            self.assertEqual(screening([lot], [ROAD], [], [lot[0]], [])(lot), 'campus')
            self.assertEqual(screening([lot], [ROAD], [], [], [lot[0]])(lot), 'underpass')

    def test_unconfirmed_station(self):
        from collections import Counter
        from clearance import lower_structure
        p = sh.box(0, 0, 30, 12)
        edge = [(sh.box(-10, -4, 1, 15), 'rail', 'track', 12)]
        for tags in [{'building':'transportation'}, {'building':'train_station','layer':'0'},
                     {'building:part':'roof','layer':'1'}]:
            opt, _, _ = lower_structure(p, 'test', tags, 'station', 12, edge, {}, Counter())
            self.assertNotIn('piers', opt)

    def test_land_exclusions(self):
        use = [('parking', sh.box(40, 5, 50, 8)), ('school', sh.box(40, 10, 50, 25))]
        cover = np.array([[50, 10, 40, 80]], dtype='u1')
        with patch.multiple('infill', E=0, N=0):
            zones = sh.union_all(exclusions([ROAD], use, [], sh.Polygon(), cover))
        for point in [(2, 0), (15, 7), (25, 7), (35, 7), (45, 6), (45, 12)]:
            self.assertTrue(zones.covers(sh.Point(point)))
        self.assertFalse(zones.intersects(sh.Point(6, 7)))


if __name__ == '__main__':
    unittest.main()
