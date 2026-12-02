# Granice domeny MARL Grand Strategy

Reguły symulacji i stan gry należą do pakietu Rust `simulation_core`.
Punktem odniesienia dla tej gałęzi jest commit `673048c`. Moduły najwyższego poziomu wynikają
z deklaracji w [`core/src/lib.rs`](../../core/src/lib.rs).

## Zależności przed i po

Strzałka `A → B` oznacza, że kod produkcyjny modułu A używa typu, operacji
lub reeksportu z modułu B. Etykieta podaje powód. Jeden uporządkowany
duet modułów liczymy raz. Diagramy pomijają zależności wewnątrz modułu,
testy, aplikację, adaptery i biblioteki Cargo. Kierunek zależności kodu
pozostaje taki sam, gdy wywołanie zwraca dane w przeciwnym kierunku.
Przerywana strzałka w widoku „przed” oznacza usuniętą zależność.

### Przed

```mermaid
flowchart LR
    S["settlement"]
    B["buildings"]
    E["economy"]
    T["trade"]
    W["world"]
    C["configuration"]
    I["ids"]
    C -->|walidacja progów| B
    S -->|budynki i produktywność| B
    S -->|stan i przydział zasobów| E
    S -->|ID budynków i projektów| I
    S -->|rezerwacje i zwroty handlowe| T
    S -->|mapa i bufor wyszukiwania| W
    B -->|zasoby i receptury| E
    B -->|ID instancji| I
    B -->|pozycja i koszt trasy| W
    B -.->|koszt projektu i rodzaj modyfikatora| S
    E -->|ID odbiorców przydziału| I
    T -->|towary i złoto| E
    T -->|trasy karawan| W
    W -.->|kolekcja i przesuwanie karawan| T
```

### Po

```mermaid
flowchart LR
    S["settlement"]
    B["buildings"]
    E["economy"]
    T["trade"]
    W["world"]
    C["configuration"]
    I["ids"]
    C -->|walidacja progów| B
    S -->|budynki i produktywność| B
    S -->|stan i przydział zasobów| E
    S -->|ID budynków i projektów| I
    S -->|rezerwacje i zwroty handlowe| T
    S -->|mapa i bufor wyszukiwania| W
    B -->|zasoby, receptury i koszt projektu| E
    B -->|ID instancji| I
    B -->|pozycja i koszt trasy| W
    E -->|ID odbiorców przydziału| I
    T -->|towary i złoto| E
    T -->|trasy karawan| W
```

Liczba krawędzi spadła z **14 do 12**. Zniknęły pary
`buildings ↔ settlement` i `world ↔ trade`. Po zmianie wszystkie siedem
modułów tworzy graf acykliczny według powyższej definicji. Importy
produkcyjne i użycia typów zweryfikowano w źródłach. Powiązania między
symbolami w lokalnym Graphify służą do wyszukiwania miejsc w kodzie.
Nazwy społeczności i trasy łączące symbole lub testy nie rozstrzygają
o kierunku zależności produkcyjnej.

| Zależność | Wejście i uzasadnienie |
| --- | --- |
| `configuration → buildings` | `TravelCostEfficiencyPolicy::new` waliduje odczytane progi. [Konfiguracja](../../core/src/configuration.rs) |
| `settlement → buildings` | `Building`, `BuildingDefinition::validate` oraz `BuildingProductivityCalculator` obsługują instancje, definicje i wydajność. [Budynki](../../core/src/buildings/mod.rs) |
| `settlement → economy` | `ResourceInventory`, `GoldInventory`, `StorageOrder`, `AllocationEngine::execute` i `ProjectCost` odpowiadają za zasoby, finansowanie oraz koszty. [Magazyn osady](../../core/src/settlement/inventory_manager.rs) |
| `settlement → ids` | `BuildingId` i `ProjectId` identyfikują odrębne encje. [Identyfikatory](../../core/src/ids.rs) |
| `settlement → trade` | `TradeBook` przechowuje oferty, a `TradeAllocationEngine` rezerwuje oraz zwraca zasoby w wyznaczonych etapach tury. [Przydział handlowy](../../core/src/trade/allocation.rs) |
| `settlement → world` | `Position`, `Map` i `PathFinder` reprezentują położenie oraz dostarczają dane do wywołań produktywności. [Tura](../../core/src/settlement/turn.rs) |
| `buildings → economy` | `ResourceType` opisuje wejścia i wyjścia receptur, a `ProjectCost` koszt budowy. [Definicja](../../core/src/buildings/definition.rs) |
| `buildings → ids` | `BuildingId` przypisuje tożsamość instancji. [Instancja](../../core/src/buildings/building.rs) |
| `buildings → world` | `Position` określa położenie. `AStar::travel_cost` oblicza koszt dojścia używany przez politykę wydajności. [Produktywność](../../core/src/buildings/productivity.rs) |
| `economy → ids` | `AllocationRecipient` rozróżnia populację, budynki i projekty. [Alokacja](../../core/src/economy/allocation.rs) |
| `trade → economy` | `ResourceType`, `ResourceInventory` i `GoldInventory` obsługują rozliczenia towarów i złota. [Księga](../../core/src/trade/book.rs), [przydział handlowy](../../core/src/trade/allocation.rs) |
| `trade → world` | `Caravan::new` przyjmuje mapę, bufor i jawne punkty, korzystając z `AStar::a_star`. [Karawana](../../core/src/trade/caravan.rs) |

