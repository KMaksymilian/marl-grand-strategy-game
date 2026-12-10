# Diagnoza startu na mapie generowanej

## Odtworzenie polityki z `24eb54a`

Wszystkie osiem epizodów na [`generated.toml`](../../../scenarios/game-balancing/generated.toml)
dotarło do 500. tury. Dla seedów 401 i 509 użyto reguł z katalogu
repozytorium i kopii [zapisanego kandydata](configuration.json).
Seed polityk wynosił 17. W rotacji 0 prowincje 1 i 3 otrzymały kolejno
profile państw `balanced` i `diplomacy` oraz profile osad `balanced`
i `trade`. Rotacja 1 zamieniała profile miejscami.

| Seed, prowincja | Wolne pola | Pola z dodatnią produktywnością dojazdu | Wybór → ukończenie | Obsada i produkcja |
| --- | ---: | ---: | --- | --- |
| 401, 1 | 8 | 1 | Plantacja na (25, 26), tury 1 → 3 | Dojazd 0%, nie wysłano komendy obsady, zero produkcji |
| 401, 3 | 54 | 24 | Kamieniołom wapienia na (16, 25), tury 1 → 3 | Dojazd 0%, nie wysłano komendy obsady, zero produkcji |
| 509, 1 | 1 | 1 | Plantacja na (24, 27), tury 1 → 3 | Dojazd 100%, 25 pracowników i pierwsze zboże w turze 4 |
| 509, 3 | 27 | 2 | Plantacja na (27, 24), tury 1 → 3, rynek na (24, 22), tury 34 → 36 | Plantacja z dojazdem 0% bez obsady. Rynek bez receptury. Zero produkcji |

Wiersze mają ten sam przebieg w obu rotacjach i zestawach reguł.
Licznik dodatniej produktywności obejmuje pola z jakąkolwiek legalną
budową i kosztem dojazdu poniżej 300. Każda branża ma dodatkowe warunki
biomu, wybrzeża lub złoża. Pierwsza produkcja zboża wyniosła 10 000
jednostek magazynowych dla bazy i 12 500 dla kandydata. Po 500 turach
pokrycie koszyka wyniosło 1,2330% dla seeda 401 i 13,5684% dla 509 we
wszystkich wariantach. Każdy epizod miał zero odrzuconych komend.

## Miejsce i obsada

`territory[].buildable` potwierdza, że pole leży w prowincji, nadaje
się pod budowę i jest wolne. Produktywność powstaje osobno z wydajności
biomu i kosztu przejścia A* od stolicy. Domyślne reguły dają 100% do
kosztu 100 i 0% od 300. W tych czterech prowincjach istniała trasa
na każde wolne pole. Odcięcie produkcji wynikało z kosztów na stromym
terenie. Koszty dojazdu do trzech źle wybranych stanowisk z tabeli
wyniosły odpowiednio 71 220, 10 551 i 51 700.
[Sprawdzenie pola](../../../core/src/world/state/construction.rs),
[koszt na zboczu](../../../core/src/world/pathfinding/path_finder.rs),
[produktywność dojazdu](../../../core/src/buildings/productivity.rs),
[reguły produktywności](../../../configuration.toml).

