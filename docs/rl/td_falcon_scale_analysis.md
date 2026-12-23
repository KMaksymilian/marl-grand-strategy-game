# Etap 5A — skala dobrobytu osady w TD-FALCON

Analizowana wersja `feature/sequential-rl-infrastructure`, SHA
`764728d94e27ab542e7105a2e643085c5288c413`. Zakres obejmuje
`SettlementReward` (`settlement-delta/v1`) i domyślny `Discount`.
Symbol L oznacza `Scale.bound` (B w [opisie TD-FALCON](td_falcon.md)).

**Do etapu 4 rekomenduję jedną Scale(100)** przy γ = 0,99 i dowolnej
prognozie modelu q ∈ [0,1]. To najmniejsza granica wynikająca z samego
|r| ≤ 1 i pełnego zakresu bootstrapu. **L = 1 wystarcza dla rzeczywistego
zwrotu** w ciągłej historii standardowej osady. Przeniesienie tej drugiej
granicy na cele treningowe wymaga dodatkowego kontraktu prognoz.

## Jedna rozliczona tura

W [rewards.py](../../ml_brain/episodes/rewards.py) funkcje `_utilities`
i `SettlementReward.__call__` wyznaczają trzy oceny i ich wagi.

| Sygnał | Warunek w Pythonie | Ocena u | Waga w |
|---|---|---|---|
| Populacja P | dokładnie int ≥ 0 | min(P,1500)/1500 | 0,50 |
| Szczęście H | dokładnie float lub int, 0 ≤ H ≤ 100 | H/100 | 0,30 |
| Złoto Z | dokładnie int ≥ 0 | Z/(Z+1000) | 0,20 |

Typ bool odpada. Dla zbioru Cₜ pól poprawnych po obu stronach kroku

$$
r_t=\sum_{i\in C_t}w_i\big(u_i(s_{t+1})-u_i(s_t)\big).
$$

Wagi pozostają stałe nawet przy brakach. Znacznik `unavailable` jest
diagnostyką. Inna rola lub brak `before` daje zero. Przy `after is None`
terminal podstawia zera za wszystkie dostępne oceny początkowe, poza
terminalem porównanie jest puste. Pusty słownik nawet na terminalu daje
zero. `initial`, wyniki komend i sama flaga `owner_changed` nie wchodzą
do wzoru. To odrębna funkcja od `PopulationReward` i `HybridReward`.

Każda ocena należy do [0,1], więc |rₜ| ≤ Σᵢ∈Cₜ wᵢ ≤ 1. Dla skończonego
Z iloraz jest matematycznie mniejszy od 1, ale przy Z = 2⁶⁴−1 Python
zaokrągla go do 1. Nie można liczyć na zapas od złota.

### Co gwarantuje środowisko

* [Obserwacja Rust](../../core/src/application/queries/observation.rs)
  zawiera P typu u32, Z typu u64 i opcjonalne H typu f64.
  [Zapytanie](../../core/src/application/queries/observe_settlement.rs)
  odczytuje bieżące zasoby i wynik reguł świata. [Standardowy loader](../../core/src/application/scenario.rs)
  instaluje reguły szczęścia przed grą. [Świat](../../core/src/world/state/happiness.rs)
  blokuje ponowną instalację, a brak historii potrzeb zastępuje wartością
  0,5. [Obliczenie wyniku](../../core/src/settlement/happiness.rs) ogranicza
  go do [0,100]. W świecie bez reguł H może być stale pominięte.
  [Kontrakt Python](../../ml_brain/contracts.py) dopuszcza brak H.
  Dekoder sprawdza złoto, ale sam nie zapewnia ciągłości wszystkich pól.
* 1500 jest progiem oceny populacji, 1000 daje połowę oceny złota.
  Ani te stałe, ani zasoby startowe scenariusza nie dowodzą małej
  maksymalnej zmiany w turze. [Kontrakt tury](../../core/src/application/turn_contract.rs)
  kończy epizod przy turn ≥ turn_limit i odrzuca dalszy krok.
  Wartość limitu ustala scenariusz.
