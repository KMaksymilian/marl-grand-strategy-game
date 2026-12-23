# B.5B — audyt kontraktu Rust

Baza 4a579a8. Odczyt przed decyzją, bez zmian schematu Rust i bez dostępu do stanu świata z Pythona.

| Źródło w osadzie | Obserwacja JSON przed i po | Semantyka i granice |
|---|---|---|
| magazyn i bufor | inventory.stored, stored_total, capacity, pending, storage_order | W mapach materiałów pomija się zera i Labour. Pusty wpis znanego materiału oznacza zero, gdy mapa jest dostępna. |
| konsumpcja | needs_per_turn, last_turn.missing_needs, satisfaction_percent | Potrzeby dotyczą obecnej populacji, braki i zaspokojenie poprzedniej tury. |
| bilans materiałowy | last_turn.lost, produced, population_consumed, project_consumed, production_consumed, production_tax | lost sumuje ilości osobno dla każdego materiału. Etapy Returns, ProductionBuffer i Warehouse są tylko w wewnętrznym raporcie. Przed pierwszą turą last_turn jest null. |
| handel | last_turn.trade_reserved, trade_received, market_trade_units, gold_received, trade.known_markets, trade.market_offers, trade_partners | Rezerwacje obejmują rynek i karawany. Obce ceny pochodzą z datowanych wiadomości, bez bieżącej księgi zleceń ani pewnej przyszłej dostawy. |
| praca i receptury | workforce, buildings, building_types | available oznacza całą populację. requested to cel, employed to ostatni przydział. Obiekt ma własny limit, recepturę i location_productivity. Katalog udostępnia koszty, wejścia i wyjścia. |
| budowa | projects, territory | Obserwowane są tylko pola własnej prowincji, ich pozycja, elevation, moisture, coastal, deposit, occupancy i buildable. Ostatni znacznik sam nie rozstrzyga wymagań konkretnego projektu. |

Ścieżka w core/src to application/queries/observe_settlement.rs → observation.rs → JSON. W ml_brain/contracts.py pola inventory, last_turn i elementy territory zachowują mapy JSON. Indeksy miejsc budowy odnoszą się do kolejności territory. Ostateczne sprawdzenie i zastosowanie poleceń pozostaje w application/commands/settlement/handler.rs i dispatch.rs. Ranking modelu nie zmienia tej domeny.

Dla wolnego pola nie ma location_productivity. W settlement/model/economy/buildings.rs mnożnik podczas budowy zależy od opcjonalnego kalkulatora. Koszt trasy od stolicy w world/settlement_environment.rs korzysta z mapy A*, która może wykraczać poza obserwację. Z samych współrzędnych nie można więc odtworzyć efektu produkcyjnego. Jednakowe obserwowane właściwości pola mogą ukrywać różnice w skutkach. Nie przekazujemy kosztów z ukrytej mapy ani wyniku przyszłej budowy.

Państwo ma osobny kontrakt nation_observation.rs. Widzi własny zapas, skarbiec, podatki, dekrety, dyplomację, własne siły i znane obserwacje wojsk oraz podsumowania własnych osad (m.in. wolna pojemność i garnizon). Nie dziedziczy pełnego bilansu poszczególnych osad.

Sprawdzenie lokalne w srl

- `cargo build --release --offline --bin simulation_bridge` zakończyło się pomyślnie.
- `cargo test --offline -p simulation_core --test observation_tests --test civilian_turn_regression_tests` zaliczyło 11 testów, w tym izolację danych innych osad, granice terytorium, serializację i odczyt raportu po turze. To wycinek testów Rust.
