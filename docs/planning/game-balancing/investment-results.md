# Dalsze inwestycje na mapie generowanej

## Diagnoza polityki z `60c56fe`

W odtworzeniu seeda 1504 pokrycie koszyka na bazie wyniosło 38,22%
i 38,27% w rotacjach 0 i 1. Słabszy seed 1511 uzyskał 23,63%
w obu rotacjach. Na regułach kandydata 1504 dał odpowiednio 41,8823%
i 41,8846%, a 1511 dał 25,10% i 25,09%. Szacunek polityki używa płaskich kosztów kroków 10
i 14 w paśmie wysokości stolicy. Rust liczy skierowany koszt A*
na mapie, z kwadratową karą od rzeczywistej różnicy wysokości.
Od kosztu 300 mnożnik produkcji spada do zera. Koszty A* z eksportu
pokryły się ze współczynnikami w obserwacjach ukończonych budynków.
[Szacunek polityki](../../../ml_brain/balancing/policies.py),
[koszt kroku](../../../core/src/world/pathfinding/path_finder.rs),
[przeliczenie kosztu](../../../core/src/buildings/productivity.rs).

| Seed | Prowincja | Wolne pola | Dodatni mnożnik według obu metod | Fałszywie dodatnie | Produktywne pominięte |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1504 | 1 | 296 | 3 | 277 | 0 |
| 1504 | 3 | 78 | 3 | 70 | 0 |
| 1511 | 1 | 22 | 1 | 0 | 0 |
| 1511 | 3 | 139 | 1 | 123 | 0 |

Liczniki porównują legalne wolne pola zgodne z co najmniej jedną budową
produkcyjną. Na otwarciu wszystkich 20 osad w badanej serii szacunek
uwzględnił wszystkie 81 pól z dodatnim mnożnikiem oraz przepuścił
759 z mnożnikiem zerowym. Jego problemem
był nadmiar pól uznanych za użyteczne oraz ich kolejność. Na 1504
w prowincji 3 polityka bazowa w rotacji 1 zleciła gliniankę (2,18)
w turze 9, plantację (2,19) w turze 22 i piekarnię (2,20) w turze 32.
Koszty szacowane wyniosły 10, 14 i 24, a Rust zwrócił odpowiednio
44 110, 44 100 i 44 082. Wszystkie trzy budowy ukończono bez późniejszej
obsady. Przy wyborze plantacji dodatnie pole (1,20) było jeszcze wolne.
W każdej bazowej rotacji 1504 na 15 zerowych budów złożyły się
dwie glinianki, dwanaście plantacji i piekarnia. Po 13 zleceń
padło po ukończeniu pierwszej zerowej budowy w danej osadzie.
Przy ośmiu zerowych budowach wciąż istniała wolna dodatnia lokalizacja
dla tego samego projektu i szacunek również uznawał ją za dodatnią.
Na 1511 w prowincji 3 glinianka i trzy plantacje miały szacowane koszty
10–14, przy rzeczywistych 2302–3713. Jedno produktywne pole zajmował
tam już obóz drwali.

Na bazowej odmianie 1504 każda rotacja zużyła na 15 takich budów
270 000 drewna, 30 000 kamienia oraz po 10 000 desek i cegieł kamiennych.
Każda rotacja 1511 straciła 75 000 drewna i 15 000 kamienia na cztery
budowy. To jednostki magazynowe, w których 100 odpowiada jednostce
wyświetlanej w regułach. Audyt zapisuje typ, pole, koszt i tury dla
każdego projektu.

Na 1504 pola (1,19) i (2,19) w prowincji 3 były wolne, bez złoża,
poza wybrzeżem i miały te same klasy wysokości oraz wilgotności.
Pierwsze miało koszt A* 10, drugie 44 100. Gdy potrzebny jest pewny wybór
przed budową, najmniejsze rozszerzenie to opcjonalny mnożnik dojazdu
obliczony przez Rust dla wolnych pól prowincji, według tych samych progów
i od tej samej stolicy co przy budowie. Pole wystarczy do rankingu
produktywności i nie ujawnia przebiegu trasy ani surowej mapy wysokości.