## Właściciele reguł i stanu

| Moduły i podmoduły | Odpowiedzialność |
| --- | --- |
| [`world`](../../core/src/world/mod.rs), `state`, `map`, `province`, `coordinates` | `World` przechowuje mapę i prowincje. `Map` przechowuje wymiary, teren i przypisania terytorialne. `Province` przechowuje obszar i określa centroid. `Point` opisuje indeksy siatki, a `Position` współrzędne ze znakiem. |
| [`world::terrain`](../../core/src/world/terrain/mod.rs), `area`, `biome`, `elevation`, `moisture` | `Area` przechowuje wysokość i wilgotność pola. Klasyfikatory określają kategorie wysokości, wilgotności i biom. |
| [`world::generation`](../../core/src/world/generation/mod.rs), `config`, `world_builder` i jego dzieci `terrain`, `provinces`, a także `noise_manager`, `voronoi` | Konfiguracja zapisuje parametry i ziarna. `WorldBuilder::generate` składa etapy. Prywatne podmoduły tworzą warstwy terenu i prowincje, próbkują szum lub wykonują przypisania Voronoi. |
| [`world::pathfinding`](../../core/src/world/pathfinding/mod.rs), `path_finder`, `a_star`, `dijkstra_flood` | `PathFinder` posiada bufor i zasady kroku. `AStar` zwraca jedną trasę lub jej koszt, a `DijkstraFlood` zwraca osiągalny obszar w zadanym budżecie kosztu. Oba algorytmy operują na mapie przekazanej przez wywołującego. |
| [`economy`](../../core/src/economy/mod.rs), `resources`, `storage_order` | `ResourceType` nadaje znaczenie identyfikatorom zasobów i określa listę materiałów. `StorageOrder` waliduje i porównuje priorytety przyjęcia materiałów. |
| [`economy`](../../core/src/economy/mod.rs), `inventory`, `gold_inventory`, `allocation`, `project_cost` | `ResourceInventory` egzekwuje pojemność i bilans zapasu. `GoldInventory` przechowuje stan waluty. `AllocationEngine` rozdziela zapas deterministycznie w całych jednostkach. `ProjectCost` współdzieli reprezentację kosztu materiałów i czasu między definicją i projektem. |
| [`buildings`](../../core/src/buildings/mod.rs), `building`, `building/production` | `Building` posiada stan instancji, aktywność, obciążenie i pracowników. Prywatny kod produkcji wylicza popyt, przydziela pracowników i rozlicza receptury wraz ze zwrotem nadwyżek. |
| [`buildings`](../../core/src/buildings/mod.rs), `definition`, `catalog`, `productivity` | Definicje walidują receptury i modyfikatory `StatType`, katalog przechowuje współdzielone definicje. Kalkulator produktywności przelicza kierunkowy koszt trasy na dokładny mnożnik. |
| [`settlement`](../../core/src/settlement/mod.rs), `commands` z dziećmi `inventory`, `buildings`, `projects`, oraz `turn`, `turn_report` | `Settlement` jest punktem wejścia do stanu osady. Polecenia delegują do właścicieli stanu. `process_turn` koordynuje kolejność, a `TurnReport` zwraca zaspokojenie potrzeb, wyniki projektów i rozliczenie zapasów. |
| [`settlement`](../../core/src/settlement/mod.rs), `inventory_manager`, `building_manager`, `population` | Menedżer magazynu posiada magazyn główny, bufor i priorytety przyjęcia. Menedżer budynków posiada uporządkowane instancje i opcjonalny kalkulator. Moduł populacji posiada liczbę ludności i współdzielone progi potrzeb, oblicza popyt oraz zaspokojenie. |
| [`settlement`](../../core/src/settlement/mod.rs), `projects`, `project_manager`, `project_lifecycle`, `stat` | `Project` posiada aktualny koszt i efekt. Menedżer posiada kolejkę, rozdziela przydziały i usuwa projekty. Koordynator cyklu życia waliduje skutki i stosuje je na budynkach. `projects::ProjectCost` i `stat::StatType` zachowują starsze ścieżki importu. |
| [`trade`](../../core/src/trade/mod.rs), `offer`, `book`, `book/matching`, `allocation`, `caravan` | Oferta posiada lokalny stan kupna lub sprzedaży. `TradeBook` posiada oferty i fundusze, a dopasowanie rozlicza transakcje bilateralne. Silnik przydziału rezerwuje i zwraca środki na granicy księgi i zapasów. `Caravan` posiada stan ruchu, trasę i przenoszoną księgę. `CaravanFleet` posiada uporządkowaną kolekcję i przesuwa jej elementy. |
| [`configuration`](../../core/src/configuration.rs), [`ids`](../../core/src/ids.rs) | Konfiguracja odczytuje i waliduje ustawienia uruchomienia. Osobny moduł identyfikatorów definiuje typy współdzielone przez instancje i ekonomiczny przydział. |

