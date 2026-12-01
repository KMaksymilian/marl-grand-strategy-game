# Settlement founding and product needs

[settlement_start.toml](../../../settlement_start.toml) declares the starting
population, warehouse capacity (`warehouse_capacity_display_units`) and
product stock (`materials_display_units`). The loader validates the combined
stock against the configured capacity.

[settlement_needs.toml](../../../settlement_needs.toml) declares population
thresholds and rates in `inventory_units_per_resident_per_turn`. At the start of a turn,
the settlement requests products from every tier it has reached. Earlier
needs continue at higher tiers. Rates for the same product add together.

Each request is fulfilled with that product from stock. The turn report
lists the products that fell short, the amount consumed per product and
the overall share of needs fulfilled.

Inventories, command quantities, reports and allocations use integer
material units. One displayed material unit equals 100 integer units.
Founding stock, building quantities, equipment and material limits convert
from displayed values on load. For example, founding stock `wood = 600`
is 600 displayed units. A tier rate of `wood = 20` requests 20 inventory
units (0.20 displayed units) per resident per turn.
