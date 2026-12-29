# P1 — wyniki eksperymentów gospodarczych

> Eksperyment historyczny na rewizji `d75fd18`. Aktualny trening opisuje [instrukcja batch](batch.md).

**Najsilniejszy wynik dotyczy magazynu.** Przy niezmienionym vigilance 0,999
nowa reprezentacja odróżnia przeciwne proporcje produkcji. Poprawne decyzje
w obu światach pojawiły się dopiero po dodaniu do treningu niezależnych
przykładów mieszanych potrzeb. Nie wykazano jeszcze przewagi gospodarczej
w pełnej grze wieloagentowej.

Przebiegi wykorzystują seedy 42, 43 i 44. W eksperymentach tensorowych
sprawdzano urządzenie pamięci ART. CPU i CUDA (cuda:0, NVIDIA GeForce RTX
4070 Ti SUPER, PyTorch 2.12.0+cu130) dały jednakową liczbę trafień.
Wyniki w tabelach podano dla pojedynczego urządzenia, bez podwajania próby.
Trafienie oznacza wybór jednego z najlepszych zmierzonych zwrotów.
Regret to różnica między największym zwrotem a zwrotem wybranej akcji.
C i D izolują ocenę pojedynczej decyzji z pełnym pokryciem alternatyw.
Ocena dotyczy rozróżniania cech i przenoszenia preferencji.

## A i B — B.5B oraz zmiana receptury

Baza `0446b3e` na CUDA. Każdy z sześciu stanów treningowych odtwarzano
24 razy. M0 i M2 uzyskały po 4/12 w TURN_RETURN i po 12/12 w SARSA(λ).
Na stanach uczących najlepsza wartość Q wskazywała poprawną akcję
odpowiednio w 6/18 i 18/18 przypadkach. Po zmianie reguły Q SARSA
utrzymała 18/18 i 12/12. Test ciągły z opóźnieniem dziewięciu tur
i historią dziesięciu tur uzyskał 36/36 w wariancie online.

W B.5B młyn otwiera turę bez przydziału. Obie alternatywy mają to samo
ustalone z góry polecenie zatrudnienia jednej osoby. Pusta prognoza
przed przydziałem dawała zero w obu światach. Skrypt przekazuje v2
projekcję samego przydziału, a Rust sprawdza produkcję względem wykonania.
W `recipe_prefers_bread` i `recipe_prefers_stone` M0 i M2 zwróciły
identyczne wektory w obu światach. W v2 różnią się zarówno stan, jak i akcje.

| Przebieg | Aktualizacje na seed | B.5B walidacja | Diagnostyka receptur | Nowa walidacja mieszana |
|---|---:|---:|---:|---:|
| Przed treningiem | 0 | 6/12 | 3/6 | 3/6 |
| A, M0 / M2 / v2 | 144 | 12/12 | 3/6 | 3/6 |
| B, M2 | 240 | 12/12 | 3/6 | 3/6 |
| B, v2 | 240 | 12/12 | 6/6 | 6/6 |

B dodaje cztery stany treningowe mix_a–d. Diagnostyka i mix_e–f pozostają
poza treningiem. Wynik v2 po rozszerzeniu jest taki sam dla każdego seeda.
Suma zdyskontowanych zwrotów na seed wzrosła w B.5B z 0,36142 do 0,98566,
w diagnostyce z 0,26619 do 0,41248, w nowej walidacji z 0,28570 do 0,42755.
Średni regret spadł odpowiednio z 0,15606, 0,07314 i 0,07093 do zera.

| Wariant | Stan / akcja | Nowe kategorie | Rezonans | Średni bezwzględny błąd TD | Aktualizacje/s CPU / CUDA | Szczyt CUDA w bajtach |
|---|---:|---:|---:|---:|---:|---:|
| A M0 | 188 / 46 | 4 | 97,22% | 0,000138 | 385 / 56 | 257536 |
| A M2 | 332 / 102 | 4 | 97,22% | 0,000138 | 372 / 45 | 474112 |
| A v2 | 385 / 205 | 6 | 95,83% | 0,000155 | 306 / 56 | 662016 |
| B M2 | 332 / 102 | 4 | 98,33% | 0,000374 | 347 / 56 | 474112 |
| B v2 | 385 / 205 | 9, 10, 10 | 95,97% | 0,000141 | 320 / 54 | 688640 |

W B v2 ponownie wykorzystano kategorie w 231, 230 i 230 aktualizacjach.
Uśrednione minimum, średnia i maksimum Q wyniosły 0,49939, 0,50034
i 0,50120, udział nasycenia zero. Kodowanie stanu i dwóch akcji
w próbie CPU B trwało średnio 560 µs dla M2 oraz 967 µs dla v2
(tylko dwa stany na profil). Przepustowość obejmuje pętlę odtwarzania
z gotowych danych Rust. Małe pamięci ART i pojedyncze aktualizacje
nie pozwalają wnioskować o szybkości dużych wsadów.

