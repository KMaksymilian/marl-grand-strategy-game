# Decyzje sekwencyjne w jednej turze

[P1 — decyzje gospodarcze](p1-economic-decision-context.md) · [Eksperymenty A–F](p1-evaluation-report.md)

[Batch B.5B — wspólny kontekst i partycje ART](b5b.md) · [Raport PM](b5b-pm.md)

[Batch B.5A — wektorowy TD-FALCON na CPU i CUDA](b5.md)

[Batch B - trening wieloepizodowy, checkpointy i walidacja](batch.md)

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

W turze 0 osada 0 wybrała `publish_market_offers → done → construct → warehouse → site 2 → STOP`. Rust potwierdził publikację i przyjęcie projektu nr 1 do kolejki. Pierwszych pięć przejść miało nagrodę 0 i γ = 1. STOP otrzymał około −0,150333 i γ = 0,99 oraz stan tej osady w turze 1. Nagroda opisuje zmianę dobrobytu w całej turze. Sam ślad nie pozwala przypisać spadku konkretnemu poleceniu.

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

## Przypisanie wyniku tury do decyzji

`run_episode` domyślnie używa `credit_assignment=CreditAssignment.TURN_RETURN`. Do porównania można ustawić `CreditAssignment.ONE_STEP_TD`. W demonstracji obie strategie uruchamia się z tym samym seedem.

```powershell
python -m ml_brain.scripts.sequential_demo --bridge $env:SIMULATION_BRIDGE --credit-assignment turn_return
python -m ml_brain.scripts.sequential_demo --bridge $env:SIMULATION_BRIDGE --credit-assignment one_step_td
```

W TRAIN metoda `max_q(state)` agenta musi zwrócić największą wartość Q spośród legalnych indeksów `state.head.valid_indices`, bez eksploracji i zmian modelu. To nowy wymóg dla własnych implementacji `Learner`. Pozwala modelowi wycenić także duże domeny bez budowania gęstej maski. `DemoAgent` zwraca 0. Zwykłe polityki poza tym runnerem nie wymagają zmian.

- **TURN_RETURN** wylicza raz dla danego aktora i tury `Y = R + 0,99 × max Q(s′, a)`, gdzie s′ to otwarcie kolejnej tury. Na terminalu `Y = R`. Przy technicznym skróceniu epizodu zachowujemy wycenę kolejnego stanu. Wszystkie samodzielne wybory, także parametry i świadomy STOP, otrzymują ten sam cel. Każdy zachowuje własną parę stan–akcja i historię. Model może więc wyznaczyć indywidualny błąd `Y − Q(sᵢ, aᵢ)`.
- **ONE_STEP_TD** wykorzystuje dotychczasowe przejścia po połączeniu wymuszonych kroków. Cel wynosi `rᵢ + γᵢ × max Q(sᵢ₊₁, a)`. Wewnątrz tury domyślnie γ = 1, na granicy tur γ = 0,99, a na terminalu γ = 0.

Przykładowo przy nagrodzie 0,8 i wartości kolejnego otwarcia 0,4 wszystkie samodzielne wybory w TURN_RETURN mają cel 1,196. Nagroda w metrykach nadal wynosi 0,8. W ONE_STEP_TD taki cel otrzymuje ostatni samodzielny wybór, a wcześniejsze korzystają z wyceny kolejnych stanów decyzyjnych.

`training_batch` zapisuje cele w polu `target` kopii przekazywanych do uczenia. W surowym raporcie pozostaje `target=None`. Obie strategie ustalają cele przed pierwszym wywołaniem `observe_transition`. Odwrócenie kolejności w `learn_trajectory` nie zmienia historii poleceń ani nie przelicza celów po aktualizacjach Q. Pakiety całkowicie wymuszone, fallbacki i EVAL pomijają wycenę i uczenie.

## Kontrakt nagrody

[RewardFunction](../../ml_brain/episodes/rewards.py) przyjmuje kontekst jednego aktora z obserwacjami początkową, przed krokiem i po nim, wynikami poleceń oraz flagami zakończenia i zmiany właściciela. Zwraca skończoną wartość, nazwane składowe diagnostyczne i wersję konfiguracji.

