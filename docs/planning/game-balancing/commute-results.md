# Dokładny mnożnik dojazdu przed budową

## Kontrakt Rust–Python

Każde pole prowincji, dla którego obserwacja zwraca `buildable: true`,
może zawierać `commute_multiplier` w przedziale od 0 do 1. Rust liczy go
od stolicy osady, po tej samej skierowanej trasie A* i z tymi samymi
progami co `location_productivity` ukończonego budynku. Zero jest
wartością rozstrzygającą również przy braku trasy. Gdy brakuje kalkulatora
stolicy, pole JSON jest pomijane. Polityka interpretuje pominięcie lub
`null` jako powrót do szacunku z `bfaaf3b`. Wynik wpływa na ocenę pola
dla projektu z recepturą. Ocena stanowisk budynków bez receptur,
rozstrzyganie remisów, priorytety projektów i przydział pracowników
zachowują reguły z `bfaaf3b`.

Pamięć podręczna należy do świata. Klucz uwzględnia osadę i jej kalkulator,
który obejmuje stolicę oraz progi. Zmiana terenu lub warstw mapy usuwa
zapamiętane wyniki. Każda obserwacja ponownie sprawdza aktualne terytorium
i dostępność pól. Zmiana zwierzchnictwa nad osadą zachowuje lokalną stolicę.
Właściciel państwa ani aktualne zajęcie pola nie wchodzą do kosztu trasy.

## Porównanie sparowane

Badanie startuje z `bfaaf3b`. Każdy epizod trwa 500 tur. Zestaw
generowany obejmuje dziesięć wcześniejszych seedów i cztery z
[rezerwacji](commute-starts.json). Od 1649 badano kolejne resety na obu
zestawach reguł. Kryterium obejmowało poprawny reset i obecność dwóch
osad oraz dwóch państw. Rezerwację zamknięto przed uruchomieniem polityk.
Scenariusze autorskie zachowują seedy i przypisania profili z poprzedniej
walidacji. Każda konfiguracja ma dwie rotacje.

Pary używają tego samego pliku wykonywalnego mostu oraz tych samych
seedów świata i polityk. `estimate` ładuje `policies.py` z `bfaaf3b`.
`exact` korzysta z nowego odczytu mnożnika. Kontrole pasywna (`passive`)
i losowa (`random`) korzystają z zamrożonej fabryki agentów `bfaaf3b`.
Mianownik koszyka pochodzi z otwarcia na bazowych regułach. Niedobór
oznacza pokrycie poniżej połowy koszyka w osadzie.

Regularność porównano liczbą tur wypieku po rozchodzie zapasu
otwarcia oraz liczbą osad z własnym zbiorem i wypiekiem w każdej
z ostatnich 100 tur. Ta druga miara nie przypisuje pochodzenia
konkretnym jednostkom zboża. Przepływy handlowe i dopłaty pozwalają
sprawdzić, skąd łańcuch mógł dodatkowo otrzymywać wsad.

## Wyniki na mapach generowanych

Każdy wiersz obejmuje 28 epizodów. Tury wypieku podano jako sumę dla
obu osad po rozchodzie startowego zboża. Kolumna „Ciągły wypiek” liczy
osady z własnym zbiorem i wypiekiem we wszystkich ostatnich 100 turach.
Populacja jest średnim stosunkiem stanu końcowego do otwarcia.
[Wyniki każdej pary i kontroli](commute-generated-pairs.csv).