## C — lokalizacje

Na 33 polach walidacyjnych po treningu na 32 polach M2 osiągnął 4/6
dla dwóch kolejności, a v2 6/6. M2 tracił średnio 0,04087 zwrotu,
v2 zero. Top 8, pierwsze pole rankingu i trzy losowe próby dały po 3/3,
przy dokładnym prawdopodobieństwie trafienia losowego 16/33.
Przed treningiem pierwsza przetasowana opcja również trafiła 3/3.
Top 8 zachował 7 z 16 optymalnych pól. Udział nadmiarowych wektorów
spadł z 96,97% do zera. Liczba kategorii wzrosła z 1 do 21, ze 107
powtórnymi aktywacjami na 128 aktualizacji. Mapy posłużyły do diagnostyki
przedziałów dostępności. Potrzebna jest kolejna niezależna próba
na nowych mapach. [Protokół lokalizacji](building-site-selection.md)

Na mapie 53 pól dodanie wielu równie słabych lokalizacji zmieniało
rangę dobrych pól. Wstępny wynik v2 wynosił 0/6. Po zmianie na rangę
wśród różnych poziomów produktywności v2 uzyskał 6/6 wobec 1/6 M2.
Na osobnej mapie 61 pól v2 uzyskał 6/6 wobec 0/6 M2. Top 8 zachował
7 z 16 najlepszych pól. Model ograniczony do Top 8 i pierwsze pole
rankingu uzyskały po 3/3, losowanie 1/3. Nie stwierdzono przewagi
nad pierwszym polem rankingu. Obie dodatkowe mapy używają tego samego
biomu i zmieniają długość terytorium.

## D — sprzedaż do dwóch partnerów

Pierwsze dwie pary służą do uczenia. Kolejne dwie zamieniają oferty
między partnerami, ostatnie dwie zmieniają ceny i ilości. Każdą sprzedaż
rozliczał Rust przez cztery tury. Porównanie wykorzystuje zdyskontowany
zwrot SettlementReward. Limit ceny stanowi osobną heurystykę.

| Metoda | Trening | Po zamianie | Nowe pary | Walidacja razem | Średni regret walidacji |
|---|---:|---:|---:|---:|---:|
| Losowanie | 3/6 | 2/6 | 4/6 | 6/12 | 0,00000852 |
| Najwyższa cena | 3/6 | 3/6 | 6/6 | 9/12 | 0,00000065 |
| M2 | 0/6 | 6/6 | 6/6 | 12/12 | 0 |
| v2 | 6/6 | 6/6 | 6/6 | 12/12 | 0 |

Wszystkie cztery pary walidacyjne premiowały pierwszego partnera
lub dawały remis. Dlatego powtórzono ocenę po odwróceniu listy. M2
uzyskał wtedy 3/12 i v2 9/12. Łącznie w obu kolejnościach wyniki
wyniosły odpowiednio 15/24 i 21/24. Zamianie ofert w v2 towarzyszyła
poprawna zmiana partnera w 6/6 prób. Przy nowych cenach jeden wybór
zależał od kolejności. Dodanie informacji o minimalnej ilości obok
maksymalnej pozwoliło odróżnić ofertę równą innym od największej.
Przed tą korektą model mylił jedną parę treningową i osiągał 6/12
w pierwotnej kolejności. Wynik po diagnozie wymaga powtórzenia na
nowych rynkach. Kolizje wektorów spadły z 6/6 do 0/6. Liczba kategorii
wzrosła z 1 do 4, z 92 ponownymi aktywacjami na 96 aktualizacji.
[Protokół handlu](trade-decision-context.md)

## E — prognoza i sekwencje poleceń

W 48 kombinacjach Rust porównano wykonanie i prognozę dla czterech
poziomów zapasu, trzech obsad, dwóch pojemności i dwóch priorytetów.
Osobne testy obejmują zmianę receptury i zatrudnienia, warianty odrzucone,
wydatki projektu, anulowanie, rezerwacje rynku i karawany. Test mostu
sprawdza, że ustawienie zatrudnienia na zero zmienia prognozę widzianą
przy wyborze magazynowania, przy niezmienionej obserwacji otwierającej.
To test zgodności danych. Nie mierzono jeszcze skuteczności uczenia
całych sekwencji budowa–handel ani receptura–handel.

