# Inwentaryzacja obserwacji otwarcia

Źródłem są SettlementObservation i NationObservation w ml_brain/contracts.py oraz
core/src/application/queries/{observation,nation_observation,troop_observation}.rs.
Sprawdzenie z ml_brain/tests/fixtures/brains/turn_contract.json obejmuje reset i krok.
Poniższe grupy dzielą zakres i regułę projekcji. Wszystkie pola są dostępne przy
otwarciu, z wyjątkiem oznaczonych ? i raportu poprzedniej tury (brak przy resecie).
Brak liczby daje zero. Brak raportu i szczęścia ma dodatkowy bit obecności.
L oznacza log1p(x)/log1p(2^64−1) z numeric na nieujemnej półosi z nasyceniem,
R iloraz ograniczony do [0,1] (zero przy zerowym mianowniku), B bit, N liczbę
elementów przez L. Każda wymieniona statystyka oznacza jeden wymiar. D dodaje
cechę tylko w Detailed. Typy uK mają zakres 0..2^K−1, listy i mapy mają
zmienny rozmiar od zera. Identyfikatory służą do powiązań poza O.
M to 26 materiałów resources.toml w pisowni JSON oraz wspólny koszyk Other.
Materiały spoza katalogu mogą się zlewać. Zmiana katalogu wymaga rewizji schematu.

## Osada

|Pola i typ|Projekcja oraz zastosowanie|
|---|---|
|turn u64, settlement_id, province_id, next_project_id? identyfikatory|0, chronologia i klucze techniczne bez miary podobieństwa|
|population u32, gold u64, happiness? f64|L, L, B i R względem 100 dla demografii i finansowania|
|inventory.stored, needs_per_turn mapy u32|M × (L zapasu, L potrzeb, B niedoboru), D dodatkowo M × (R pokrycia, L nadwyżki). Przy braku potrzeb pokrycie pełne. Zakupy i produkcja|
|inventory.capacity u32, stored_total u64, pending mapa u32, storage_order lista|L pojemności, R zapełnienia, L sumy bufora dla magazynu. Kolejność poza O, lista zmiennej długości|
|workforce.available u32, requested i employed u64|3 L i R zatrudnienia względem dostępnych dla obsady|
|buildings[].active bool, selected_recipe_id? tekst, requested_workers, current_workers, max_workers u32, location_productivity f64 0..1|N budynków, N aktywnych, N wybranych receptur, średnia wydajność, D suma bezwzględnych różnic obsady i celu L oraz suma limitów L. Identyfikatory building_id, building_type i position poza O dla decyzji szczegółowych|
|projects[].target.kind enum, remaining_resources mapa u32, remaining_turns u32|N projektów, N ulepszeń, L sumy zaległości, D L łącznego czasu. project_id i pola celu building_type, building_id, position poza O dla wyboru obiektu|
|territory[].buildable bool, deposit? materiał, coastal bool, position, elevation, moisture, occupancy|N dostępnych pól. Geometria, teren, złoża i zajętość poza O z powodu rozmiaru mapy. Buildable nie gwarantuje legalności|
|building_types[] katalog z building_type, name, tier, max_workers, construction_resources, construction_turns, required_deposit?, requires_coast, requires_province_deposit, biome_efficiencies?, passive_rules?, recipes[].id?/inputs/outputs, stat_modifiers[].stat/base_amount/per_worker_amount|0, koszt i technologia zależą od konkretnego kandydata, statyczny katalog rozcieńczyłby podobieństwo|
|passive_building_effects.warehouse_capacity, housing_capacity, trade, happiness, defense_basis_points|0, efekty częściowo odzwierciedlone w bieżących limitach i szczęściu, brak modelowania obrony|
|trade_partners[].trade_allowed bool, settlement_id, province_id, nation_id|N dozwolonych kierunków, bez identyfikatorów|
|trade.market_offers lista, known_markets[].offers mapa z side, units, unit_price_limit u32, market, province_id, observed_turn u64|N własnych ofert i znanych rynków, D L sumy jednostek i L średniej ceny obcych ofert. Migawki historyczne, agregat traci stronę, materiał, kierunek i wiek oferty|
|trade.caravans_in_transit, caravans_returning usize, limits? liczby caravan_slots, offer_slots, caravan_cargo, open_offer_units|2 L liczby karawan i D 4 L limitów dla handlu|
|nation.tax_rate f32 0..1, is_capital bool, active_decrees, at_war_with listy, nation_id, capital|stawka, B, 2 N dla podatku i ograniczeń handlu, bez ID|
|last_turn?.satisfaction_percent f32 0..1, missing_needs lista, gold_received u64, happiness?.gold_income/gold_tax/gold_credited u64, score, demographics|B raportu, udział, N braków, L wpływów handlowych, D 2 L dochodu i podatku. Wynik, zmiany ludności i kwota netto częściowo powtarzają stan bieżący|
|last_turn.produced, population_consumed, production_consumed, project_consumed, lost, trade_reserved, trade_received, market_trade_units, production_tax mapy u64|D 9 L sum dla trendów produkcji, podatku i handlu. Rezerwacje historyczne nie pomniejszają budżetu|
|last_turn.market_trades, caravans_dispatched, unfunded_caravan_orders usize, completed_projects, failed_projects listy|D 3 L i 2 N dla historii finansowania i rozwoju|

