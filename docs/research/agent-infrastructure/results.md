# Infrastruktura decyzji agentów · wyniki pilotażu

13 grudnia 2026 · [Metoda i komendy](methodology.md) · [Decyzje projektowe](research-to-design.md) · [Hipotezy](hypotheses.md) · [Literatura](literature-review.md) · [BibTeX](references.bib)

Lokalne archiwum pomiarów z 13 grudnia 2026 to `.local/experiments/agent-infrastructure/pilot/pilot.json`. Git nie przechowuje tego pliku.

**Najważniejszy wynik.** Na 81 tych samych obserwacjach konfiguracja domyślna Jeva ograniczyła żądania z 550 do 409 (−25,6%) i objętość ich treści o 79,9% względem A. Wszystkie wartości parametrów nadal były dostępne. Siatka dziewięciu punktów obniżyła liczbę żądań do 307 (−44,2%), kosztem wykluczenia części wartości. Nie uruchomiono płatnej inferencji. **Cel redukcji tokenów o 70% pozostaje niezweryfikowany**, podobnie jak wpływ na strategię prawdziwego modelu.

## Audyt bazowy

W `develop` 49a08a2 istniały już kontrakt V3, warunkowe domeny, STOP, walidacja, rejestr wyników, warstwa RL i wykonanie jednego kroku Rust dla całej tury. Brakowało Jeva. W `feature/jev-demo` 9eb89fb każde pytanie otwierało połączenie HTTPS, pełna obserwacja wracała przy każdym wyborze typu akcji, a awaria późniejszego żądania mogła wyzerować wiedzę o wcześniejszym zużyciu. Wykonanie oryginalnego klienta tej gałęzi na tych samych migawkach z podstawionym transportem dało 550 żądań, 5 369 522 bajty stanu oraz 6 696 286 bajtów treści. Kontrola A ma nieco krótsze opisy podatków. Skrót decyzji w obu przypadkach zaczyna się od `a661d40da47dd10f`.

Dla osady 0 w otwarciu smoke oraz evaluation uzyskano **12 344 znaki**, w tym 10 320 znaków katalogu (83,6%). Wcześniejsze 12 342 i 10 338 nie odtworzyły się dokładnie. W turach 3 i 5 evaluation obserwacja osiągnęła 13 075 znaków. W continental początkowe obserwacje 20 osad miały 18 133–19 603 znaki, a w turze 75 od 19 032 do 20 810. Katalog miał wciąż 10 320 znaków.

| Widok osady 0 w turze 0, znaki JSON lub tekstu | Evaluation | Continental |
|---|---:|---:|
| Pełny | 12 344 | 18 587 |
| Dynamiczny bez katalogu | 2 006 | 8 249 |
| Skrót wyboru typu | 417 | 512 |
| Skrót w formacie klucz=wartość | 387 | 482 |
| Macierze numeryczne zapisane jako JSON | 2 667 | 4 749 |
| Samo terytorium, JSON obiektów | 787 | 5 666 |
| To samo terytorium, kolumny i wiersze | 451 | 3 012 |
| To samo terytorium, TSV | 421 | 2 908 |

## Powtórzenie zapisanych stanów

Każdy wiersz obejmuje 81 decyzji w pięciu migawkach. Czasy dotyczą lokalnego odtworzenia. Kolumna połączeń zlicza otwarcia w symulatorze HTTP. Skrót decyzji był taki sam dla każdego wariantu.

| Wariant | Żądania | Pytania | Połączenia | Stan, B | Treść, B | p50 / p95, ms |
|---|---:|---:|---:|---:|---:|---:|
| A · kontrola | 550 | 550 | 550 | 5 369 522 | 6 629 000 | 3,839 / 4,939 |
| B · skrót | 550 | 550 | 550 | 1 332 714 | 2 028 824 | 3,462 / 3,643 |
| C · skrót i katalog | 550 | 550 | 550 | 1 332 714 | 2 028 824 | 3,194 / 3,401 |
| D · siatka | 431 | 431 | 431 | 5 347 269 | 6 392 258 | 3,886 / 6,023 |
| E · grupowanie | 542 | 630 | 542 | 5 284 150 | 6 560 132 | 3,962 / 6,506 |
| F · adaptacja | 409 | 409 | 409 | 4 006 465 | 5 070 895 | 2,877 / 3,187 |
| G · pula | 550 | 550 | 1 | 5 369 522 | 6 629 000 | 3,743 / 4,117 |
| I · łącznie | 307 | 307 | 1 | 716 624 | 1 089 332 | 2,437 / 2,650 |
| I-exact · pełna domena | 409 | 409 | 1 | 735 698 | 1 334 540 | 2,576 / 4,067 |
| I-sequential | 431 | 431 | 1 | 1 310 461 | 1 792 082 | 3,772 / 4,729 |
| I-full | 307 | 307 | 1 | 3 987 391 | 4 825 687 | 3,425 / 4,489 |
| I-cold | 307 | 307 | 1 | 716 624 | 1 089 332 | 3,651 / 4,578 |
| I-close | 307 | 307 | 307 | 716 624 | 1 089 332 | 2,509 / 3,756 |

Wariant C miał 63 trafienia na 64 obserwacje osad. Warianty B i C przesłały tyle samo danych. E zaoszczędził osiem żądań, ale dodał 80 pytań. Dlatego zwykły tryb adaptacyjny ogranicza spekulację do ośmiu rodziców. W pilotażu wcześniejszy limit 24 przy siatce dawał 303 żądania i 391 pytań. Zmiana na 8 podniosła liczbę żądań o cztery, a zmniejszyła liczbę pytań o 84. To strojenie na zbiorze pilotażowym. Dalsza ocena wymaga niezależnych map.