## Zmiana polityki

Po ukończeniu budynku o zerowym mnożniku na polu, któremu szacunek
przypisywał dodatnią wydajność, agent zawęża dalsze poszukiwania
budów produkcyjnych. Rozważa pole oddalone o najwyżej jeden krok od
stolicy lub budynku o dodatnim mnożniku, o ile najbliższa pomyłka
jest dalej. Obserwowany mnożnik sąsiada i odległość od pomyłki
obniżają ocenę stanowiska. Projekty pasywne nadal korzystają
z dotychczasowej oceny miejsc. Reguła ogranicza kolejne kosztowne
próby, choć dwa sąsiednie pola mogą mieć różną wydajność.

Polityka dopuszcza częściowo zasilane receptury na potrzeby
mieszkańców. Współdzielony wsad musi pochodzić z niedawnej własnej
produkcji i być dostępny w magazynie. Ocena projektu maleje wraz
z przewidywanym udziałem we wspólnej alokacji, a obsada jest
ograniczona przez ilość dostępnego wsadu. Pozwala to zgłosić popyt
piekarni przy podziale proporcjonalnym. Stałej rezerwy mieszkańców
dalej używają receptury bez potwierdzonego lokalnego źródła
współdzielonego surowca.
[Polityka osady](../../../ml_brain/balancing/policies.py).

## Próba kontrolowana ze zbożem i chlebem

Na 1504 i 1410 można było umieścić plantację na stolicy oraz piekarnię
na osobnym polu, z pełnym mnożnikiem dojazdu obu budynków. W próbie komendy
budowy i obsady wskazywał skrypt korzystający z eksportu A*. Druga osada
nie dostarczała zboża ani budulca. W każdej osadzie plantacja zużyła
20 000 drewna i ukończyła się w turze 3. Piekarnia zużyła po 10 000
desek i cegieł kamiennych w turze 4 i ukończyła się w turze 8.
Pierwsze tury z 25 pracownikami to odpowiednio 4 i 9. Obie inwestycje
mieściły się w zapasie otwarcia. Ostatnie 250 ze startowych 25 000
jednostek zboża mieszkańcy zużyli w turze 4 przed pierwszym zbiorem.

| Seed | Prowincja | Plantacja | Piekarnia | Koszt A* piekarni | Chleb łącznie, baza | Chleb łącznie, kandydat |
| ---: | ---: | --- | --- | ---: | ---: | ---: |
| 1504 | 1 | (26,4) | (25,5) | 14 | 1 098 755 | 1 135 996 |
| 1504 | 3 | (1,18) | (1,19) | 10 | 1 098 755 | 1 135 996 |
| 1410 | 1 | (6,20) | (5,21) | 14 | 2 180 919 | 2 000 331 |
| 1410 | 3 | (16,0) | (16,1) | 10 | 1 525 266 | 1 450 085 |

W każdym wierszu zboże powstawało przez 497 tur (4–500), a chleb
przez 492 (9–500), bez przerwy i bez dopływu zboża z handlu.
Przebieg 1504 w prowincji 3 na bazie pokazuje, jak piekarnia działa
mimo niedostatecznej podaży zboża do pokrycia pełnych potrzeb.

| Tura | Zboże na otwarciu | Popyt mieszkańców | Przydział mieszkańcom | Zużycie w piekarni | Zbiór brutto | Wypiek |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 4 | 250 | 8550 | 250 | 0 | 2500 | 0 |
| 8 | 2250 | 8250 | 2250 | 0 | 2500 | 0 |
| 9 | 2250 | 8175 | 1396 | 854 | 2500 | 854 |
| 10 | 2250 | 8025 | 1386 | 864 | 2500 | 864 |
| 11 | 2250 | 7950 | 1381 | 869 | 2500 | 869 |
| 12 | 2250 | 7800 | 1371 | 879 | 2500 | 879 |
| 25 | 2250 | 0 | 0 | 2250 | 2500 | 2250 |
| 500 | 2250 | 0 | 0 | 2250 | 2500 | 2250 |

