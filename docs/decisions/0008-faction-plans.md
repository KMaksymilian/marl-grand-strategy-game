# 0008 - One faction plan per V3 turn

Status: accepted for the TD-FALCON experiment.

## Opening evidence

At f281ff1 the release simulation_bridge reset on
[continental-training](../../scenarios/continental-training.toml) with seed
2026, V3 and command limit five returned turn 0 of 100, five nations and
twenty settlements. Nation 0 owned settlements 0, 1, 2 and 3. In a single
TurnRequest the nation set tax to 0.25 (rate_bits 1048576000), settlement
0 requested a bakery at (19, 28), and all remaining actors submitted empty
packets. Turn 1 confirmed tax_rate_set and project_queued (project 1).
Those two commands contribute to one transition for nation 0.

Counting construction sites per available building type with CandidatePacket
gave 1005, 937, 1213 and 1128 choices respectively. Even restricting each
settlement to one construction and the nation to a nonnegative tax float
(bits 0 through 1065353216) gives 1,372,679,585,164,138,130,280 combinations
of opening candidates. This counts proposals before simultaneous resolution.
Materializing the product or even the tax domain is impractical.

## Decision

Reuse [ADR 0007](0007-shared-turn-contract.md). Build each packet from that
actor's opening observation and corresponding V3 candidates. Respect dependent
parameter stages, local budgets and command order. Rebuild membership from
the nation's owned settlements every turn. Give Random and Q the same bounded
versioned set of complete plans including pass. Deduplicate by canonical
actor identifiers and ordered concrete commands. Keep identifiers out of
ordinal features. Report the unrestricted reference policies separately
because their decide methods filter by action types and do not enumerate
the restricted plan set. Preserve engine outcomes including conflicts.
A rejected batch or unknown bridge outcome supplies no training sample.
