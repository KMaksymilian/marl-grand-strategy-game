# Settlement founding and product needs

[settlement_start.toml](../../../settlement_start.toml) declares the starting
population, Gold, `warehouse_capacity` and stock by product under `materials`.
The loader validates the combined stock against the configured capacity.

[settlement_needs.toml](../../../settlement_needs.toml) declares population
thresholds and rates in `inventory_units_per_resident_per_turn`. At the start of a turn,
the settlement requests products from every tier it has reached. Earlier
needs continue at higher tiers. Rates for the same product add together.

Each request is fulfilled with that product from stock. The turn report
lists the products that fell short, the amount consumed per product and
the overall share of needs fulfilled.

Inventories, commands, reports, allocations and the UI use the same whole
material units. A starting stock of `wood = 10000` holds 10,000 wood.
The tier rate `wood = 10` requests 1,000 wood per turn for a settlement
with 100 residents.
