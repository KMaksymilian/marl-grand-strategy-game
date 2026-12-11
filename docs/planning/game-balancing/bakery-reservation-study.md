# Rezerwacja pól a rozruch gospodarki

**Decyzja. Rezerwacja pozostaje eksperymentem.** Na niezależnych seedach oba warianty obniżyły średnie pokrycie koszyka, w trzech parach dały gorszy wynik i nie zwiększyły liczby osad wypiekających w każdej z ostatnich 100 tur. Zachowano standardową politykę, reguły domeny, konfiguracje, wagi i zastaną diagnostykę.

## Protokół zapisany przed uruchomieniem epizodów

Punktem odniesienia jest `acd23c3` na `feature/game-balancing`. Próba diagnostyczna obejmuje znane seedy 1504, 1511 i 1592. Do próby niezależnej trafia pierwszych osiem seedów z zakresu 20000–21999, dla których reset powiedzie się na obu zestawach reguł i utworzy dwie osady oraz dwa państwa. Kolejność jest rosnąca. Sprawdzenie resetu nie uruchamia polityki i nie selekcjonuje pól ani jakości gospodarki. Dalsza obserwacja obejmuje oba zestawy reguł, obie rotacje i wszystkie trzy warianty na każdym zakwalifikowanym seedzie.

Warunkiem wdrożenia jest dodatnia średnia sparowana zmiana pokrycia stałego koszyka i wzrost liczby osad ze zbiorem i wypiekiem we wszystkich ostatnich 100 turach w próbie niezależnej. Sprawdzamy minimum pokrycia, najgorszy niedobór i produkcję drewna na najsłabszych startach oraz regresję par na czterech mapach autorskich. Starty bez miejsca dla pełnego łańcucha w osadzie zachowujemy w głównym porównaniu i opisujemy także oddzielnie.

## Zbiory i jednostka porównania

[Manifest](bakery-study-starts.json) zamknięto po samych resetach. W skanie 20000–20231 udało się uruchomić 8 z 232 map. Na obu zestawach reguł te same 224 resety zwróciły `NoCapitalSite`, w tym 184 dla prowincji 1 i 40 dla prowincji 3. Wniosek o polityce dotyczy map, na których generator zdołał założyć obie osady. Przy ponownym skanowaniu `reserve_starts` z `investment_experiment.py` wywołuje się dla `range(20000, 22000)`, a następnie dla zakresu od `end + 1` do 22000. Każde wywołanie rezerwuje cztery poprawne resety.

Jedna konfiguracja to mapa i seed świata, zestaw reguł, seed i obsada polityk po rotacji oraz 500 tur. Trzy epizody z konfiguracji dają dwie pary względem bieżącej polityki. W obrębie konfiguracji porównanie wymaga zgodności obserwacji otwarcia, obsady, horyzontu i mianownika koszyka. Próba autorska zachowuje seedy i obsadę z `authored_cases`. Kandydat jest kopią reguł z nałożonymi zapisanymi nadpisaniami.

Macierz ukończono w 84 konfiguracjach, 168 parach z bieżącą polityką i 252 epizodach. Diagnoza obejmuje 12 konfiguracji i 24 pary, próba niezależna 32 konfiguracje i 64 pary, kontrola autorska 40 konfiguracji i 80 par. Osiem niezależnych map to osiem obserwacji geometrii. Rotacje i zestawy reguł stanowią powtórzenia tej samej mapy. Dodatkowe 12 epizodów pierwotnego skryptu służy wyłącznie odtworzeniu 1504. [Diagnoza](bakery-study-diagnosis.tsv) · [Próba niezależna](bakery-study-holdout.tsv) · [Kontrola autorska](bakery-study-authored.tsv)

Rezerwacje zakłada się na podstawie zaakceptowanego w pierwszej turze zlecenia obozu drwali albo produktywnego obozu istniejącego na starcie. Z pozostałych pól wybieramy rozłączne stanowiska brakujących zakładów, maksymalizując wydajność plantacji, a przy remisie piekarni. Dany wariant wyłącza jedno albo oba pola z rozważań obcych projektów. Właściwy zakład może dostać inne pole, jeśli wybierze je standardowa ocena. Pierwszeństwo obozu, ranking projektów, rezerwa materiałów i obsada pochodzą z bieżącej polityki.

