from dataclasses import replace
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from ml_brain.episodes import faction_marl as fm, training as tr


class Sentinel:
    def __init__(self, value):
        self.value = value

    def dump(self):
        return self.value


class FactionRosterTests(TestCase):
    def setUp(self):
        self.settings = tr.Settings(seed=1001)
        self.models = [Sentinel(i) for i in range(5)]
        self.refs = tuple(fm.ModelRef(Path("self.json"), "sha", i, 1001, "self-play") for i in range(5))

    def test_all_indices_are_loaded_for_every_rotation(self):
        with patch.object(fm, "_file_sha256", return_value="sha"), patch.object(
                tr, "load", return_value=(replace(self.settings, self_play=True), self.models, [])) as load:
            for rotation in range(5):
                roster = fm.rotate_roster(self.refs, rotation)
                players, roles = fm.load_roster("bridge", self.settings, roster)
                self.assertEqual({i: p.value for i, p in players.items()},
                                 {i: (i - rotation) % 5 for i in range(5)})
                self.assertEqual(len({id(p) for p in players.values()}), 5)
                self.assertTrue(all(not ids for ids in roles.values()))
            self.assertEqual(load.call_count, 5)  # one checkpoint load per game, not per seat

    def test_reject_duplicate_and_settings_mismatch(self):
        with patch.object(fm, "_file_sha256", return_value="sha"), patch.object(
                tr, "load", return_value=(replace(self.settings, self_play=True), self.models, [])):
            with self.assertRaisesRegex(ValueError, "twice"):
                fm.load_roster("bridge", self.settings, (self.refs[0],) * 5)
            with self.assertRaisesRegex(ValueError, "incompatible"):
                fm.load_roster("bridge", replace(self.settings, gamma=.1), self.refs)
            inconsistent = (*self.refs[:-1], replace(self.refs[-1], checkpoint_sha256="wrong"))
            with self.assertRaisesRegex(ValueError, "inconsistent SHA"):
                fm.load_roster("bridge", self.settings, inconsistent)

    def test_paired_focal_and_roster_contrasts(self):
        def cell(policy, values):
            return dict(policy=policy, rotation=2, source_seed=1001, map_hash="terrain",
                        result=dict(factions=[dict(mean_n=x) for x in values]))

        cells = [cell("self-play", [0., 0., 1., 0., 0.]),
                 cell("random", [.4] * 5), cell("solo-random", [.2] * 5)]
        for i in range(5):
            cells.append(cell(f"self-{i}-random", [0., 0., i / 5, 0., 0.]))
        results = fm.paired(cells)
        self.assertAlmostEqual(results["model0-focal:self-play/random"]["mean"], .6)
        self.assertAlmostEqual(results["all-roster:self-play/random"]["mean"], -.2)
        for i in range(5):
            label = f"model{i}-focal:self-{i}-random/solo-random"
            self.assertAlmostEqual(results[label]["mean"], i / 5 - .2)
        average = "all-five-models-v-random:average-focal/solo-random"
        self.assertAlmostEqual(results[average]["mean"], .2)
        self.assertEqual(results[average]["seeds"], 1)
        self.assertNotIn(average, fm.paired(cells[:-1]))
        with self.assertRaisesRegex(ValueError, "duplicate comparison"):
            fm.paired(cells + [cells[0]])

    def test_frozen_mutation_detected(self):
        job = fm.Play(Path("bridge"), self.settings, 2114, "geom", 1, 2, self.refs)
        with patch.object(fm, "load_roster", return_value=(dict(enumerate(self.models)),
                           dict(reference=[], economic_reference=[], **{"pass": [], "random": []}))), patch.object(
                               tr, "episode", return_value=dict(map_hash="geom", turns=100)):
            self.assertTrue(fm.play_roster(job)["frozen"])
        def mutate(*args, **kwargs):
            self.models[4].value = "changed"
            return dict(map_hash="geom", turns=100)
        with patch.object(fm, "load_roster", return_value=(dict(enumerate(self.models)),
                           dict(reference=[], economic_reference=[], **{"pass": [], "random": []}))), patch.object(
                               tr, "episode", side_effect=mutate):
            with self.assertRaisesRegex(RuntimeError, "mutated"):
                fm.play_roster(job)

    def test_cross_sources_and_seat_pairing(self):
        other = tuple(fm.ModelRef(Path("rival.json"), "rival", i, 1002, "self-play") for i in range(5))
        solos = {s: (fm.ModelRef(Path(str(s)), str(s), 0, s, "solo"),) for s in (1001, 1002)}
        rows = list(fm.comparison_rosters(solos, {1001: self.refs, 1002: other}, (1001, 1002), economy=True))
        cross = next(r for r in rows if r[0] == 1001 and r[2] == "cross-self")
        self.assertEqual([(r.source_seed, r.model_index) for r in cross[3]],
                         [(1001,0),(1002,1),(1001,2),(1002,3),(1001,4)])
        self.assertEqual(cross[4], (0,2,4))
        self.assertEqual(len([r for r in rows if r[0] == 1001 and "-random" in r[2] and r[2].startswith("self-")]), 5)
        row = dict(seed=2119, geometry="geom")
        gs = [fm.game(Path("bridge"), self.settings, "reference100", "validation", row, 3, roster, "design")
              for roster in (self.refs, other, ("random",) * 5)]
        self.assertEqual(len({(g.payload.world_seed, g.payload.policy_seed) for g in gs}), 1)
        self.assertEqual(len({g.key for g in gs}), 3)

    def test_selection_validation_only_earliest_tie(self):
        rows = [dict(method=m, source_seed=s, anchor=a, split="validation", focal_seats=[0],
                     result=dict(factions=[dict(success=False, mean_n=.3)]))
                for m in ("solo", "self-play") for s in (1001,1002) for a in (1,3)]
        self.assertEqual(set(fm.select_checkpoints(rows, (1001,1002), (1,3)).values()), {1})
        rows[0]["split"] = "test"
        with self.assertRaisesRegex(ValueError, "non-validation"):
            fm.select_checkpoints(rows, (1001,1002), (1,3))

    def test_training_barrier_and_single_elimination(self):
        """Trace the existing real episode runner with a scripted transition stream."""
        from contextlib import nullcontext
        from types import SimpleNamespace as NS
        updates = []
        models = {}
        learners = {}
        for seat in range(5):
            model = NS(weights=[], seat=seat)
            def learn(s, a, value, seat=seat):
                self.assertEqual(s[0], seat)
                self.assertEqual(a[0], seat)
                updates.append((seat, s[1]))
            model.learn = learn
            models[seat] = model
            learners[seat] = NS(model=model, steps=0, choose=lambda *a: 0)
        # The runner requires distinct/hashable learners to prevent shared models.
        class Agent:
            def __init__(self, value):
                self.__dict__.update(value.__dict__)
        learners = {seat: Agent(value) for seat, value in learners.items()}

        class Environment:
            def __init__(self):
                self.state = NS(turn=0, turn_limit=2)
                self.active = self.decisions(range(5), 0)
                self.generation_ms = {i: 0 for i in range(5)}

            @staticmethod
            def decisions(seats, turn):
                return {i: NS(seat=i, turn=turn, options=[NS(key=str(i))]) for i in seats}

            def reset(self, seed):
                return self.active

            def choose(self, policies, workers):
                return {i: policies[i](d) for i, d in self.active.items()}

            def step(self, selected):
                previous = self.active
                self.state.turn += 1
                self.active = self.decisions((0,1,3,4), 1) if self.state.turn == 1 else {}
                return {i: NS(terminated=i not in self.active,
                              following=self.active.get(i), info={"reward": .4},
                              reason=("eliminated" if i == 2 else "horizon") if i not in self.active else None,
                              action=selected[i]) for i in previous}

        env = Environment()
        scored_future = []
        def score(model, decision):
            self.assertEqual(model.seat, decision.seat)
            # At first step's bootstrap none of the five models may have learned yet.
            if decision.turn == 1 and env.state.turn == 1 and len(scored_future) < 4:
                self.assertEqual(updates, [])
                scored_future.append(decision.seat)
            return (model.seat, decision.turn), [(model.seat,)], [.5], 0

        with patch.object(tr, "bridge", return_value=nullcontext(None)), patch.object(
                tr, "MarlEnvironment", return_value=env), patch.object(tr, "score", side_effect=score), patch.object(
                tr, "map_hash", return_value="geom"), patch("ml_brain.episodes.td_metrics.summarize", side_effect=lambda rows,*_: rows), patch(
                "ml_brain.episodes.journal._result_payload", return_value={}):
            result = tr.episode("bridge", 2114, 1, 2, replace(self.settings, self_play=True, horizon=2), learners, train=True)
        self.assertEqual(scored_future, [0,1,3,4])
        self.assertEqual([learners[i].steps for i in range(5)], [2,2,1,2,2])
        self.assertEqual([x for x in updates if x[0] == 2], [(2,0)])
        self.assertEqual(result["factions"][2][0]["reason"], "eliminated")

    def test_development_design_cannot_use_test_maps(self):
        from types import SimpleNamespace
        from ml_brain.episodes import eval_protocol
        args = SimpleNamespace(profile="reference100", seeds=[1001,1002], episodes=1,
                               rotations=1, validation_maps=1, sealed=False, policies=["self-play"],
                               plan_profile="faction-economy-v1", vigilance=(.96,.99,0.),
                               candidate_limit=9, binary=Path("fake"))
        with patch.object(fm, "_metadata", return_value={"source_hashes":{}}):
            spec, _ = fm.design(args)
            self.assertEqual(spec["comparison_split"], "validation-reused-development")
            closed = {r["seed"] for r in eval_protocol.load()["profiles"]["reference100"]["maps"]["test"]}
            self.assertFalse(closed.intersection(r["seed"] for r in spec["train"] + spec["comparison"]))
            args.sealed = True
            with self.assertRaisesRegex(ValueError, "full preregistered budget"):
                fm.design(args)
