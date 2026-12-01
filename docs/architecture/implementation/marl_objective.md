# Cooperative settlement objective

The pilot task uses a fixed cohort of settlements in an economic scenario.
Each actor chooses the same types of production, construction, inventory and
trade actions from its local observation. An action can be rejected by Rust
when it is applied. IPPO and MAPPO receive the same reward. The MAPPO critic may
use broader state during training. Evaluation policies use local observations.

## Reward

Let `D[s,p,t]` be the positive inventory quantity of product `p` requested by
settlement `s` in the observation before step `t`. Let `C[s,p,t]` be the
quantity reported as consumed by that settlement's population in the completed
step. Use the opening demand because the closing observation can already
reflect population growth and new needs.

1. For each requested product, compute `min(C[s,p,t], D[s,p,t]) / D[s,p,t]`.
   A missing consumption entry is zero.
2. Take the mean of these ratios for each settlement. Set a settlement's
   score to zero if it requests no products.
3. Give every settlement the unweighted mean of the settlement scores as
   its shared reward for the step. The result is a dimensionless number from
   0 to 1. Keep settlement membership fixed throughout the pilot episode.

The mean gives each active product equal weight without adding unlike physical
quantities. It can differ from the engine's `satisfaction_percent`, which
weights products by the number of inventory units requested. Happiness and
population are evaluation metrics. Action rejection currently carries no
explicit reward penalty.

## Evaluation metrics

| Metric | Definition and units |
| --- | --- |
| Fulfillment | Per-settlement product-ratio mean and its mean across settlements, each in 0–1. |
| Fixed-basket fulfillment | Apply the same ratio to each settlement's episode-start demand. Use actual consumption from each completed turn. The result is in 0–1. |
| Shortage turns | Count settlement-turns where Rust reports one or more missing products. Divide by observed settlement-turns for the shortage rate. |
| Production and losses | Sum `produced` and `lost` across turns separately by product, in integer inventory units. |
| Trade | Sum `market_trade_units` by product and `market_trades` by count. Each execution is attributed to the market host once. Returned cargo is a separate logistics metric from `trade_received`, which can include unsold stock. |
| Happiness | Use closing `happiness` in points from 0 to 100. Treat an absent value as unavailable. |
| Population | Record opening and closing residents. Report absolute changes and final population as a proportion of the initial population, where defined. |
| Action rejections | Count all attempted actions from the outcome list and rejected actions from its `status` field. Rate equals rejections divided by attempts and is undefined on turns with no actions. |

One display unit corresponds to 100 inventory units. Keep material reports
broken down by product, with happiness, population, trade count and action
counts in their own units. To compare episodes, use the same horizon and
settlement/scenario sampling for every policy.

## Pilot check for a shrinking needs basket

Call `summarize_turn(initial, before, result.observations, result.outcomes)`
after every step and compare two consecutive summaries with
`shrinking_basket_warnings`. A warning identifies a settlement where opening
population decreased, at least one product's demand fell, the current-basket
score rose and the episode-start basket score did not improve. Report the two
scores and the change in needs for flagged settlement-turns.

The deterministic pilot case starts with 100 residents who request wood and
bread. Wood alone gives a dynamic score of 0.5. At 99 residents bread drops out
of demand, so consuming 99 of 99 wood gives a dynamic score of 1.0, although
the fixed-basket score falls from 0.5 to 0.495. The check flags this result.

A live no-op pilot used `scenarios/reference-trade.toml`, seed 2026, and the
release bridge. From turn 1 to 2, the buyer's opening population fell from 100
to 99. Its active-basket score rose from 0.7000 to 1.0000, while its
fixed-basket score fell from 0.7000 to 0.2475. The diagnostic flagged the buyer
on turn 2 and again on turn 4. Inspect the same diagnostic with trained policies
before freezing the reward configuration for the final experiments.
