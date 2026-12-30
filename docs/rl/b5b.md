# B.5B · Wspólny kontekst decyzji

[Raport PM](b5b-pm.md) · Wykresy lokalne (`b5b-results/index.html`) · [Sterowanie eksperymentem](b5b-run.md)

## Co wie aktor

```mermaid
flowchart TD
  R[Rust · obserwacja aktora i domena V3] --> S[DecisionState na początku kroku]
  P[CandidatePacket i DomainConfig] --> S
  S --> V[context.provide · wersja 1]
  V --> J[JEV Choice]
  V --> L[OpenAI Responses]
  V --> T[ContextEncoder · stan i akcje]
  T --> A[ART wspólny lub partycjonowany]
  A --> I[Legalny indeks]
  J --> I
  L --> I
  I --> P
  P --> F[Gotowy pakiet]
  F --> E[Rust · rozliczenie tury]
  E --> W[Nagroda i następna obserwacja]
  W --> B[Zamrożone cele TD]
  B --> A
```

Wszystkie drogi zaczynają się od oddzielnych obserwacji aktorów. Python otrzymuje przez most JSON także legalne domeny. Kursor buduje pakiet na tej samej obserwacji otwierającej turę. Kolejne kroki zmieniają historię, rezerwacje i dopuszczalne opcje. Symulacja może odrzucić legalnie zbudowane polecenie przy rozliczeniu. [Audyt Rust](b5b-rust.md) opisuje granice widoczności. Zmiany produkcyjne dotyczą wyłącznie Pythona.

| Tor przed B.5B | Co przechodziło z obserwacji do modelu | Po włączeniu nowego trybu |
|---|---|---|
| JEV | Zależnie od strategii pełny widok aktora albo overview, details, katalog i skompresowane tabele. Adaptacyjny dobór danych zależał od pola. | contextual-v1 korzysta z provide dla każdego niewymuszonego wyboru. |
| OpenAI | DecisionCodec przygotowywał prompt i schemat odpowiedzi pakietowej. Model widział dane aktora i domeny przed rozpoczęciem sekwencji. | ContextualOpenAI otrzymuje ten sam dokument JSON co JEV przed kodowaniem transportowym. |
| TD Compact | Stały zestaw cech obserwacji, zapasy, potrzeby, braki, budżet, historia i skróty kandydatów. Brak rozbicia strat i bieżącej kolejności. Detailed agregował straty. | M1–4 kodują dodatkowe przepływy. M2–4 wyłączają niepotrzebne pola. |
| ReferenceNationAgent i ReferenceSettlementAgent | Reguły wprost na obserwacji i domenie aktora. | Bez zmian. Ustalona polityka pozostałych aktorów. |
| Inne modele pakietowe i dotychczasowe tryby JEV | Własny kontrakt agenta, bez gwarancji tego samego zakresu co TD. | Zachowane. Nie były ramionami eksperymentu. |

Wspólnym wejściem jest [provide](../../ml_brain/policies/context.py). Zwraca nazwane cechy, rolę, etap, wybrane pola, historię, budżet i listę rekordów (indeks, wartość, cechy). Wykorzystuje istniejący CatalogCache, overview dla otwarcia, details dla legalnych lokalizacji i funkcje dynamic z kodera sekwencyjnego. Nie ma dostępu do nagrody, wyników bieżącej tury ani obiektów świata. last_turn dotyczy tury zakończonej. Jawne identyfikatory w tekście służą wyborowi opcji. Wektor TD traci część szczegółów historii, nie koduje numeru pola, kompresuje słowniki do bitów i stosuje stały porządek cech. Dostęp do tego samego źródła nie gwarantuje identycznej zdolności rozróżniania. [Transport, limity i atrapy](b5b-text.md).

## Mapa decyzji