## H · pełne rozgrywki z symulowanym opóźnieniem

| Mapa i opóźnienie żądania | Wykonawcy | Tury/s = kroki/s | Tura p50 / p95, ms | Aktor p50 / p95, ms |
|---|---:|---:|---:|---:|
| Evaluation, 10 ms | 1 | 8,05 | 122,39 / 124,76 | 43,35 / 45,04 |
| Evaluation, 10 ms | 4 | 19,17 | 50,87 / 51,68 | 44,55 / 47,64 |
| Continental, 2 ms | 1 | 3,24 | 277,48 / 396,15 | 7,81 / 13,37 |
| Continental, 2 ms | 4 | 5,62 | 157,70 / 234,19 | 39,08 / 103,41 |

Równoległy pomiar aktora zawiera oczekiwanie od zgłoszenia całej grupy. Sekwencyjny rozpoczyna się przy wywołaniu aktora. Czas całej tury jest wspólną podstawą porównania. W obu parach identyczne były bajty wszystkich kroków, stan końcowy i liczby rozstrzygnięć. Nie wystąpiły timeouty ani błędy aktorów.

- Evaluation trwało 6 tur. Na 18 decyzji przypadły 64 żądania, zastosowano 18 poleceń, odrzucono 0. Pozostały jedno państwo i dwie osady, populacja 167, skarb 3, bez zmian właściciela. Osobny przebieg z tracemalloc dał 1 672 633 i 1 722 605 bajtów szczytu alokacji Pythona w kolejności 1 i 4 wykonawców.
- Continental trwało 100 tur. Na 2500 decyzji przypadło 6120 żądań, zastosowano 1380 poleceń, odrzucono 0. Na końcu było pięć państw i dwadzieścia osad, populacja 1300, suma skarbców 0, bez zmian właściciela. Skrypt nie próbował prowadzić skutecznej polityki gospodarczej. Osobny test CLI obejmuje odrzucenie karawany przez Rust, awarię dostawcy i replay.

## Koszty mostu, katalogu i dziennika

Początkowy stan continental miał 512 503 bajty po ponownym kodowaniu, w tym 206 400 bajtów katalogów i 124 914 bajtów V3. W próbie po optymalizacji mediany kodowania, wczytania i walidacji stanu wynosiły odpowiednio 6,88, 8,39 i 6,08 ms. Kodowanie pustego żądania kroku trwało 23,7 µs. Dla osady 0 kopia obserwacji trwała 870 µs, a utworzenie pakietu i pierwszej domeny 473 µs. Mediana pustego kroku wyniosła 92,86 ms. Obejmuje wiele etapów, więc nie przypisujemy jej całej Rustowi.

Zimny katalog i trafienie zajęły 578 i 150 µs, kodowanie numeryczne 1078 i 207 µs. Usunięcie rekurencyjnego kopiowania całej odpowiedzi przed serializacją skróciło medianę trwałego zapisu wyniku z 115,34 do 38,88 ms na continental (7 próbek), a na evaluation z 4,09 do 3,43 ms (5 próbek). Zachowano synchronizację dysku i kanoniczny skrót. Sześć kontrolnych stanów miało zgodne skróty. Przebiegi wykonano osobno i przy zmiennym obciążeniu hosta.

## Ocena hipotez i gotowość

| Hipoteza | Ocena na podstawie pilotażu |
|---|---|
| H1 | Mniejszy rozmiar danych potwierdzony. Tokeny i równoważność jakości pozostają do zbadania. |
| H2 | Obsłużono ponad miliard wartości podatku przez zakresy bez ich materializacji. Dla obsady dwóch budynków przetestowano pięć legalnych par zamiast sześciu kombinacji. Brakuje ogólnej krzywej skalowania kosztu. |
| H3 | Liczba żądań spadła, lecz lokalne p95 wzrosło w E. Brak podstaw, by uznać szerokie grupowanie za lepsze dla każdego zadania. |
| H4 | Tryb F ograniczył liczbę żądań bez siatki. Zgodność skryptu nie ustala jakości wyborów Jeva. |
| H5 | Obie pary gier wspierają hipotezę przy symulowanym I/O i stałych odpowiedziach. Nie ustalono wyniku pod limitami usługi. |
| H6 | Potwierdzono ponowne użycie połączenia w teście oraz mniejszy koszt ciepłego kodowania. Nie zmierzono oszczędności rzeczywistego TLS. |

**Gotowość RL.** Można rozpocząć prototypowanie selektora na zamaskowanych głowicach. `MaskedAgent.decide_with_trace` i `replay_trace` odtwarzają wybory w obrębie jednej decyzji. Macierze obejmują aktora, zasoby, miejsca, budynki, osady i projekty typów budynku. Liczności używają skalowania ze znakiem przez log1p względem maksimum u64, flagi i ułamki pozostają bez zmian. Identyfikatory są oddzielone od cech. Przed treningiem potrzebne będą m.in. pełniejsze cechy wojskowe i dyplomatyczne, trwałe zapisy śladów polityki oraz testy stabilności długich przebiegów. Treningu, nagrody i architektury sieci nie implementowano.

Weryfikacja obejmowała 126 testów Python z mostem Rust i kontrolę zmian Git. Wyniki dotyczą pilotażu offline. Kod obsługi modeli i [konfigurację](../../planning/ml-brains/cli.md) można testować bez uruchamiania płatnego eksperymentu.
