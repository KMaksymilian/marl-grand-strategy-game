# Przepustowość łańcucha zboże–chleb

Badanie wykonano na `feature/game-balancing` od `8aea646`. Reguły bazowe i zapisany kandydat z `configuration.json` są dwoma punktami odniesienia. Wszystkie próby używają kopii reguł. Eksperyment zachowuje politykę agentów, modele, wagi, koszty, potrzeby, podatki i generator map. Warianty strojenia zachowują również pozostałe nadpisania zapisanego kandydata. [Protokół i progi decyzji](throughput-protocol.md)

## Odtworzenie pełnej obsady

Scenariusz poprzedniego badania ma 108 mieszkańców na starcie, 25 pracowników w plantacji i piekarni, mnożnik dojazdu 1 i podatek produkcyjny 10%. W obu regułach i biomach rozchód zapasu otwarcia metodą FIFO kończy się w turze 2 dla zboża i w turze 4 dla chleba. Wszystkie 160 tur odniesienia zgadza się z zapisanym pomiarem przepływów i zapasów poprzedniego badania. Dane poniżej to średnie z tur 36–40, z populacją i popytem przed konsumpcją danej tury. Jednostki odpowiadają raportowi silnika.

| Biom i reguły | Populacja | Zboże brutto / netto | Zboże mieszkańcy / potrzeba | Zboże wsad | Chleb brutto / netto | Chleb mieszkańcy / potrzeba |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Trawa, baza | 149 | 10 000 / 9 000 | 6217,8 / 11 175 | 2782,2 | 2782,2 / 2504,6 | 2516 / 3725 |
| Trawa, zapisany | 170 | 12 500 / 11 250 | 7990,8 / 12 750 | 3259,2 | 2694,6 / 2425,6 | 2435,8 / 4250 |
| Las, baza | 148 | 7500 / 6750 | 4653,6 / 11 100 | 2096,4 | 2096,4 / 1887,4 | 1896,2 / 3700 |
| Las, zapisany | 149 | 9375 / 8438 | 5758,4 / 11 175 | 2679,6 | 2215,6 / 1994,6 | 2003,8 / 3725 |
| Trawa, finalista | 198,2 | 15 000 / 13 500 | 10 636,6 / 14 865 | 2863,4 | 3077,8 / 2770,6 | 4623,4 / 4955 |
| Las, finalista | 192 | 13 500 / 12 150 | 9508,6 / 14 400 | 2641,4 | 2839 / 2555,6 | 2566 / 4800 |

Przy początkowych 108 mieszkańcach i 10% podatku potrzeby wynoszą 8100 zboża oraz 2700 chleba. Po doliczeniu wsadu na chleb pełne pokrycie wymaga około 11 100 zboża netto na bazie, 11 728 u zapisanego kandydata i 10 891 u finalisty. Odtworzone plony bazowy i zapisany pozostają poniżej własnych progów na obu biomach. Finalista przekracza swój próg dla populacji otwarcia na obu biomach. Ludność rośnie i bieżący popyt podnosi próg. Na trawie część chleba spożywanego w końcówce pochodzi z produkcji z wcześniejszych tur. [Przepływy każdej tury](throughput-controlled.tsv)

## Strojenie i zamrożenie wyboru

Pokrycie to suma konsumpcji podzielona przez sumę bieżących potrzeb za tury 5–40. W tym oknie kontrolowany koszyk pozostałych potrzeb zachował 100% pokrycia, a straty magazynowe zboża i chleba wyniosły 0 we wszystkich próbach.

| Zmiana względem zapisanego kandydata | Trawa zboże / chleb | Las zboże / chleb |
| --- | ---: | ---: |
| Baza | 59,87% / 93,53% | 45,13% / 72,77% |
| Zapisany kandydat | 69,47% / 83,19% | 55,39% / 74,76% |
| Plon 115 | 65,29% / 81,51% | 51,21% / 70,07% |
| Plon 137 | 74,71% / 86,31% | 60,71% / 81,36% |
| Plon 150 | 81,47% / 92,26% | 64,21% / 81,09% |
| Trawa 90% | 64,21% / 81,09% | 55,39% / 74,76% |
| Las 85% | 69,47% / 83,19% | 61,91% / 81,22% |
| Las 93% | 69,47% / 83,19% | 65,84% / 81,75% |
| Wsad 40 | 74,10% / 86,13% | 60,02% / 80,39% |
| Produkt 53 | 69,47% / 100,00% | 55,39% / 92,16% |
| Plon 137, las 90%, wsad 40 | 80,69% / 91,79% | 73,27% / 85,54% |
| **Plon 150, las 90%, wsad 40** | **88,47% / 98,82%** | **79,45% / 90,57%** |
| Plon 150, las 93%, produkt 53 | 81,25% / 100,00% | 75,80% / 100,00% |