- `ZeroReward` zawsze zwraca 0.
- `SettlementReward` mierzy zmianę dobrobytu osady. Przy kompletnych danych `U = 0,50 × min(P / 1500, 1) + 0,30 × H / 100 + 0,20 × G / (G + 1000)`. Nagroda wynosi `U(po) − U(przed)`. Utrzymanie tego samego stanu daje 0. Państwo otrzymuje 0.
- Składowa populacji P osiąga 1 przy 1500 mieszkańcach niezależnie od startu. Zadowolenie H pochodzi z zakresu 0–100. Dla 0, 1000 i 9000 złota G składowa majątku wynosi odpowiednio 0, 0,5 i 0,9. Wydatki obniżają tę składową od razu, a korzyści inwestycji mogą nadejść później.
- Wagi, `POPULATION_CAP` i `GOLD_HALF_SATURATION` są stałymi w module nagród. To parametry do kalibracji. Jeden punkt zadowolenia daje tyle co dziewięciu mieszkańców poniżej progu. Diagnostyka zapisuje wartości znormalizowane przed i po kroku oraz ważony wkład każdej składowej.
- Brak lub błąd pola po którejkolwiek stronie wyłącza tylko tę składową bez zmiany pozostałych wag. Dotyczy to również ukrytych pól przy zmianie właściciela. Eliminacja zeruje wszystkie dostępne składowe końcowe. Zakończenie z dostępną obserwacją zachowuje jej wartości.
- `PopulationReward` pozostaje wariantem jednoskładnikowym z tym samym progiem 1500. Wymaga dodatniej populacji początkowej, w przeciwnym razie zwraca 0 i oznacza `unavailable`.
- `HybridReward` łączy wynik indywidualny i dostarczony z zewnątrz sygnał zespołu według `(1 − w) × indywidualny + w × zespołowy`, gdzie w należy do [0, 1]. Wersja zawiera obie wersje źródłowe i wagę. Agregację zespołową trzeba dostarczyć oddzielnie.

## Integracja przyszłego modelu

W [module epizodu](../../ml_brain/episodes/sequential.py) agent otrzymuje przez `reset_episode` identyfikator epizodu, seed i tryb. Metoda `select_action` powinna kodować lokalny stan i wybierać wyłącznie legalny indeks. W TRAIN można eksplorować, a po rozliczeniu tury wykorzystać `observe_transition` i `learn_trajectory`. Przyszły model powinien aktualizować wiedzę tylko raz na wybrane doświadczenie, również gdy obsługuje oba wywołania. W EVAL polityka deterministyczna wyłącza eksplorację i aktualizacje, a pomiary pozostają dostępne. Zwykłe polityki skryptowe zachowują dotychczasowy kontrakt.

Obecny agent demonstracyjny nie uczy wartości Q. Kodowanie wejść TD-FALCON, skalowanie sygnałów, uczenie kategorii i przechowywanie wiedzy między epizodami pozostają po stronie przyszłego modelu. Pełne migawki ułatwiają diagnostykę kosztem pamięci. Maska opisuje możliwości w chwili planowania, a o powodzeniu polecenia decyduje rozliczenie.

[Podstawy naukowe i bibliografia](references.md)

## Raport i kolejność aktualizacji

`run_episode` przyjmuje domyślnie `SettlementReward()`. Przez argument `reward` można przekazać funkcję wybierającą inną miarę dla każdej roli na podstawie `context.role`. Przy przekazaniu osady funkcja nagrody poprzedniego właściciela otrzymuje z obserwacji końcowej jedynie populację, o ile jest dostępna.

W TRAIN `observe_transition` dostaje wybory chronologicznie. Następnie `learn_trajectory` dostaje te same wybory z jednej tury domyślnie od końca. Ustawienie `reverse=False` zachowuje kolejność chronologiczną. W EVAL oba wywołania są pomijane.

`Report` zawiera liczbę rozliczonych tur, przyczynę zakończenia, ewentualny błąd, pełne trajektorie i metryki. Każdy wiersz metryk dotyczy jednej pary aktor–tura i podaje liczbę poleceń, długość sekwencji decyzji, wybory wymuszone, świadome STOP, przypadki użycia pakietu awaryjnego, liczbę przejść, nagrodę bieżącą i jej sumę od początku epizodu. Historia raportu zachowuje klucz osady po zmianie właściciela. Granicę okresów kontroli wyznacza `owner_changed`.

## TD-FALCON

[Model, konfiguracja, testy i wyniki kontroli](td_falcon.md)

[Etapy 3B i 3C — semantyczny encoder, domeny i wyniki](semantic.md)

[Batch A — trening online, diagnostyka i wyniki](online.md)