Wersja kandydata dała pierwszej piekarni 1094 z dostępnych 2813
jednostek zboża (popyt piekarni 5200, mieszkańców 8175) i wyprodukowała
904 jednostki chleba. Silnik rozdziela zboże proporcjonalnie,
a zbiory przekazuje do magazynu po alokacji, więc stają się dostępne
od następnej tury. Na seedzie 1504 agent z `60c56fe` połączył wybór
nieproduktywnego pola z regułą obsady, która przed wyliczeniem
dostępnego wsadu odkładała pełny popyt mieszkańców. Na 1511 barierą
tej lokalnej konfiguracji jest teren. W każdej osadzie tylko jedno
pole ma dodatni mnożnik, a łańcuch wymaga dwóch. Produkcja chleba w
próbie kontrolowanej nie zapobiegła spadkowi populacji 1504 do 49
z 108 w każdej osadzie. Przy populacji poniżej 100 znika popyt
mieszkańców na zboże, chleb i piwo. W prowincji 3 seeda 1410 konkurencja
pozostała do końca. Na bazie w turze 500 gospodarstwa domowe zgłosiły
9525 jednostek zboża, a piekarnia zużyła 3098 z 9000 dostępnych.
[Alokacja](../../../core/src/economy/allocation.rs),
[progi potrzeb](../../../settlement_needs.toml),
[kolejność tury](../../../core/src/settlement/model/turn/mod.rs).

## Łańcuch uruchomiony przez agenta

Na bazowej odmianie 1504 w rotacji 1 osada w prowincji 1 zużyła
startowe zboże i chleb do tury 4. Pierwszą produktywną plantację
na (25,5) ukończyła w turze 18, a 25 pracowników dało zboże turę
później. Piekarnia na (26,6) kosztowała 10 000 desek i 10 000 cegieł
kamiennych w turze 27. Ukończyła się w turze 31. Koszt A* 161 dał
mnożnik 0,695. Przy pierwszym wypieku 11 pracowników zużyło
2200 ze znajdujących się w magazynie 2250 jednostek zboża i wytworzyło
1529 chleba. Turę później mieszkańcy zgłosili popyt na 7500 zboża
i uzyskali 1778 z dostępnych 2300. Piekarnia dostała 522 i
wytworzyła 362 chleba. W turze 500 dwunastu pracowników zużyło 591
jednostek zboża i wytworzyło 410 chleba. Łącznie osada wytworzyła
398 035 jednostek chleba przez 373 tury. W ostatnich 100 turach
piekła przez 80. Po 50. turze każda przerwa trwała jedną turę.
Pierwszy zwrot zboża z handlu odnotowano w turze 20. Łącznie raport
wykazał 28 954 jednostki zwrócone z rynku i karawan oraz 27 992
odłożone na handel. Wpływ netto wyniósł 962 jednostki. Osobny
przebieg bez handlu i dopłat potwierdził wykonalność z lokalną plantacją.

Na regułach kandydata w rotacji 0 wypiek utrzymały obie osady
1504. Prowincja 1 zaczęła w turze 30 i piekła przez 386 tur,
a prowincja 3 zaczęła w turze 28 i piekła przez 399. Piekarnia
w prowincji 3 zajęła pole (1,20) o koszcie 39, a plantacja
działała na (1,19). W rotacji 1 ten sam seed i kandydat
nie dały chleba. W prowincji 1 agent zużył budulec na piekarnię
na (24,5) o koszcie 4403, po czym zbudował plantację na
produktywnym polu (26,6). W prowincji 3 obsadził produktywne
pola plantacjami, a piekarnię skierował na (1,21) o koszcie 654.
Pozostają zatem dwa ograniczenia wyboru, czyli błędna ocena
dojazdu mimo wcześniejszych obserwacji i konkurencja o produktywne
stanowiska.

