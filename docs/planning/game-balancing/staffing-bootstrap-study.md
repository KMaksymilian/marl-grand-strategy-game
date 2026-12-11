# Obsada i ograniczenia rozruchu gospodarki

Poprawka `8aea646` usunęła 16 odrzuceń decyzji osad przez walidator Pythona w 116 sparowanych konfiguracjach. Na dotychczasowym manifeście pokrycie koszyka i populacja były identyczne w każdej parze. Nowa pula ujawniła jeden start z gorszym pokryciem i niższą populacją po przyjęciu wcześniej odrzucanej decyzji. Próby kontrolowane potwierdziły dwa oddzielne ograniczenia rozruchu, czyli brak użytecznej geometrii i za małą podaż nawet przy pełnej obsadzie.

## 1. Odtworzenie obsady

Seed 20188, rotacja 1, reguły bazowe, osada 1 w prowincji 3, decyzja przed turą 93. Glinianka 3 obniżyła planowany popyt z 3 do −69. Glinianka 4 dostała `workers: -1`. Python odrzucił całą decyzję, w tym cztery oferty sprzedaży. Po poprawce pozostały popyt wyniósł 0. Glinianka 4 miała już żądaną obsadę 0, więc bot pominął polecenie obsady i wysłał oferty. Most przyjął `publish_market_offers`.

Plan odejmuje wyłącznie produkcję wynikającą z przydzielonych pracowników i przycina pozostały popyt każdego dobra do zera. Przydział uwzględnia pułap budynku, pozostałą siłę roboczą i ograniczenia wsadu. Zakłady spoza planu produkcji także podlegają pułapowi budynku. Test regresji przechodzi przez pełną decyzję heurystyki i jej walidację, sprawdza uwolnienie pracowników przez ustawienie zera oraz zachowanie prawidłowej komendy magazynu. Szczegóły tury są w `staffing_trace_93` w [wynikach dotychczasowej próby](../../../target/staffing-study/holdout.json).

## 2. Porównanie polityk przez 500 tur

Każda para używa tej samej mapy, seeda świata i polityki, profili, rotacji, reguł oraz koszyka otwarcia. Porównano 84 konfiguracje z [poprzedniego manifestu i map autorskich](bakery-reservation-study.md) oraz 32 konfiguracje na [ośmiu nowych seedach](staffing-fresh-starts.json). Nowe seedy to pierwsze osiem poprawnych resetów z zakresu 22000–22247 z dwiema osadami i dwoma państwami na obu regułach. Wybrano je przed uruchomieniem polityki. W obu wersjach użyto standardowej polityki. Runner podstawia metodę z `acd23c3` i sprawdza składniową zgodność reszty modułu. Wszystkie 84 przebiegi bazowe odtworzyły zapisane wyniki poprzedniego badania. [Wyniki 232 epizodów](staffing-study-pairs.tsv)

Tabele pokazują wartości przed poprawką i po niej tam, gdzie wystąpiła różnica. Koszyk to średnie pokrycie stałych potrzeb otwarcia. Niedobór to najdłuższy ciąg tur z pokryciem poniżej 50% w jednej osadzie. Populacja to średnia końcowa liczba mieszkańców na epizod. Handel to liczba wykonanych transakcji rynkowych. Eksport zawiera też ich wolumen, pokrycie według dobra i obserwowanego popytu, najdłuższe niedobory poszczególnych dóbr oraz minima populacji.

| Zbiór | Reguły | Pary | Koszyk | Najdłuższy niedobór | Populacja | Handel | Python, odrzucone decyzje | Rust, odrzucone / wysłane komendy |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Diagnoza | Baza | 6 | 29,35% | 494 | 212,67 | 3 | 0 | 0 / 13 080 |
| Diagnoza | Kandydat | 6 | 34,04% | 494 | 243,83 | 109 | 0 | 0 / 8 961 |
| Znane osiem seedów | Baza | 16 | 22,75% | 494 | 200,69 | 681 → 678 | 3 → 0 | 0 / 30 192 → 0 / 30 199 |
| Znane osiem seedów | Kandydat | 16 | 22,47% | 494 | 217,88 | 728 | 2 → 0 | 0 / 23 057 → 0 / 23 059 |
| Nowe osiem seedów | Baza | 16 | 27,92% → 27,79% | 494 | 256,19 → 255,31 | 320 → 356 | 6 → 0 | 0 / 30 793 → 0 / 30 387 |
| Nowe osiem seedów | Kandydat | 16 | 28,82% | 494 | 297,38 | 676 | 5 → 0 | 0 / 18 903 → 0 / 18 912 |