| Reguły | Polityka | Zerowe budowy | Koszyk | Tury wypieku | Ciągły wypiek | Maks. niedobór | Populacja | Transakcje | Odrzucone / wysłane |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Baza | Szacunek | 70 | 25,98% | 1729 | 2 | 494 | 107,37% | 951 | 0/52 743 |
| Baza | Dokładny | 0 | 26,29% | 1966 | 4 | 494 | 112,38% | 1002 | 0/51 994 |
| Baza | Pasywna | 0 | 1,64% | 0 | 0 | 494 | 45,37% | 0 | 0/0 |
| Baza | Losowa | 76 | 24,45% | 1588 | 2 | 494 | 112,10% | 524 | 14/14 952 |
| Kandydat | Szacunek | 68 | 27,49% | 3151 | 4 | 494 | 124,49% | 1284 | 0/45 911 |
| Kandydat | Dokładny | 0 | 27,53% | 2949 | 6 | 494 | 121,92% | 1258 | 0/45 017 |
| Kandydat | Pasywna | 0 | 1,64% | 0 | 0 | 494 | 45,37% | 0 | 0/0 |
| Kandydat | Losowa | 68 | 23,59% | 1938 | 4 | 494 | 109,46% | 600 | 2/14 402 |

Na wcześniejszych seedach odtworzono 48 zerowych budów na bazie i 46
u kandydata. Na nowych seedach szacunek dał po 22 kolejne. Na pełnej
próbie szacunek stracił na te budowy 1 230 000 drewna, 390 000 kamienia,
80 000 desek i 80 000 cegieł kamiennych na bazie oraz odpowiednio
1 235 000, 375 000, 80 000 i 80 000 u kandydata. Dokładny sygnał
wyeliminował ten koszt. Liczba produktywnych budów wzrosła z 114 do 135
na bazie i ze 121 do 129 u kandydata. W każdej z 331 ukończonych budów
produkcyjnych polityki `exact` na wszystkich mapach wartość przed
zleceniem zgadzała się z ukończonym budynkiem. Dla wszystkich polityk
i kontroli łącznie zgodnych było 1251 z 1251 porównań.

Na każdym zestawie reguł wypiek po rozchodzie zboża wzrósł w dwóch
parach, spadł w dwóch i pozostał równy w 24. W obu osadach jednocześnie
ciągły wypiek osiągnęły wyłącznie dwie rotacje 1592 u kandydata,
w obu politykach. Na czterech nowych seedach `exact` nie uruchomił
wypieku. U kandydata `estimate` miał tam 400 tur wypieku po rozchodzie
zboża. Dokładny sygnał oszczędził materiały, ale nie potwierdził
częstszego uruchamiania trwałych łańcuchów w obu osadach ani poprawy
regularności na nowych seedach. Na 1504 wszystkie cztery epizody
`exact` zakończyły się bez wypieku.

## Najlepszy epizod i przyczyny niedoboru

Najwyższe pokrycie na mapach generowanych osiągnęły obie polityki na
seedzie 1592, w rotacji 1 u kandydata. Wynik wyniósł 45,44%, najdłuższy
niedobór 15 tur, a populacja końcowa 292. Zboże zaczęto zbierać w turze 4.
Piekarnie z mnożnikiem 1 zaczęły pracę w turach 10 i 9 i piekły bez
przerwy do końca przez 491 i 492 tury. W obu osadach zapasy otwarcia
zboża i chleba rozeszły się do tury 4. Piekarnie zużyły łącznie
1 808 992 i 1 648 183 zboża przy własnych zbiorach brutto 6 205 000
i 4 659 375. Dopłaty wyniosły 600 500 i 447 800, poniżej podatku
produkcyjnego 620 500 i 465 689. Handel zbożem i liczba transakcji
wyniosły zero. Most przyjął wszystkie 465 komend.

W turze 500 każda plantacja i piekarnia miała po 25 pracowników.
Gospodarstwa otrzymały 7950 z 12 525 oraz 5458 z 9525 jednostek
potrzebnego zboża. Piekarnie otrzymały pozostałe 3300 i 2980,
z których wypiekły 2728 i 2464 chleba. Początkowy zapas chleba w tej
turze pokrył 2447 z 4175 i 2218 z 3175 bieżącego zapotrzebowania.
Proporcjonalna alokacja dzieli ograniczoną podaż zboża między mieszkańców
i zakłady. Zbiór oraz wypiek trafiają do magazynu po alokacji. Drewno
i piwo miały w obu osadach zerowe pokrycie. Łącznie dało to w turze 500
47,19% i 37,38% stałego koszyka mimo pełnej obsady i regularnego wypieku.