## Wejścia i ograniczenia po zmianach

- **Koszt i modyfikator.** `economy` definiuje `ProjectCost`, a
  `buildings::definition` definiuje `StatType`. Dotychczasowe importy
  z `settlement` wskazują te same typy. Reguła postępu czasu i wydawania
  zasobów pozostaje w `Project`. Statystyki mają reprezentację w definicjach
  budynków, a wykonanie globalnej agregacji jest poza obecnym zakresem.
- **Transport.** `CaravanFleet::default`, `add`, `caravans`, `get_mut`
  i `advance` zastępują kolekcję `World::caravans` oraz metodę
  `World::caravan_travel`. To jawna migracja publicznego API Rust.
  Żaden konsument w tym checkoucie nie wywoływał starej ścieżki.
  `World::new` zachowuje sygnaturę. Wywołujący nadal dostarcza punkty
  i wywołuje handel przy przybyciu. Test floty sprawdza ruch do celu i stan
  przybycia. Odejmowanie kroku na krótkiej trasie powrotnej może przekroczyć
  dolną granicę indeksu.
- **Magazyn.** `Settlement::deposit`, `withdraw`, `set_inventory_capacity`
  i `set_storage_order` delegują do menedżera, który posiada oba magazyny.
  Tura wywołuje jego operacje rezerwacji i zwrotu środków, lokalnej alokacji,
  zapisu produkcji i przeniesienia zawartości bufora. Odczyty
  `Settlement::inventory` i `pending_inventory` zwracają współdzielone referencje.
- **Budynki i projekty.** Odczyty budynków i projektów przechodzą przez widoki
  menedżerów. Ustawienie obciążenia i aktywności deleguje do menedżera
  budynków, który wyszukuje instancję. Menedżer projektów zachowuje
  kolejność rejestracji, odrzucania i kończenia. Koordynator przekazuje
  walidację zależną od budynków bez bezpośredniej edycji wektora projektów.
- **Świat.** Wywołujący buduje mapę przez `WorldBuilder` i konfigurację
  generowania. Voronoi, szum, `WorldBuilder::new` i pola budowniczego
  są teraz prywatne. Nawigacja zachowuje osobne operacje publiczne
  ścieżki, kosztu i zasięgu. Odczyt kosztu kroku, rodziców i generacji
  bufora należy do podmodułów `pathfinding`. Odbiorcy publicznych operacji
  otrzymują bezpośrednio `Point`. Pola danych mapy pozostają współdzielonym
  kontraktem generowania, odczytów renderera i jawnych modyfikacji terenu
  w istniejących scenariuszach.

## Zbliżenie osady

