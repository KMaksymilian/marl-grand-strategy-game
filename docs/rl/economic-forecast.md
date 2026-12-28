# Prognoza gospodarcza osady, schemat 1

`Simulation::observe` udostępnia opcjonalne `economic_forecast`.
W moście JSON Lines pole włącza się dla sesji przez
`{"op":"reset","seed":42,"economic_context":true}`.
Stare sesje zachowują poprzedni format i pomijają obliczenia. Rozszerzenie
dodaje też `travel_cost` i `access_efficiency` do pól prowincji. Koszt pochodzi
z kierunkowego A* od stolicy. Brak polityki odległości oznacza mnożnik 1
i brak kosztu, brak trasy przy aktywnej polityce daje mnożnik 0.

## Projekcja planu

Przykład zapytania do bieżącej sesji, przy założeniu że osada 0 ma budynek 1.

```json
{"op":"forecast","turn":0,"settlement_id":0,"actions":[{"type":"set_building_workers","building_id":1,"workers":2}],"variants":[{"type":"set_building_recipe","building_id":1,"recipe_id":"bread"}]}
```

Zapytanie sprawdza numer tury. Pole `result.economic_forecast` opisuje plan,
`rejected` zawiera indeksy odrzuconych działań, a `variants` niezależne wyniki
po dopisaniu pojedynczej akcji. Odrzucony wariant daje `null`.
Różnica wariantu i planu mierzy wpływ akcji w tych samych warunkach.
Rozstrzygnięcie legalności przy wykonaniu nadal należy do komend Rust.

`application/queries/forecast/plan.rs` stosuje komendy domenowe na kopii
osady i rzadkiej tablicy zajętości. Współdzieli z wykonaniem rejestr kolizji
`Claims`, katalogi, reguły finansowania i walidację położenia. Każdy wariant
kopiuje zatwierdzony prefiks. Bufor wyszukiwania dróg jest wspólny dla
zapytania. Po zwróceniu wyniku Rust usuwa dane planu. Koszt rośnie m.in.
z liczbą zajętych pól i wariantów. Obsługa nowych typów poleceń wymaga też
aktualizacji adaptera projekcji.

## Założenia i fazy

Prognoza warunkowa obejmuje jedną turę przy bieżącej polityce i statusie
podatkowym (`unchanged_policy=true`). Pomija ruch karawan w świecie, nowe
wizyty, działania innych graczy, wojnę, zdarzenia losowe oraz zmiany polityki
(`includes_external_events=false`). Obejmuje własne powroty już czekające
na rozładunek. Nie pobiera ofert obcych rynków. Wynik przy zmianach
zewnętrznych pozostaje nieznany. Strategia modyfikująca produkcję musi być
czystą funkcją kontekstu budynku.

Kolejność z koordynatora obejmuje finansowanie karawan, przygotowanie wraz
z rezerwacją rynku, wspólny przydział dóbr i pracy, konsumpcję, postęp
projektów, produkcję, podatek od produkcji i zamknięcie magazynu.
Budowa ukończona przy zamykaniu tury nie dostarcza w niej produkcji.
Prognoza nie wyznacza przyszłych zmian szczęścia ani podatku od złota.

## Interpretacja pól

* `resources` jest uporządkowaną mapą materiałów. `current_stock` oznacza
  stan po komendach, w tym finansowaniu karawan, a `available_stock` stan po
  dodatkowych rezerwacjach rynku. `summary.gold` jest wolnym złotem w tym
  samym momencie. Niesprzedany towar wraca w fazie zamknięcia.
* `potential_output` zakłada pełną obsadę i wejścia przy aktywnej recepturze.
  `planned_output` zachowuje plan zatrudnienia przy pełnych wejściach.
  `feasible_output` jest produkcją brutto z rzeczywistych przydziałów.
  `expected_accepted_output` odejmuje podatek oraz straty bufora i magazynu.
  Przy wspólnym składowaniu dostaw tego samego zasobu to dolne oszacowanie,
  gdyż symulacja nie odróżnia ich pochodzenia.
* `expected_population_consumption`, `expected_production_consumption`,
  `expected_project_consumption`, `expected_production_tax`, `expected_loss`
  i `expected_end_stock` pochodzą z raportu tury. `known_incoming_deliveries`
  liczy wyłącznie powroty czekające na rozładunek. `expected_balance` to stan
  końcowy pomniejszony o `current_stock`.
* `expected_shortage` to brak do pokrycia bieżących żądań ludności,
  projektów i budynków przed produkcją. `expected_unmet_needs` dotyczy
  ludności po alokacji. `expected_surplus` to zapas końcowy ponad jedną
  kolejną turę takiego popytu. `estimated_turns_of_supply` dzieli dostępny
  zapas przez popyt, zwracając `null` przy zerowym popycie.
* `buildings` przechowuje według ID aktywność, ważność lokalizacji, mnożnik
  dojścia, recepturę przed planem i po nim, obsadę poprzednią, wymaganą,
  przydzieloną i maksymalną, wymagane i przydzielone wejścia oraz produkcję.
* `summary` obejmuje populację, plan zatrudnienia, wolnych pracowników po
  alokacji, pojemność w trakcie przyjęcia produkcji, pojemność po ukończeniu projektów (`expected_end_capacity`), stan końcowy, straty i
  wykorzystanie (przy zerowej pojemności `null`). Brakująca pojemność to
  nadwyżka zapasu końcowego wraz ze stratami nad pojemnością. To oszacowanie,
  bo ograniczenia bufora i magazynu mogą działać w różnych fazach.

## Weryfikacja

```powershell
cargo test -j 2 -p simulation_core --test economic_forecast_tests --bin simulation_bridge
cargo test -j 2 -p simulation_core --test economic_forecast_tests measure_queries -- --ignored --nocapture
```

Test porównawczy wykonuje 48 kombinacji dostępności ziarna, zatrudnienia,
pojemności i priorytetu dostaw przy konkurencji receptur, modyfikatorze,
różnych trasach i konsumpcji. Dalsze testy dotyczą konfliktów, izolacji
wariantów, zmiany receptury, rezerwacji i ponownej budowy po anulowaniu.
Pomiar czasu obejmuje 500 zapytań każdego rodzaju na małej mapie 5 × 1.