## Metoda porównania

Seedy 1592, 1600, 1627 i 1648 zarezerwowano przed uruchomieniem
polityk jako pierwsze cztery legalne starty od 1571 na obu zestawach
reguł. Reset sprawdzał obecność dwóch osad i dwóch państw. Do seeda
1648 włącznie silnik odrzucił na każdym zestawie 57 startów z brakiem
miejsca na stolicę w prowincji 1 i 17 w prowincji 3.

Każda para na mapie generowanej używa tego samego seeda świata,
seeda polityk 17, dwóch zamiennych przypisań profili państw
`balanced`/`diplomacy` i osad `balanced`/`trade` oraz limitu 500 tur.
Kontrola pasywna obejmuje obie role. Kontrola losowa korzysta
z generatora propozycji `60c56fe` i wspólnego otwarcia. Na mapach
autorskich odtworzono seedy, profile i 160 tur z
[poprzedniej walidacji](bootstrap-results.md#regresja-na-mapach-autorskich).
Miara koszyka ma stały mianownik potrzeb z otwarcia na bazowych
regułach. Niedobór oznacza pokrycie poniżej połowy koszyka.
Powtórne straty liczą projekty zlecone po ukończeniu pierwszej
zerowej budowy produkcyjnej w danej osadzie.

## Wyniki na mapie generowanej

[Wyniki każdej pary i kontroli](investment-pairs.csv) obejmują 240
epizodów. Każdy wiersz podaje między innymi rzeczywisty koszt zerowych
budów według materiału, pierwszą turę produkcji każdej osady i liczbę
tur z produkcją każdego dobra. W poniższej tabeli każdy wiersz to
20 epizodów. Populacja jest średnim stosunkiem stanu końcowego do
otwarcia. Liczba tur chleba sumuje obserwacje obu osad po pierwszym
zaobserwowanym wyczerpaniu zapasu chleba.

| Reguły | Polityka | Koszyk | Zerowe budowy (powtórne) | Tur chleba po wyczerpaniu | Maks. niedobór | Populacja | Transakcje | Odrzucone / wysłane |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Baza | `60c56fe` | 26,55% | 84 (58) | 141 | 494 | 111,44% | 774 | 0/39 139 |
| Baza | Nowa | 27,12% | 48 (22) | 1729 | 494 | 110,67% | 757 | 0/40 519 |
| Baza | Pasywna | 1,64% | 0 (0) | 0 | 494 | 45,37% | 0 | 0/0 |
| Baza | Losowa | 25,32% | 90 (60) | 234 | 494 | 119,03% | 424 | 16/11 554 |
| Kandydat | `60c56fe` | 27,83% | 82 (58) | 376 | 494 | 132,89% | 1035 | 0/31 561 |
| Kandydat | Nowa | 29,03% | 46 (22) | 2751 | 494 | 130,69% | 1070 | 0/33 194 |
| Kandydat | Pasywna | 1,64% | 0 (0) | 0 | 494 | 45,37% | 0 | 0/0 |
| Kandydat | Losowa | 24,16% | 74 (50) | 424 | 494 | 120,00% | 504 | 8/10 532 |

Na obu zestawach reguł zerowych budów ubyło w 12 z 20 par.
Na bazie ich koszt spadł z 1 640 000 do 820 000 drewna i z 360 000
do 300 000 kamienia, przy jednakowym koszcie po 60 000 desek
i cegieł kamiennych. U kandydata zużycie spadło z 1 590 000
do 785 000 drewna, z 350 000 do 285 000 kamienia i z 70 000 do
60 000 dla każdego z dwóch pozostałych materiałów. Budowy produkcyjne
o dodatnim mnożniku utrzymały się na poziomie 88 w bazie i wzrosły
z 94 do 95 u kandydata. Po zaobserwowanej stracie agent nadal obsadził
11 nowych budynków na bazie i 17 u kandydata, przy 11 i 12
w polityce odniesienia. Pierwszą produkcję obie aktywne polityki
uruchomiły w każdej osadzie, w turze 4 lub 5. Jeden wybór referencyjny
u kandydata i po dwa wybory losowe na zestaw reguł odrzucono przed
wysłaniem do silnika.

Na czterech wcześniejszych seedach walidacyjnych zerowe budowy
spadły z 54 do 29 na bazie i z 52 do 28 u kandydata. Średnie
pokrycie koszyka wyniosło odpowiednio 27,58% → 27,14%
i 28,69% → 27,95%. Na czterech nowych seedach zerowe budowy spadły
z 28 do 17 oraz z 30 do 18, a pokrycie wzrosło z 26,66% do 28,52%
oraz z 28,86% do 32,60%. Na nowych seedach kontrola losowa osiągnęła
29,56% na bazie i 28,00% u kandydata. W całej serii maksimum
niedoboru pozostało na poziomie 494 tur. Na przykład na 1511 oba
produktywne obszary pozostają ograniczone do jednego pola na osadę,
więc oszczędność materiałów nie tworzy drugiego stanowiska dla łańcucha.

**Najlepszy epizod generowany** to nowa polityka, seed 1592,
rotacja 1, reguły kandydata. Koszyk wzrósł z 30,33% do 45,44%,
a najdłuższy niedobór skrócił się z 23 do 15 tur. Na dwóch osadach
piekarnie kosztowały po 10 000 desek i cegieł kamiennych. W prowincji 1
piekarnia na (14,0) ukończyła się w turze 9 i pracowała od tury 10,
w prowincji 3 piekarnia na (27,27) ukończyła się w turze 8
i pracowała od tury 9. Obie utrzymały pełny mnożnik i wyprodukowały
chleb bez przerwy odpowiednio przez 491 i 492 tury. Do tury 4
obie osady zużyły po 25 000 startowego zboża. W turze 500 dwie
piekarnie zużyły 3300 i 2980 jednostek zboża i wytworzyły 2728 i 2464
chleba. Cały epizod zakończył się populacją 292, bez zerowych
budów, transakcji i odrzuconych komend. Państwa zwracały część
zboża w dopłatach. Dopłaty na każdą osadę były mniejsze od pobranego
w niej podatku od produkcji zboża.

## Regresja na mapach autorskich

We wszystkich 40 parach obie polityki produkowały od tury 1 i żaden
ukończony projekt produkcyjny nie miał zerowego mnożnika. Wzrost
pokrycia stałego koszyka wystąpił obok spadku końcowej populacji
we wszystkich grupach. Najlepszy wynik całej macierzy wyniósł
98,26% na `shortage`, seed 251, rotacja 0, baza i nowa polityka.

| Mapa | Reguły | Koszyk | Maks. niedobór | Populacja | Transakcje | Odrzucone / wysłane |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| `development` | Baza | 65,55% → 87,04% | 0 → 0 | 517,59% → 436,11% | 52 → 28 | 0/3466 → 0/2424 |
| `development` | Kandydat | 66,48% → 86,74% | 0 → 0 | 508,56% → 434,03% | 62 → 74 | 0/3112 → 0/2540 |
| `shortage` | Baza | 69,65% → 98,23% | 1 → 1 | 526,85% → 280,79% | 26 → 6 | 0/3662 → 0/2474 |
| `shortage` | Kandydat | 71,64% → 97,59% | 0 → 1 | 533,33% → 343,52% | 32 → 12 | 0/3272 → 0/2396 |
| `asymmetric` | Baza | 27,20% → 42,62% | 158 → 158 | 162,08% → 146,23% | 30 → 27 | 18/4083 → 27/2040 |
| `asymmetric` | Kandydat | 32,67% → 43,02% | 158 → 158 | 174,86% → 164,91% | 156 → 90 | 18/4437 → 21/2454 |
| `recovery` | Baza | 59,58% → 86,32% | 0 → 0 | 242,97% → 230,86% | 54 → 48 | 15/3006 → 12/2712 |
| `recovery` | Kandydat | 60,06% → 85,67% | 0 → 0 | 241,60% → 227,93% | 57 → 48 | 18/3378 → 15/3078 |

W `recovery` na bazie zmiana jest dalszym spadkiem po historycznym
180 → 54. Na obu zestawach reguł liczba tur produkcji chleba po
zaobserwowanym wyczerpaniu zapasu wzrosła do 918 w osadach z tych
epizodów, z 330 na bazie i 318 u kandydata.

## Weryfikacja

Przeszło 589 testów Rust i 75 testów Python z mostem release.
Wszystkie 240 epizodów osiągnęło zaplanowaną liczbę tur. Walidacja
raportu sprawdziła inwarianty, wspólne wejścia par i brak błędów
wykonania polityk. Reguły TOML i konfiguracja kandydata pozostały
w wersji `60c56fe`. Badanie korzystało z heurystyk i kontroli.

## Odtworzenie

Uruchom w PowerShellu z katalogu repozytorium. Obie polityki korzystają
z tego samego pliku wykonywalnego, tych samych scenariuszy i reguł.
Archiwum dostarcza jedynie wersję polityki z rewizji odniesienia.

```powershell
cargo build --locked --release -p simulation_core --bin simulation_bridge
$study = 'target/investment-study'
$bridge = 'target/release/simulation_bridge.exe'
New-Item -ItemType Directory -Force $study | Out-Null
git archive --format=zip --output="$study/60c56fe.zip" 60c56fe ml_brain/balancing/policies.py
Expand-Archive -LiteralPath "$study/60c56fe.zip" -DestinationPath "$study/archive" -Force

python -m docs.planning.game-balancing.investment_experiment --bridge $bridge --output "$study/reservation" --reserve-only
python -m docs.planning.game-balancing.investment_experiment --bridge $bridge --output "$study/reference" --reference-policy "$study/archive/ml_brain/balancing/policies.py"
python -m docs.planning.game-balancing.investment_experiment --bridge $bridge --output "$study/current" --reference-report "$study/reference/report.json"
python -m docs.planning.game-balancing.investment_report --reference "$study/reference/report.json" --current "$study/current/report.json" --output "$study/episodes.csv"

$balanceCore = Get-ChildItem target/release/deps/libsimulation_core-*.rlib |
    Sort-Object LastWriteTime -Descending | Select-Object -First 1
rustc --edition 2024 -L dependency=target/release/deps --extern simulation_core=$($balanceCore.FullName) -o target/investment_sites.exe docs/planning/game-balancing/investment_sites.rs
target/investment_sites.exe scenarios/game-balancing/generated.toml 401 509 1410 1504 1511 1570 1592 1600 1627 1648 |
    Set-Content -Encoding utf8 target/investment-sites.csv
python -m docs.planning.game-balancing.investment_site_audit --bridge $bridge --sites target/investment-sites.csv --output "$study/site-audit.json" --reference-policy "$study/archive/ml_brain/balancing/policies.py" --reference-report "$study/reference/report.json" --seeds 401 509 1410 1504 1511 1570 1592 1600 1627 1648
python -m docs.planning.game-balancing.investment_chain --bridge $bridge --sites target/investment-sites.csv --output target/investment-chain --seeds 1504 1511 401 509 1410 1570
python -m docs.planning.game-balancing.investment_chain --bridge $bridge --active --output target/investment-chain-active --seeds 1504 1592

$env:SIMULATION_BRIDGE = (Resolve-Path $bridge).Path
cargo test --locked -p simulation_core
python -m unittest discover -s ml_brain/tests -q
```

Wyniki epizodów zawierają tury i współrzędne projektów, mnożnik
ukończonych budynków, rzeczywistą obsadę oraz liczbę i wolumen tur
produkcji. Próba kontrolowana zapisuje dodatkowo otwarcie magazynu,
popyt mieszkańców, przydział wsadu i wypiek w każdej turze. Ponowne
wywołanie eksperymentu wznawia serię z zachowanych epizodów o tych
samych wejściach.