Wybrany `mix-150` zwiększył średnią z pokryć o 17,32 pp na trawie i 19,93 pp w lesie wobec zapisanego kandydata. Wygrał według słabszego z tych dwóch przyrostów. Decyzję i skróty kopii reguł zapisano przed uruchomieniem polityki na zbiorze walidacyjnym. [Zamrożony wybór](throughput-selection.json)

## Dobór map walidacyjnych

Skan wygenerował 12 różnych map na świeżych seedach. Na ośmiu mapach obie osady miały rozłączne produktywne pola pod obóz drwali, plantację i piekarnię. Cztery mapy miały co najmniej jedną osadę bez produktywnego pola pod plantację. Położenie stolic ustalił silnik. Skan na bazie podjął 2903 próby resetu pary prowincji, w tym 2836 nieudanych z powodu `NoCapitalSite`. Z pozostałych 67 poprawnych resetów 44 miały pośrednią geometrię, 15 brak pola w co najmniej jednej osadzie, a 8 pełny układ w obu osadach. Dodatkowe 24 resety na wybranych mapach dla zapisanych reguł i finalisty przeszły ze zgodną kategorią. Dla tej samej mapy różne pary prowincji liczą się jako osobne próby resetu. Wyniki gospodarki pochodzą z 40 trójek epizodów, łącznie 120 epizodów po 500 tur z obiema rotacjami. Cztery mapy autorskie mają po dwa świeże seedy przebiegu, przy zachowanej autorskiej geografii. [Manifest i wyniki resetów](throughput-starts.json)

## Wyniki walidacji

**Odrzucono `mix-150`.** Na wykonalnych mapach przewaga w pokryciu żywności przez całe 500 tur wyniosła 14,83 pp wobec bazy i 17,09 pp wobec zapisanego kandydata. W turach 401–500 zmieniła się odpowiednio na −4,65 i +0,33 pp przy wymaganych +3 pp. Średnie spadki stałego koszyka pozostałych potrzeb wyniosły 20,17 i 16,28 pp przy limicie 2 pp. Średnia z ilorazów końcowych populacji wyniosła 87,92% i 84,85% przy progu 95%. [Decyzja według poszczególnych progów](throughput-decision.json)

Zboże i chleb używają bieżącego popytu. Najpierw sumujemy pokrytą ilość i popyt w danym epizodzie i oknie, a następnie uśredniamy ilorazy epizodów z równą wagą. Dla okna bez dodatniego popytu zapisujemy 0. Stały koszyk używa wszystkich dodatnich potrzeb otwarcia bazy dla danej osady. Pokrycie każdego dobra przycinamy do 100% i uśredniamy po dobrach, osadach i turach. Straty obejmują cały raport `lost`. Handel liczy wykonane transakcje z raportu mostu. TSV zawiera także wolumen, rozbicie strat żywności, końcowe zapasy, minima populacji, najdłuższe niedobory i przypisania prób. [Wyniki sparowane](throughput-pairs.tsv)

Poniższe wartości poza niedoborami są średnimi na epizod. Para liczb podaje całe 500 tur i tury 401–500.

