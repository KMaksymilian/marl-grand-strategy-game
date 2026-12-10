"""Collect construction, grain, bread and trade evidence for the commute comparison."""

from collections import Counter, deque
from statistics import mean

from ml_brain.balancing import runner
from ml_brain.balancing.policies import _best_site, _position

from .investment_experiment import InvestmentTrail


COMMUTE_FIELD = "commute_multiplier"
CHAIN_BUILDINGS = ("plantation", "bakery", "brewery")


def _grain_consumers(buildings, blueprints):
    for building in buildings:
        if not building["current_workers"]:
            continue
        recipes = blueprints[building["building_type"]]["recipes"]
        selected = building.get("selected_recipe_id")
        for recipe in recipes:
            if selected is not None and recipe.get("id") != selected:
                continue
            if selected is None and len(recipes) != 1:
                continue
            if recipe["inputs"].get("Grain", 0):
                yield building["building_type"]


class CommuteTrail(InvestmentTrail):
    def __init__(self, opening):
        super().__init__(opening)
        self.chain_totals = Counter()
        self.trade_units = Counter()
        self.samples = {}
        self.conflicts = []
        self.opening_population = opening["population"]
        self.opening_remaining = {m: self.opening_stock.get(m, 0) for m in ("Grain", "Bread")}
        self.opening_depleted = {m: 0 for m, amount in self.opening_remaining.items() if not amount}
        self.after_opening = {m: Counter() for m in self.opening_remaining}
        self.no_bread_streak = Counter()
        self.last_bread_turns = deque(maxlen=100)

    def record_construction(self, opening, actions, results):
        for result in results:
            outcome = result["outcome"]
            action = actions[result["index"]]
            if action["type"] != "construct" or outcome["status"] != "applied":
                continue
            project = self.projects[outcome["effect"]["project_id"]]
            sites = [tile for tile in opening["territory"] if tile["buildable"]]
            site = next((tile for tile in sites if tile["position"] == action["position"]), {})
            project["commute_before"] = site.get(COMMUTE_FIELD)
            if project["commute_before"] is not None and "location_productivity" in project:
                project["commute_matches"] = project["commute_before"] == project["location_productivity"]
            if len(self.conflicts) < 3 and action["building_type"] != "bakery":
                self._record_bakery_conflict(opening, project, sites)

    def _record_bakery_conflict(self, opening, project, sites):
        bakery = self.blueprints.get("bakery")
        if bakery is None or any(b["building_type"] == "bakery" for b in opening["buildings"]):
            return
        if not project["commute_before"]:
            return
        deposits = {tile.get("deposit") for tile in opening["territory"] if tile["elevation"] != "ocean"}
        exact = {_position(tile): (tile.get(COMMUTE_FIELD) or 0, 0) for tile in sites}
        occupied = project["position"]
        if _best_site([tile for tile in sites if tile["position"] == occupied], bakery, deposits, exact) is None:
            return
        remaining = [tile for tile in sites if tile["position"] != occupied]
        if _best_site(remaining, bakery, deposits, exact) is not None:
            return
        stock = opening["inventory"]["stored"]
        cost = bakery["construction_resources"]
        last = opening["last_turn"] or {}
        self.conflicts.append({
            "turn": project["queued_turn"],
            "winner": project["building_type"],
            "position": occupied,
            "commute_before": project["commute_before"],
            "remaining_productive_bakery_sites": 0,
            "bakery_stock_less_cost": {m: stock.get(m, 0) - q for m, q in cost.items()},
            "grain_opening": stock.get("Grain", 0),
            "grain_need": opening["needs_per_turn"].get("Grain", 0),
            "grain_produced_last_turn": last.get("produced", {}).get("Grain", 0),
            "workforce": opening["workforce"],
        })

    def record_turn(self, observation, turn):
        super().record_turn(observation, turn)
        for project_id in observation["last_turn"]["completed_projects"]:
            project = self.projects.get(project_id)
            if project and project.get("commute_before") is not None:
                project["commute_matches"] = project["commute_before"] == project["location_productivity"]

    def record_chain(self, opening, observation, turn, subsidies, basket):
        report = observation["last_turn"]
        stock = opening["inventory"]["stored"]
        closing = observation["inventory"]["stored"]
        chain_buildings = [building for building in observation["buildings"]
                           if building["building_type"] in CHAIN_BUILDINGS]
        workers = Counter()
        for building in chain_buildings:
            workers[building["building_type"]] += building["current_workers"]
        grain_industry = report["production_consumed"].get("Grain", 0)
        grain_consumers = set(_grain_consumers(observation["buildings"], self.blueprints))
        ambiguous = ("bakery" in grain_consumers and len(grain_consumers) > 1 and grain_industry > 0)
        grain_bakery = None if ambiguous else grain_industry if "bakery" in grain_consumers else 0
        row = {
            "turn": turn,
            "population": observation["population"],
            "grain_opening": stock.get("Grain", 0),
            "grain_household_need": opening["needs_per_turn"].get("Grain", 0),
            "grain_household": report["population_consumed"].get("Grain", 0),
            "grain_industry": grain_industry,
            "grain_bakery": grain_bakery,
            "grain_produced": report["produced"].get("Grain", 0),
            "grain_tax": report["production_tax"].get("Grain", 0),
            "grain_loss": report["lost"].get("Grain", 0),
            "grain_trade_received": report["trade_received"].get("Grain", 0),
            "grain_trade_reserved": report["trade_reserved"].get("Grain", 0),
            "grain_subsidy": subsidies["Grain"],
            "grain_closing": closing.get("Grain", 0),
            "bread_opening": stock.get("Bread", 0),
            "bread_household_need": opening["needs_per_turn"].get("Bread", 0),
            "bread_household": report["population_consumed"].get("Bread", 0),
            "bread_produced": report["produced"].get("Bread", 0),
            "bread_tax": report["production_tax"].get("Bread", 0),
            "bread_loss": report["lost"].get("Bread", 0),
            "bread_trade_received": report["trade_received"].get("Bread", 0),
            "bread_trade_reserved": report["trade_reserved"].get("Bread", 0),
            "bread_subsidy": subsidies["Bread"],
            "bread_closing": closing.get("Bread", 0),
            "workers": dict(workers),
            "missing_needs": report["missing_needs"],
        }
        coverage = {m: min(report["population_consumed"].get(m, 0) / q, 1)
                    for m, q in basket.items() if q > 0}
        row["basket"] = mean(coverage.values()) if coverage else None
        row["basket_by_material"] = coverage
        self._count_chain(row, report, workers)
        self._sample_chain(row, report)

    def _count_chain(self, row, report, workers):
        turn = row["turn"]
        bread = row["bread_produced"] > 0
        for key in ("grain_household", "grain_industry", "grain_produced", "grain_tax", "grain_loss",
                    "grain_trade_received", "grain_trade_reserved", "grain_subsidy", "bread_produced",
                    "bread_trade_received", "bread_trade_reserved", "bread_subsidy"):
            self.chain_totals[key] += row[key]
        self.chain_totals["grain_bakery_measured"] += row["grain_bakery"] or 0
        self.chain_totals["grain_bakery_ambiguous_turns"] += row["grain_bakery"] is None
        self.chain_totals["bread_turns_without_grain_trade_or_subsidy_this_turn"] += (
            bread and row["grain_subsidy"] == row["grain_trade_received"] == 0
        )
        self.chain_totals["market_trades"] += report["market_trades"]
        self.chain_totals["caravans_dispatched"] += report["caravans_dispatched"]
        self.chain_totals["unfunded_caravan_orders"] += report["unfunded_caravan_orders"]
        self.trade_units.update(report["market_trade_units"])
        self.last_bread_turns.append(bread)

        for material in self.opening_remaining:
            if material in self.opening_depleted:
                counters = self.after_opening[material]
                counters["turns"] += 1
                counters["bread_turns"] += bread
                counters["bread_units"] += row["bread_produced"]
                counters["grain_bakery_measured"] += row["grain_bakery"] or 0
                counters["grain_bakery_ambiguous_turns"] += row["grain_bakery"] is None
                for kind in ("plantation", "bakery"):
                    counters[f"{kind}_worker_turns"] += workers[kind]
                    counters[f"{kind}_staffed_turns"] += workers[kind] > 0
                self.no_bread_streak[material] = 0 if bread else self.no_bread_streak[material] + 1
                counters["longest_no_bread"] = max(counters["longest_no_bread"], self.no_bread_streak[material])
                continue
            # FIFO proxy for warehouse provenance. Consumption draws opening units first.
            # Trade reservations can return unsold and do not establish depletion.
            amount = sum(report[field].get(material, 0)
                         for field in ("population_consumed", "project_consumed", "production_consumed"))
            self.opening_remaining[material] -= min(amount, self.opening_remaining[material])
            if not self.opening_remaining[material]:
                self.opening_depleted[material] = turn

    def _sample_chain(self, row, report):
        turn = row["turn"]
        if turn == 1:
            self.samples["first"] = row
        new_samples = {
            "first_grain": row["grain_produced"] > 0,
            "first_bread": row["bread_produced"] > 0,
            "first_gap_after_bread": "first_bread" in self.samples and not row["bread_produced"],
            "first_grain_trade_return": row["grain_trade_received"] > 0,
            "first_grain_subsidy": row["grain_subsidy"] > 0,
            "first_market_trade": report["market_trades"] > 0,
            "first_shortage": row["basket"] is not None and row["basket"] < 0.5,
            "first_shortage_with_bread": row["basket"] is not None and row["basket"] < 0.5
            and row["bread_produced"] > 0,
            "grain_opening_depleted": self.opening_depleted.get("Grain") == turn,
            "bread_opening_depleted": self.opening_depleted.get("Bread") == turn,
        }
        for label, add in new_samples.items():
            if add:
                self.samples.setdefault(label, row)
        self.samples["last"] = row

    def summary(self):
        return {
            **super().summary(),
            "opening_population": self.opening_population,
            "chain": {
                **self.chain_totals,
                "grain_trade_net": self.chain_totals["grain_trade_received"] - self.chain_totals["grain_trade_reserved"],
                "market_trade_units": dict(self.trade_units),
                "opening_depleted": self.opening_depleted,
                "after_opening": {m: dict(counts) for m, counts in self.after_opening.items()},
                "bread_turns_last_100": sum(self.last_bread_turns),
                "bakery_site_conflicts": self.conflicts,
                "samples": self.samples,
            },
        }


class CommuteStatistics(runner._Statistics):
    def collect(self, record):
        super().collect(record)
        result = record.result
        opening = record.intent.opening.settlement_observations
        closing = result.state.settlement_observations
        requests = {decision.settlement_id: decision.actions
                    for decision in record.intent.request.settlement_decisions}
        for decision in result.settlement_decisions:
            actor = decision.settlement_id
            self.economies[actor].record_construction(opening[actor], requests[actor], decision.results)
        subsidies = {}
        for decision in result.nation_decisions:
            for action in decision.results:
                effect = action["outcome"].get("effect", {})
                if effect.get("effect") == "subsidy_delivered":
                    subsidies.setdefault(effect["settlement_id"], Counter()).update(effect["delivered"])
        for actor, observation in closing.items():
            self.economies[actor].record_chain(
                opening[actor], observation, result.state.turn, subsidies.get(actor, Counter()),
                self.basket.get(str(actor), {}),
            )