Średni czas zapytania Rust w kompilacji testowej, po 500 powtórzeń,
wyniósł 194 µs dla obserwacji, 126 µs dla prognozy bez planu,
314 µs dla planu zatrudnienia i receptury oraz 899 µs dla tego planu
z dwoma wariantami magazynu. Pomiar nie obejmuje serializacji mostu.
Brak porównywalnych pomiarów RAM i skuteczności cache w tej próbie.

Dwa epizody po pięć tur z zapisem i wznowieniem na reference-trade
(seed 42, pomiary w trakcie innych testów) dały poniższe średnie
z dwóch podsumowań. Czasy w µs, RSS całego procesu w MiB.

| Profil | Urządzenie | Kodowanie stanu i akcji | Wyszukiwanie | Aktualizacja | Tura | Tury/s z obsługą epizodu | RSS |
|---|---|---:|---:|---:|---:|---:|---:|
| M2 | CPU | 936 | 1852 | 4796 | 44946 | 16,47 | 550 |
| v2 | CPU | 1398 | 2133 | 5105 | 42227 | 9,92 | 584 |
| M2 | CUDA | 930 | 16032 | 24332 | 120745 | 7,31 | 1038 |
| v2 | CUDA | 1262 | 5593 | 22942 | 92409 | 8,83 | 1042 |

Cache dekodowanych obserwacji miał 18 trafień na 29 wywołań w M2
i 41 na 52 w v2. Profil v2 ponownie pyta o tę samą obserwację przy
uzupełnianiu cech. Przebiegi wybrały różne pakiety. To kontrola kosztu
i wznowienia, bez podstaw do wniosków o przyspieszeniu.

## F — odwrócenie preferencji

W obu fazach skrypt powtarza osiem decyzji, po których nadchodzi
wymuszona tura z płatnością. Trening ma zrównoważone pokrycie działań.
Poniższe sumy dotyczą równolegle mierzonego wyboru zachłannego.
Po pierwszych 64 próbach następuje zapis i odczyt modelu oraz zamiana
korzystnego działania. Wszystkie seedy i oba urządzenia dały ten sam wynik.

| Wynik na przebieg | Dawna reguła | Kierunkowa |
|---|---:|---:|
| Trafienia przed zmianą | 64/64 | 64/64 |
| Trafienia po zmianie | 0/64 | 62/64 |
| Suma nagród po zmianie | −5120 | 4800 |
| Suma zdyskontowana po zmianie | −5068,8 | 4752 |
| Regret po zmianie | 10240 | 320 |
| Końcowe Q | 1 i 1 | 0,104 i 0,896 |
| Nasycenie końcowe | 100% | 0% |
| Średni bezwzględny błąd TD | 0,04173 | 0,00365 |
| Zdarzenia z korektą | 34 | 128 |
| Największa korekta | 0,584 | 0,448 |

Oba modele utworzyły dwie kategorie, z 1022 ponownymi aktywacjami
na 1024 aktualizacje i 3584 wizytami historycznymi. Maksymalna liczba
aktywnych śladów wyniosła osiem. Średni czas aktualizacji po zmianie
reguły to 1,43 ms na CPU i 12,88 ms na CUDA. Oddzielne testy
[domknięcia](truncation.md) porównują krótszy i dłuższy budżet,
wymuszone tury i przejęcie osady. Zapis obejmuje granice rozliczonych
przebiegów. Nie badano migawki całego środowiska w połowie tury.

## Odtworzenie

W PowerShell z katalogu worktree, w środowisku wyposażonym w CUDA.
Dla wyników bazowych B.5B należy uruchomić dwa polecenia
`b5b_storage_learning` także na osobnym checkout `0446b3e`.

~~~powershell
$py = '..\mgs-gpu-venv\Scripts\python.exe'
cargo build --offline -p simulation_core --bin simulation_bridge
$env:SIMULATION_BRIDGE = (Resolve-Path target/debug/simulation_bridge.exe).Path
cargo test --offline -p simulation_core --test economic_forecast_tests
cargo test --offline -p simulation_core --test economic_forecast_tests measure_queries -- --ignored --nocapture
& $py -m unittest ml_brain.tests.test_economic_context ml_brain.tests.test_rollout_closure
& $py -m ml_brain.scripts.b5b_storage_learning --seeds 42 43 44 --repeats 24 --credit turn_return --out target/turn.json
& $py -m ml_brain.scripts.b5b_storage_learning --seeds 42 43 44 --repeats 24 --credit sarsa_lambda --out target/sarsa.json
& $py -m ml_brain.scripts.p1_storage
foreach ($n in 33,53,61) { & $py -m ml_brain.scripts.p1_sites --fields $n }
& $py -m ml_brain.scripts.p1_live
& $py -m ml_brain.scripts.p1_trade
& $py -m ml_brain.scripts.p1_stability
~~~