Produkcja poniżej to suma netto po podatku, liczona od tury po rozchodzie otwarcia danego dobra według protokołu badania. Jednostki odpowiadają raportom silnika.

| Zbiór | Reguły | Drewno | Zboże | Chleb | Osady z ciągłym zbiorem i wypiekiem w turach 401–500 |
| --- | --- | ---: | ---: | ---: | ---: |
| Diagnoza | Baza | 9 888 750 | 12 781 628 | 2 770 593 | 2 |
| Diagnoza | Kandydat | 6 012 618 | 32 738 632 | 5 109 544 | 4 |
| Znane osiem seedów | Baza | 27 021 829 → 27 021 709 | 15 932 661 | 737 675 | 1 |
| Znane osiem seedów | Kandydat | 20 894 497 | 40 256 136 | 887 279 | 1 |
| Nowe osiem seedów | Baza | 30 920 248 → 30 512 038 | 51 534 645 → 51 524 064 | 0 | 0 |
| Nowe osiem seedów | Kandydat | 26 906 677 | 85 094 549 | 2 412 927 | 2 |

W znanej puli przy bazowych regułach zmienił się handel na 20231, w rotacji 0 z 27 do 24 transakcji. W nowej puli przy bazowych regułach na 22095 w rotacji 1 Python odrzucił obsadę osady w turze 60. Po poprawce pokrycie koszyka spadło z 32,28% do 30,12%, a populacja z 242 do 228 osób. Pokrycie drewna w prowincji 1 spadło z 97,46% do 80,15%, a liczba transakcji w epizodzie wzrosła z 21 do 57. Tylko ta para zmieniła pokrycie całego koszyka i populację w nowej puli. To skutek porównania pełnych przebiegów, bez przypisywania zmiany konkretnemu późniejszemu działaniu handlowemu.

### Mapy autorskie

We wszystkich 40 parach wyniki, produkcja, populacja i odrzucenia zachowały zgodność. Python zaakceptował wszystkie decyzje w obu wersjach. Most odrzucił po 75 komend w każdej wersji, w tym 60 z powodu `no_free_decree_slot` i 15 z powodu `trade_blocked`. Wartości w dwóch środkowych kolumnach są rozbite na bazę i kandydata.

| Mapa | Średni koszyk | Maks. niedobór | Rust, odrzucone / wysłane |
| --- | ---: | ---: | ---: |
| `development` | 86,16% / 85,38% | 0 / 0 | 0 / 3 792 · 0 / 3 904 |
| `shortage` | 97,09% / 95,69% | 1 / 1 | 0 / 5 208 · 0 / 4 550 |
| `asymmetric` | 41,32% / 41,49% | 498 / 498 | 27 / 2 709 · 21 / 2 925 |
| `recovery` | 84,82% / 83,94% | 0 / 0 | 12 / 5 148 · 15 / 4 074 |

## 3a. Start scenariusza