We wszystkich wierszach model dostaje etap, komendę, historię i liczbę pozostałych poleceń. Kod numeryczny przechowuje dwie pozycje historii i rekurencyjny skrót nadmiaru. Parametry procentowe i strategie są opcjonalnymi projekcjami. Pełny spis syntetycznych przypadków obejmuje 27 poleceń i 30 nazw parametrów w [teście](https://github.com/KMaksymilian/marl-grand-strategy/blob/d75fd18830f80b3d0bd0d6c06ac7d307f36a87ae/ml_brain/tests/test_b5b_context.py). Nie wszystkie występują w każdym scenariuszu.

| Komenda | Parametry | Grupa, przesłanka wyboru i ograniczenia |
|---|---|---|
| Każda, w tym stop i clear_market_offers | type | command. Populacja lub jej wskaźniki, szczęście, zaspokojenie, przepływy, pojemność, zatrudnienie, liczba projektów, aktywnych budynków, miejsc i rynków, złoto. Pozwala porównać obszary interwencji bez listy wszystkich pól. |
| construct, upgrade | building_type, przy ulepszeniu także building_id | construction. Zapasy, potrzeby, siła robocza, istniejące projekty, koszt, niedobór materiałów, receptury, czas i limit obsady. Pozwala rozpoznać produkty i bariery budowy. |
| construct | site | site. Typ, wymaganie wybrzeża, możliwość budowy, wysokość, wilgotność, wybrzeże, złoże i dostępna wydajność biomu w akcji. W M2–4 bez stanu magazynu. Współrzędne i przyszły koszt trasy nie zasilają TD. |
| demolish, cancel_project | building_id, project_id | construction. Cechy budynku albo suma pozostałych materiałów. Ten sam koszt może ukrywać inne skutki projektu. |
| set_building_workers | building_id, workers lub productivity_percent | workers. Obsada, limit, zamówiona praca, wykorzystanie siły roboczej, wydajność, surowce i produkty. Po wskazaniu budynku zostają materiały jego receptur. |
| set_building_recipe | building_id, recipe_id | recipe. Obecna receptura, wejścia, niedobór produktu i stan pracy. Przy wielu materiałach koder zachowuje sumę, flagę niedoboru i pierwszy rodzaj w kolejności leksykograficznej. |
| set_storage_order | resource, more lub storage_strategy | storage. Pojemność, zapełnienie, przepełnienie, priorytet, zapasy, potrzeby, straty, produkcja, zużycie i oczekujące zasoby według materiału. Bieżące polecenie nie antycypuje wyniku dostawy. |
| publish_market_offers, order_caravan | receiver_id dla karawany, resource, side, units, price_per_unit, more | trade. Złoto, rynki, trasy, ładowność, sloty, poprzednie rezerwacje i odbiory. Po wyborze materiału zawęża zapasy i potrzeby, wiąże historyczną ofertę z odbiorcą. Przed tym wyborem różne rynki mogą mieć ten sam kod. |
| set_tax_rate, enact_decree, revoke_decree | rate_bits lub rate_percent, decree | other. Państwo zachowuje skrót Compact skarbu, podatków, osad, zapasów i dekretów, gdyż decyzje mają skutki w całym kraju. |
| subsidize | settlement_id, gold, resource, amount, more | other. Budżet po rezerwacjach, ludność, złoto i przestrzeń odbiorcy pomagają ocenić wykonalność. |
| declare_war, declare_embargo, lift_embargo, break_trade_agreement, break_alliance, propose_treaty, respond_to_proposal | target lub proposer, treaty, accept | other. Obraz państwa, zmęczenie wojną, rodzaj i odpowiedź traktatowa. Brakuje pełnych cech relacji celu, różne cele wojny mogą się zlewać. |
| recruit_units, disband_army, merge_armies, split_army, move_army | settlement_id, unit, units, army_id, into, unit_index, more, province_id | other. Koszt utrzymania, garnizon i zagrożenie wskazanej osady, typ jednostki i wielkość. Brak pełnego opisu taktycznego każdej armii i prowincji. |

Państwo ma osobną rolę i schemat. Nie ma wglądu w indywidualne bilanse produkcji osad. B.5B trenuje osadę, a pokrycie nazw etapów państwa nie potwierdza jakości jego polityki.

## Reprezentacja i uczenie

| Wariant | Stan | Akcja | Różnica |
|---|---:|---:|---|
| M0 compact | 188 | 46 | Koder referencyjny i jego dotychczasowy skrót schematu |
| M1 enriched | 520 | 102 | Compact z dodatkowymi cechami stanu i kandydatów |
| M2 contextual | 332 | 102 | Stałe pozycje z zerami dla grup pominiętych w aktualnym zadaniu |
| M3 relative | 332 | 102 | Ilorazy w wybranych polach gospodarczych |
| M4 partitioned | 332 | 102 | Jak M3 z ośmioma osobnymi bankami, lokalnie 324 pola po zdjęciu prefiksu |

Wymiary dotyczą osady przed kodowaniem dopełniającym. Liczby bezwzględne korzystają z log1p(x)/log1p(2^64−1). M3 i M4 stosują x/(x+y), z wynikiem 0 dla dwóch zer. Równość dodatnich ilości daje 0,5. Pokrycie 20/50 i 200/500 koduje się jako 2/7. Dodatkowe pola opisują dostępność map, dodatnią pojemność, przepełnienie i dodatni popyt. Brak klucza w dostępnej rzadkiej mapie oznacza zero. Nie wszystkie progi są zachowane. Gdy zapas wynosi zero, każda dodatnia strata tego materiału daje 1. Konkretne wartości bezwzględne pozostają m.in. dla akcji, wybranego zasobu i kosztów. Maskowanie zerami ogranicza informację, ale nie zmniejsza macierzy. Stałe pola zmieniają udział różnic w średnim dopasowaniu ART, więc ten sam próg nie ma identycznego znaczenia we wszystkich wariantach.

Kandydat otrzymuje wektor na podstawie legalnej wartości dołączonej do już wybranych pól. Ocena dotyczy pary stan–akcja. Pozycja zwycięzcy wraca przez valid_indices, również przy dziurach w domenie. Remis wygrywa pierwsza opcja, z wyjątkiem eksploracji. [Sonda kolizji](b5b-probe.md) opisuje ryzyko tej reguły.

M4 wybiera bank na podstawie prefiksu one-hot. Wszystkie banki mają wspólną konfigurację i osobne kategorie. Pojedynczy model nadrzędny obsługuje RNG, epsilon, liczniki globalne i kolejność tworzenia kategorii. Macierze float64 rosną geometrycznie od 64 wierszy. Konstruktor zakłada też indeks nadrzędny, a lokalne prototypy są odtwarzane z lustra na CPU. To zwiększa koszt pamięci, zwłaszcza dla wielu kopii. Granica vigilance uruchamia pełne wyszukanie referencyjne również bez rankingu. Sam remis aktywacji nie wymaga odrzucenia odległych od progu poprawnych kategorii.

W ścieżce command → construction → site → command każdy krok zachowuje własny stan. ONE_STEP_TD liczy r + γ max Q następnego kroku w jego banku. TURN_RETURN współdzieli cel ostatniej krawędzi środowiska. Wszystkie cele pakietu są zamrożone przed aktualizacjami. Wymuszone wybory są składane z poprzednią krawędzią, błędy pomijane, bez następnego stanu znika bootstrap. Scale(100) mapuje zwrot na 0,5 + zwrot/200. Aktualizacja to Q + α(cel − Q)(1 − Q) w skali modelu. Zmiana banku nie resetuje eksploracji. Trening ma α=0,5, γ tury 0,99, γ wewnętrzne 1, epsilon 0,2 → 0,02 w 1000 decyzji. Nie zmieniano nagrody.

Manifest zawiera profil, schemat i jego skrót, dziedziny, konfigurację, seedy i sumy kontrolne. Kod projekcji wchodzi do skrótu, dlatego zmiany pliku mogą unieważnić wznowienie. M4 zapisuje układ banków, prototypy z prefiksem, RNG i liczniki. RESUME wymaga zgodności całego kontraktu. Jawny import fine-tune odczytuje dane na hoście i tworzy nowy harmonogram na wybranym urządzeniu. EVAL działa na kopii z epsilon równym zero. [Porównanie pełnych modeli i restart](b5b-verification.md).

## Podstawy i granice wnioskowania

[Dietterich, 1999](https://papers.nips.cc/paper_files/paper/1999/hash/e5a4d6bf330f23a8707bb0d6001dfbe8-Abstract.html) analizuje warunki abstrakcji zależnej od podzadania w MAXQ. Tu etap parametru wyznacza ręczną maskę, bez hierarchicznego rozkładu wartości MAXQ. [Li, Walsh i Littman, 2006](https://thomasjwalsh.net/pub/aima06Towards.pdf) rozróżniają m.in. zachowanie modelu przejść, wartości i polityki. [Abel, Hershkowitz i Littman, 2016](https://proceedings.mlr.press/v48/abel16.html) badają granice strat dla przybliżonych abstrakcji. Nie znamy optymalnej funkcji wartości ani granic błędu tej projekcji. Częściowa obserwowalność, inni aktorzy i zmienne zbiory legalnych opcji uniemożliwiają proste przeniesienie tych gwarancji.

[Carpenter, Grossberg i Rosen, 1991](https://sites.bu.edu/steveg/files/2016/06/CarGroRos1991NNFuzzyART.pdf) opisują Fuzzy ART i kodowanie dopełniające. [Tan, Lu i Xiao, 2008](https://pubmed.ncbi.nlm.nih.gov/18269955/) łączą wielokanałowe kategorie Fusion ART z uczeniem TD. Podział na banki według kursora, dobór miar względnych, reprezentacja ofert i wspólna historia pakietu są decyzjami projektu. Kontrolujemy je przez pary obserwacji, testy efektów w Rust, sparowane treningi i zamrożone decyzje. Większa liczba trafień ART sama nie dowodzi zachowania właściwej polityki.