```mermaid
flowchart LR
    Entry["Settlement: polecenia i odczyty"] --> Store["inventory_manager: magazyn i bufor"]
    Entry --> Buildings["building_manager: instancje"]
    Entry --> Projects["project_manager: aktywne projekty"]
    Turn["Settlement::process_turn"] --> Store
    Turn --> Buildings
    Turn --> Projects
    Turn --> Pop["population: liczba i potrzeby"]
    Turn --> Lifecycle["project_lifecycle: skutki zakończenia"]
    Lifecycle --> Projects
    Lifecycle --> Buildings
    Store --> Economy["economy: stan magazynu i alokacja"]
    Store --> Trade["trade: rezerwacja i zwroty"]
    Buildings --> BuildRules["buildings: receptury i produktywność"]
    Projects --> Project["Project: koszt i postęp"]
```

Właściciel magazynu głównego i bufora przekazuje zapas do silników alokacji.
Logika etapów oraz budowa raportu pozostają w turze. Osobne testy obejmują
priorytety przyjęcia, podział zapasów, potrzeby populacji, produkcję,
stan projektu i dopasowanie ksiąg. Testy tury sprawdzają ich współpracę.

## Przepływ tury osady

Strzałka poniżej oznacza kolejność wykonania. Menedżerowie i silniki
z tabeli modułów egzekwują reguły na swoich etapach.

```mermaid
flowchart TD
    Route["Odśwież produktywność z kosztu tras"] --> Open["Zapisz stan otwarcia magazynu i bufora"]
    Open --> Validate["Odrzuć nieprawidłowe projekty i odśwież pracę"]
    Validate --> Reserve["Zarezerwuj środki dla ofert"]
    Reserve --> Request["Zbierz potrzeby populacji, projektów i budynków"]
    Request --> Allocate["Rozdziel lokalny zapas"]
    Allocate --> Work["Rozlicz potrzeby, postęp projektów i produkcję"]
    Work --> Store["Przyjmij zwroty, zbuforuj i przenieś produkcję"]
    Store --> Close["Zapisz stan zamknięcia magazynu i bufora"]
    Close --> Projects["Zatwierdź i zastosuj zakończone projekty"]
    Projects --> Return["Zwróć środki handlowe"]
    Return --> Report["Zwróć TurnReport"]
```

Stan otwarcia powstaje przed rezerwacją handlową, a stan zamknięcia przed
zwrotem z handlu. `InventoryTurnReport::is_balanced` dotyczy lokalnej
alokacji i produkcji. Zamknięcie raportu przed zwrotem handlowym i
odrębna ścieżka przyjęcia tego zwrotu są częścią obecnego zachowania.
Znane ograniczenia ruchu i handlu opisuje [prototyp handlu](trading.md).

## Zbliżenie świata i transportu

```mermaid
flowchart LR
    Builder["WorldBuilder::generate"] --> Params["generation::config"]
    Builder --> Noise["Prywatne próbkowanie szumu i teren"]
    Builder --> Voronoi["Prywatne przypisania Voronoi i prowincje"]
    Builder --> World["World posiada Map i Province"]
    Caravan["Caravan::new"] --> AStar["AStar::a_star"]
    Product["BuildingProductivityCalculator"] --> Cost["AStar::travel_cost"]
    View["GameScreen"] --> AStar
    View --> Flood["DijkstraFlood"]
    AStar --> Scratch["PathFinder posiada bufor"]
    Cost --> Scratch
    Flood --> Scratch
    Scratch --> Terrain["Map i reguły ruchu po terenie"]
    Fleet["CaravanFleet posiada kolekcję"] --> Caravan
```

Strzałki pokazują tu współpracę podmodułów i wejścia do operacji.
`WorldBuilder` tworzy `World`, a wielokrotnie używany bufor należy do
oddzielnej instancji `PathFinder`. Testy algorytmów mogą korzystać z małych
map zbudowanych bez generatora, a testy transportu z jawnie podanych
punktów i pustej księgi.

## Konsumenci, testy i funkcje planowane

- [`main_app`](../../main_app/src/main.rs) ładuje konfigurację, generuje mapę i składa ekran. [`adapters::view::map`](../../adapters/src/view/map/mod.rs)
  obejmuje `game_screen`, `map_camera`, `map_texture` i `view_generator`.
  Adapter odczytuje świat i wywołuje nawigację. Kolory, szum wizualny,
  kamera i obsługa wejścia są częścią prezentacji. Reguły symulacji
  znajdują się w bibliotece Rust. Pętla aplikacji obsługuje podgląd mapy.