| Mapy i reguły | Zboże % | Chleb % | Stały koszyk % | Pozostałe potrzeby % | Populacja końcowa | Straty zapasów | Handel |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Wykonalne, baza | 43,40 / 45,91 | 17,95 / 15,98 | 39,94 / 42,99 | 48,05 / 47,95 | 373,81 | 0 / 0 | 77,0 / 17,5 |
| Wykonalne, zapisany | 36,33 / 34,55 | 20,49 / 17,39 | 39,40 / 40,61 | 44,16 / 44,13 | 393,44 | 0 / 0 | 25,4 / 4,3 |
| Wykonalne, finalista | 52,34 / 34,21 | 38,66 / 18,38 | 31,16 / 31,21 | 27,88 / 26,92 | 362,62 | 0 / 0 | 63,8 / 14,6 |
| Bez pola, baza | 15,75 / 0 | 20,80 / 0 | 6,83 / 5,73 | 12,96 / 11,46 | 123 | 0 / 0 | 12,5 / 0 |
| Bez pola, zapisany | 15,75 / 0 | 20,80 / 0 | 6,83 / 5,73 | 12,96 / 11,46 | 123 | 0 / 0 | 22,8 / 0 |
| Bez pola, finalista | 15,75 / 0 | 20,80 / 0 | 6,83 / 5,73 | 12,96 / 11,46 | 123 | 0 / 0 | 22,8 / 0 |

| Mapa autorska i reguły | Zboże % | Chleb % | Stały koszyk % | Pozostałe potrzeby % | Populacja końcowa | Straty zapasów | Handel |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `development`, baza | 64,85 / 62,23 | 29,68 / 24,18 | 86,16 / 85,74 | 75,17 / 75,00 | 942 | 0 / 0 | 7,0 / 0 |
| `development`, zapisany | 63,88 / 60,60 | 26,22 / 21,10 | 85,38 / 84,74 | 75,22 / 75,00 | 937,5 | 0 / 0 | 18,5 / 0 |
| `development`, finalista | 67,64 / 63,87 | 24,78 / 19,65 | 86,71 / 86,32 | 75,26 / 75,00 | 1084,5 | 0 / 0 | 25,5 / 0 |
| `shortage`, baza | 50,61 / 47,73 | 35,36 / 30,71 | 97,09 / 96,56 | 99,95 / 100 | 606,5 | 0 / 0 | 1,5 / 0 |
| `shortage`, zapisany | 54,32 / 51,01 | 27,79 / 23,06 | 95,69 / 94,80 | 99,95 / 100 | 742 | 0 / 0 | 3,0 / 0 |
| `shortage`, finalista | 63,01 / 59,20 | 24,96 / 20,10 | 98,32 / 97,98 | 99,87 / 100 | 988 | 13 913,5 / 0 | 3,0 / 0 |
| `asymmetric`, baza | 66,78 / 63,66 | 48,35 / 42,66 | 41,32 / 40,64 | 29,00 / 28,57 | 1676,5 | 0 / 0 | 4,5 / 0 |
| `asymmetric`, zapisany | 76,33 / 73,09 | 42,49 / 37,56 | 41,49 / 40,74 | 28,99 / 28,57 | 1880 | 0 / 0 | 15,0 / 0 |
| `asymmetric`, finalista | 92,83 / 90,83 | 29,52 / 22,07 | 30,85 / 27,25 | 16,86 / 13,83 | 2375,5 | 10 695 400,5 / 2 683 001,5 | 5,5 / 0 |
| `recovery`, baza | 62,05 / 58,54 | 42,75 / 37,00 | 84,82 / 84,11 | 75,22 / 75,00 | 599,5 | 0 / 0 | 8,0 / 0 |
| `recovery`, zapisany | 67,70 / 64,11 | 41,61 / 36,22 | 83,94 / 83,12 | 75,01 / 74,93 | 583,5 | 0 / 0 | 8,0 / 0 |
| `recovery`, finalista | 72,70 / 68,40 | 37,89 / 31,78 | 85,11 / 84,40 | 74,88 / 74,73 | 709,5 | 39,5 / 0 | 12,5 / 0 |

Na `asymmetric` finalista stracił średnio 12,14 pp pozostałych potrzeb wobec bazy i 12,13 pp wobec zapisanego. Straty chleba wyniosły łącznie 13 652 288 jednostek w czterech przebiegach, przy zerowych stratach chleba w obu odniesieniach. To 3,41% produkcji netto zboża i chleba według średniej epizodów oraz 4,41% w oknie końcowym. Pozostałe trzy mapy autorskie przeszły zadeklarowane limity regresji, choć średnie pokrycie chleba spadło na każdej z nich względem obu odniesień.

### Najsłabsze pary i ciągłość produkcji

