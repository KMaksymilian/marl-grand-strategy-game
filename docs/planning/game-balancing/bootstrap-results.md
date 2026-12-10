# Uruchamianie gospodarki przez agentów

## Poprawki polityki osad

- Agent dostaje współrzędne stolicy z wejścia scenariusza lub odtwarza
  domyślny wybór silnika przy resecie. Budowy produkcyjne ocenia według
  biomu i szacowanego dojazdu. Szacunek używa drogi w obrębie połączonego
  obszaru tego samego pasma wysokości, kosztów kroków po płaskim terenie
  i progów z reguł. Uwzględnia też stwierdzone miejsca o zerowej wydajności.
  Obserwacja daje pasma wysokości, więc szacunek może pominąć dobre pola
  albo zawyżyć wydajność pola o dużym nachyleniu wewnątrz pasma.
- Przy braku produkcji polityka preferuje projekty, które są w stanie
  pokrywać część potrzeb mieszkańców własnym wyrobem bez wsadu. Potencjał
  istniejących budynków uwzględnia zarówno biom, jak i zmierzony mnożnik
  dojazdu. Budynki pasywne mogą zajmować pola o słabym dojeździe.
- Jeśli zdobycie brakujących materiałów na inwestycję jest możliwe przez
  zwiększenie własnej produkcji surowców, polityka podnosi cel zapasu.
  W próbie z samą poprawką rozmieszczenia osada w prowincji 3 dla seeda 401
  obsadzała obóz drwali maksymalnie 11 z 25 pracowników. Przez 100 tur nie
  odkładała drewna na następny projekt. W próbie po zmianie zgromadziła
  środki i zaczęła wytwarzać wapień przed 18. turą.

Testy lokalizacji, obsady i braku wsadu opisuje [diagnoza](bootstrap-diagnosis.md).

## Metoda

Każda para używa tego samego mostu Rust, reguł, scenariusza, seeda świata,
seeda polityk i przypisania do pozycji. Każdy epizod na `generated` trwa
500 tur. Zestaw diagnostyczny obejmuje seedy 401 i 509. Walidacja obejmuje
1410, 1504, 1511 i 1570. Wszystkie seedy mają dwie rotacje profili państw
`balanced`/`diplomacy` i profili osad `balanced`/`trade`, z seedem polityk 17.
Kontrole obsadzają obie role pasywnie lub losowo. Losowa kontrola używa
generatora propozycji z `24eb54a` i losuje jedną propozycję lub wstrzymanie.
Użyto bazowych reguł oraz kopii zapisanego kandydata. Miara koszyka
w każdym wariancie odnosi się do potrzeb z otwarcia na bazowych regułach.

Seedy walidacyjne wybrano przed uruchomieniem polityki. Reset odrzucił
701, 907, 1103 i 1301. Skanowanie od 1401 do czwartego legalnego startu
zakończyło się na 1570. Łącznie 145 odrzuconych seedów nie miało miejsca
na stolicę w prowincji 1, a 25 w prowincji 3. Kryterium włączenia stanowił
udany reset z dwiema osadami i dwoma państwami. Dobór warunkuje wnioski
o gospodarce legalnym startem w ustalonych prowincjach.

## Próba diagnostyczna po 500 turach

W ośmiu epizodach polityki `24eb54a` odtworzono historyczne metryki.
W obu rotacjach seeda 401 pokrycie wyniosło 1,23%, a seeda 509 13,57%.
Po zmianie obie osady z każdego epizodu produkowały, zaczynając między
4. a 5. turą. Tabela podaje wyniki z czterech epizodów na wiersz.
Populacja jest średnią relacją stanu końcowego do startu. Suma dóbr
liczy unikalne dobra wyprodukowane w całej grupie. Odrzucenia obejmują
komendy obu ról. Niedobór oznacza pokrycie poniżej połowy koszyka.

| Reguły | Polityka | Koszyk | Osady z produkcją (pierwsza tura) | Dobra | Maks. niedobór | Populacja | Transakcje | Odrzucone / wysłane |
| --- | --- | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| Baza | `24eb54a` | 7,40% | 2/8 (4) | 1 | 494 | 67,59% | 15 | 0 / 1014 |
| Baza | Poprawiona | 24,27% | 8/8 (4–5) | 5 | 494 | 102,31% | 262 | 0 / 7480 |
| Baza | Pasywna | 1,64% | 0/8 | 0 | 494 | 45,37% | 0 | 0 / 0 |
| Baza | Losowa | 1,20% | 2/8 (11) | 1 | 494 | 45,37% | 0 | 0 / 360 |
| Kandydat | `24eb54a` | 7,40% | 2/8 (4) | 1 | 494 | 76,27% | 15 | 0 / 1120 |
| Kandydat | Poprawiona | 24,05% | 8/8 (4–5) | 5 | 494 | 110,65% | 443 | 0 / 5860 |
| Kandydat | Pasywna | 1,64% | 0/8 | 0 | 494 | 45,37% | 0 | 0 / 0 |
| Kandydat | Losowa | 1,20% | 2/8 (11) | 1 | 494 | 45,37% | 0 | 0 / 296 |

