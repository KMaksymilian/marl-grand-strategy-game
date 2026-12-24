# Trading and Caravans

Trading runs inside `Simulation::step()`. World owns the settlement registry
and holds the fleet. Each settlement owns its treasury, published market
templates, funded market book and order, departure and return queues.

See the [implementation reference](../implementation/trading.md) for file and method
responsibilities, and [global lifecycle](../overview/turn_lifecycle.md) for phase order.

## Ownership and boundaries

```mermaid
classDiagram
    Simulation *-- World
    World *-- SettlementRegistry
    SettlementRegistry *-- Settlement
    World *-- CaravanFleet
    CaravanFleet *-- Caravan
    Settlement *-- GoldInventory
    Settlement *-- TradeBook : funded market
    Settlement *-- TradeManager
    TradeManager *-- TradeOffer : published templates
    TradeManager *-- CaravanOrder : pending requests
    TradeManager *-- CaravanCargo : funded departures
    TradeManager *-- CaravanReturn : pending unloading
    Caravan *-- TradeBook : cargo and funds
    Caravan *-- TradeExecution : journey log
    TradeBook *-- TradeOffer : one per resource
    Caravan *-- CaravanRoute : prepared path
    World ..> AStar : route query
    Settlement ..> ConstructionSpace : construction capability
    Settlement ..> TravelCostSource : productivity capability
```

Settlement funds cargo and trades with supplied visitors. World resolves
participants by `SettlementId` and supplies visitors and temporary map adapters.


## Offers and funding

`TradeOffer::sell(units, minimum_price)` reserves warehouse materials;
`TradeOffer::buy(units, maximum_price)` reserves treasury gold.

Published market offers persist until replaced or cleared. Preparation rebuilds
and funds a fresh book from those templates each turn; previous purchases do not
reduce the next turn's published quantity. A caravan order reserves its stock
and gold when accepted. Unfundable orders are rejected before either balance
changes. Funded orders depart in submission order, after the settlement's
production phase. Market reservations occur before allocation to population,
buildings, and projects.

## Global execution

```mermaid
sequenceDiagram
    participant Sim as Simulation
    participant W as World
    participant C as Existing caravans
    participant S as Registered settlements
    participant M as Market book
    Sim->>W: preflight all settlements
    Sim->>W: execute decisions
    Sim->>W: begin_trade_turn()
    W->>C: move once
    W->>W: collect completed returns
    W->>S: queue returns at sender
    loop Every settlement in ascending ID order
        Sim->>W: prepare_settlement_turn(id, finder)
        W->>S: prepare_turn(environment, arrived visitors)
        S->>M: reserve published offers
        S->>M: trade_with_visitors(visitor books)
        S->>M: withhold customs duties from the buyers
        S->>C: record mirrored executions
        S->>C: start return state
        W->>W: store the duties in the national stocks
    end
    Sim->>S: global allocation, consumption, construction, production
    Sim->>S: finish_turn(state, environment)
    S->>S: unload returns, admit materials and record losses
    Sim->>W: finish_trade_turn(locations, finder)
    W->>C: create A* routes for funded departures
    Note over W,C: Route failures queue unchanged cargo for next-turn unloading
    Sim->>Sim: increment turn
```

New caravans first move next turn. Arrivals can trade in their arrival turn, but
start moving home in a later turn. Market purchases, unsold stock and caravan
returns join production at economic updates, after earlier allocation/trade.
Gold returns directly to the treasury; material admission uses storage order,
warehouse/buffer capacities and loss reporting. New receipts cannot satisfy
requests earlier in the same turn.

## Matching and deterministic order

Opposing offers match when seller minimum <= buyer maximum. Each price is
whole gold per inventory unit. The execution price is the midpoint rounded
down, and the total is the execution price multiplied by the traded count.

With several visitors, the market splits contested offers and its gold into
near-equal shares, redistributes unused shares over at most 64 sharing rounds,
then attempts bilateral trades in visitor order. This is deterministic sharing,
not an auction or a guarantee of equal final value. Settlements follow registry
order and caravan orders follow queue order. A caravan trades with one receiver.

## Customs duties

A trade between a caravan and a market of different nations pays the
relation's tariff from `diplomacy.toml` (neutral and truce 20%, trade
agreement 5%, alliance 0%) in kind. Half of it belongs to each nation, times
that nation's decree `tariff_multiplier` (Protectionism ×2, Free Trade ×0.5),
rounded down per nation. The buyer, whether the market or the caravan, pays
the full price but receives the traded units less the duties; the duties go
to the two national stocks (`World::collect_duties`, above capacity lost).
Trade within one nation pays nothing. The market's report shows `duty` for
every trade and `duties` per nation; the nation's tax report shows
`tariffs_received` and `tariffs_lost`; every trade partner in the settlement
observation shows `tariff_rate`. The rules live in
[trade/tariff.rs](../../../core/src/trade/tariff.rs).

## Caravan states and routes

```mermaid
stateDiagram-v2
    [*] --> TravelTo: funded cargo receives A* route
    TravelTo --> TravelTo: advance outbound path
    TravelTo --> Trading: destination reached
    Trading --> TravelBack: matching finishes, even without executions
    Trading --> TravelBack: receiver missing
    TravelBack --> TravelBack: advance reverse path
    TravelBack --> Back: origin reached
    Back --> [*]: World removes caravan and queues return
```

World prepares an A* route between the recorded capitals of the sender and
receiver. The caravan receives its validated route and funded cargo together.
An unreachable capital produces `NoRoute` and the cargo is returned.

Movement advances `speed` stored path indices per turn: `economy.caravan_speed`
of `configuration.toml` (10), × `(1 + caravan_speed)` of the sender owner's
decrees (Free Trade: 12), rounded down, at least 1, recomputed every turn
(`World::caravan_speed`). A* terrain costs influence route selection, not a
movement budget.

## Reports and conservation

`TurnReport.trade` records market reservations and executions, funded
departures, unloaded returns, received materials, and credited gold.
Returns with an unreachable route unload on the following turn. Materials
enter the same admission pipeline as production. The warehouse reports stock
that did not fit. Trade gold above the liquid balance capacity is recorded
as overflow. `TurnReport::is_gold_balanced()` reconciles the credited gold
against reservations, regular income, and the closing balance.

For each material, `InventoryTurnReport::is_balanced()` checks:

```text
opening stock + produced + trade received
    = closing stock + population consumed + project consumed
      + production inputs consumed + trade reserved + taxed + losses
```

`trade received` is what the settlement actually got: customs duties never
enter the buyer's stock, so they leave the balance unchanged. `produced`
already includes decree production changes and the siege penalty, and
`population consumed` the Food Rationing ration. Stock snapshots cover the
warehouse, production buffer, and funded orders awaiting departure. Active caravans carry their own cargo and funds between turns.

## Entry points and current limits

`Simulation::step()` advances trading as part of the global turn. The world
routes active caravans and exposes them through the read-only `World::caravans()`
view. Each caravan visits one receiver and returns along its route.