* Małe typowe przyrosty, rzadkie skrajne stany i trafność modelu byłyby
  założeniami empirycznymi. Poniższe przykłady są rachunkowe. Nie ustalają
  osiągalności skrajnych przejść w konkretnym scenariuszu.

## Zwrot i ciągłość potencjału

Dla N ≥ 1 kolejnych tur od bieżącego stanu, bez wartości po ostatniej
turze, sama nierówność trójkąta daje

$$
|G_N|=\left|\sum_{t=0}^{N-1}\gamma^t r_t\right|
\le (1-\gamma^N)/(1-\gamma)\le100.
$$

Przy starcie od tury 0 limity z `scenarios/ml-brains-evaluation.toml`,
`continental-training.toml` i `ippo-pilot.toml` wynoszą odpowiednio
6, 100 i 500. Dają 5,852, 63,397 i 99,343. W środku epizodu pozostaje
co najwyżej turn_limit − turn tur. Liczymy tury środowiska, bez mnożenia
przez liczbę decyzji. Przy N = 0 suma jest zerowa.

Jeżeli każde zamknięcie jest następnym otwarciem i zestaw sygnałów
jest stały, połóżmy Uₜ = Σᵢ wᵢ uᵢ(sₜ) ∈ [0,W], gdzie W to suma
aktywnych wag. Wtedy rₜ = Uₜ₊₁ − Uₜ. Po przesunięciu indeksów

$$
G_N=-U_0+(1-\gamma)\sum_{k=1}^{N-1}\gamma^{k-1}U_k
+\gamma^{N-1}U_N.
$$

Współczynniki przy przyszłych potencjałach są nieujemne i sumują się
do 1. Stąd **−U₀ ≤ G_N ≤ W−U₀**, również w granicy N → ∞, gdy
ostatni wyraz zanika. W = 1 dla kompletu, 0,7 przy stale nieobecnym H.
Przykładowo 0,4 → 0,7 → 0,5 daje 0,3 − 0,99·0,2 = 0,102.
To zwykła różnica potencjałów, bez czynnika γ przy Uₜ₊₁ w nagrodzie.

### Granice historii aktora

[run_episode](../../ml_brain/episodes/sequential.py) i
[settle](../../ml_brain/episodes/transitions.py) określają ostatnią obserwację.

| Zdarzenie | Skutek dla dowodu i celu |
|---|---|
| Limit Rust, osada widoczna | Rzeczywista ostatnia zmiana, d = 0. Nie zerujemy dobrobytu za koniec gry. |
| Osada znika | Terminal, U końcowe = 0, r = −U przed zniknięciem, d = 0. |
| Zmiana właściciela, osada widoczna | Terminal starego kontrolera, d = 0. Widzi tylko P po zmianie, więc r = 0,5 Δuₚ. Na potrzeby dowodu końcowe H i Z zachowują poprzednie oceny. Gdy osada znika, obowiązuje poprzedni wiersz. |
| Reset lub nowy właściciel | Nowy początek bez przejścia między historiami. To samo ID w trajectories lub totals nie scala zwrotów. totals sumuje bez dyskonta. |
| Lokalne max_turns przy trwającej grze | TRUNCATED z następnym stanem zachowuje d = 0,99. Terminal aktora ma pierwszeństwo. Granica sumy prefiksu nie ogranicza dowolnej prognozy ogona. |
| Timeout decyzji | Przy potwierdzonym kroku fallback rejestruje nagrodę, lecz nie daje próbki. Learner jest usuwany, initial pozostaje poza terminalem. Sam timeout nie kończy świata. Błąd kroku bez wyniku nie daje przejścia. |

Dowód obejmuje pełną sekwencję rozliczeń, także tury wymuszone i fallback.
Usunięcie ujemnych zmian wraz z pominiętymi próbkami może zniszczyć
teleskopowanie. Nie sumować też powielonych etykiet decyzji.

### Gdy pola znikają w środku historii