Pokrycie stałego koszyka utrzymuje popyt z otwarcia epizodu. Niedobór koszyka oznacza pokrycie poniżej 50% w osadzie. Eksport zapisuje także pokrycie popytu na poszczególne dobra obserwowanego na początku każdej tury i najdłuższy ciąg tur z pokryciem tego dobra poniżej 100%. Zdarzenia takie jak straty bojowe mogą zmienić ludność już po obserwacji, przed alokacją. Produkcję po rozchodzie otwarcia liczymy od następnej tury po wykorzystaniu początkowej ilości danego dobra na potrzeby domowe, przemysł i projekty. To umowny rozchód FIFO. Produkcja netto odejmuje podatek produkcyjny. Oddzielny licznik wypieku odcina początkowy zapas zboża. Ostatnie 100 tur to tury 401–500. Produkcja obu dóbr w tej samej turze wskazuje ciągłość zbioru i wypieku.

## Odtworzenie seeda 1504

Pierwotny skrypt badawczy odtworzył zapisane wyniki koszyka po zaokrągleniu we wszystkich 12 epizodach po 500 tur. Most przyjął każdą wysłaną komendę. [Pierwsze badanie rezerwacji](bakery-reservation-1504.md)

| Reguły | Rotacja | Bieżąca | Pole piekarni | Oba pola | Tury wypieku przy obu polach, prow. 1 / 3 | Najdłuższy niedobór przy obu polach |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Baza | 0 | 29,98% | 23,63% | 34,97% | 385 / 395 | 400 |
| Baza | 1 | 29,98% | 23,63% | 34,66% | 381 / 396 | 389 |
| Kandydat | 0 | 31,61% | 23,63% | 35,96% | 390 / 405 | 154 |
| Kandydat | 1 | 31,61% | 23,63% | 35,47% | 395 / 394 | 88 |

Wypiek w bieżącej polityce i przy ochronie samej piekarni wyniósł zero. Przy ochronie samej piekarni glinianka zajęła ostatnie produktywne pole plantacji. Przy ochronie obu pól wciąż nie uzyskano lokalnego zbioru i wypieku nieprzerwanie przez ostatnie 100 tur.

Na 1511 w obu osadach brakuje stanowisk dla pełnego łańcucha. Żaden wariant nie rozpoczął wypieku. Na 1592 w bazie ochrona obu pól umożliwiła ciągły zbiór i wypiek w drugiej osadzie. Kandydat miał ciągły zbiór i wypiek w obu osadach już przy bieżącej polityce. Para żywnościowa może działać także w osadzie, w której na starcie nie mieści się dodatkowo produktywny obóz drwali.

## Próba niezależna po 500 turach

Każdy wiersz obejmuje 16 epizodów i 32 osady. „Ciągły zbiór i wypiek” liczy osady produkujące oba dobra w każdej z tur 401–500. Oba warianty miały w próbie niezależnej takie same wyniki koszyka. Na bazie poprawiły go w dwóch parach i pogorszyły w dwóch, a u kandydata pogorszyły w jednej. Pozostałe 27 par każdego wariantu dało identyczny koszyk. Minimum pozostało na poziomie 12,49%, a najdłuższy niedobór trwał 494 tury. Największe spadki sparowane wyniosły 6,19 p.p. na bazie i 6,06 p.p. u kandydata.

| Reguły | Polityka | Średni koszyk | Średnia / min. populacja końcowa epizodu | Ciągły zbiór i wypiek | Tury wypieku po rozchodzie zboża | Odrzucone / wysłane do mostu | Decyzje odrzucone przed mostem |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Baza | Bieżąca | 22,75% | 200,69 / 148 | 1 | 661 | 0/30 192 | 3 |
| Baza | Pole piekarni | 22,24% | 197,00 / 148 | 1 | 878 | 0/31 500 | 11 |
| Baza | Oba pola | 22,24% | 197,00 / 148 | 1 | 878 | 0/32 064 | 29 |
| Kandydat | Bieżąca | 22,47% | 217,88 / 148 | 1 | 700 | 0/23 057 | 2 |
| Kandydat | Pole piekarni | 22,09% | 214,88 / 148 | 1 | 508 | 0/21 680 | 331 |
| Kandydat | Oba pola | 22,09% | 214,88 / 148 | 1 | 508 | 0/21 680 | 331 |