Reset stałej pary prowincji 1 i 3 dał 8 z 232 poprawnych map na obu regułach. Pierwsze niepowodzenie przypadało 184 razy na prowincję 1 i 40 razy na prowincję 3. Niezależny od polityki odczyt wygenerowanego terenu potwierdził przyczynę wszystkich niepowodzeń. W 219 przypadkach wymagana prowincja była w całości oceanem, w pięciu nie miała pól. Stolicy szuka się przed uruchomieniem agenta, w kolejności pól prowincji. Wyrównanie granic w generatorze zamienia całą prowincję w ocean po znalezieniu w niej pola poniżej progu oceanicznego. Audyt przyczyny zgodził się z 3480 resetami par prowincji. [Wybór stolicy](../../../core/src/world/state.rs#L500) · [Wyrównanie granic](../../../core/src/world/generation/world_builder/provinces.rs#L60) · [Pomiary](../../../target/staffing-capital/capital.json)

| Wymaganie dla dwóch osad | Stała para, 1 próba | Dobierana para, 1 próba | Stała para, do 8 prób | Dobierana para, do 8 prób |
| --- | ---: | ---: | ---: | ---: |
| Poprawny reset | 8/232 | 71/232 | 52/225 | 213/225 |
| Rozłączne legalne pola pod obóz, plantację i piekarnię w obu osadach | 6/232 | 64/232 | 38/225 | 206/225 |
| Rozłączne produktywne pola pod te trzy budynki w obu osadach | 0/232 | 8/232 | 0/225 | 57/225 |

**Dobór prowincji** odzyskuje 63 mapy na tych samych seedach. Najlepsza inna stała para daje tylko 9/232. Na 161 mapach dostępna była najwyżej jedna prowincja lądowa. **Ponawianie generowania** pozwala osiągnąć 213/225 okien przy doborze pary już w ośmiu próbach. Każde okno to osiem kolejnych seedów w tym samym skanie. Okna nakładają się. **Jawne kryterium jakości** zapewnia przestrzeń na lokalny rozruch kosztem większej liczby odrzuconych map i może wykluczyć celowo asymetryczne starty. Wyniki dotyczą obecnego położenia stolic.

## 3b. Geometria produkcji

### Pola istnieją, ale decyzja może zamknąć łańcuch

Na 1504 pełny układ był dostępny przy otwarciu, a standardowa polityka nie wypiekła chleba. Poprzedni eksperyment z ochroną rozłącznych stanowisk wykazał, że wypiek był wykonalny. Na 20188 w prowincji 1 baza w rotacji 0 oddała przewidywane pole plantacji kamieniołomowi w turze 59, a plantację postawiła na polu piekarni. Dodatkowo w przebiegu z ochroną pól zabrakło materiałów na plantację przez 499 tur. Ocena stanowisk i kolejności inwestycji należy do agenta, a wykonalność kosztowa wymaga oddzielnego pomiaru. [Ślady z poprzedniego badania](bakery-reservation-study.md#co-blokowało-rozruch)

### Brakuje miejsca albo wydajności dla całego łańcucha

Na 7 z 11 dotychczasowych map generowanych żadna osada nie miała trzech rozłącznych, produktywnych pól. W dwóch z tych siedmiu map osobno mieściła się para plantacja–piekarnia. Na wszystkich 11 mapach skrypt dostarczył 1000 zboża między neutralnymi osadami w ciągu 3–15 tur, korzystając z zapasu i trasy dostępnej na starcie. Na 20027 i 20032 wstępnie zbudowane i w pełni obsadzone specjalizacje wymieniały nowo wytworzone zboże i chleb w obu kierunkach, przy zerowych zapasach wejściowych tych dóbr i zapewnionym kapitale handlowym. Na początku tury 40 w osadzie z piekarnią pozostawało 81–84 mieszkańców z początkowych 108. To pomiar wykonalności częściowego zaopatrzenia przez rynek.

Na tych siedmiu mapach najwyższy łączny potencjał wszystkich startowych pól pod plantacje wyniósł 17 500 zboża brutto na bazie i 21 875 u kandydata na turę. To górna granica pomijająca konkurencję o stanowiska, koszty, obsadę i przewóz. Dwie osady po 108 osób potrzebowałyby odpowiednio 21 600 i około 22 731 zboża na zaspokojenie potrzeb zboża i chleba już przy zerowym podatku. Handel może przesunąć istniejącą podaż, a osiągnięcie pełnego pokrycia wymaga dodatkowego źródła albo zmiany parametrów lub zasad startu. [Pomiar handlu i geometrii](../../../target/staffing-chain/chain.json)

## 3c. Przepustowość plantacji i piekarni

Kontrolowany start ma działającą plantację i piekarnię po 25 pracowników, dojazd o mnożniku 1, podatek 10% oraz początkowo 108 mieszkańców. Bilans mierzono po rozchodzie otwarcia zboża i chleba, odpowiednio do tury 2 i 4. Podano średnie z ostatnich pięciu tur, z rzeczywistym popytem rosnącej populacji. Bieżące zboże trafia do magazynu po rozdziale zapasu z poprzedniej tury. W każdej z pięciu tur zboże netto zrównało się z łącznym zużyciem gospodarstw i piekarni. [Raport kontrolowany](../../../target/staffing-chain/chain.json) · [Kolejność tury](../../../core/src/settlement/model/turn/mod.rs)

| Reguły, trawa | Zboże brutto / netto | Zboże dla mieszkańców / potrzeba | Zboże na wypiek | Chleb brutto / netto | Chleb dla mieszkańców / potrzeba |
| --- | ---: | ---: | ---: | ---: | ---: |
| Baza | 10 000 / 9 000 | 6217,8 / 11 175 | 2782,2 | 2782,2 / 2504,6 | 2516 / 3725 |
| Kandydat | 12 500 / 11 250 | 7990,8 / 12 750 | 3259,2 | 2694,6 / 2425,6 | 2435,8 / 4250 |

Już przy stałych 108 osobach na osadę pełne pokrycie 8100 zboża i 2700 chleba wymaga około 11 100 zboża netto na bazie i 11 728 u kandydata. Różnicę daje receptura chleba 1:1 lub 52:43 i przeliczenie podatku również na produkcji chleba, czyli `8100 + 2700 × (wsad / produkt) / 0,9`. Zmierzone plony 9000 i 11 250 netto są poniżej obu progów. Na lesie plon spadł do 75% poziomu z trawy, przy pokryciu zboża 41,92% / 51,53% oraz chleba 51,25% / 53,79% dla bazy i kandydata. Do kolejnego strojenia TOML kwalifikują się plon plantacji, wydajności biomów, koszt zboża na jednostkę chleba oraz relacja tych parametrów do potrzeb mieszkańców i podatku. [Receptury](../../../buildings.toml) · [Potrzeby](../../../settlement_needs.toml) · [Kandydat](configuration.json)

## Decyzje po pomiarze

- **Agent.** Poprawka eliminuje generowanie ujemnej obsady i wynikające z niej pominięcie decyzji. Dobór rozłącznych pól i kolejności inwestycji pozostaje problemem agenta tam, gdzie pola, materiały i wydajność pozwalają na łańcuch. Przebieg 22095 pokazuje, że skutecznie wysłana decyzja może też pogorszyć alokację drewna w długim horyzoncie.
- **TOML.** Strojenie przepustowości ma uzasadnienie na osadach z działającą plantacją i piekarnią, gdzie zmierzona podaż przy pełnej obsadzie pozostaje poniżej potrzeb. Kontrolowany start odróżnia ten przypadek od problemu wyboru stanowiska.
- **Mapy lub zasady.** Dobór prowincji, próby generatora, kryterium jakości i dopuszczenie startów uzależnionych od specjalizacji to decyzje projektowe. Dwie osady na słabej mapie mogą przesyłać towary, lecz startowe pola mogą ograniczać łączną podaż poniżej potrzeb obu osad.

## Odtworzenie i weryfikacja

Uruchom w katalogu repozytorium z zachowanymi skryptami i manifestem poprzedniego badania. Dane szczegółowe z pomiarów trafiają do `target/`.

```powershell
cargo build --locked --release -p simulation_core --bin simulation_bridge
$bridge = 'target/release/simulation_bridge.exe'
$docs = 'docs/planning/game-balancing'
$starts = "$docs/bakery-study-starts.json"
python -m docs.planning.game-balancing.staffing_study --bridge $bridge --starts $starts --fresh "$docs/staffing-fresh-starts.json" --output target/staffing-study --workers 12
python -m docs.planning.game-balancing.staffing_chain_probe --bridge $bridge --starts $starts --output target/staffing-chain
New-Item -ItemType Directory -Force target/staffing-capital | Out-Null
$core = (Get-ChildItem target/release/deps/libsimulation_core-*.rlib | Sort-Object LastWriteTime -Descending | Select-Object -First 1).FullName
$rand = (Get-ChildItem target/release/deps/librand-*.rlib | Sort-Object LastWriteTime -Descending | Select-Object -First 1).FullName
rustc --edition 2024 -O -L dependency=target/release/deps --extern "simulation_core=$core" --extern "rand=$rand" "$docs/staffing_capital_terrain.rs" -o target/staffing-capital/terrain.exe
& target/staffing-capital/terrain.exe 20000 20231 | Set-Content -Encoding ascii target/staffing-capital/terrain-legacy.csv
python -m docs.planning.game-balancing.staffing_capital_probe --bridge $bridge --starts $starts --output target/staffing-capital --terrain-csv target/staffing-capital/terrain-legacy.csv
cargo test --locked -p simulation_core
$env:SIMULATION_BRIDGE = (Resolve-Path $bridge).Path
python -m unittest discover -s ml_brain/tests -q
```

Komplet 590 testów Rust i 78 testów Python przeszedł. Most release zbudował się i miał ten sam SHA-256 co w poprzednim badaniu. Sprawdzono pary pod kątem obserwacji otwarcia, obsady profili, horyzontu i koszyka. Skróty 11 zastanych plików porównawczych, skryptów i konfiguracji pozostały zgodne. Commit obejmuje poprawkę i test. Raport, nowe skrypty oraz wyniki badawcze są zapisane lokalnie obok zastanych materiałów.