- Publiczne scenariusze obejmują
  [produktywność budynków](../../core/tests/building_productivity_tests.rs),
  [walidację gospodarki](../../core/tests/economy_validation_tests.rs).
  Testy lokalne są przy modułach. Przykłady `compile_fail` sprawdzają
  niedostępność szczegółów instancji, osady i magazynu.
- W `ml_brain` jest [lista zależności](../../ml_brain/src/requirements.txt).
  W tym checkoucie brak wykonywalnej polityki bota, definicji botowych
  obserwacji i akcji oraz adaptera treningowego. Najbliższymi działającymi
  kontraktami są odczyty i polecenia `Settlement` oraz `TurnReport`.
  Pozostałe granice zweryfikowano na bezpośrednich konsumentach Rust.
- [Plan agregatów](../planning/aggregates.md) opisuje państwa, dyplomację,
  armie i HRL. [Plan gospodarki](../planning/economy_roadmap.md) opisuje
  globalne etapy tury, opóźnione obserwacje, rynki i rozbudowaną logistykę.
  W tej wersji gospodarkę koordynuje lokalna tura osady, funkcje handlowe
  są prototypem, a żądanie rekrutacji zwraca `UnsupportedRecruitment`.

## Weryfikacja zachowania

| Sprawdzenie | Wynik |
| --- | --- |
| `cargo test --workspace --all-targets --locked` na stanie początkowym | 150 testów przeszło, w tym 133 jednostkowe `simulation_core` oraz 11 i 6 w dwóch zestawach integracyjnych. |
| Testy workspace po integracji | 151 testów przeszło. Nowy test sprawdza jednokrotne przesunięcie dwóch karawan z różną długością tras. |
| Testy dokumentacji `simulation_core` | Przeszły wszystkie trzy przykłady `compile_fail`. |
| `complete_overflow_reports_are_independent_of_building_order` | Przed i po odwrócenie porządku budynków daje równe, zbilansowane raporty. Zapas końcowy to 3 jednostki drewna i 0 kamienia. |
| `production_is_available_for_consumption_in_the_next_turn` | Przed i po stan (zboże, kamień) wynosi kolejno (1, 0) oraz (1, 1), a bufor jest pusty. |

Oba scenariusze osady tworzą płaską mapę 64 × 8 bez losowania. Weryfikacja
dotyczy lokalnej tury i kontraktów Rust dostępnych w tym checkoucie.
Interaktywny ekran i pełny cykl powrotu karawany nie są objęte tymi
scenariuszami.

## Zależności Cargo i indeks techniczny

Usunięto dwie z 13 bezpośrednich zależności całego workspace.
`ordered-float` i `priority-queue` występowały jedynie w deklaracji
`simulation_core` oraz w lockfile. A* i Dijkstra używają już
`std::collections::BinaryHeap` z `Reverse`, więc usunięcie nie wprowadza
kodu zastępczego. `Cargo.lock` usunął tylko te pakiety i ich wpisy
w zależnościach `simulation_core`.
[Manifest](../../core/Cargo.toml) · [A*](../../core/src/world/pathfinding/a_star.rs) ·
[Dijkstra](../../core/src/world/pathfinding/dijkstra_flood.rs)

Pozostałe bezpośrednie zależności mają konsumentów produkcyjnych.
`noise`, `rand` i `rayon` wspierają generowanie. `serde` i `toml`
obsługują konfigurację. Adapter i aplikacja używają
`macroquad`, a adapter używa też `rand` dla tekstury. Manifesty
workspace nie deklarują zależności opcjonalnych ani testowych. Sekcja
`build-dependencies` w adapterze jest pusta. Zależności przechodnie, takie
jak `num-traits`, `indexmap` oraz `equivalent`, mają nadal ścieżki
przez `noise`, `toml_edit` lub biblioteki renderowania. Kontrola
`cargo check --workspace --all-targets --all-features --locked --offline`
po zmianie manifestu przeszła na konfiguracji hosta.

Polecenie `graphify extract . --code-only --cargo` odświeża lokalny indeks kodu.
Ekstrakcja nie używa modelu językowego. Ścieżki od
`BuildingDefinition` do `ProjectCost`, od `CaravanFleet` do `AStar`
oraz między turą i magazynem sprawdzono w źródłach. `graphify-out/`
stanowi lokalny artefakt nawigacyjny.