W kolumnie pokrycia podano procent stałego koszyka według dobra w kolejności drewno, zboże, chleb, piwo. W kolumnach produkcji kolejność to drewno, zboże, chleb. Wartości produkcji są sumą po osadach i epizodach, w milionach jednostek silnika. Eksport zawiera ilości całkowite, rzeczywiste pokrycie popytu obserwowanego na początku tury i długość niedoboru dla każdego dobra.

| Reguły | Polityka | Pokrycie dobra, % | Produkcja netto po rozchodzie otwarcia, mln | Produkcja brutto w ostatnich 100 turach, mln |
| --- | --- | ---: | ---: | ---: |
| Baza | Bieżąca | 75,68 / 11,48 / 2,55 / 1,30 | 27,022 / 15,933 / 0,738 | 5,563 / 3,789 / 0,156 |
| Baza | Pole piekarni | 75,33 / 8,71 / 3,62 / 1,30 | 26,693 / 12,604 / 1,193 | 5,458 / 2,855 / 0,270 |
| Baza | Oba pola | 75,33 / 8,71 / 3,62 / 1,30 | 26,664 / 12,604 / 1,193 | 5,458 / 2,855 / 0,270 |
| Kandydat | Bieżąca | 57,93 / 27,74 / 2,91 / 1,29 | 20,894 / 40,256 / 0,887 | 4,294 / 9,034 / 0,182 |
| Kandydat | Pole piekarni | 56,49 / 27,75 / 2,82 / 1,29 | 20,447 / 40,174 / 0,853 | 4,187 / 9,025 / 0,173 |
| Kandydat | Oba pola | 56,49 / 27,75 / 2,82 / 1,29 | 20,447 / 40,174 / 0,853 | 4,187 / 9,025 / 0,173 |

## Starty z ograniczoną geometrią

Na żadnej z ośmiu map nie dało się na otwarciu wskazać produktywnych, rozłącznych stanowisk obozu, plantacji i piekarni w obu osadach. Rozkład na każdym zestawie reguł i w każdej rotacji był taki sam.

| Stanowiska na otwarciu | Mapy z 0 / 1 / 2 osadami spełniającymi warunek | Seedy i prowincje |
| --- | ---: | --- |
| Legalne pola pod trzy budynki | 0 / 2 / 6 | Wyjątki to prowincja 1 na 20165 i prowincja 3 na 20207 |
| Produktywne pola pod plantację i piekarnię przed wyborem obozu | 4 / 4 / 0 | 20032 prow. 3, 20178 prow. 1, 20188 prow. 1, 20207 prow. 1 |
| Produktywne pola pod trzy budynki | 6 / 2 / 0 | 20188 i 20207, w obu prow. 1 |
| Para po zachowaniu pola pierwszego obozu | 6 / 2 / 0 | 20188 i 20207, w obu prow. 1 |

Na sześciu mapach bez produktywnego układu trzech budynków w którejkolwiek osadzie wszystkie 24 konfiguracje na obu zestawach i rotacjach dały identyczne wyniki we wszystkich wariantach. Nie wyprodukowano tam chleba. Na 20178 i 20201 każda polityka zakończyła z koszykiem 12,49%. Na 20188 i 20207, gdzie można było chronić pola w jednej osadzie, oba warianty dały po dwie poprawy, trzy pogorszenia i trzy remisy. Jedyną mapą z ciągłym wypiekiem pozostała 20207 w rotacji 1, po jednej osadzie na każdy zestaw reguł.

## Co blokowało rozruch