Na bazowych regułach seed 401 osiągnął 23,63% w obu rotacjach, a seed 509
od 24,88% do 24,92%. W 401 obie osady wytworzyły drewno, a osada
w prowincji 3 dodatkowo wapień, kamień i glinę. W 509 pierwsza osada
produkowała zboże, druga drewno i wapień. Liczba ukończonych projektów
wzrosła z 10 do 22 w każdym zestawie reguł. Udział próbek w niedoborze
pozostał na poziomie 98,65% w przebiegach obu aktywnych polityk.

## Walidacja na odłożonych seedach po 500 turach

Każdy wiersz obejmuje osiem epizodów. Pokrycie wzrosło w 4 z 8 par na
regułach bazowych oraz w 6 z 8 par na kandydacie. Pozostałe pary dały
ten sam wynik. Najlepszy epizod osiągnął **41,88%** dla seeda 1504,
rotacji 1 i reguł kandydata. Stara polityka uzyskała tam 23,63%.

| Reguły | Polityka | Koszyk | Osady z produkcją (pierwsza tura) | Dobra | Maks. niedobór | Populacja | Transakcje | Odrzucone / wysłane |
| --- | --- | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| Baza | `24eb54a` | 21,12% | 14/16 (4–5) | 2 | 494 | 91,20% | 0 | 0 / 14557 |
| Baza | Poprawiona | 27,58% | 16/16 (4–5) | 3 | 494 | 101,27% | 26 | 0 / 16313 |
| Baza | Pasywna | 1,64% | 0/16 | 0 | 494 | 45,37% | 0 | 0 / 0 |
| Baza | Losowa | 20,85% | 14/16 (6–11) | 2 | 494 | 91,55% | 34 | 0 / 4412 |
| Kandydat | `24eb54a` | 21,12% | 14/16 (4–5) | 2 | 494 | 95,37% | 0 | 0 / 15664 |
| Kandydat | Poprawiona | 28,69% | 16/16 (4–5) | 2 | 494 | 117,48% | 126 | 0 / 13778 |
| Kandydat | Pasywna | 1,64% | 0/16 | 0 | 494 | 45,37% | 0 | 0 / 0 |
| Kandydat | Losowa | 20,89% | 14/16 (6–11) | 2 | 494 | 95,25% | 30 | 0 / 4590 |

