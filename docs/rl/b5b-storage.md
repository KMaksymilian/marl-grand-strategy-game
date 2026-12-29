# Kontrola magazynu i zatrudnienia w symulacji Rust

> Eksperyment historyczny na rewizji `d75fd18`. Aktualny trening opisuje [instrukcja batch](batch.md).

Przy tej samej sumie strat 18 mieszkańcy mogą zaspokoić 100% albo 0% potrzeb.
Rozstrzyga to, który materiał przepadł. Różnicę widać dopiero w następnej turze.

## Układ doświadczenia

Test tworzy w Rust osadę dziesięciu osób, która potrzebuje 10 jednostek
chleba na turę. Początkowo nie ma chleba. Testowy budynek ma jedno stanowisko.
Jeden pracownik zużywa jednostkę ziarna i wytwarza po 20 jednostek chleba
i kamienia. Jedna receptura z dwoma produktami eliminuje kolejność obsługi
budynków jako źródło różnic. Symulacja pobiera po 2 jednostki podatku,
więc do przyjęcia pozostaje po 18. Kamień nie ma zastosowania w tej osadzie.
To kontrolowana konfiguracja testowa, odrębna od scenariusza reference-trade.
Nie zmieniono reguł symulacji, nagród ani katalogu produkcyjnego.

W każdym przebiegu silnik przyjął oba polecenia i potwierdził zastosowanie
kolejności w obserwacji. W pierwszej turze zużycie chleba i szczęście
wynosiły zero. Nowa produkcja trafia do zapasów po konsumpcji. Druga
tura przebiega bez kolejnych poleceń.

## Wyniki

Pary w tabeli podają kolejno chleb i kamień. Zapas pokazuje stan po
pierwszej turze. Konsumpcja, zaspokojenie potrzeb i szczęście dotyczą drugiej.

| Warunek | Pojemność | Przyjęto | Utracono | Zapas | Konsumpcja | Potrzeby | Szczęście |
|---|---:|---:|---:|---:|---:|---:|---:|
| A. Pierwszy chleb | 37 | 18 / 18 | 0 / 0 | 18 / 18 | 10 | 100% | 100 |
| A. Pierwszy kamień | 37 | 18 / 18 | 0 / 0 | 18 / 18 | 10 | 100% | 100 |
| B/C. Pierwszy kamień, strata potrzebnego chleba | 18 | 0 / 18 | 18 / 0 | 0 / 18 | 0 | 0% | 0 |
| B/D. Pierwszy chleb, strata zbędnego kamienia | 18 | 18 / 0 | 0 / 18 | 18 / 0 | 10 | 100% | 100 |
| Brak obsady, ziarno dostępne | 37 | 0 / 0 | 0 / 0 | 0 / 0 | 0 | 0% | 0 |
| Pracownik bez ziarna | 37 | 0 / 0 | 0 / 0 | 0 / 0 | 0 | 0% | 0 |
| Pełny magazyn, pierwszy chleb | 37 | 1 / 0 | 17 / 18 | 1 / 36 | 1 | 10% | 10 |

W podstawowym wariancie dostępnych jest dziesięć osób na jedno stanowisko.
Zerowa obsada oznacza cel ustawiony na zero, a nie osadę bez ludności.
Przy braku ziarna rzeczywiste zatrudnienie wyniosło jeden, ale produkcja
wyniosła zero. W ostatnim przebiegu 36 jednostek kamienia i jedno ziarno
wypełniały magazyn. Produkcja zużyła ziarno i zwolniła jedno miejsce.
Takie rozdzielenie pokazuje, dlaczego samo zatrudnienie nie wyjaśnia
produkcji, a sama produkcja nie wyjaśnia dostępności dóbr dla mieszkańców.

## Porównanie reprezentacji

Test Pythona odbiera JSON otwarcia oraz JSON po pierwszej turze bezpośrednio
z testu Rust dla czterech pierwszych przebiegów. Tworzy lokalną domenę V3
ograniczoną do polecenia magazynowania, z pełną listą materiałów z obserwacji.
Sprawdza, że CandidatePacket buduje dokładnie tę samą kolejność, którą
zastosował Rust. Dla tej samej pojemności obie przyszłe decyzje mają
identyczny kontekst otwarcia. Dla różnych pojemności wektory stanu
różnią się. Wszystkie legalne pierwsze wybory materiału mają rozłączne
wektory akcji w M1–M4. Po pierwszej turze wektory rozróżniają obie osady
z sumą strat 18. Pole loss.Bread jest dodatnie tylko przy stracie chleba.
W tym porównaniu zmieniają się też zapas i kolejność. Izolowaną zmianę
samego rodzaju straty sprawdza [sonda reprezentacji](b5b-probe.md).

## Odtworzenie

Z katalogu głównego repozytorium uruchom oba polecenia. Drugie ponownie
wykonuje warianty magazynowe z włączonym przekazywaniem obserwacji.
Test integracyjny Pythona uruchamia się jawnie, aby standardowa kolekcja
testów Pythona nie kompilowała Rust.

~~~powershell
cargo test --offline -p simulation_core --test b5b_storage_tests -- --nocapture
python -m unittest ml_brain.tests.b5b_storage_projection
~~~

Zaliczone 2/2 testy Rust oraz 1/1 test integracyjny Pythona.
Kompilator skopiował pliki pamięci podręcznej zamiast utworzyć twarde
dowiązania i zgłosił ostrzeżenie. Oba polecenia zwróciły kod 0.
