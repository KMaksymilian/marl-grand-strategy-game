# Settlement happiness, demographics and income

[settlement_happiness.toml](../../../settlement_happiness.toml) defines the base
score, needs weight, happiness bands, conquest and capital loss effects, and
gold income. The population allocation supplies the same fulfilment fraction to
the consumption report and to happiness. At the default weight of 80, half
fulfilment is neutral, complete fulfilment adds 40 points, and zero fulfilment
subtracts 40. Before the first allocation the adjustment is neutral.

The owner's tax rate, war weariness, conquest and capital loss, decrees and
completed monuments also apply. The rules are installed once during setup.
The final score is clamped to 0–100. Its whole part selects the demographic
band. Population changes use the opening headcount and take effect at the end
of the turn. Fractions of a person are rounded down. Production uses its
staffing, recipe, resources and site modifiers.

Gold income uses the opening population and unrounded, clamped happiness.
The final amount is floored once. A population of 1,000 at happiness 50 earns
1,000 gold. Gold is credited up to the settlement's balance limit, and the
report records both gross income and the amount actually credited.

Settlements expose current happiness and the last turn's demographic and
income report. The nation's decree slots use the mean current happiness of its
settlements. The world accepts national war weariness from the system that
owns it. Changes in ownership and capital update their existing timers.
