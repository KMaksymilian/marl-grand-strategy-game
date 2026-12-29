# Sequential TD-FALCON z SARSA(λ)

> Eksperyment historyczny na rewizji `d75fd18`. Aktualny trening opisuje [instrukcja batch](batch.md).

W B.5B oba profile wybrały lepszy priorytet w **12 z 12** prób walidacyjnych.
Dawny TURN_RETURN osiągnął 4/12. W osobnej próbie z dobrowolnymi decyzjami
w każdej turze błąd z dziesiątej tury zmienił Q pierwszej decyzji.
Żaden z tych wyników nie rozstrzyga o jakości całej gospodarki w długiej grze.

## Dlaczego ginęła nagroda

TURN_RETURN zamrażał wspólny cel dla wyborów z jednej tury, z maksimum Q
następnego stanu. W B.5B druga tura z wymuszonym STOP nie miała uczonej
akcji. Wszystkie 864 aktualizacje pierwszej tury miały cel −0,15.
Nowa ścieżka dostaje również potwierdzone tury bez wyboru i składa
nagrody do następnej dobrowolnej decyzji lub końca.

## Od polityki do ART

~~~mermaid
flowchart TD
    A[CandidatePacket i legalna maska] --> B[Wybór ε-greedy]
    B --> C[Potwierdzenie pakietu przez Rust]
    C --> D[settle i SettlementReward]
    D --> E{Rodzaj zdarzenia}
    E -->|wymuszenie| F[Dodaj nagrodę i dyskonto do oczekującej decyzji]
    F --> E
    E -->|kolejny wybór| G[Q wybranej akcji]
    E -->|koniec| H[Bootstrap zero]
    G --> I[Zamroź błąd TD]
    H --> I
    I --> J[Adaptuj bieżący wzorzec raz]
    J --> K[Dopasuj historię i zsumuj siły według kategorii]
    K --> L[Zapisz pary Q i 1−Q]
~~~

