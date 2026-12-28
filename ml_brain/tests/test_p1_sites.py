"""Legal V3 positions are opaque. Ranking and vectors use local properties."""
from unittest import TestCase

from ml_brain.policies.sites import describe, rank


class SiteTests(TestCase):
    def setUp(self):
        self.obs = {
            "building_types": [
                dict(building_type="camp", recipes=[dict(outputs={"Wood": 100})],
                     biome_efficiencies={"forest": 100, "grassland": 50}),
                dict(building_type="warehouse"),
                dict(building_type="mine", required_deposit="Coal"),
                dict(building_type="port", requires_coast=True),
            ],
            "territory": [
                dict(elevation="plains", moisture="humid", buildable=True,
                     position={"x": i, "y": 2}, access_efficiency=1-i/100)
                for i in range(64)
            ],
        }
        self.tiles = self.obs["territory"]
        self.tiles[0].update(deposit="Coal")
        self.tiles[1].update(coastal=True)

    def test_domain_and_control(self):
        for size in (0, 1, 7, 8, 9, 64):
            legal = range(size)
            for k in (1, 5, 8, 10, None):
                ids = rank(self.obs, "camp", legal, k)
                self.assertEqual(len(set(ids)), min(size, k or size))
                self.assertTrue(set(ids) <= set(legal))
                self.assertEqual(ids, rank(self.obs, "camp", reversed(legal), k))
        self.assertEqual(rank(self.obs, "mine", [0], 8), (0,))
        self.assertEqual(rank(self.obs, "port", [1], 8), (1,))
        with self.assertRaises(ValueError):
            rank(self.obs, "camp", [0], 0)

    def test_unique_and_alternative_deposits(self):
        self.tiles[2]["access_efficiency"] = 1.
        uses = dict(mine=(0,), port=(1,))
        rows = describe(self.obs, "camp", range(8), uses)
        self.assertEqual(rows[0]["productivity"], rows[2]["productivity"])
        self.assertEqual(rows[0]["unique"], 1.)
        self.assertEqual(rows[1]["coast_rarity"], 1.)
        self.assertEqual(rows[2]["opportunity"], 0.)
        self.tiles[3]["deposit"] = "Coal"
        rows = describe(self.obs, "camp", range(8), dict(mine=(0, 3)))
        self.assertEqual(rows[0]["deposit_rarity"], .5)
        self.assertEqual(rows[0]["unique"], 0.)
        self.assertGreater(rows[0]["other_alternatives"], 0.)

    def test_productive_and_passive(self):
        self.tiles[0]["moisture"] = "normal"
        self.assertEqual(rank(self.obs, "camp", range(64), 8)[0], 1)
        self.assertEqual(rank(self.obs, "warehouse", range(64), 8)[0], 2)
        rows = describe(self.obs, "camp", range(64))
        self.assertEqual(rows[0]["productivity"], .5)
        self.assertGreater(rows[1]["productivity"], rows[2]["productivity"])
        self.assertTrue(all(0 <= v <= 1 for row in rows.values() for v in row.values()))

    def test_extra_ties_do_not_shift_productivity_rank(self):
        before = describe(self.obs, "camp", range(8))
        self.tiles.append(dict(self.tiles[0]))
        after = describe(self.obs, "camp", [*range(8), len(self.tiles)-1])
        for i, row in before.items():
            self.assertEqual(row["rank"], after[i]["rank"])

    def test_renumbering_preserves_properties(self):
        ids = rank(self.obs, "camp", range(64), 8)
        rows = describe(self.obs, "camp", range(64))
        self.tiles.reverse()
        self.assertEqual(ids, tuple(63-i for i in rank(self.obs, "camp", range(64), 8)))
        self.assertEqual(rows, {63-i: row for i, row in describe(self.obs, "camp", range(64)).items()})
