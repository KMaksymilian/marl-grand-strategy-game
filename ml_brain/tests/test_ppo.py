import math
import unittest

import torch
from torch.distributions import Categorical

from marl_env.ippo import centralized_features
from marl_env.ppo import ActorCritic, PPOConfig, Rollout, generalized_advantages, update_ppo


class PPOTests(unittest.TestCase):
    def test_centralized_critic_sees_only_its_world_and_actor_stays_local(self):
        torch.manual_seed(7)
        model = ActorCritic(1, 2, hidden_size=4, critic_input_size=3)
        local = torch.tensor([[[1.0], [2.0]], [[3.0], [4.0]]])
        critic = centralized_features(local)
        torch.testing.assert_close(
            critic, torch.tensor([[[1.0, 1.0, 2.0], [2.0, 1.0, 2.0]], [[3.0, 3.0, 4.0], [4.0, 3.0, 4.0]]]),
        )
        logits, values = model(local, critic)
        local[0, 1] = -9.0
        updated_logits, updated_values = model(local, centralized_features(local))
        torch.testing.assert_close(logits[0, 0], updated_logits[0, 0])
        torch.testing.assert_close(values[1], updated_values[1])
        self.assertNotEqual(values[0, 0].item(), updated_values[0, 0].item())

    def test_advantages_keep_separate_settlement_timelines_and_stop_at_terminal_steps(self):
        rollout = Rollout(
            features=torch.zeros(3, 2, 1),
            actions=torch.zeros(3, 2, dtype=torch.long),
            old_log_probs=torch.zeros(3, 2),
            values=torch.tensor([[1.0, 2.0], [3.0, 4.0], [5.0, 6.0]]),
            rewards=torch.tensor([[0.0, 1.0], [2.0, 3.0], [4.0, 5.0]]),
            dones=torch.tensor([[False, False], [True, False], [False, True]]),
            bootstrap_values=torch.tensor([10.0, 20.0]),
        )
        config = PPOConfig(gamma=0.5, gae_lambda=1)
        expected = torch.tensor([[0.0, 1.75], [-1.0, 1.5], [4.0, -1.0]])
        torch.testing.assert_close(generalized_advantages(rollout, config), expected)

    def test_training_updates_actor_and_critic(self):
        with torch.random.fork_rng():
            torch.manual_seed(10)
            model = ActorCritic(observation_size=3, action_count=2, hidden_size=8)
            features = torch.ones(8, 2, 3)
            actions = torch.tensor([[0, 1]] * 8)
            with torch.no_grad():
                old_logits, values = model(features)
                distribution = Categorical(logits=old_logits)
                old_prob = distribution.probs[0, 0, 0].item()
                old_log_probs = distribution.log_prob(actions)
                self.assertEqual(values.shape, (8, 2))
                self.assertTrue(torch.all(distribution.probs > 0))
            rollout = Rollout(
                features=features,
                actions=actions,
                old_log_probs=old_log_probs,
                values=values,
                rewards=torch.tensor([[1.0, 0.0]] * 8),
                dones=torch.ones(8, 2, dtype=torch.bool),
                bootstrap_values=torch.zeros(2),
            )
            metrics = update_ppo(
                model,
                torch.optim.Adam(model.parameters(), lr=0.01),
                rollout,
                PPOConfig(epochs=3, minibatch_size=7),
                generator=torch.Generator().manual_seed(7),
            )
            with torch.no_grad():
                new_logits, new_values = model(features)
                self.assertGreater(Categorical(logits=new_logits).probs[0, 0, 0].item(), old_prob)
                self.assertGreater(new_values.mean().item(), values.mean().item())
            self.assertTrue(all(math.isfinite(value) for value in metrics.values()))


if __name__ == "__main__":
    unittest.main()
