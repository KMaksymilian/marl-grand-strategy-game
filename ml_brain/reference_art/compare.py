"""Optional differential test for artlib 0.1.12. See docs/rl/science.md."""
import numpy as np
from artlib import FuzzyART, FusionART, TD_FALCON
from artlib.common.utils import complement_code

from ml_brain.policies.td_falcon import Falcon, complement, td_update


def check(actual, expected):
    np.testing.assert_allclose(actual, expected, rtol=0, atol=1e-12)


def main():
    rho = (.9, .95, 0.)
    modules = [FuzzyART(rho=r, alpha=.001, beta=1.) for r in rho]
    for module in modules:
        module.set_data_bounds(np.zeros(1), np.ones(1))
    ref = TD_FALCON(*modules, gamma_values=[.5, .5, 0.], channel_dims=[2, 2, 2],
                    td_alpha=.1, td_lambda=.95)
    fusion = ref.fusion_art
    assert isinstance(fusion, FusionART)
    local = Falcon(vigilance=rho)
    # R1 III-B, R5 §2. Rejection, separate action and state, then resonance.
    for s, a, q in [(.1, .1, .5), (.9, .1, .2), (.9, .9, .8), (.14, .12, .7), (.5, .5, .5)]:
        x = [complement_code(np.array([[v]])) for v in (s, a, q)]
        for actual, v in zip(x, (s, a, q)):
            check(complement([v]), actual[0])
        predicted = local.search([s], [a], q)
        fusion.partial_fit(np.hstack(x))
        winner = int(fusion.labels_[-1])
        assert predicted == (winner if winner < len(local.weights) else None)
        local.learn([s], [a], q)
        check(local.weights, fusion.W)
        assert local.search([s], [a]) == winner
        read = local.predict([s], [a])
        check(read, ref.get_rewards(*x[:2]).item())
        print(f"category={winner} q={read:.6f}")
    # R1 §V-C. Feed artlib the already scaled reward and the exploratory action.
    states = complement_code(np.array([[.5], [.9]]))
    actions = complement_code(np.array([[.5], [.1]]))
    rewards = complement_code(np.array([[.05], [0.]]))
    sarsa = ref.calculate_SARSA(states, actions, rewards)[2][0, 0]
    check(sarsa, .474)
    off_policy = td_update(.5, 1., [.2, .8], terminal=False)
    check(off_policy, .531)
    print(f"SARSA={sarsa:.6f} (Q-learning={off_policy:.6f})")


if __name__ == "__main__":
    main()

