"""Verify Stage II model views. Run as a module to compare local bridge encodings."""

from copy import deepcopy
from unittest import TestCase

from ml_brain.policies.observations import compact, compress_state, economy, table


def _view(view, obs=None):
    state = {"ordered_commands": [], "opening_observation": view}
    return compress_state(state, obs or view)["opening_observation"]


def _bytes(value):
    return len(compact(value).encode())


def territory_sizes(tiles):
    """Identical visible tiles in each encoding. TSV cells are JSON, including strings."""
    data = table(tiles)
    columns, rows = data["columns"], data["rows"]
    if not any(row[-1] for row in rows):
        columns, rows = columns[:-1], [row[:-1] for row in rows]
    vectors = dict(zip(columns, zip(*rows, strict=True), strict=True))
    tsv = "\n".join(["\t".join(columns), *("\t".join(map(compact, row)) for row in rows)])
    return {"tiles": len(tiles), "json": _bytes(tiles), "column_vectors": _bytes(vectors),
            "tsv": len(tsv.encode()), "stage_2": _bytes(_view({"territory": tiles})["territory"])}


class CompressionTest(TestCase):
    def test_inventory_flows_and_pending_materials_remain_separate(self):
        stock = {f"Material_{n}": 5 for n in range(10)}
        obs = {
            "inventory": {"stored": stock, "capacity": 100, "stored_total": 50,
                          "pending": {"Material_0": 2}},
            "needs_per_turn": {**stock, "Material_0": 0},
            "last_turn": {"produced": stock, "production_consumed": {"Material_0": 6},
                          "population_consumed": {}, "project_consumed": {},
                          "satisfaction_percent": 1.0, "missing_needs": [],
                          "trade_reserved": {"Material_0": 3}},
        }
        view = _view(economy(obs), obs)
        self.assertEqual(view["capacity"], 100)
        resources = view["resources"]
        row = dict(zip(resources["columns"], resources["rows"][0], strict=True))
        self.assertEqual(row, {"resource": "Material_0", "stock": 5, "needs": 0,
                               "stock_minus_needs": 5, "last_production_minus_consumption": -1,
                               "last_trade_reserved": 3, "pending": 2})
        self.assertIsNone(resources["rows"][1][-1])
        sparse = {"inventory": {"stored": {"A": 0}}}
        self.assertEqual(_view(economy(sparse), sparse), economy(sparse))

    def test_selected_history_preserves_age_and_excludes_other_markets(self):
        selected = {"market": 7, "observed_turn": 4, "offers": {"Wood": {"unit_price_limit": 3}}}
        obs = {"trade": {"known_markets": [selected, {"market": 9, "offers": {"Secret": 9}}]}}
        view = {"trade": {"known_markets": [selected], "market_offers": [], "limits": {"offer_slots": 2}}}
        trade = _view(view, obs)["trade"]
        self.assertEqual(trade, {"historical_markets": [selected], "market_offers": [],
                                 "limits": {"offer_slots": 2}})

    def test_packet_history_preserves_order_sites_and_optional_fields(self):
        sites = [{"site": i, "position": {"x": i, "y": 2}} for i in (8, 3)]
        sites[0]["deposit"] = None
        commands = [{"type": "set_building_workers", "building_id": 1, "workers": i} for i in range(5)]
        state = {"opening_observation": {}, "ordered_commands": commands, "sites": table(sites)}
        original = deepcopy(state)
        result = compress_state(state, {})
        self.assertEqual(result["ordered_commands"], commands)
        self.assertTrue(result["commands_pending"])
        self.assertEqual(result["sites"], {"columns": ["position.x", "position.y", "site", "extras"],
                                           "rows": [[8, 2, 8, {"deposit": None}], [3, 2, 3, {}]]})
        self.assertEqual(state, original)
        self.assertEqual(compress_state(state, {}), result)

    def test_military_and_diplomacy_keep_entity_keys(self):
        result = _view({
            "military": {"conscription": {"1": {"available": 0}, "7": {"available": 4}}},
            "diplomacy": {"relations": {"3": {"relation": {"state": "war"}},
                                        "8": {"relation": {"state": "neutral"}}}},
        })
        self.assertEqual(result["military"]["conscription"]["rows"], [[0, "1"], [4, "7"]])
        self.assertEqual(result["diplomacy"]["relations"]["rows"], [["3", "war"], ["8", "neutral"]])

    def test_encoding_sizes_are_utf8_bytes(self):
        tiles = [{"position": {"x": n, "y": 2}, "terrain": "łąka"} for n in range(48)]
        sizes = territory_sizes(tiles)
        self.assertGreater(sizes["json"], len(compact(tiles)))
        self.assertLess(sizes["stage_2"], sizes["json"])


if __name__ == "__main__":
    from pathlib import Path
    from ml_brain import DualRoleEnvironment

    bridge = Path("target/debug/simulation_bridge")
    with DualRoleEnvironment(bridge if bridge.exists() else bridge.with_suffix(".exe"),
                             "scenarios/continental-training.toml", command_limit=5) as env:
        print(territory_sizes(env.reset(2026).settlement_observations[0]["territory"]))
