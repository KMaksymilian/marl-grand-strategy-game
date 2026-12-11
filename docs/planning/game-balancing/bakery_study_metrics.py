"""Site reservation and settlement evidence for the paired bakery study."""

from collections import Counter
from itertools import product
from statistics import mean

from ml_brain.balancing import policies


CHAIN = {"logging_camp": "Wood", "plantation": "Grain", "bakery": "Bread"}
PRODUCED = tuple(CHAIN.values())
CONSUMPTION = ("population_consumed", "project_consumed", "production_consumed")


def _territory(observation):
    tiles = observation["territory"]
    return (
        {policies._position(tile): tile for tile in tiles},
        {tile.get("deposit") for tile in tiles if tile["elevation"] != "ocean"},
    )


def _legal_site(tile, blueprint, deposits):
    required = blueprint.get("required_deposit")
    if blueprint.get("requires_province_deposit"):
        deposit_ok = required is not None and required in deposits
    else:
        deposit_ok = required is None or tile.get("deposit") == required
    return (
        tile["buildable"] and deposit_ok and (not blueprint.get("requires_coast") or tile["coastal"])
        and policies._efficiency(tile, blueprint.get("biome_efficiencies")) > 0
    )


def _productive_site(tile, blueprint, deposits):
    if tile["buildable"] and (tile.get("commute_multiplier") or 0) > 0:
        return policies._best_site([tile], blueprint, deposits, None)
    return None


def _productive_buildings(observation, blueprints, tiles):
    return {
        building["building_type"] for building in observation["buildings"]
        if building["building_type"] in CHAIN
        and policies._existing_efficiency(
            building, blueprints[building["building_type"]], tiles.get(policies._position(building)),
        ) > 0
    }


def _distinct(options):
    for combination in product(*options.values()):
        if len(set(combination)) == len(combination):
            yield dict(zip(options, combination, strict=True))