## Państwo

|Pola i typ|Projekcja oraz zastosowanie|
|---|---|
|turn u64, nation_id, capital|0, klucze i chronologia nie określają kondycji|
|capital_loss_turns u32, war_weariness u8, tax_rate f32 0..1, treasury u64|L, R do 255, stawka i L dla strategii i finansowania|
|stock mapa u32, stock_total u64, stock_capacity u32|M × L oraz R zapełnienia i L pojemności dla subsydiów|
|settlements[].population u32, gold u64, free_capacity u64, garrison i conquest_turns u32, under_attack bool, settlement_id, province_id|N osad, L sumy populacji, R atakowanych. L minimum, średniej i maksimum ludności, złota oraz wolnego miejsca, D takie same statystyki garnizonu i podboju. ID poza O. Brak szczęścia, potrzeb i zapasów osad uniemożliwia bezpośrednią ocenę niedoboru|
|other_nations lista, diplomacy.relations mapa relation/since_turn, warning_period, incoming_proposals, outgoing_proposals listy, reputation mapa u32|N państw, D 4 N relacji, ostrzeżeń i obu kierunków propozycji. Brak szczegółów traktatu i reputacji w profilu gospodarczym|
|decrees.slots, used_slots usize, minimum_active_turns, cooldown_turns u32, states, upkeep, effects|L obu limitów, D N stanów. Szczegóły reguł i mnożniki zależne od konkretnego dekretu poza O|
|military.food_upkeep, gold_upkeep u64, armies[].soldiers u32, army_id, province_id, movement, destination?, units, recruitments, conscription|2 L kosztów, D N armii i rekrutacji, L sumy żołnierzy oraz dostępnych poborowych. Manewry, skład i szczegóły poboru poza profilem gospodarczym|
|last_turn?.taxes.gold_received u64, stock_received, stock_lost mapy, gold_lost u128, settlements mapa, decree_upkeep.gold_paid u64, paid i revoked_unpaid listy|B raportu, 2 L wpływów i wydatków, D 2 L sum materiałów i N wymuszonych odwołań. Szczegóły podatników, przepełnienie złota i lista opłaconych pominięte dla kompaktowości|
|last_turn.tax_rate, capital, capital_loss_turns, settlements, closing_treasury, closing_stock, decrees, diplomacy, military|0, stan zamknięcia powtarza otwarcie lub jest listą historycznych zdarzeń strategicznych|
|obie role troops[].province_id, observed_turn, source, troops lista|D N łącznie widzianych grup bez lokalizacji i czasu. To obserwacje historyczne, bez gwarancji aktualności|

Osada nie otrzymuje historii subsydiów ani dokładnego salda po przyszłym
rozliczeniu. Państwo nie odczytuje prywatnych obserwacji osad. Suma zasobów
różnych typów występuje tylko jako pomocniczy opis przepływów i projektów.
