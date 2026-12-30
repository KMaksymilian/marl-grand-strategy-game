# Stage II · Przestrzeń decyzji `discrete-v1`

[Konfiguracja CLI](../../planning/ml-brains/cli.md) · [Metoda](stage-2-methodology.md) · [Wyniki](stage-2-results.md) · [Projekt bazowy](research-to-design.md)

## Kto wybiera i kto wykonuje

Kontrolą jest [PR #83](https://github.com/KMaksymilian/marl-grand-strategy-game/pull/83), commit `8b85cce`. Brak `space` i `bins` zachowuje pełny wybór V3. Starsze eksperymenty mogą nadal ustawiać `bins`. Nowy wariant wymaga V3 oraz jawnego [PolicySpace](../../../ml_brain/policies/space.py). Ustawienia Jeva zawierają rozwinięte wartości przełączników i wersję. W eksperymentach RL należy zapisać ten sam zestaw razem z konfiguracją polityki.

```text
PR #83
Rust V3 → CandidatePacket → opcjonalne bins → Jev lub selektor numeryczny
        ← standardowe komendy ← kolejne wybory parametrów

Stage II
Rust V3 → CandidatePacket → PolicyPacket
                             ├─ poziomy liczbowe i warunki finansowania
                             ├─ pojedyncze oferty i profile magazynowania
                             └─ ranking pól budowy
                          → domena warunkowa → Jev lub selektor numeryczny
Rust V3 ← standardowe komendy ← CandidatePacket ← wybór w domenie
```

[PolicyPacket](../../../ml_brain/policies/discretization.py) korzysta z otwarcia jednego aktora. Po wyborze typu następują parametry i zapis kompletnej komendy. Pakiet aktualizuje rezerwacje i proponuje kolejny typ aż do świadomego `stop` lub osiągnięcia limitu. Jedna dopuszczalna wartość wystarcza do automatycznego przejścia. Dotyczy to również samotnego `stop`. Każdy przypisany aktor nadal decyduje w każdej turze. Przy 25 aktorach i 100 turach pułap wynosi 2500 decyzji oraz 12 500 komend.

Lista `ordered_commands` opisuje zamierzenia. Wszystkie trafiają razem do jednego kroku Rust. Silnik rozstrzyga konflikty i faktyczne finansowanie. Przykładowo publikacja i późniejsze czyszczenie rynku w tym samym pakiecie mogą przejść przez domeny otwarcia, po czym Rust odrzuci drugą zmianę rynku z powodu konfliktu. Dziennik i replay nadal używają konkretnych komend V3.

## Poziomy i maski

| Parametr | Poziomy przed maskowaniem | Podstawa |
| --- | --- | --- |
| `set_building_workers.workers` | 0, 20, 40, 60, 80, 100% | Maksymalna obsada danego budynku |
| `set_tax_rate.rate_bits` | 0, 10, 20, 30, 40, 50% | Stawka bezpośrednia 0,0 do 0,5 |
| `recruit_units.units` | 10, 20, 40, 60, 80, 100% | Dostępna rekrutacja w wybranej osadzie dla danego typu |
| `subsidize.gold` | 0, 10, 20, 40, 60, 80, 100% | Pozostały skarbiec ograniczony przez V3 |
| `subsidize.amount` | 10, 20, 40, 60, 80, 100% | Pozostały zapas danego materiału państwa |
| `units` sprzedaży w ofercie lub karawanie | 10, 20, 40, 60, 80, 100% | Mniejsza z dostępnego zapasu i limitu wolumenu |
| `units` kupna w ofercie lub karawanie | 10, 20, 40, 60, 80, 100% | Limit wolumenu ograniczony przez środki przy najniższej dopuszczalnej cenie |
| `price_per_unit` | 1, 2, 3, 5, 8, 13, 20, 32, 50, 80, 100 | Złoto za jednostkę, po wyborze wolumenu |

Dla maksimum M i poziomu p stosujemy `(M*p + 50) // 100`. Gdy zero jest zabronione, dodatni poziom daje co najmniej 1. Przecinamy wyniki z domeną i ograniczeniami. Pierwszy indeks zachowuje wartość po zbiegu kilku poziomów. Na przykład dla rekrutacji 5 jednostek wyniki to 1, 1, 2, 3, 4, 5. Maska to `[1,0,1,1,1,1]`, a indeks 2 nadal oznacza 40%. Identyfikatory, cechy logiczne, nazwy materiałów, receptury i indeksy pól zachowują własne domeny.

- Budynek o 50 miejscach daje 0, 10, 20, 30, 40 i 50 pracowników. Przy 15 wolnych osobach i zerowej bieżącej obsadzie dostępne są 0 i 10. Wcześniejsze zmiany obsady i rozbiórki wpływają na oszacowanie wolnej siły roboczej. Wydajność oblicza silnik.
- V3 udostępnia bity binary32 dla zakresu od 0 do 1 oraz osobne ujemne zero. Używamy dodatniego zera i kodujemy każdą stawkę raz do binary32. Przykładowo 30% daje `0x3e99999a`, a w komendzie `{"type":"set_tax_rate","rate":0.30000001192092896}`. Siatka usuwa m.in. 15% i wszystkie stawki powyżej 50%. Jev może wybrać stawkę jednym pytaniem.
- Rekrutacja odejmuje wcześniejsze wybory od maksimum danego typu i od największego widocznego limitu w osadzie. To przybliżenie wspólnej puli. Domeny nie ujawniają pełnego kosztu wyposażenia każdej jednostki. Przy łączeniu typów i subsydiów ostateczną dostępność sprawdza Rust.
- Dotacja bez złota wymaga materiału. V3 uwzględnia dostępne miejsce odbiorcy i zwroty przy wyznaczaniu stanu następnej dotacji. Kwota 10% z 25 jednostek materiału daje 3.

## Handel i skala cen

**Obserwacja lokalna.** W [continental-training](../../../scenarios/continental-training.toml) przy seedzie 2026 osada 0 otwierała grę z 5000 złota. Po jednym kroku bez komend przychód 10 000 i podatek 1000 dały saldo 14 000, a skarbiec państwa 0 osiągnął 4000. Osada zużyła po 1000 jednostek drewna i chleba. Otwarcie przewidywało dwie karawany, 400 jednostek ładunku, cztery pozycje ofert i 800 jednostek w ofertach. [Katalog budynków](../../../buildings.toml) przewiduje dla plantacji koszt 2000 drewna i bazową produkcję 5000 zboża na turę przy pełnej obsadzie. Budowa kosztuje materiały, więc ten koszt sam nie wyznacza kursu złota.

**Decyzja projektowa.** Dla początkowych 5000 złota i 400 jednostek próg finansowania wynosi 12,5 złota za sztukę. Cena silnika jest całkowita. Przy cenie 100 wystarczy środków na 50 jednostek. Poziomy 8 i 13 leżą po obu stronach pierwszego progu. Przy saldzie 14 000 próg pełnego ładunku wynosi 35, między 32 a 50. Wspólna skala zachowuje gęste wybory blisko 1 oraz drogie małe zlecenia. Ceną uproszczenia jest m.in. brak darmowej wymiany, ceny 12 i premii powyżej 100. Dane otwarcia nie wystarczają do kalibracji osobnych rynków materiałów. To hipoteza do sprawdzenia na zawartych transakcjach.

Przy zakupie 4 jednostek i 20 złota pozostają ceny 1, 2, 3 i 5. Limit kupna oznacza maksimum płatności, limit sprzedaży oznacza minimum akceptowanego wpływu. Rezerwujemy środki i materiały na wcześniej wybrane karawany. Przy wyznaczaniu budżetu karawan uwzględniamy także oferty mieszczące się w limitach rynku. Pierwsza zmiana rynku w pakiecie zastępuje otwarcie w tym oszacowaniu. Przyszłe wpływy z handlu i nieznane dotacje mogą sprawić, że ostrożna maska wykluczy wykonalny zakup.

`publish_market_offers` zastępuje zestaw jedną pozycją. Do usuwania ofert służy wyłącznie komenda `clear_market_offers`. Karawany pozostają osobnymi komendami aż do limitu miejsc, ładunku lub pakietu. Każda lista automatycznie wykonuje `add` i `done`. Dla 100 dostępnych jednostek drewna, celu 2 i co najmniej 100 miejsc ładunku wybór sprzedaży 40% po minimum 5 daje

```json
{"type":"order_caravan","receiver_id":2,"offers":[{"resource":"Wood","side":"sell","units":40,"price_per_unit":5}]}
```

Jedna oferta ogranicza jednoczesne poszukiwanie kilku towarów. Dwie różne przesyłki wymagają dwóch miejsc i dwóch komend. Pełny V3 nadal obsługuje oferty wielopozycyjne.

[Planer Jeva](../../../ml_brain/strategies/jev_plan.py) sprawdza na kopiach pakietu pary odbiorca–materiał, materiał–strona oraz ilość–cena. Ogranicza liczbę par handlowych do 64 i wspólny rozmiar stanu oraz pytań przed opakowaniem do 24 000 bajtów. Przy czasie do 10 ms pomija planowanie. Dla par porównuje rozmiary wejścia przy założeniu równomiernego wyboru rodzica, powtórzenia stanu i około 4 bajtów na token. Przy ostatnim dozwolonym żądaniu priorytet ma zmieszczenie dwóch wyborów w jednym wywołaniu. Pozostaje tryb sekwencyjny. Mniej wywołań może mimo to oznaczać więcej tokenów.

## Magazyn

[Profile](../../../ml_brain/policies/profiles.py) w kolejności indeksów korzystają z listy materiałów V3 zgodnej z [katalogiem](../../../resources.toml). Klucze sortowania są malejące, a remisy zachowują kolejność katalogu.

| Profil | Priorytet |
| --- | --- |
| `default` | Kolejność katalogu |
| `food_first` | Grain, Cattle, Fish, Dates, Bread, Meat, SmokedFish i DateSyrup przed pozostałymi |
| `population_first` | Potrzeby mieszkańców na turę |
| `construction_first` | Suma pozostałych kosztów projektów, następnie liczba typów budynków wymagających materiału |
| `industry_first` | Suma wejść aktywnych receptur, następnie liczba receptur z danym wejściem |
| `military_first` | FortificationComponents, potem Bronze, Planks, Tools, Cattle i Steel w kolejności katalogowej |
| `scarcity_first` | Dodatnia część sumy potrzeb mieszkańców i kosztów trwających projektów po odjęciu zapasu |
| `balanced` | Naprzemiennie potrzeby ludności, budowa i produkcja, z pominięciem powtórzeń, potem reszta katalogu |

V3 nie przekazuje pełnych kategorii ani [katalogu jednostek](../../../units.toml). Grupy żywności i wyposażenia są stałymi wskazówkami dla znanych nazw. Nowe materiały nadal wystąpią w każdej permutacji. `Labour` jest wykluczone. Identyczne kolejności zachowują pierwszy profil. Dla małego katalogu `[Wood, Grain, Bread]` wybór `food_first` daje `{"type":"set_storage_order","order":["Grain","Bread","Wood"]}`. W rzeczywistej grze wysyłamy pełną listę. Jev pyta najwyżej o typ i profil. Wynik obowiązuje zgodnie z regułami magazynu do kolejnej zmiany. Profil dynamiczny przelicza się wyłącznie przy wydaniu komendy.

## Budowa, widoczność i RL

Dla `construct → building_type → site` wybieramy z legalnych pól do K najlepszych według `biome_efficiencies` wybranego typu, domyślnie osiem. V3 rozstrzyga dopuszczalność terenu, złóż i wybrzeża. Python odwzorowuje [Biome::determine](../../../core/src/world/terrain/biome.rs) z wysokości i wilgotności. Zmiana tej tabeli w Rust wymaga kontroli zgodności. Brak oceny oznacza zero, remisy rozstrzyga rosnący indeks pola. Przy wielu remisach część równorzędnych miejsc znika, co ogranicza możliwość zachowania terenu dla innej budowy. Punktacja nie prognozuje końcowej produktywności. Planer rezygnuje z łączenia typów z polami, jeśli łącznie wymagałoby to pokazania ponad K różnych miejsc. `top_k=None` w Pythonie zachowuje pełną domenę.

[Widok Jeva](../../../ml_brain/encoding/observations.py) zachowuje podział na skrót otwarcia i szczegóły bieżącej decyzji. Tabele współdzielą nagłówki, także dla współrzędnych. Pola opcjonalne zachowujemy w `extras`. Rzadkie mapy materiałów pozostają mapami, jeśli tabela byłaby większa. W tabeli `null` oznacza brak wpisu. Zapas minus potrzeby jednej tury, bilans produkcji i konsumpcji poprzedniej tury, poprzednie rezerwacje handlu oraz materiały oczekujące są osobnymi wielkościami. Historia rynku zawiera turę obserwacji. Po wskazaniu partnera lub materiału widok szczegółowy może już pomijać alternatywne rynki i towary. Wcześniejsze komendy pozostają w kolejności z oznaczeniem `commands_pending`, więc koszt kontekstu rośnie z długością pakietu.

[MaskedAgent i NumericActionSpace.choose_packet](../../../ml_brain/policies/rl.py) przyjmują `space=PolicySpace()`. Przy wyborze z pełnego wektora ocen trzeba zachować szerokość `Head.width` oraz maskę `valid_indices`. `Head.local_index` przekłada indeks polityki na pozycję w `stage.options`. Dla poziomów procentowych `stage.levels` opisuje wszystkie indeksy, również zablokowane. Dla miejsc budowy wartość opcji jest rzeczywistym indeksem w `territory`, który można powiązać z wierszem macierzy pól przez `ids`. Pozycja w rankingu zmienia się z budynkiem i historią pakietu. Ślad `MaskedAgent` obejmuje także wymuszone etapy. Do `replay_trace` przekazujemy tę samą konfigurację i obserwację.

[Przegląd literatury](literature-review.md) i [bibliografia](references.bib) opisują analogię do drzew decyzji warunkowych (R01), maskowanie w uczeniu polityki (R04), odrębne reprezentacje obserwacji (R03) i motywację selektywnego doboru kontekstu (R06a/b). Progi, profile, ceny oraz ocena przydatności par są decyzjami projektu. Test dekodera nie mierzy jakości uczenia ani skuteczności strategii prawdziwego Jeva.