Najdłuższe niedobory mierzymy w pojedynczej osadzie jako kolejne tury z pokryciem poniżej 50%. Każda komórka pokazuje maksymalną długość dla zboża, chleba i stałego koszyka. Dwa pierwsze liczniki używają bieżącego popytu. Na startach bez pola spadek populacji wyłączył bieżący popyt. Przy stałych potrzebach otwarcia niedobory zboża i chleba trwały tam odpowiednio do 497 i 496 tur na wszystkich trzech regułach.

| Zbiór | Baza | Zapisany | Finalista |
| --- | ---: | ---: | ---: |
| Wykonalne | 353 / 452 / 494 | 8 / 436 / 494 | 334 / 476 / 494 |
| Bez pola | 8 / 7 / 494 | 8 / 7 / 494 | 8 / 7 / 494 |
| `development` | 407 / 437 / 0 | 0 / 442 / 0 | 0 / 425 / 0 |
| `shortage` | 410 / 438 / 1 | 1 / 442 / 1 | 1 / 429 / 0 |
| `asymmetric` | 0 / 408 / 498 | 0 / 442 / 498 | 0 / 424 / 498 |
| `recovery` | 0 / 440 / 0 | 0 / 435 / 0 | 0 / 437 / 0 |

Najgorszą zmianę średniej pokrycia zboża i chleba w całym epizodzie na wykonalnym zbiorze dał seed **30142, rotacja 0**, ze spadkiem o 6,71 pp wobec bazy oraz 10,19 pp wobec zapisanego. W końcówce seed **30023, rotacja 0** stracił 37,14 pp wobec bazy. U finalisty pierwszy wypiek pojawił się w turach 9 i 10, a w ostatnich 100 turach obie osady miały zerową produkcję obu dóbr. Końcowa populacja wyniosła 98 wobec 229 i 198. Nie było wtedy dodatniego bieżącego popytu na oba dobra, ale stały koszyk wciąż naliczał potrzeby otwarcia. Wobec zapisanego najgorsza końcówka przypadła na **30142, rotacja 0**, ze spadkiem o 10,57 pp. Piekarnia działała równolegle z plantacją przez całe ostatnie 100 tur w jednej osadzie finalisty wobec obu osad zapisanego kandydata. W całym końcowym oknie produkcja netto obu osad finalisty wyniosła 1 563 050 zboża i 221 400 chleba wobec 3 099 700 i 441 000 u zapisanego.

Na wykonalnych mapach 26 z 32 osad finalisty wypiekło chleb przynajmniej raz, wobec 18 na bazie i 14 u zapisanego. Oba zakłady wytwarzały jednocześnie przez wszystkie tury 401–500 w 11 osadach finalisty wobec 12 w każdym odniesieniu. W tym zbiorze żadna konfiguracja nie odnotowała strat magazynowych. Na mapach bez produktywnego pola w co najmniej jednej osadzie żadna osada nie wyprodukowała zboża ani chleba w żadnym z 24 epizodów. Dane potwierdzają ograniczenie dostępności pól na tych startach oraz ograniczenie ciągłości produkcji na wykonalnych startach. Wyższa przepustowość pełnej obsady wcześnie pomaga, ale utrzymanie rozruchu oraz pozostałych potrzeb pozostaje warunkiem korzyści przez 500 tur.

## Odtworzenie

Polecenia w PowerShell, z katalogu repozytorium i Pythonem 3.12 lub nowszym. Opcja `--starts` używa wersjonowanego manifestu. Pominięcie tej opcji uruchamia skan przed epizodami. `--scan-only` kończy po zapisaniu manifestu.

```powershell
cargo build --locked --release -p simulation_core --bin simulation_bridge
$bridge = 'target/release/simulation_bridge.exe'
$docs = 'docs/planning/game-balancing'
$out = 'target/throughput'
python -m docs.planning.game-balancing.throughput_controlled --bridge $bridge --output $out
python -m docs.planning.game-balancing.throughput_validation --bridge $bridge --selection "$out/throughput-selection.json" --starts "$docs/throughput-starts.json" --output $out --workers 10
python -m docs.planning.game-balancing.throughput_decision --output $out
cargo test --locked -p simulation_core
$env:SIMULATION_BRIDGE = (Resolve-Path $bridge).Path
python -m unittest discover -s ml_brain/tests -q
```

Komplet 590 testów Rust i 78 testów Python przeszedł. Most release zbudował się z bieżącego checkoutu.
