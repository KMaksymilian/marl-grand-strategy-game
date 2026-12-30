# Trading Implementation Reference

The [system guide](../systems/trading.md) explains ownership, timing, matching,
states and limitations. This reference maps those operations to source files.
Child modules add methods to their owning types rather than extra service objects.

## Offers, books and matching

| File | Types, methods and responsibility |
| --- | --- |
| [trade/mod.rs](../../../core/src/trade/mod.rs) | Exports allocation, book, caravan, execution, offer and tariff modules. |
| [trade/tariff.rs](../../../core/src/trade/tariff.rs) | `TariffTerms`: the market's and the visitor's nation with their duty rates in millionths. `duties(units)` gives each nation's share, rounded down, together at most `units`; `total_rate` the whole rate. |
| [trade/offer.rs](../../../core/src/trade/offer.rs) | `TradeOffer`, `BuyTradeOffer`, `SellTradeOffer`, `TradeDemand`. `buy`/`sell` construct offers; `remaining_units` reads open quantity; `calculate_demand` requests stock or gold. `without_progress` strips earlier purchases from templates; `take_share`/`absorb` split/merge offers. Buy/sell accessors track stock and purchases. Buy gold demand uses saturating multiplication. |
| [trade/book.rs](../../../core/src/trade/book.rs) | `TradeBook` owns reserved funds and offers. `new`/`with_offers`/`default` construct it; `replace_offers` installs templates; `calculate_demand` sums reservations; `update_sell_resource_amount` and `add_gold_amount` apply funding. `gold`, `offers`, `goods_for_sale`, `bought_goods` expose state; `return_resources` drains materials and funds; `pay_duty` gives up bought units as a customs duty. |
| [trade/book/matching.rs](../../../core/src/trade/book/matching.rs) | `TradeBook::trade` returns executions from self's perspective. Private `transaction` scales purchases to gold, orders price/resource ties and spends remainders. `execute_single_trade` updates buyer/seller quantities and funds. |
| [trade/book/market.rs](../../../core/src/trade/book/market.rs) | `TradeBook::trade_with_visitors` shares a market and returns execution vectors in visitor order. `visitor_interest`, `price`, `equal_shares`, `split`, `take_share`, `absorb` implement repeated sharing. |
| [trade/execution.rs](../../../core/src/trade/execution.rs) | `TradeExecution`: resource, units, unit price, `TradeSide`. `total_price` multiplies in `u64`; `mirrored` and `TradeSide::opposite` switch perspective. |
| [trade/allocation.rs](../../../core/src/trade/allocation.rs) | `TradeAllocationEngine::execute` withdraws available stock and gold, reducing unfunded sell quantities. |

## Settlement state and lifecycle

| File | Types, methods and responsibility |
| --- | --- |
| [settlement/model.rs](../../../core/src/settlement/model.rs) | Owns treasury, funded market book and private `TradeManager`; exports `CaravanOrder` and `TradeCommandError`. |
| [settlement/model/commands/trade.rs](../../../core/src/settlement/model/commands/trade.rs) | Public commands/views on Settlement, listed below. |
| [settlement/model/trading/mod.rs](../../../core/src/settlement/model/trading/mod.rs) | `CaravanOrder`: receiver ID and offers. Private `TradeManager`: templates, pending orders, funded departures and pending returns. |
| [settlement/model/trading/lifecycle.rs](../../../core/src/settlement/model/trading/lifecycle.rs) | Funds the market during preparation, matches visitors, withholds customs duties from the buyer of every trade (`duty` in `MarketTrade`, `duties` in `TradeTurnReport`), collects returns, and realizes reserved orders in FIFO order at the end of the local turn. |
| [settlement/model/turn/mod.rs](../../../core/src/settlement/model/turn/mod.rs) | The opening material snapshot includes caravan reservations already held at decision time. The closing snapshot follows normal storage admission. The report accounts for outgoing reservations and returned materials. |
| [settlement/model/turn/report.rs](../../../core/src/settlement/model/turn/report.rs) | `TurnReport.trade`, `TradeTurnReport`, `MarketTrade`, `DispatchedCaravan`, `ReturnedCaravan`. `TradeTurnReport::reserved` totals outgoing market/departure materials. `InventoryTurnReport::is_balanced` accounts for reservations/receipts. Report records do not own runtime cargo. |
| [settlement/model/economy/inventory.rs](../../../core/src/settlement/model/economy/inventory.rs) | `process_production_results` admits internal returns and produced/trade goods in storage order. `commit_pending_production` transfers buffered materials; both report rejected quantities. |
| [economy/gold_inventory.rs](../../../core/src/economy/gold_inventory.rs) | Currency counter: `amount`, `add`, `consume`, `consume_available`; no warehouse capacity. |

### Public commands and views