- **Pola i koszt inwestycji.** Na 20188 w bazie, w rotacji 0, kamieniołom wapienia zajął planowane pole plantacji w turze 59. Bieżąca polityka zleciła plantację na stanowisku planowanej piekarni, zbierała od tury 139 i utraciła ostatnie produktywne pole piekarni. Przy ochronie obu pól w prowincji 1 stan magazynu był niższy od samego kosztu budowy plantacji przez 499 tur. Piekarnia pozostała bez wsadu w rozumieniu filtra polityki przez 498 tur. Ochrona stanowiska nie przywróciła zboża ani wypieku. U kandydata oba ograniczenia wystąpiły także w bieżącej polityce.
- **Wsad i przydział pracowników.** Na 20207 na bazie, w rotacji 0, w prowincji 1 bieżąca piekarnia zaczęła piec w turze 30. Po jej powstaniu odnotowano 122 tury bez wypieku i bez żądanej obsady oraz 154 tury bez wypieku mimo obsady, z zerowym raportowanym zużyciem zboża przez przemysł. Ochrona obu pól skróciła te liczniki do 25 i 34. W ostatnich 100 turach dała 50 wspólnych tur zbioru i wypieku wobec zera. Liczniki stanu opisują współwystępowanie zdarzeń i mogą obejmować turę ukończenia budynku, po fazie produkcji.
- **Błąd decyzji przy obsadzie.** Na tym samym 20207 u kandydata w rotacji 0 oba warianty wywołały po 329 odrzuconych decyzji osady z nieprawidłowym `set_building_workers`. Bieżąca polityka miała zero. W prowincji 1 końcowa populacja spadła z 98 do 49, a produkcja drewna brutto z 1 121 232 do 670 408. Wynik koszyka epizodu spadł z 24,25% do 18,19%. Te przebiegi mierzą skutek rezerwacji przy istniejącym błędzie agenta. Ocena skutku po poprawce obsady wymaga ponownego porównania.

## Kontrola map autorskich

Obie rezerwacje dały identyczne wyniki jak bieżąca polityka we wszystkich 40 konfiguracjach, czyli 80 parach. Zgodne były m.in. pokrycie poszczególnych dóbr, produkcja, populacja i odrzucenia. Bieżące wyniki odtworzyły pozycje `exact` z poprzedniego badania. Kolumny podają kolejno wyniki bazy i kandydata. [Poprzednia kontrola](commute-authored-pairs.csv)

| Mapa | Średni koszyk | Maks. niedobór w turach | Odrzucone / wysłane |
| --- | ---: | ---: | ---: |
| `development` | 86,16% / 85,38% | 0 / 0 | 0/3792 · 0/3904 |
| `shortage` | 97,09% / 95,69% | 1 / 1 | 0/5208 · 0/4550 |
| `asymmetric` | 41,32% / 41,49% | 498 / 498 | 27/2709 · 21/2925 |
| `recovery` | 84,82% / 83,94% | 0 / 0 | 12/5148 · 15/4074 |

## Zakres ograniczeń silnika i reguł