Przy braku jawnej pozycji scenariusza silnik umieszcza stolicę na pierwszym
polu lądowym prowincji w kolejności wierszowej. Silnik zapisuje stolicę
jako pozycję osady. Stara heurystyka szukała jej wśród budynków typu `capital`.
Przy braku takiego budynku porównywała wydajność biomu i rozstrzygała remisy
kolejnością pól. Przy zerowym mnożniku dojazdu poprawnie zostawiała
budynek bez obsady. W ocenie następnej inwestycji uwzględniała dojazd
istniejących budynków, ale liczyła ich nominalną wydajność bez korekty
o biom, dostęp pracy i wsad. [Wybór stolicy](../../../core/src/world/state.rs),
[stara polityka](https://github.com/KMaksymilian/marl-grand-strategy/blob/24eb54a/ml_brain/balancing/policies.py).

W kontrolnej próbie na bazowych regułach osada otrzymała jedną komendę
budowy w turze otwarcia i 25 pracowników po ukończeniu. W seedzie 401
plantacja na starym polu dała zero mimo obsady, a ta sama plantacja na
stolicy (24, 25) dostarczyła 5000 jednostek zboża przy wydajności biomu
50%. Analogicznie kamieniołom w prowincji 3 dostarczył 7500 jednostek
wapienia na stolicy (19, 19) i zero na polu ze starego przebiegu.
W seedzie 509 w prowincji 3 oba pola z dodatnią produktywnością są
tundrą, na której plantacja jest niedozwolona. Obóz drwali na stolicy
(24, 22) dostarczył 5000 jednostek drewna. Na terenach z jednym
produktywnym polem każda nowa branża wchodzi w konflikt o to samo
stanowisko. [Dopuszczalne biomy i receptury](../../../buildings.toml).

## Dostawy dla przetwórstwa i kopalni

- **Pieczywo.** Piekarnia zużywa zboże. Materiały budowlane na piekarnię są obecne na starcie, ale
  nie wybrano jej w żadnym z ośmiu epizodów. Początkowe 25 000 jednostek
  zboża przy zapotrzebowaniu 8100 na turę kurczy się do 250 na początku
  tury 4 i zera na początku tury 5 bez produkcji lub dostawy. W próbie
  kontrolnej piekarnia na stolicy, zlecona w pierwszej turze, ukończyła
  się w piątej i w szóstej dostała 25 pracowników bez zboża i bez
  produkcji. Stara heurystyka przy wyborze inwestycji sprawdzała wsad
  pełnej obsady lub równoważny potencjał produkcji. Przy obsadzie
  odkładała pełne potrzeby mieszkańców przed przydziałem wsadu. Silnik
  przydziela dostępny materiał proporcjonalnie do zgłoszonego popytu.
  [Receptura](../../../buildings.toml),
  [alokacja](../../../core/src/economy/allocation.rs).
- **Piwo.** Start obejmuje 10 000 jednostek desek i 10 000 cegieł
  kamiennych. Browar wymaga 20 000 desek i 10 000 zwykłych cegieł,
  a jego receptura zużywa zboże i drewno. W obu seedach browar pozostał
  przed etapem budowy. [Browar](../../../buildings.toml),
  [stan początkowy](../../../scenarios/game-balancing/generated.toml).
- **Rudy.** Przy seedzie 401 miedź w prowincji 1 i żelazo w prowincji 3
  spełniają warunek złoża w prowincji. W obu osadach brakuje na
  starcie 5000 jednostek kamienia oraz po 10 000 gliny i wapienia do
  budowy kopalni. Obie kopalnie zatrzymały się przed zleceniem.
  Przy seedzie 509 żadna z dwóch osad nie ma złoża.
  [Wymagania kopalń](../../../buildings.toml),
  [stan początkowy](../../../scenarios/game-balancing/generated.toml).

## Odtworzenie testu pola

Do sprawdzenia kosztu umieść poniższy kod w `target/site_travel.rs`.
Używa tego samego generatora i obliczenia trasy co silnik. Test
obsady można powtórzyć przez `DualRoleEnvironment` dla tego samego
seeda. Wyślij `construct` na wybrane współrzędne w kroku 0, po
`last_turn.completed_projects` odczytaj identyfikator ukończonego
budynku i wyślij `set_building_workers` z 25 pracownikami. Po tej
turze odczytaj `current_workers`, `location_productivity` i
`last_turn.produced`. Pozostałe decyzje obu ról są puste.

```rust
use simulation_core::application::scenario::Scenario;
use simulation_core::world::pathfinding::a_star::AStar;
use simulation_core::world::pathfinding::path_finder::PathFinder;

fn main() {
    for seed in [401, 509] {
        let scenario =
            Scenario::load_with_seed("scenarios/game-balancing/generated.toml", Some(seed))
                .unwrap();
        let world = scenario.simulation.world();
        let map = world.map();
        let mut finder = PathFinder::new(map.width, map.height);
        for settlement in world.settlements() {
            let capital = settlement.capital().unwrap();
            let start = (capital.x as usize, capital.y as usize);
            for site in world.controlled_positions(settlement.id()).unwrap() {
                if map.validate_building_position(site).is_ok() {
                    let end = (site.x as usize, site.y as usize);
                    let cost = AStar::travel_cost(map, &mut finder, start, end);
                    println!("{seed} {:?} {capital:?} {site:?} {cost:?} {:?}",
                        settlement.id(), map.biome_at(site));
                }
            }
        }
    }
}
```

```powershell
cargo build --locked --release -p simulation_core --bin simulation_bridge
$balanceCore = Get-ChildItem target/release/deps/libsimulation_core-*.rlib |
    Sort-Object LastWriteTime -Descending | Select-Object -First 1
rustc --edition 2024 -L dependency=target/release/deps --extern simulation_core=$($balanceCore.FullName) -o target/site_travel.exe target/site_travel.rs
target/site_travel.exe
```
