# Settlement happiness, demographics and income

[settlement_happiness.toml](../../../settlement_happiness.toml) defines the
happiness bands, conquest and capital loss effects, and gold income. The
population allocation supplies the same fulfilment fraction to the consumption
report and to happiness. Express that fraction as a percentage to get the
base score. Before the first allocation, the base score is 50.

The owner's tax rate, war weariness, conquest and capital loss, decrees and
completed monuments also apply. The rules are installed once during setup.
The final score is clamped to 0–100. Its whole part selects the demographic
band. Growth starts at 55 with the default bands. Population changes use the opening headcount and take effect at the end
of the turn. Fractions of a person are rounded down. Production uses its
staffing, recipe, resources and site modifiers.

Gold income uses the opening population and unrounded, clamped happiness.
The final amount is floored once. With the default
`gold_per_person_basis_points = 10000`, a population of 1,000 at happiness 50
earns 1,000 × 50 = 50,000 gold. Gold is credited up to the settlement's balance limit, and the
report records both gross income and the amount actually credited.

Settlements expose current happiness and the last turn's demographic and
income report. The nation's decree slots use the mean current happiness of its
settlements. National war weariness comes from the war weariness rules in
[diplomacy.toml](../../../diplomacy.toml), updated at the end of every turn
(see [nations](nations.md)); `World::set_war_weariness` remains for scenarios.
Changes in ownership and capital update their existing timers.