## Scenariusze autorskie i handel w `recovery`

Wyniki aktywne były identyczne w każdej z 40 par. Obie polityki zaczynały
produkcję w pierwszej turze, a projekty produkcyjne miały dodatni
mnożnik. Poniżej podano wynik dla obu aktywnych polityk.
[Wyniki każdej pary i kontroli](commute-authored-pairs.csv).

| Scenariusz | Reguły | Koszyk | Tury wypieku po rozchodzie zboża | Maks. niedobór | Populacja | Transakcje | Odrzucone / wysłane |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `development` | Baza | 86,16% | 3984 | 0 | 436,11% | 28 | 0/3792 |
| `development` | Kandydat | 85,38% | 3984 | 0 | 434,03% | 74 | 0/3904 |
| `shortage` | Baza | 97,09% | 3980 | 1 | 280,79% | 6 | 0/5208 |
| `shortage` | Kandydat | 95,69% | 3980 | 1 | 343,52% | 12 | 0/4550 |
| `asymmetric` | Baza | 41,32% | 5976 | 498 | 158,16% | 27 | 27/2709 |
| `asymmetric` | Kandydat | 41,49% | 5976 | 498 | 177,36% | 90 | 21/2925 |
| `recovery` | Baza | 84,82% | 5940 | 0 | 234,18% | 48 | 12/5148 |
| `recovery` | Kandydat | 83,94% | 5937 | 0 | 227,93% | 48 | 15/4074 |

W `recovery` dokładny sygnał nie zmienił handlu w żadnej parze. Na
bazie 48 transakcji przeniosło 22 728 chleba, 6000 desek, 453 drewna
i 3150 piwa. Zboża w zawartych transakcjach nie było, choć raport
odnotował 15 675 jednostek wpłaconych na handel i tyle samo zwróconych.
U kandydata 48 transakcji przeniosło 16 431 chleba, 17 394 zboża
i 3000 piwa. Na seedzie 401 w rotacji 0 wschodnia osada pozyskała
5798 zboża od zachodniej przy własnym zbiorze brutto 9 315 250
i dopłacie 184 107. Wypiek w tej osadzie zaczął się w turze 8
także na bazie, gdzie przepływ zboża z handlu netto wyniósł zero.

## Miary przepływu

Pierwsza tura produkcji jest numerowana od 1. Kolumna `chain` zapisuje
własny zbiór brutto, podatek produkcyjny, zużycie domowe i przemysłowe,
dopłaty państwa, odłożenie zboża na handel i zwroty handlowe oddzielnie.
Zwrot z handlu obejmuje także własne, niesprzedane dobra. `grain_trade_net`
to zwroty pomniejszone o rezerwacje i zależy także od stanu ofert na
końcu okna. `market_trade_units` i liczba transakcji pochodzą z raportu
silnika. Sumy w części `chain` są podane osobno dla każdej osady.

`after_opening` liczy wypiek po rozchodzie początkowych zapasów, licząc
najstarsze jednostki jako zużyte w pierwszej kolejności. Rozchód to
zużycie domowe, przemysłowe i projektowe. Licznik
`bread_turns_after_observed_stockout` korzysta z zaobserwowanego stanu
zerowego magazynu chleba. Gdy zboże w tej samej turze pobiera kilka
typów pracujących zakładów, raport zachowuje łączne zużycie przemysłowe
i zlicza osobno tury, w których nie da się przypisać go piekarni.

## Konkurencja o stanowiska

