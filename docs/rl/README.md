# Decyzje sekwencyjne w jednej turze

Państwo i każda osada budują osobne pakiety poleceń. Wybór parametru zmienia dostępne opcje, ale nie przesuwa czasu gry. Dopiero po zebraniu pakietów wszystkich aktorów Rust rozlicza turę. Model demonstracyjny pozwala sprawdzić przepływ danych bez aktualizacji wartości Q.

## Uruchomienie

Z katalogu głównego repozytorium w PowerShell, z Pythonem 3.12 lub nowszym i narzędziami Rust, wykonaj poniższe polecenia.

```powershell
cargo build --locked --bin simulation_bridge
$env:SIMULATION_BRIDGE = (Resolve-Path target/debug/simulation_bridge.exe).Path
python -m ml_brain.scripts.sequential_demo --bridge target/debug/simulation_bridge.exe
python -m unittest discover -s ml_brain/tests -p "test_sequential*.py" -v
```

Domyślny scenariusz to [ml-brains-evaluation.toml](../../scenarios/ml-brains-evaluation.toml), a seed to 7. Do odtworzenia eksperymentu zachowaj tę samą rewizję kodu i binarki, konfigurację scenariusza, seed, tryb, politykę, limity, dyskonto i wersję nagrody. Test integracyjny porównuje trajektorie powtórzonych uruchomień. Przekroczenie limitu czasu przez agenta może zmienić wynik.

Most wymaga jawnego `command_limit`, aby zwrócić domeny. Demonstracja ustawia 10, a polityka próbuje złożyć dwa polecenia i wybrać STOP. Dodatkowy bezpiecznik `build_packet(max_decisions=1024)` odrzuca cały niedokończony pakiet po wyczerpaniu limitu wyborów. Orkiestrator stosuje wówczas awaryjne wstrzymanie się od działania. Stan zawiera czas pozostały do końca scenariusza (`turn_limit − turn`). Opcjonalne `--max-turns` ogranicza tylko zbieranie danych.

### Wynik uruchomienia na moście

W TRAIN przy seedzie 7 w sześciu turach państwo i dwie osady złożyły 36 poleceń. Zapisano 221 przejść, w tym 67 wymuszonych wyborów i 18 świadomych STOP. Nie było zastępstw awaryjnych. W EVAL odnotowano odpowiednio 36 poleceń, 108 przejść, 8 wymuszonych wyborów i 18 świadomych STOP.

W turze 0 osada 0 wybrała `publish_market_offers → done → construct → warehouse → site 2 → STOP`. Rust potwierdził publikację i przyjęcie projektu nr 1 do kolejki. Pierwszych pięć przejść miało nagrodę 0 i γ = 1. STOP otrzymał około −0,008333 i γ = 0,99 oraz stan tej osady w turze 1. Nagroda opisuje zmianę populacji w całej turze. Sam ślad nie pozwala przypisać spadku konkretnemu poleceniu.

## Architektura

```mermaid
flowchart LR
    R[Rust simulation_bridge] <--> E[DualRoleEnvironment]
    E <--> O[EpisodeOrchestrator]
    S[run_episode] --> O
    O --> P[build_packet]
    P <--> C[CandidatePacket]
    P <--> A[Agent jednej roli i ID]
    P --> D[Ślad decyzji]
    O --> W[RewardFunction]
    W --> T[settle]
    D --> T
    T --> M[Trajektorie i metryki]
    T --> L[learning_steps]
    L -->|TRAIN| A
```

Klucz aktora to para (rola, ID). Państwo 0 i osada 0 mają osobne obserwacje, historie i instancje agenta. Fabryka powinna za każdym razem zwracać nowy obiekt. [DecisionState](../../ml_brain/policies/sequential.py) zawiera migawki obserwacji i kandydatów w JSON, gotowe polecenia, historię wyborów, bieżący etap i pozostałe limity. Agent nie dostaje żywego obiektu środowiska. Właścicielem reguł i wyniku rozliczenia pozostaje Rust.

## Przebieg tury