class StudyReservation:
    def __init__(self, mode):
        self.mode = mode
        self.opening = {}
        self.sites = {}
        self.investment_evidence = {}

    def record_opening(self, observation, accepted_logging):
        actor = observation["settlement_id"]
        tiles, deposits = _territory(observation)
        blueprints = {entry["building_type"]: entry for entry in observation["building_types"]}
        existing = _productive_buildings(observation, blueprints, tiles)
        legal, productive = {}, {}
        for kind in CHAIN.keys() - existing:
            blueprint = blueprints[kind]
            legal[kind] = [site for site, tile in tiles.items() if _legal_site(tile, blueprint, deposits)]
            productive[kind] = {}
            for site in legal[kind]:
                match = _productive_site(tiles[site], blueprint, deposits)
                if match is not None:
                    productive[kind][site] = match[1]

        logging = policies._position(accepted_logging) if accepted_logging is not None else None
        if logging is not None and logging not in productive.get("logging_camp", {}) and "logging_camp" not in existing:
            raise ValueError(f"opening logging camp lacks a productive site for settlement {actor}")
        remaining = {
            kind: {site: efficiency for site, efficiency in productive[kind].items() if site != logging}
            for kind in ("plantation", "bakery") if kind not in existing
        }
        coordinates = max(
            _distinct(remaining),
            key=lambda sites: tuple(remaining[kind][site] for kind, site in sites.items()),
            default=None,
        )
        logging_secured = logging is not None or "logging_camp" in existing
        self.opening[actor] = {
            "existing_productive": sorted(existing),
            "has_distinct_legal_chain": next(_distinct(legal), None) is not None,
            "has_distinct_productive_chain": next(_distinct(productive), None) is not None,
            "legal_sites": {kind: len(sites) for kind, sites in legal.items()},
            "productive_sites": {kind: len(sites) for kind, sites in productive.items()},
            "unknown_commute_sites": sum(
                tile["buildable"] and tile.get("commute_multiplier") is None for tile in tiles.values()
            ),
            "opening_logging_site": logging,
            "logging_secured": logging_secured,
            "has_chain_with_opening_logging": logging_secured and coordinates is not None,
            "productive_sites_after_logging": {kind: len(sites) for kind, sites in remaining.items()},
            "planned_food_sites": coordinates,
        }
        if self.mode == "baseline" or not logging_secured or coordinates is None:
            return
        self.sites[actor] = {
            kind: site for kind, site in coordinates.items() if kind == "bakery" or self.mode == "reserve-chain"
        }

    def site_query(self, observation):
        best_site = policies._best_site
        protected = {site: kind for kind, site in self.sites.get(observation["settlement_id"], {}).items()}
        if not protected:
            return best_site

        def reserve_sites(sites, blueprint, deposits, locations):
            kind = blueprint["building_type"]
            free = [tile for tile in sites if protected.get(policies._position(tile), kind) == kind]
            return best_site(free, blueprint, deposits, locations)

        return reserve_sites

    def observe_investment(self, observation, reserve, context, choice, *, plan=None):
        actor = observation["settlement_id"]
        evidence = self.investment_evidence.setdefault(actor, _Evidence())
        tiles, deposits = _territory(observation)
        blueprints = {entry["building_type"]: entry for entry in observation["building_types"]}
        present = _productive_buildings(observation, blueprints, tiles)
        queued = {project["target"].get("building_type") for project in observation["projects"]}
        stock = observation["inventory"]["stored"]
        needs = observation["needs_per_turn"]
        workforce = observation["workforce"]
        for kind in CHAIN.keys() - present - queued:
            evidence.mark(kind, "missing_productive_building", context.turn + 1)
            if observation["projects"]:
                evidence.mark(kind, "other_project_queued", context.turn + 1)
            if workforce["available"] <= workforce["requested"]:
                evidence.mark(kind, "no_unrequested_workforce", context.turn + 1)
            blueprint = blueprints[kind]
            if not any(_productive_site(tile, blueprint, deposits) for tile in tiles.values()):
                evidence.mark(kind, "no_productive_site", context.turn + 1)
                continue
            cost = blueprint["construction_resources"]
            cost_gap = {m: q - stock.get(m, 0) for m, q in cost.items() if q > stock.get(m, 0)}
            reserve_gap = {
                m: q + reserve.get(m, 0) - stock.get(m, 0)
                for m, q in cost.items() if q + reserve.get(m, 0) > stock.get(m, 0)
            }
            if cost_gap:
                evidence.mark(kind, "stock_below_cost", context.turn + 1, missing=cost_gap)
            elif reserve_gap:
                evidence.mark(kind, "stock_below_cost_plus_policy_reserve", context.turn + 1, missing=reserve_gap)
            if sum(q + reserve.get(m, 0) for m, q in cost.items()) > observation["inventory"]["capacity"]:
                evidence.mark(kind, "cost_plus_policy_reserve_exceeds_warehouse", context.turn + 1)
            if choice is not None and choice.action["building_type"] != kind:
                evidence.mark(kind, "policy_selected_other_building", context.turn + 1,
                              selected=choice.action["building_type"])
            if kind == "bakery":
                grain = stock.get("Grain", 0)
                grain_need = min(recipe["inputs"].get("Grain", 0) for recipe in blueprint["recipes"])
                if grain < needs.get("Grain", 0) + grain_need:
                    evidence.mark(kind, "opening_grain_below_household_plus_recipe", context.turn + 1,
                                  grain=grain, household_need=needs.get("Grain", 0), recipe_need=grain_need)
                if plan is not None:
                    potential = sum(
                        recipe["outputs"].get("Grain", 0) * policies._existing_efficiency(
                            building, blueprints[building["building_type"]], tiles.get(policies._position(building)),
                        ) for building, recipe in plan
                    )
                    local = policies._usable_local_inputs(observation).get("Grain", 0)
                    household_share = bool(local and needs.get("Grain", 0) and needs.get("Bread", 0))
                    if grain < needs.get("Grain", 0) + grain_need and potential < grain_need and not household_share:
                        evidence.mark(kind, "policy_no_grain_input", context.turn + 1,
                                      grain=grain, local_grain=local, potential_grain=potential)