[Sutton i Barto, rozdziały 6, 7 i 12](https://www.andrew.cmu.edu/course/10-703/textbook/BartoSutton.pdf)
opisują bootstrap on-policy, wielokrokowe zwroty i ślady. [Tan, Lu i Xiao](https://pubmed.ncbi.nlm.nih.gov/18269955/)
łączą TD z samoorganizującą się pamięcią. Przy składaniu dyskonta korzystamy z
[opisu czasu trwania działań Suttona, Precup i Singha](https://web.cs.umass.edu/publication/docs/1998/UM-CS-1998-074.pdf).
Rozróżnienie limitu i terminala wynika z [Pardo i in.](https://proceedings.mlr.press/v80/pardo18a.html).
Dynamiczne prototypy i ograniczona korekta nie dają gwarancji równoważności
z liniowym [True Online TD(λ) van Seijena i Suttona](https://proceedings.mlr.press/v32/seijen14.pdf).
To adaptacja akumulujących śladów do ART.

### Równania i kolejność

Dla dobrowolnej decyzji i jej wymuszonego sufiksu, do chwili następnego
wyboru, stosujemy poniższy zapis. Pusty iloczyn wynosi 1.

~~~text
R = Σ_i r_i Π_{j<i} γ_j      D = Π_i γ_i      P = Π_i (γ_i λ_i)
Q(q) = B(2q−1)               B = 100
y = R + D Q(q_next)          δ = y − Q(q_current)
δ_encoded = δ/(2B)           encoded_target = 0.5 + y/(2B)
E_c = Σ_{i dopasowane do c} e_i
d_c = 1−q_c jeśli δ_encoded ≥ 0, inaczej −q_c
s = α_td |δ_encoded|
f_c = min(s E_c, max(0.5, s), 1)
q'_c = clip(q_c + f_c d_c, 0, 1)
value'_c = (q'_c, 1−q'_c)
~~~

W P1.1 kierunek błędu wskazuje granicę, do której mierzymy odległość.
Dla q=1 błąd ujemny korzysta z całej odległości do zera. Przy q=0
działa to symetrycznie. Przesunięcie 0,5 kodera Scale znika w różnicy,
więc znak δ jest zachowany. Dla pojedynczego celu w skali stosujemy
δ_encoded = target − q oraz E=1. Ta sama funkcja obsługuje ślady
i pojedyncze aktualizacje w obu układach pamięci, także na CUDA.

Klasyczna suma śladów nadal działa, dopóki wzmocnienie nie przekracza
połowy odległości do granicy. Wybraliśmy połowę, żeby po typowym dużym
impulsie pozostała co najmniej połowa zapasu. Jeżeli już pojedynczy krok
jest silniejszy, zachowujemy jego siłę bez dodatkowego wzmocnienia.
Przy α=0,5 i δ_encoded=0,5 osiem pełnych wizyt daje f=0,5 zamiast 2.
Ograniczenie osłabia duże korekty, pozostawia historię i dyskonto bez
zmian. Ekstremalny błąd lub zaokrąglenie może nadal dać 0 albo 1.

1. Każdy dobrowolny wybór, także STOP, zaczyna z e=1. Najpierw
   zamykamy poprzednie przejście. Q obu akcji czytamy z bieżącej pamięci
   przed zmianami. Indeks następnej akcji pochodzi z potwierdzonego
   pakietu, także przy eksploracji. Wybory jednej tury powstają przed
   uczeniem z jej wyniku. Nie losujemy ich drugi raz.
2. Model adaptuje stan i akcję bieżącej kategorii raz, zgodnie z dawnymi
   regułami vigilance i beta. Zapisane wektory historyczne ponownie
   przechodzą wyszukiwanie. Brak rezonansu pomija daną korektę historyczną.
   Powtórzone wizyty sumują siły przed jednym zapisem wartości. W logu
   wizyty wspólnej kategorii pokazują tę samą zmianę, więc nie należy
   sumować ich zmian Q. Nie powtarzamy nauki prototypów z historii.
3. Po korekcie mnożymy wcześniejsze e przez P i usuwamy ślady zerowe
   oraz starsze od okna. Dla jednej decyzji na turę e(k)=0,9405^k.
   Wagi dla wieku 0, 1, 5, 9 wynoszą 1, 0,9405, 0,735858 i 0,575744.
   Wiek 10 wyklucza nową nagrodę. Przy λ środowiska równym 0 pozostaje
   jedynie bieżąca decyzja przy jednym wyborze na turę. Dla celu w skali
   jest to kierunkowa reguła bounded TD z bootstrapem SARSA. Przy celu poza
   skalą ograniczamy końcowe q. Historyczny licznik mean_abs_td ogranicza
   moduł do 1 z powodu formatu checkpointu, log δ zachowuje pełny błąd.
4. Wymuszony parametr, STOP, fallback i potwierdzony timeout nie tworzą
   śladów. W obrębie złożonego przejścia nagrody mnoży γ, a λ działa
   na przeniesienie błędu między wyborami. Jeśli wymuszony ciąg przekroczy
   okno, tylko wygasająca część dostaje resztę R_dotąd − Q_current
   przed nową nagrodą. To przybliżenie bez wartości dalszej części,
   oznaczone cutoff. Pozostałe ślady nadal czekają na pełne przejście.

### Odwrócenie preferencji P1.1

`python -m ml_brain.scripts.p1_stability` porównuje dawny wzór z P1.1.
W każdej z dwóch faz odtwarzamy 64 zbalansowane pakiety po osiem takich
samych zleceń, z technicznym przerwaniem i wznowieniem w pamięci przed
wymuszonym STOP. Marża ±10 za sztukę wpływa turę później. Między fazami
odczytujemy checkpoint modelu i odwracamy marże. Przed każdym pakietem
oceniamy osobno wybór zachłanny. Dla seeda 42 na CPU i cuda:0 po zmianie
dawna reguła dała Q=(1,1) i 0/64 trafień, P1.1 Q≈(0,104  0,896)
i 62/64. Udział nasyconych kategorii spadł z 1 do 0, liczba rzeczywistych
korekt wzrosła z 34 do 128 na 1024 aktualizacje dwóch kategorii.
To próba mechanizmu kredytu z kontrolowaną ekspozycją na obie akcje.

### Granice i konfiguracja

Każde środowisko wymaga osobnego TDFalconLearner. Można współdzielić
model, przy szeregowej kolejności aktorów. Klucz historii obejmuje rolę,
aktora, epizod i okres kontroli. Pamięć na aktora jest ograniczona liczbą
wyborów w H turach plus ostatnia krawędź. Opcjonalny pełny zapis przebiegu
do raportu ma osobny koszt. EVAL nie uczy ani nie konsumuje śladów.

Terminal i utrata osady zamykają okres z ostatnią widoczną nagrodą
i zerowym bootstrapem. Nie kodujemy stanu nowego właściciela.
Bezpośredni strumień TRUNCATED można kontynuować na tym samym learnerze
bez resetu. Runner run_episode zawsze resetuje świat przy kolejnym wywołaniu.
Przy limicie tylko aktywne ślady potrzebują akcji kontynuacji. Wymuszony STOP powoduje [domknięcie](truncation.md) na dodatkowych potwierdzonych turach, raportowanych osobno w closure_turns. Wznawianie z dysku działa
na granicy rozliczonych przebiegów, z RNG modelu i kontraktem parametrów.
Sam plik wag nie zawiera środowiska ani oczekujących przejść.

| Opcja td_falcon_online | Domyślnie |
|---|---|
| --credit-assignment | sarsa_lambda |
| --gamma-environment (alias --gamma-turn) | 0.99 |
| --gamma-internal | 1 |
| --lambda-environment | 0.95 |
| --lambda-internal | 1 |
| --trace-horizon-turns | 10 |
| --alpha-td | 0.5 |
| --scale | 100 |
| --diagnostics | light |

W JSON batch używaj podkreśleń zamiast łączników. Historyczne plany
batch.json i b5b.json jawnie zachowują turn_return. Aby uruchomić nowy
trening, usuń ten jawny wybór w kopii planu lub wpisz sarsa_lambda.
Nie zmieniono SettlementReward, profili, masek, ε-greedy ani progów
dopasowania. Tryb trace zapisuje wektory zmian w events.jsonl.
Bez emit pomijamy tworzenie zdarzeń. reward_raw oznacza R, last_reward_raw
oznacza ostatnią nagrodę. q_current i q_next_selected są w jednostkach
ekonomicznych, q_before, q_after i accumulated_q_change w skali zakodowanej.
effective_horizon_turns mierzy wiek najstarszej zmienionej wizyty plus 1,
a zero oznacza brak zmiany.

## Wyniki

Baza 26e8571 w .local/srl z lokalnymi przypadkami B.5B. Pełny zestaw
unittest przeszedł **340/340** w 34,67 s, bez pominięć, z mostem Rust
i archiwalną macierzą A. Przed eksperymentami niezależna referencja
licząca sumę potęg bez bufora sprawdziła błędy i Q przy ponownych
wizytach. Testy obejmują m.in. oba zegary, granicę okna, 500 tur,
wymuszenia, eksplorację gorszej akcji, terminal, wznowienie, zmianę
właściciela, duplikaty, EVAL, dwóch agentów na modelu i zgodność wsadowego
wyszukiwania CUDA ze skalarnym ART.

### Magazynowanie B.5B na CUDA

Stany wejściowe i wyniki Rust były identyczne dla obu metod. Sześć
stanów treningowych × 24 powtórzenia × 3 seedy × 2 profile daje 864
aktualizacje online na metodę. Każdy model utworzył cztery kategorie.
Walidacja to cztery stany powtórzone dla trzech seedów, a nie 12 różnych stanów.

| Profil | Przed | TURN_RETURN 42 / 43 / 44 | SARSA(λ) 42 / 43 / 44 | Po SARSA |
|---|---:|---|---|---:|
| M0 Compact | 6/12 | 2 / 0 / 2 | 4 / 4 / 4 | 12/12 |
| M2 Contextual | 6/12 | 2 / 0 / 2 | 4 / 4 / 4 | 12/12 |

Przy pojemności 18 w bread_original chleb daje −0,15 + 0,99 × 0,395070…
= **+0,24111947**, kamień **−0,15**. W stone_original kolejność się
odwraca. Przy pojemności 37 oba priorytety dają **+0,24111947**.
Wszystkie 864 cele nowej metody zgadzają się z odtworzeniem obu tur
z dokładnością 1e−10. To przypadek jednego wyboru bez kolejnej dobrowolnej
akcji. Przy q=0,5 pierwszy dodatni cel zwiększa q tylko o około 0,0003014.
Wartość zwrotu nie jest wielkością korekty.

Dla seeda 43 w stone_small zabrakło wyboru chleba. Dodatkowa próba
z wymuszonym pokryciem obu opcji dała 4/4 dla obu profili i nie weszła
do tabeli. Osobne stany różniące się recepturą nadal dają 3/6 na profil.
Te same wektory nie pozwalają wybrać dwóch przeciwnych odpowiedzi.

### Decyzja w każdej turze

Syntetyczna próba izoluje propagację od reprezentacji M0/M2. Cena wybranego
na początku kontraktu pomniejszona o koszt 3 wpływa dopiero na końcu.
Rynki (4,2) i (2,4) odwracają poprawną decyzję, (3,3) to kontrola.
Każdy krok ma dwa wybory. Kolejne działania nie zmieniają kontraktu.
Osobny enkoder testowy koduje ceny, czas, zapas i kontrakt. Stany treningowe
mają zapas 500 lub 502, walidacyjne 499, 501 i 503. Sprawdzono obie
kolejności kandydatów. Każdy wariant ma 48 epizodów, seed 42, backend Python.

| Opóźnienie | ε-greedy przed → po | Zrównoważony pierwszy wybór | Remisy w każdej próbie | Δq pierwszej decyzji przy pierwszym −1 |
|---:|---|---|---|---:|
| 2 | 6/12 → 12/12 | 6/12 → 12/12 | 6/6 | −0,00110568 |
| 5 | 6/12 → 12/12 | 6/12 → 12/12 | 6/6 | −0,00091982 |
| 9 | 6/12 → 12/12 | 6/12 → 12/12 | 6/6 | −0,00071968 |

W ostatnim rekordzie sarsa-continuous.json wybierz examples, klucz "-1",
epizod 0/0. Pole actions odtwarza wybory. W updates dla pierwszych
dziewięciu błędów Q pierwszego wyboru pozostaje na 0,5. W dziesiątym
zdarzeniu traces[0] ma wiek 9, e=0,575744 i q_after=0,49928032.
Przy δ=−1 zmiana to 0,5 × 0,5 × (−1/200) × e. Przykład +1 z epizodu
0/1 kończy się q=0,50071968, a kontrola 0/3 pozostaje na 0,5.
To dowód lokalnej generalizacji i przeniesienia błędu w kontrolowanych
warunkach. Nie sprawdza skutków konkurujących inwestycji w pełnej grze.

### Koszt

RTX 4070 Ti SUPER, PyTorch 2.12.0+cu130. W końcowym pomiarze B.5B
łączny czas treningu online trzech seedów M0/M2 wyniósł 1,774/1,499 s
dla TURN_RETURN i 2,276/2,404 s dla SARSA (3,27 → 4,68 s, +43%).
W pierwszej parze pomiarów było 4,96 → 5,10 s (+3%). Obciążenie maszyny
i diagnostyka wpływają na te krótkie pomiary. Szczyt alokacji tensorów
CUDA pozostał na 257536/474112 bajtach dla M0/M2. B.5B ma tylko jeden
ślad, dlatego koszt dłuższej historii mierzymy oddzielnie.

Mediany trzech przebiegów po rozgrzewce w ms na potwierdzoną decyzję,
80 tur na aktora, 13 stanów, wspólny model, jeden wątek Torch. Bez Rust,
wyboru polityki i logowania. H=1 zachowuje bootstrap i wyłącza korektę
wcześniejszych tur. W pliku kosztów 0 oznacza TURN_RETURN.

| Backend | Aktorzy | TURN_RETURN | H=1 | H=10 |
|---|---:|---:|---:|---:|
| Python | 1 | 0,056 | 0,071 | 0,238 |
| Python | 4 | 0,056 | 0,058 | 0,211 |
| CPU Torch | 1 | 0,338 | 0,560 | 2,093 |
| CPU Torch | 4 | 0,359 | 0,611 | 1,792 |
| CUDA | 1 | 1,507 | 2,242 | 2,943 |
| CUDA | 4 | 1,539 | 2,307 | 3,073 |

Końcowe Q były identyczne między backendami dla każdej konfiguracji.
RSS procesu po próbach wynosił odpowiednio około 502–503, 506 i 985 MiB,
włącznie z bibliotekami i kontekstem CUDA. Szczyt tensorów GPU wynosił
0,014 MiB. RSS nie izoluje rozmiaru bufora. Małe macierze nie pozwalają
przewidzieć przepustowości dużych pamięci ART. Historia zachowuje zakodowane
akcje i stany. CUDA grupuje dopasowania bez match tracking oraz zapisy
wartości. Przy remisie lub granicy vigilance wraca do wyszukiwania skalarnego.

## Odtworzenie w PowerShell

Z katalogu repozytorium nadrzędnego, z istniejącym środowiskiem PyTorch,
psutil, mostem i lokalnymi danymi B.5B. Macierz A służy wyłącznie do
archiwalnego testu zgodności. Bez niej pomiń ustawienie B5B_STAGE_A.

~~~powershell
Set-Location .local/srl
$py = '..\mgs-gpu-venv\Scripts\python.exe'
$env:SIMULATION_BRIDGE = (Resolve-Path target/debug/simulation_bridge.exe).Path
$env:B5B_STAGE_A = 'target/b5b2/A'
& $py -m unittest ml_brain.tests.test_sarsa ml_brain.tests.test_art_traces
& $py -m unittest discover -s ml_brain/tests -v
& $py -m ml_brain.scripts.b5b_storage_learning --seeds 42 43 44 --repeats 24 --credit turn_return --out target/b5b-turn.json
& $py -m ml_brain.scripts.b5b_storage_learning --seeds 42 43 44 --repeats 24 --credit sarsa_lambda --out target/b5b-sarsa.json
& $py -m ml_brain.scripts.sarsa_continuous --out target/sarsa-continuous.json
& $py -m ml_brain.scripts.sarsa_cost > target/sarsa-cost.jsonl
~~~