```mermaid
flowchart TD
    A[Obserwacja aktora] --> B[Typ polecenia lub STOP]
    B -->|polecenie| C[Wybór kolejnych parametrów z aktualnej domeny]
    C --> D[Kompletne polecenie i rezerwacje]
    D -->|pozostał limit| B
    D -->|limit osiągnięty| E[Zamknięcie pakietu]
    B -->|STOP| E
    E --> F[Po zebraniu pakietów jeden krok Rust]
    F -->|potwierdzony| G[Wyniki, nagroda i następna obserwacja aktora]
    F -->|błąd| H[Bez uczenia z niepotwierdzonego kroku]
    G --> I[Domknięcie trajektorii i ewentualne uczenie]
```

Agent wybiera indeks z `state.head.valid_indices`. Sama szerokość domeny nie wystarcza, bo niektóre indeksy są zamaskowane. Po wyborze `CandidatePacket` wyznacza następną domenę z uwzględnieniem wcześniejszych rezerwacji. Jedyną dozwoloną opcję kod przyjmuje automatycznie i oznacza jako `forced`. Dotyczy to również STOP. Świadomy STOP jest możliwy także przed pierwszym poleceniem. Osiągnięcie limitu nie wymaga sztucznej dodatkowej decyzji.

### Przykład pełnego śladu jednej tury

W [teście polityki](../../ml_brain/tests/test_sequential_policy.py) państwo ma 5 sztuk złota i jedną dostępną osadę o ID 3. Poniżej pokazano wartości domenowe po dekodowaniu indeksów. Dla przykładu zakładamy udany krok, dalszą grę i `ZeroReward`.

| Indeks | Wybór | Wymuszony | Następny etap | Rodzaj | Nagroda | γ |
|---|---|---|---|---|---:|---:|
| 0 | subsidize | nie | osada | parameter | 0 | 1 |
| 1 | ID 3 | tak | kwota 1–5 | parameter | 0 | 1 |
| 2 | 3 złota | nie | typ | command | 0 | 1 |
| 3 | subsidize | nie | osada | parameter | 0 | 1 |
| 4 | ID 3 | tak | kwota 1–2 | parameter | 0 | 1 |
| 5 | 2 złota | nie | typ | command | 0 | 1 |
| 6 | STOP | tak | typ w kolejnej turze | turn | 0 | 0,99 |

Pełny zapis obejmuje siedem decyzji i dwa polecenia. Widok do uczenia zawiera indeksy 0, 2, 3 i 5. W kolejności odwrotnej najpierw trafia do niego decyzja 5 z wynikiem rozliczenia.

## Przejścia i dyskontowanie

[Transition](../../ml_brain/episodes/transitions.py) wiąże epizod, turę, aktora i indeks decyzji z bieżącym stanem, akcją, następnym stanem i maskami. Ostatnie przejście pakietu zawiera wyniki poleceń oraz pojedynczy obiekt `feedback`. Pole `reward` to jego wartość liczbowa. Nie należy dodawać ich do siebie.

| Rodzaj | Znaczenie | Domyślne γ |
|---|---|---:|
| parameter | Dalej powstaje to samo polecenie | 1 |
| command | Powrót do wyboru typu w tej samej turze | 1 |
| turn | Rozliczenie i dostępny stan kolejnej tury | 0,99 |
| truncated | Zewnętrzny limit `max_turns`, zachowany stan do wyceny kontynuacji | 0,99 |
| terminal | Koniec scenariusza w Rust lub koniec życia aktora, brak dalszego stanu | 0 |

Dla zwrotu liczonego według `G_i = r_i + γ_i G_{i+1}` każda dodatkowa decyzja wewnętrzna wnosi 0 i mnoży kontynuację przez 1. Dwie sekwencje prowadzące do tego samego wyniku dają więc ten sam zwrot niezależnie od długości. Zmiana `Discount.internal` może naruszyć tę własność.