class _Evidence:
    def __init__(self):
        self.counts = {kind: Counter() for kind in CHAIN}
        self.first = {kind: {} for kind in CHAIN}

    def mark(self, kind, event, turn, **details):
        self.counts[kind][event] += 1
        self.first[kind].setdefault(event, {"turn": turn, **details})

    def summary(self):
        return {kind: {"turns": dict(self.counts[kind]), "first": self.first[kind]} for kind in CHAIN}


class StudyMetrics:
    def __init__(self, reservation, fixed_basket=None):
        self.reservation = reservation
        self.fixed_basket = fixed_basket or {}
        self.trails = {}
        self.turn = 0

    def collect(self, record):
        result = record.result
        self.turn = result.state.turn
        opening = record.intent.opening.settlement_observations
        actions = {decision.settlement_id: decision.actions for decision in record.intent.request.settlement_decisions}
        outcomes = {decision.settlement_id: decision.results for decision in result.settlement_decisions}
        for actor, before in opening.items():
            action_results = [
                (actions[actor][item["index"]], item["outcome"]) for item in outcomes.get(actor, ())
            ]
            accepted = {
                action["building_type"]: action for action, outcome in action_results
                if action["type"] == "construct" and outcome["status"] == "applied"
            }
            if actor not in self.trails:
                basket = self.fixed_basket.get(str(actor), self.fixed_basket.get(actor, before["needs_per_turn"]))
                self.trails[actor] = _SettlementMetrics(before, basket)
                self.reservation.record_opening(before, accepted.get("logging_camp"))
            after = result.state.settlement_observations.get(actor)
            self.trails[actor].collect(self.turn, before, after, accepted, action_results)

    def summary(self):
        return {
            trail.province: {
                **trail.summary(self.turn),
                "opening_sites": self.reservation.opening[actor],
                "protected": self.reservation.sites.get(actor, {}),
                "investment_evidence": self.reservation.investment_evidence.get(actor, _Evidence()).summary(),
            }
            for actor, trail in self.trails.items()
        }