- `NoCapitalSite` powstaje przy szukaniu lądowego stanowiska stolicy we wskazanej prowincji, jeszcze przed uruchomieniem agenta. Do decyzji projektowej pozostaje dobór startowych prowincji, ponawianie generowania albo wymaganie odpowiedniej jakości otoczenia stolicy. W tym badaniu reset odsiewa wyłącznie mapy bez startu, a pomiar geometrii produkcyjnej dotyczy działających map. [Wybór stolicy](../../../core/src/world/state.rs#L500)
- Na bazowych regułach przy 108 mieszkańcach i pełnej wydajności jedna plantacja daje 10 000 jednostek zboża brutto na turę. Gospodarstwa potrzebują 8100 zboża i 2700 chleba. Przy przeliczniku 1:1 pełne pokrycie wymaga co najmniej 10 800 zboża już przy zerowym podatku. U zapisanego kandydata, przy założonej stawce 10%, plantacja dostarcza 11 250 zboża netto. Po uwzględnieniu opodatkowania chleba i receptury 52:43 potrzeba około 11 728. To podstawa strojenia relacji wydajności, receptur, potrzeb i podatku dla rozmieszczonego i obsadzonego łańcucha bez dopłat i importu. [Receptury](../../../buildings.toml) · [Potrzeby](../../../settlement_needs.toml) · [Nadpisania](configuration.json)
- Silnik dzieli dostępny wsad między gospodarstwa, projekty i zakłady przed dodaniem bieżącej produkcji do magazynu. Raport pokazuje łączne wykorzystanie zboża przez przemysł. Kilka zakładów w tej samej osadzie ogranicza możliwość przypisania go piekarni. Próg 100 mieszkańców przełącza zestaw potrzeb. Spadek populacji może więc zredukować popyt odczytywany przez agenta i zatrzymać przydzielanie pracowników mimo późniejszego powrotu zapasów. [Kolejność tury](../../../core/src/settlement/model/turn/mod.rs) · [Alokacja](../../../core/src/economy/allocation.rs) · [Obsada](../../../ml_brain/balancing/policies.py)
- Niezależny seed 20188 ujawnił błąd agenta. W 93. turze rotacji 1 na bazowych regułach pierwsza glinianka obniżyła pozostały planowany popyt na glinę z 3 do −69. Obliczenie obsady drugiej glinianki zleciło `workers: -1`. Walidator odrzucił całą decyzję, łącznie z ofertami handlowymi, przed wysłaniem do mostu. Pomiar zachowuje standardowe pominięcie decyzji w takiej turze i zlicza osobno decyzje odrzucone przez walidator oraz komendy odrzucone przez most. Ograniczenie liczby pracowników do nieujemnych wartości należy do poprawki agenta. [Obsada](../../../ml_brain/balancing/policies.py#L256) · [Walidacja](../../../ml_brain/policies/codec.py#L80) · [Obsługa tury](../../../ml_brain/orchestrator.py#L279)

## Odtworzenie

Polecenia PowerShell uruchamiane z katalogu repozytorium:

```powershell
cargo build --locked --release -p simulation_core --bin simulation_bridge
$bridge = 'target/release/simulation_bridge.exe'
$starts = 'docs/planning/game-balancing/bakery-study-starts.json'
$out = 'target/bakery-study'
python -m docs.planning.game-balancing.bakery_reservation --bridge $bridge --output 'target/bakery-replay/1504.json' --modes baseline reserve reserve-chain
foreach ($cohort in @('diagnosis', 'holdout', 'authored')) {
    python -m docs.planning.game-balancing.bakery_study --bridge $bridge --starts $starts --output $out --cohort $cohort --workers 8
    if ($LASTEXITCODE) { throw "Badanie $cohort zakończyło się błędem" }
    Import-Csv -LiteralPath "$out/$cohort.csv" |
        Export-Csv -LiteralPath "docs/planning/game-balancing/bakery-study-$cohort.tsv" -Delimiter "`t" -UseQuotes AsNeeded
}
cargo test --locked -p simulation_core
cargo build --locked -p simulation_core --bin simulation_bridge
$env:SIMULATION_BRIDGE = (Resolve-Path $bridge).Path
python -m unittest discover -s ml_brain/tests -q
```

Skrypt zapisuje CSV i szczegółowy JSON dla każdego zbioru. Dołączone tabele TSV zawierają te same pola co CSV. JSON zawiera również skróty scenariusza, reguł, mostu i implementacji, pierwsze zdarzenia diagnostyczne, zlecenia budowy oraz próbki decyzji odrzuconych przed wysłaniem. Gotowe konfiguracje z tej samej wersji wejść można wznowić z `runs/` w katalogu wyjściowym.

## Weryfikacja

Przeszło 590 testów Rust, 77 testów Python z mostem release oraz kompilacja obu nowych skryptów Python. Sprawdzono kompletność rotacji, zgodność obserwacji i rezerwowanego stanowiska obozu w obrębie konfiguracji, zgodność eksportów CSV z JSON, równoważność dwunastu odtworzeń 1504 z nowym skryptem oraz zgodność kontroli autorskich z `exact`. Trzy zastane pliki diagnostyczne i zapisany `configuration.json` zachowały początkowe skróty SHA-256. `HEAD` pozostał na `acd23c3`.