| Method | Contract |
| --- | --- |
| `deposit_gold(amount)`, `gold()` | Seed/read treasury currency. |
| `publish_trade_offers(offers)` | Reject labour and duplicate resources, remove previous purchase progress and replace persistent templates in publication order. Earlier offers keep priority if market capacity falls. |
| `clear_trade_offers()`, `market_offers()` | Clear/read published templates. |
| `order_caravan(receiver_id, offers)` | Reject self-trade, empty open demand and labour; queue a normalized one-shot order. Registry membership/routes are checked later by World. |
| `cancel_caravan_orders()`, `caravan_orders()` | Cancel or read orders waiting for end-of-turn realization. Canceling restores their held resources. Travelling cargo has its own lifecycle. |
| `trade_book()` | Read funded market state, normally drained between turns. |
| `take_dispatched_caravans()` | Drain funded cargo for routing by the coordinator. |
| `receive_caravan(returned)` | Queue cargo for unloading/reporting at the next local economic update. |

`TradeCommandError` contains `LabourIsNotTradable`, `TradeWithSelf`, `EmptyOrder`.
Agent trade actions (`PublishMarketOffers`, `ClearMarketOffers`, `OrderCaravan`) are
defined in the [decision contract](settlement_decisions.md); the application handler validates and executes them during `Simulation::step()`.

## Routing and global orchestration

| File | Types, methods and responsibility |
| --- | --- |
| [trade/caravan.rs](../../../core/src/trade/caravan.rs) | `CaravanRoute::from_points` checks endpoints and adjacent steps. `Caravan::from_cargo_route` combines a prepared route and funded cargo. `Caravan::travel(speed)` moves along the route; `CaravanFleet` owns the ordered collection, advances movement at each sender's speed and extracts completed returns. `CaravanReturn` holds the returned book, outcome and log. Direct callers can pass an explicit route to `Caravan::from_route` or use `Caravan::new` and `Caravan::from_cargo` with a map and pathfinder. |
| [world/state.rs](../../../core/src/world/state.rs) | Holds the fleet and settlement/province registries. `path_between` reads the map and returns an A* path. |
| [world/state/trade.rs](../../../core/src/world/state/trade.rs) | `caravan_speed` (base × decrees) and `set_caravan_speed`; `begin_trade_turn` moves caravans at their speed, removes them, queues returns and turns back missing receivers. `tariff_terms`/`tariff_rate` compute customs duties between two settlements; `collect_duties` stores them in the national stocks. `prepare_settlement_turn` supplies sender-sorted arrivals, their tariff terms and a map adapter. `capital_trade_locations` reads the registered capital positions. `finish_trade_turn` prepares each route before creating a caravan and reports the result together with its cargo. |
| [world/state/construction.rs](../../../core/src/world/state/construction.rs) | `validate_settlement_turn` checks project membership before mutation. |
| [world/settlement_environment.rs](../../../core/src/world/settlement_environment.rs) | Temporary construction/productivity adapters; Settlement does not receive Map/PathFinder/TerritoryManager directly. |
| [application/simulation/turn_coordinator.rs](../../../core/src/application/simulation/turn_coordinator.rs) | `step` preflights all settlements, applies decisions, starts transport, runs global phases, routes departures and increments time. |
| [test_support/trade_network.rs](../../../core/src/test_support/trade_network.rs) | Caravan lifecycle scenarios using the global coordinator and settlement capitals. |
| [world/pathfinding/a_star.rs](../../../core/src/world/pathfinding/a_star.rs) | `AStar::a_star` returns point paths; terrain costs affect route choice. |
| [world/pathfinding/path_finder.rs](../../../core/src/world/pathfinding/path_finder.rs) | Reusable search buffers owned/supplied by the coordinator. |

This integration preserves existing matching, movement and temporary endpoint
selection. Use exactly one whole-world runner for an intended turn.

## Failure and report timing

| Situation | Result |
| --- | --- |
| Invalid command | Immediate `TradeCommandError`; existing templates/orders unchanged. |
| Insufficient stock or gold | Reject at acceptance. Existing orders and held resources remain unchanged. |
| Missing receiver at dispatch | Queue unchanged cargo with `ReceiverMissing`. |
| Missing endpoint or A* route | Queue unchanged cargo with `NoRoute`. |
| Missing receiver on arrival | Start return journey; later report `ReceiverMissing`. |
| No compatible trades | Normal return with `Traded` and empty executions. |
| Material capacity exceeded | Storage order decides admission; rejected quantities become inventory losses. Gold is credited separately without a storage limit. |

An applied `CaravanOrdered` action confirms acceptance and funding. The local
report records realization at the end of the settlement turn. The world reports
each cargo together with its route result as it sends the caravan or queues the
unchanged cargo for return. A failed departure remains visible in the outgoing material report
and returns on the next turn. Market executions use the host's perspective.