Na 1504 w prowincji 3 nowe pole podaje `1.0` dla `(1,19)` i `0.0`
dla `(2,19)`. Według wcześniejszego audytu koszty A* wynosiły tam 10
i 44 100. Pozostałe etykiety obu wolnych pól są identyczne.
[Audyt kosztów](investment-results.md#diagnoza-polityki-z-60c56fe).

W pierwszej turze 1504 piekarnia mogła zostać opłacona i miała wsad.
W obu osadach wybrała to samo pole co obóz drwali, odpowiednio `(26,4)`
i `(1,18)`, oba z mnożnikiem 1. Obóz drwali oceniono na 0,158358
z priorytetem rozruchu, a piekarnię na 0,127358. Późniejsze plantacje
zajęły ostatnie produktywne pola piekarni, `(26,6)` i `(1,20)`.
Na bazie stało się to w turach 16 i 22, z kolejnością zamienioną między
rotacjami. U kandydata w obu osadach stało się to w 16. turze.
Magazyny miały wtedy po 10 000 desek i cegieł kamiennych, ale zboże
w magazynie i lokalny zbiór wynosiły zero przy popycie domowym 7500.
Piekarnia była już poza listą projektów zdolnych pozyskać wsad.

Na 1511 obie osady zaczynają z jednym produktywnym wolnym polem,
odpowiednio `(1,11)` w prowincji 1 i `(13,3)` w prowincji 3.
Rozdzielny układ plantacji i piekarni wymaga w osadzie dwóch takich pól.

W osobnej próbie na 1504 zmieniono kolejność tylko wśród projektów
spełniających dotychczasowe warunki. Pierwsza plantacja dostała
priorytet, gdy pozostawało wolne produktywne pole na piekarnię.
Następnie priorytet dostała piekarnia. W obu rotacjach i na obu
zestawach reguł wypiek zaczął się w turze 10. Utrzymał się przez
8 i 11 tur na bazie oraz 10 i 12 u kandydata, z zamianą osad między
rotacjami. Populacja spadła do 49 w każdej osadzie, koszyk do 1,29%
na bazie i 1,36% u kandydata, a najdłuższy niedobór nadal trwał 494 tury.
Polityka główna zachowuje kolejność z `bfaaf3b`.

## Narzut obserwacji i kompatybilność

Mierzono medianę 51 prób release dla obu osad łącznie. Zimny odczyt
obejmuje pierwsze wypełnienie pamięci podręcznej po załadowaniu świata.
Pomiar bez pamięci podręcznej obejmuje samo ponowne liczenie tras A*
dla wolnych pól. Za każdym razem jego wynik porównano z obserwacją.

| Seed | Wolne pola | Zimna obserwacja, µs | Ciepła obserwacja, µs | Same trasy bez pamięci, µs | JSON danych osad przed → po, B |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1504 | 374 | 5042,9 | 123,6 | 4880,3 | 73 773 → 83 125 |
| 1511 | 161 | 1222,9 | 119,0 | 1016,0 | 45 184 → 49 209 |
| 1592 | 223 | 2520,9 | 94,1 | 2275,3 | 53 660 → 59 235 |

Pomiar pasywnej tury przez most trwa od wysłania żądania do odebrania
bajtów, bez dekodowania w Pythonie. Po usunięciu `commute_multiplier`
wszystkie 1503 odpowiedzi starego i nowego mostu były równoważne jako
JSON. Dotyczy to resetu i 500 tur dla każdego z trzech seedów na
bazowych regułach. Tabela czasów pomija reset.

| Seed | Mediana przed → po, µs | 95. percentyl przed → po, µs | Mediana odpowiedzi przed → po, B |
| ---: | ---: | ---: | ---: |
| 1504 | 673,5 → 739,5 | 839,9 → 933,8 | 80 324 → 89 676 |
| 1511 | 485,7 → 530,0 | 645,8 → 647,1 | 51 735 → 55 760 |
| 1592 | 539,1 → 562,8 | 680,8 → 697,4 | 60 211 → 65 786 |

## Weryfikacja

Ukończono 384 epizody po 500 tur, w tym 96 par aktywnych i ich
192 kontrole. Eksport sprawdzał tożsamość par, wspólny mianownik
koszyka, pełny horyzont i inwarianty. Jeden z nowych seedów ujawnił
błąd statystyk przy pustym magazynie. Licznik przyjmuje teraz minimum
domyślne zero. Całą serię generowaną uruchomiono ponownie po poprawce.

Przeszło 590 testów Rust i po 77 testów Python z mostem release bieżącej
wersji i z mostem `bfaaf3b`. Testy
obsługują opcjonalne pole, literalne zero, nieosiągalne pole, zmianę
lokalnej stolicy, przejęcie osady, zmianę przynależności pola oraz
zgodność z ukończonym budynkiem. Zachowano bazowe TOML i zapisany
plik `configuration.json`. Badanie korzystało z heurystyk i kontroli.

## Odtworzenie

Polecenia PowerShell uruchamiane z katalogu repozytorium:

```powershell
$study = 'target/commute-study'
$bridge = 'target/release/simulation_bridge.exe'
$starts = 'docs/planning/game-balancing/commute-starts.json'
cargo build --locked --release -p simulation_core --bin simulation_bridge
New-Item -ItemType Directory -Force $study | Out-Null
git archive --format=zip --output="$study/bfaaf3b.zip" bfaaf3b ml_brain/balancing/policies.py
Expand-Archive -LiteralPath "$study/bfaaf3b.zip" -DestinationPath "$study/archive" -Force
$policy = "$study/archive/ml_brain/balancing/policies.py"
python -m docs.planning.game-balancing.commute_experiment --bridge $bridge --output $study --starts "$study/reproduced-starts.json" --reserve-only
python -m docs.planning.game-balancing.commute_experiment --bridge $bridge --output "$study/generated" --starts $starts --reference-policy $policy --cohort generated --workers 8
python -m docs.planning.game-balancing.commute_experiment --bridge $bridge --output "$study/authored" --starts $starts --reference-policy $policy --cohort authored --workers 6
python -m docs.planning.game-balancing.commute_ranking --bridge $bridge --output "$study/ranking-1504.json" --seeds 1504 --turns 30
python -m docs.planning.game-balancing.commute_ranking --bridge $bridge --output "$study/ranking-base-1504.json" --seeds 1504
python -m docs.planning.game-balancing.commute_ranking --bridge $bridge --output "$study/ranking-variant-1504.json" --seeds 1504 --prefer-chain
$env:SIMULATION_BRIDGE = (Resolve-Path $bridge).Path
cargo test --locked -p simulation_core
python -m unittest discover -s ml_brain/tests -q

$balanceCore = Get-ChildItem target/release/deps/libsimulation_core-*.rlib |
    Sort-Object LastWriteTime -Descending | Select-Object -First 1
rustc -O --edition 2024 -L dependency=target/release/deps --extern simulation_core=$($balanceCore.FullName) -o target/commute_observation_benchmark.exe docs/planning/game-balancing/commute_observation_benchmark.rs
target/commute_observation_benchmark.exe scenarios/game-balancing/generated.toml 1504 1511 1592

git archive --format=zip --output="$study/source-bfaaf3b.zip" bfaaf3b
Expand-Archive -LiteralPath "$study/source-bfaaf3b.zip" -DestinationPath "$study/source-bfaaf3b" -Force
cargo build --locked --release --manifest-path "$study/source-bfaaf3b/Cargo.toml" -p simulation_core --bin simulation_bridge --target-dir "$study/legacy-build"
$oldBridge = "$study/legacy-build/release/simulation_bridge.exe"
python -m docs.planning.game-balancing.commute_bridge_benchmark --old $oldBridge --new $bridge
```

`report.json` zachowuje wariant, tożsamość par, koszt i tury poszczególnych
projektów, mnożniki przed i po budowie oraz próbki pojedynczych tur.
Ponowne uruchomienie w tym samym katalogu wznawia pomiary z zapisanych
epizodów, jeżeli ich wejścia i wersje implementacji się zgadzają.