`learning_steps` dołącza wymuszone kroki do poprzedniego swobodnego wyboru, sumując zdyskontowane nagrody i mnożąc współczynniki. Wymuszony początek bez wcześniejszego wyboru pozostaje tylko w diagnostyce. Awaryjne zastąpienie pakietu daje wpis z błędem bez akcji modelu i nie trafia do uczenia. Przy zmianie właściciela osady poprzednia trajektoria się kończy. Nowy agent rozpoczyna z nowym punktem odniesienia.

## Kontrakt nagrody

[RewardFunction](../../ml_brain/episodes/rewards.py) przyjmuje kontekst jednego aktora z obserwacjami początkową, przed krokiem i po nim, wynikami poleceń oraz flagami zakończenia i zmiany właściciela. Zwraca skończoną wartość, nazwane składowe diagnostyczne i wersję konfiguracji.

- `ZeroReward` zawsze zwraca 0.
- `PopulationReward` dla osady oblicza użyteczność `U(P) = min(P / (1,5 × P₀), 1)`. Nagroda wynosi `U(po) − U(przed)`. Przykładowo wzrost z 75 do 160 przy P₀ = 100 daje 1 − 0,5 = 0,5. Spadek może dać nagrodę ujemną.
- Brak obserwacji końcowej przy zakończeniu oznacza eliminację z użytecznością 0. Dostępna obserwacja końcowa zachowuje swoją wartość. Przy zerowym P₀, innych brakach danych, niepoprawnej populacji lub roli państwa funkcja zwraca 0 i oznacza `unavailable`.
- `HybridReward` łączy wynik indywidualny i dostarczony z zewnątrz sygnał zespołu według `(1 − w) × indywidualny + w × zespołowy`, gdzie w należy do [0, 1]. Wersja zawiera obie wersje źródłowe i wagę. Agregację zespołową trzeba dostarczyć oddzielnie.

## Integracja przyszłego modelu

W [module epizodu](../../ml_brain/episodes/sequential.py) agent otrzymuje przez `reset_episode` identyfikator epizodu, seed i tryb. Metoda `select_action` powinna kodować lokalny stan i wybierać wyłącznie legalny indeks. W TRAIN można eksplorować, a po rozliczeniu tury wykorzystać `observe_transition` i `learn_trajectory`. Przyszły model powinien aktualizować wiedzę tylko raz na wybrane doświadczenie, również gdy obsługuje oba wywołania. W EVAL polityka deterministyczna wyłącza eksplorację i aktualizacje, a pomiary pozostają dostępne. Zwykłe polityki skryptowe zachowują dotychczasowy kontrakt.

Obecny agent demonstracyjny nie uczy wartości Q. Kodowanie wejść TD-FALCON, skalowanie sygnałów, uczenie kategorii i przechowywanie wiedzy między epizodami pozostają po stronie przyszłego modelu. Pełne migawki ułatwiają diagnostykę kosztem pamięci. Maska opisuje możliwości w chwili planowania, a o powodzeniu polecenia decyduje rozliczenie.

[Podstawy naukowe i bibliografia](references.md)

## Raport i kolejność aktualizacji

`run_episode` przyjmuje domyślnie `PopulationReward()`. Przez argument `reward` można przekazać funkcję wybierającą inną miarę dla każdej roli na podstawie `context.role`. Przy przekazaniu osady funkcja nagrody poprzedniego właściciela otrzymuje z obserwacji końcowej jedynie populację, o ile jest dostępna.

W TRAIN `observe_transition` dostaje wybory chronologicznie. Następnie `learn_trajectory` dostaje te same wybory z jednej tury domyślnie od końca. Ustawienie `reverse=False` zachowuje kolejność chronologiczną. W EVAL oba wywołania są pomijane.

`Report` zawiera liczbę rozliczonych tur, przyczynę zakończenia, ewentualny błąd, pełne trajektorie i metryki. Każdy wiersz metryk dotyczy jednej pary aktor–tura i podaje liczbę poleceń, długość sekwencji decyzji, wybory wymuszone, świadome STOP, przypadki użycia pakietu awaryjnego, liczbę przejść, nagrodę bieżącą i jej sumę od początku epizodu. Historia raportu zachowuje klucz osady po zmianie właściciela. Granicę okresów kontroli wyznacza `owner_changed`.