class _SettlementMetrics:
    def __init__(self, observation, basket):
        self.province = observation["province_id"]
        self.basket = {m: q for m, q in basket.items() if q > 0}
        self.opening_population = self.final_population = self.minimum_population = observation["population"]
        opening_stock = observation["inventory"]["stored"]
        self.remaining = {m: opening_stock.get(m, 0) for m in PRODUCED}
        self.depleted = {m: 0 if self.remaining[m] == 0 else None for m in PRODUCED}
        self.production = {m: Counter() for m in PRODUCED}
        self.first_production = {m: None for m in PRODUCED}
        self.bread_after_opening_grain = Counter()
        self.need = Counter()
        self.consumed = Counter()
        self.fixed_covered = Counter()
        self.shortage_streak = Counter()
        self.longest_shortage = Counter()
        self.basket_streak = self.longest_basket_shortage = 0
        self.commands = Counter()
        self.operations = _Evidence()
        self.construction = []
        self.joint_grain_bread_last_100 = 0

    def collect(self, turn, before, after, accepted, results):
        population = after["population"] if after else 0
        self.final_population = population
        self.minimum_population = min(self.minimum_population, population)
        self.commands["submitted"] += len(results)
        for action, outcome in results:
            if outcome["status"] != "applied":
                self.commands["rejected"] += 1
                self.commands["rejected:" + outcome["error"]["reason"]] += 1
        self.construction.extend({"turn": turn, **action} for action in accepted.values())

        report = after["last_turn"] if after else {}
        produced = report.get("produced", {})
        consumed = report.get("population_consumed", {})
        if self.depleted["Grain"] is not None and produced.get("Bread", 0):
            self.bread_after_opening_grain["gross"] += produced["Bread"]
            self.bread_after_opening_grain["turns"] += 1
        if turn > 400 and produced.get("Grain", 0) and produced.get("Bread", 0):
            self.joint_grain_bread_last_100 += 1
        for material in PRODUCED:
            self._record_production(turn, material, report)
        for material, need in before["needs_per_turn"].items():
            units = min(consumed.get(material, 0), need)
            self.need[material] += need
            self.consumed[material] += units
            self.shortage_streak[material] = self.shortage_streak[material] + 1 if units < need else 0
            self.longest_shortage[material] = max(self.longest_shortage[material], self.shortage_streak[material])
        for material in self.shortage_streak.keys() - before["needs_per_turn"].keys():
            self.shortage_streak[material] = 0
        if self.basket:
            shares = {m: min(consumed.get(m, 0) / q, 1) for m, q in self.basket.items()}
            self.fixed_covered.update(shares)
            self.basket_streak = self.basket_streak + 1 if mean(shares.values()) < 0.5 else 0
            self.longest_basket_shortage = max(self.longest_basket_shortage, self.basket_streak)
        if after is not None:
            self._record_production_barriers(turn, before, after, report)

    def _record_production(self, turn, material, report):
        produced = report.get("produced", {}).get(material, 0)
        net = produced - report.get("production_tax", {}).get(material, 0)
        counts = self.production[material]
        counts["gross"] += produced
        counts["net_of_tax"] += net
        if produced and self.first_production[material] is None:
            self.first_production[material] = turn
        if self.depleted[material] is not None:
            counts["gross_after_opening"] += produced
            counts["net_after_opening"] += net
            counts["turns_after_opening"] += produced > 0
        else:
            consumption = sum(report.get(field, {}).get(material, 0) for field in CONSUMPTION)
            self.remaining[material] = max(0, self.remaining[material] - consumption)
            if not self.remaining[material]:
                self.depleted[material] = turn
        if turn > 400:
            counts["gross_last_100"] += produced
            counts["net_last_100"] += net
            counts["turns_last_100"] += produced > 0

    def _record_production_barriers(self, turn, before, after, report):
        for kind, material in CHAIN.items():
            if report["produced"].get(material, 0):
                continue
            buildings = [b for b in after["buildings"] if b["building_type"] == kind]
            if not buildings:
                pending = next((p for p in after["projects"] if p["target"].get("building_type") == kind), None)
                self.operations.mark(kind, "construction_pending" if pending else "no_building", turn)
                if pending and pending["remaining_resources"]:
                    self.operations.mark(kind, "pending_material_payment", turn,
                                         missing=pending["remaining_resources"])
                continue
            staffing = sum(b["current_workers"] for b in buildings)
            requested = sum(b["requested_workers"] for b in buildings)
            stock = before["inventory"]["stored"].get("Grain", 0)
            if not staffing:
                event = "no_workers_requested" if not requested else "requested_workers_not_received"
                self.operations.mark(kind, event, turn, grain_opening=stock)
                if kind == "bakery" and not stock:
                    self.operations.mark(kind, "unstaffed_and_zero_opening_grain", turn)
            elif kind == "bakery" and not report["production_consumed"].get("Grain", 0):
                self.operations.mark(kind, "staffed_without_reported_grain_consumption", turn, grain_opening=stock)
            else:
                self.operations.mark(kind, "staffed_without_reported_output", turn, grain_opening=stock)

    def summary(self, turns):
        return {
            "turns": turns,
            "opening_population": self.opening_population,
            "minimum_population": self.minimum_population,
            "final_population": self.final_population,
            "coverage": {m: self.consumed[m] / q for m, q in self.need.items() if q > 0},
            "fixed_coverage": {m: amount / turns for m, amount in self.fixed_covered.items()},
            "demanded_units": dict(self.need),
            "longest_shortage_by_good": dict(self.longest_shortage),
            "longest_basket_shortage": self.longest_basket_shortage,
            "production": {
                m: {"first_turn": self.first_production[m], "opening_depleted": self.depleted[m], **counts}
                for m, counts in self.production.items()
            },
            "bread_after_opening_grain": dict(self.bread_after_opening_grain),
            "joint_grain_bread_last_100": self.joint_grain_bread_last_100,
            "commands": dict(self.commands),
            "construction": self.construction,
            "production_evidence": self.operations.summary(),
        }