Przy stałych P i Z oraz H w sekwencji (0, 100, brak) powtórzonej trzy
razy i zakończonej (0, 100) zwrot z dziesięciu tur wynosi
0,3·(1 + γ³ + γ⁶ + γ⁹) = 1,147589. To kontrprzykład dla słowników
akceptowanych przez nagrodę, poza zwykłą ścieżką loadera Rust.

Można nadal wykorzystać ciągłość wspólnych obserwacji. Dla pojedynczego
pola każdy spójny blok obecności z przynajmniej jedną porównywalną
parą wnosi najwyżej swoją wagę co do modułu przed dyskontem do początku
bloku. Początki takich bloków dzielą co najmniej trzy kroki (para,
brak, powrót). Zatem dla pola o wadze w granica wynosi
**w·(1−γ^(3⌈N/3⌉))/(1−γ³)**. Przy lukach tylko H i ciągłych P,Z
daje to łącznie najwyżej 0,7 + 0,3/(1−γ³) ≈ 10,801.
Przy dowolnych lukach wszystkich pól najwyżej 33,669. Jeśli nawet
obserwacje na styku tur nie są wspólne, pozostaje ogólna granica 100.

## Cele treningowe i decyzja o L

[training_batch](../../ml_brain/episodes/transitions.py) zamraża cele
przed aktualizacjami. `learning_steps` pomija fallback i składa wymuszone
kroki z poprzednim wyborem. Bez wyborów paczka jest pusta. Dla domyślnego
dyskonta wewnętrznego 1 i zerowych nagród wewnętrznych złożenie zachowuje
jedną wypłatę środowiska. Niech V̂ = L(2q′−1), gdzie q′ to maksymalna
zakodowana prognoza legalnej akcji w stanie następnym.

| Krawędź | Cel surowy y | Zakres przy q′ ∈ [0,1] |
|---|---|---|
| Terminal | r | [−1,1] |
| TURN lub TRUNCATED | r + 0,99 V̂ | [r−0,99L, r+0,99L] |
| Wewnętrzna | V̂ | [−L,L] |

**TURN_RETURN** daje wszystkim wyborom cel ostatniej rzeczywistej
krawędzi pakietu, także po wymuszonym STOP. **ONE_STEP_TD** stosuje
tabelę osobno po złożeniu wymuszeń. Wcześniejszy wybór może więc
bootstrapować wewnętrznie nawet w ostatniej turze gry.

Przy dowolnym błędzie modelu wystarcza i dla niezależnych krańców
jest konieczne R + 0,99L ≤ L, gdzie R ogranicza |r| na krawędziach
z bootstrapem środowiska. Łącznie L ≥ max(R_terminal, 100R).
Z R = 1 otrzymujemy 100. Dla L = 1 już r = 0,03 i q′ = 0,995 dają
y = 1,0101. Analogicznie r = −0,03 i q′ = 0,005 dają −1,0101.
Skończony horyzont nie usuwa tego problemu, jeśli pozostała choć jedna
taka krawędź. Przy wyłącznie terminalnych wypłatach jak w pełnym
jednoturowym `ml-brains-smoke.toml` wystarcza 1.

### Warianty dla PM

1. **Etap 4 bez nowego kontraktu** — L = 100. Wymaga q ∈ [0,1],
   wspólnej skali, powyższych dyskont i nagrody v1. Dowolny callback
   zwracający jedynie skończone liczby nie gwarantuje zakresu.
2. **L = 1 przy ciągłości** — wymaga również V̂(s′) ∈ [−U′,1−U′]
   dla każdej prognozy użytej na granicy tur. Wtedy
   y ∈ [−U + (1−γ)U′, −U + (1−γ)U′ + γ] ⊆ [−U,1−U].
   Dokładne wartości oczekiwane spełniają warunek, sam model go nie
   wymusza. Przy udowodnionym odchyleniu od tego przedziału najwyżej ε
   wystarcza L = 1 + 0,99ε (np. 1,099 dla ε = 0,1).