Najdłuższy niedobór nadal trwał 494 tury. Na poprawionej polityce
98,72% próbek w bazie i 98,62% u kandydata pozostawało poniżej połowy
koszyka. Produkcja na odłożonych seedach obejmowała zboże i drewno,
a na bazie także wapień. Żaden epizod na mapie generowanej nie dał
produkcji chleba, piwa ani rud. Porównanie pozycji ukończonych budynków
z rzeczywistymi kosztami A* wykazało w walidacji 54 budowy produkcyjne
bez obsady na polach o zerowym mnożniku w bazie oraz 52 u kandydata.
Szacunek dojazdu pomógł przy wyborze pierwszej inwestycji, lecz wciąż
przepuszczał późniejsze inwestycje na zbyt stromych polach.
[Odtworzenie kosztu dojazdu](bootstrap-diagnosis.md#odtworzenie-testu-pola).

## Regresja na mapach autorskich

Po 160 turach porównano 40 par. `development` i `shortage` użyły seedów
177 i 251, dwóch rotacji, profili państw `balanced`/`diplomacy`, profili
osad `economy`/`trade` i seeda polityk 17. `asymmetric` i `recovery`
odtworzyły układ historycznej walidacji z seedami 401, 509 i 601, dwoma
rotacjami, profilami państw `military`/`defense`, profilami osad
`balanced`/`expansion` i seedem polityk 31. Każda osada produkowała od
pierwszej tury w obu politykach. Strzałka oznacza przejście od starej
polityki do poprawionej.

| Mapa | Reguły | Koszyk | Maks. niedobór | Populacja | Dobra | Transakcje | Odrzucone / wysłane |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `development` | Baza | 59,11% → 65,55% | 0 → 0 | 286,11% → 517,59% | 4 → 5 | 54 → 52 | 0/2870 → 0/3466 |
| `development` | Kandydat | 61,64% → 66,48% | 0 → 0 | 356,48% → 508,56% | 4 → 5 | 72 → 62 | 0/3204 → 0/3112 |
| `shortage` | Baza | 61,19% → 69,65% | 1 → 1 | 285,65% → 526,85% | 4 → 4 | 14 → 26 | 0/3146 → 0/3662 |
| `shortage` | Kandydat | 64,94% → 71,64% | 0 → 0 | 354,63% → 533,33% | 4 → 4 | 20 → 32 | 0/3420 → 0/3272 |
| `asymmetric` | Baza | 27,24% → 27,20% | 158 → 158 | 147,50% → 162,08% | 4 → 5 | 0 → 30 | 18/4593 → 18/4083 |
| `asymmetric` | Kandydat | 32,54% → 32,67% | 158 → 158 | 175,24% → 174,86% | 4 → 5 | 156 → 156 | 18/4341 → 18/4437 |
| `recovery` | Baza | 58,92% → 59,58% | 0 → 0 | 216,41% → 242,97% | 4 → 5 | 180 → 54 | 9/3546 → 15/3006 |
| `recovery` | Kandydat | 60,08% → 60,06% | 0 → 0 | 241,60% → 241,60% | 4 → 5 | 57 → 57 | 18/3330 → 18/3378 |

Największe poprawy koszyka wystąpiły w rozwoju i niedoborze. Baza na
`asymmetric` oraz kandydat na `recovery` straciły odpowiednio 0,04
i 0,02 pp pokrycia. Na `recovery` z regułami bazowymi zmalała liczba
transakcji i wzrosły odrzucenia. Ten efekt wystąpił obok wzrostu
pokrycia, populacji i różnorodności produkcji. Wszystkie odrzucenia
w tej grupie dotyczyły braku wolnego miejsca na dekret. Największy
spadek w pojedynczej parze na mapie autorskiej wyniósł 0,14 pp.

Właściwe serie objęły 176 kompletnych epizodów bez naruszenia
monitorowanych inwariantów, błędów polityk ani przerwań kroku. Testy
przeszły w `simulation_core` (589) i w Pythonie (74). Modele nie były
ładowane. Dalsze strojenie TOML odłożono ze względu na utrzymujące się
bariery dojazdu i dostaw przy budowie łańcuchów przetwórczych.

## Odtworzenie

Z katalogu repozytorium w PowerShellu uruchom poniższe polecenia. Archiwum
dostarcza politykę bazową. Kopia aktualnego runnera zbiera ten sam ślad po
obu stronach porównania. Przełącznik `--legacy` dostosowuje wywołanie starej
fabryki polityk do aktualnego runnera. Skopiowanie scenariuszy zapewnia
identyczne bajty wejściowe w obu kopiach niezależnie od ustawień Git dla
końców wierszy.

```powershell
cargo build --locked --release -p simulation_core --bin simulation_bridge
$bootstrapRoot = (Get-Location).Path
$bootstrapBridge = Join-Path $bootstrapRoot 'target/release/simulation_bridge.exe'
$bootstrapOutput = Join-Path $bootstrapRoot 'target/bootstrap-study'
New-Item -ItemType Directory -Force $bootstrapOutput | Out-Null
$bootstrapArchive = Join-Path $bootstrapOutput '24eb54a.zip'
$bootstrapLegacy = Join-Path $bootstrapOutput 'legacy'
git archive --format=zip --output=$bootstrapArchive 24eb54a
Expand-Archive -LiteralPath $bootstrapArchive -DestinationPath $bootstrapLegacy -Force
Copy-Item 'ml_brain/balancing/runner.py' "$bootstrapLegacy/ml_brain/balancing/runner.py"
Copy-Item 'docs/planning/game-balancing/bootstrap_experiment.py' "$bootstrapLegacy/docs/planning/game-balancing/"
Copy-Item 'scenarios/game-balancing/*.toml' "$bootstrapLegacy/scenarios/game-balancing/"

foreach ($bootstrapCohort in @('diagnosis', 'holdout', 'authored')) {
    $bootstrapOptions = @()
    if ($bootstrapCohort -ne 'authored') { $bootstrapOptions += '--controls' }
    Push-Location $bootstrapLegacy
    try {
        python -m docs.planning.game-balancing.bootstrap_experiment --bridge $bootstrapBridge --output "$bootstrapOutput/legacy-$bootstrapCohort" --cohort $bootstrapCohort --legacy @bootstrapOptions
        if ($LASTEXITCODE -ne 0) { throw 'Błąd epizodu polityki bazowej' }
    } finally { Pop-Location }
    python -m docs.planning.game-balancing.bootstrap_experiment --bridge $bootstrapBridge --output "$bootstrapOutput/current-$bootstrapCohort" --cohort $bootstrapCohort
    if ($LASTEXITCODE -ne 0) { throw 'Błąd epizodu poprawionej polityki' }
}
```

Każda seria zapisuje `report.json` i metryki epizodów w `runs/`. Ponowne
uruchomienie z tymi samymi wejściami wznawia serię z ukończonych epizodów.
Pola `economy_by_settlement` pokazują wolne pola na otwarciu, zlecenia
i wyniki budowy, rzeczywistą obsadę oraz pierwszą turę i łączny wolumen
produkcji każdego dobra. Tura oznacza numer stanu zwróconego po kroku.
Wersja kontraktu mostu i pliki reguł są wspólne dla pomiarów.

```powershell
cargo test --locked -p simulation_core
python -m unittest discover -s ml_brain/tests -q
```