3. **Mniejsze L bez warunku trafności** — udowodnić osobno R dla
   wszystkich nieterminalnych wypłat, w tym ucięć. Przykładowe R = 0,02
   pozwoliłoby na L = 2. Percentyl z przebiegów nie jest takim dowodem.

## Rozdzielczość i bounded TD

[Scale i bounded_q](../../ml_brain/algorithms/td_falcon/model.py)
stosują f(y) = 0,5 + y/(2L). W tabeli zmienia się tylko nagroda,
przy niezmienionym bootstrapie.

| Zmiana | Δr | Δf przy L = 1 | Δf przy L = 100 |
|---|---:|---:|---:|
| P rośnie o 1 poniżej progu | 0,000333333 | 0,000166667 | 0,00000166667 |
| H rośnie o 1 punkt | 0,003 | 0,0015 | 0,000015 |
| Z rośnie z 1000 do 1001 | 0,000049975 | 0,000024988 | 0,00000024988 |

Przy L = 100 rzeczywiste zwroty z [−1,1] zajmują [0,495,0,505].
Różnice kodów maleją stukrotnie. Funkcja afiniczna zachowuje kolejność
w arytmetyce dokładnej, ale bardzo małe różnice mogą zniknąć po
zaokrągleniu. Nie wynika z tego stukrotne spowolnienie uczenia.

Aktualizacja to Δq = α(f(y)−q)(1−q). Przy [domyślnych](../../ml_brain/algorithms/td_falcon/art.py)
α = q = 0,5 i y = 0,003 daje 0,000375 dla L = 1 oraz 0,00000375
dla L = 100. W jednostkach surowych ΔV = α(y−V)(1−q), więc przy
V = 0 oba kroki są równe 0,00075. Dla q = 0,99 mnożnik (1−q)
wynosi tylko 0,01 także przy korekcie w dół. Przy q = 1 aktualizacja
wartości jest zerowa nawet dla celu 0. Cel równy 1 sam w sobie nie
oznacza natychmiastowego nasycenia. Duże L oddala typowe cele od 1,
ale nie naprawi już nasyconej kategorii. Zachować neutralne initial_q = 0,5.

## Integracja i kontrole

Zgodnie z [kontraktem skali](td_falcon.md) i [opisem aktualizacji](td_falcon_sources.md)
pozostawić r surowe, w `max_q` zdekodować maksimum legalnych prognoz,
wywołać `training_batch`, następnie zakodować każdy gotowy cel **raz**
przed `learn`. To daje f(r+dV̂) = r/(2L) + (1−d)/2 + dq′.
Kodowanie r osobno wprowadziłoby dodatkowe przesunięcie. Sprawdzić
całą paczkę przed pierwszą aktualizacją. Zachować błąd `Scale.encode`
przy przekroczeniu, również numerycznym, bez przycinania i ponownej
normalizacji. Zapisać L, wersję nagrody, dyskonta i strategię z modelem.
Monitorować zakres r, V̂ i y, brakujące pola, przekroczenia z ID i turą,
częstość q = 1 i rozkład 1−q. Wyniki [zadań syntetycznych](td_falcon_results.md)
nie kalibrują rozkładu dobrobytu.

Wykonano przegląd wskazanych źródeł i scenariuszy. Zapytanie Graphify
o SettlementReward nie znalazło węzła, więc zależności sprawdzono w kodzie.
Polecenie `python -B -m unittest ml_brain.tests.test_sequential_rewards ml_brain.tests.test_transitions ml_brain.tests.test_td_falcon`
zakończyło się powodzeniem (32 testy). Dodatkowy rachunek w Pythonie
potwierdził cztery kombinacje r = ±1 i q′ ∈ {0,1} dla L = 100,
odrzucenie 1,0101 dla L = 1, nieruchomość q = 1 oraz przykład luk.
Dla N od 1 do 8 wyczerpująco sprawdzono granicę bloków H na ciągach
z {0,100,brak} z tolerancją 10⁻¹². Dowody dotyczą arytmetyki rzeczywistej.
Nie uruchamiano symulacji Rust ani treningu. Wpływ skali na jakość
polityki wymaga pomiaru po integracji.
