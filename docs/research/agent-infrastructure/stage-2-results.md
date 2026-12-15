# Etap II · wyniki offline i zakres zmian

13 grudnia 2026 · [Projekt, poziomy i przykłady](stage-2-design.md) · [Metoda i komendy](stage-2-methodology.md) · [Przewodnik CLI](../../planning/ml-brains/cli.md)

Lokalne archiwum pomiarów z 13 grudnia 2026 to `.local/experiments/agent-infrastructure/stage-2/stage-2-data.json`. Git nie przechowuje tego pliku.

**W pakiecie pięciu komend liczba symulowanych żądań spadła o 80,29%, a ich łączna objętość o 83,32%.** Silnik wykonał jednak o 663 polecenia mniej. Oszczędności zależą od rozkładu akcji, zwłaszcza częstego wyboru magazynu. Nie uruchomiono płatnej inferencji ani treningu. Jakość decyzji Jeva pozostaje nieznana.

## Pełne rozgrywki

W każdym z 39 epizodów Rust rozstrzygnął 100 tur dla 20 osad i 5 państw. Wszystkie 2500 pakietów w każdej próbie osiągnęło cel skryptu. Poniżej sumy dla pakietów mieszanych. Kolumna USD przedstawia symulację kosztu przy umownych stawkach opisanych niżej.

| Cel | Wariant | Komendy | Wykonane | Odrzucone | Żądania | Pytania | Bajty żądań | USD |
|---:|---|---:|---:|---:|---:|---:|---:|---:|
| 1 | A | 2500 | 2500 | 0 | 35 797 | 35 797 | 63 155 862 | 18,54 |
| 1 | I | 2500 | 2500 | 0 | 10 646 | 11 638 | 16 287 437 | 4,96 |
| 3 | A | 7500 | 5752 | 1748 | 112 604 | 112 604 | 215 143 910 | 62,46 |
| 3 | I | 7500 | 5549 | 1951 | 25 495 | 27 635 | 42 730 823 | 12,83 |
| 5 | A | 12 500 | 7294 | 5206 | 193 483 | 193 483 | 401 906 046 | 115,40 |
| 5 | B | 12 500 | 6631 | 5869 | 140 555 | 142 835 | 282 897 176 | 81,73 |
| 5 | C | 12 500 | 6631 | 5869 | 129 350 | 131 630 | 259 300 746 | 74,98 |
| 5 | D | 12 500 | 6631 | 5869 | 118 434 | 120 714 | 241 046 484 | 69,58 |
| 5 | E | 12 500 | 6631 | 5869 | 117 904 | 120 184 | 240 435 301 | 69,38 |
| 5 | F | 12 500 | 6631 | 5869 | 38 128 | 40 408 | 69 952 441 | 20,68 |
| 5 | G | 12 500 | 6631 | 5869 | 38 128 | 40 408 | 68 447 066 | 20,30 |
| 5 | H | 12 500 | 6631 | 5869 | 38 128 | 40 408 | 68 186 699 | 20,24 |
| 5 | I | 12 500 | 6631 | 5869 | 38 128 | 40 408 | 67 035 963 | 19,95 |

W próbie po pięć komend etap F oszczędził 79 776 żądań względem E. To dokładnie 24 na każdą z 3324 zmian kolejności magazynowania. Łączenie parametrów handlowych E względem D oszczędziło tylko 530 żądań i 611 183 bajty. Sumaryczny czas przygotowania wzrósł z 18,05 do 25,21 s. Na tych danych warto sprawdzić, czy koszt obliczania par zwraca się przy rzeczywistym opóźnieniu sieci. Kompresja i ranking ograniczyły objętość przy niezmienionej liczbie wywołań.

### Role w pakiecie pięciu komend

| Rola | Wariant | Wykonane / odrzucone | Żądania / komendę | Bajty stanu | Suma rozmiarów domen | Automatyczne | Przygotowanie | Szczyt próbki B |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Osady | A | 5556 / 4444 | 17,60 | 215 060 072 | 24 893 636 366 822 | 41,98% | 23,23 s | 226 397 |
| Osady | I | 5556 / 4444 | 3,31 | 39 772 682 | 380 811 | 13,57% | 17,89 s | 173 269 |
| Państwa | A | 1738 / 762 | 7,00 | 8 452 142 | 1 344 613 895 583 | 16,56% | 2,00 s | 108 722 |
| Państwa | I | 1075 / 1425 | 2,00 | 2 531 264 | 33 937 | 9,43% | 0,87 s | 38 858 |

A obejmuje ogromne leniwe zakresy liczb. Usunięcie etapów listy zmniejsza też mianownik odsetka przejść automatycznych. Pełne obserwacje aktorów zajęły 56 547 543 B w A i 56 550 335 B w I. Oszczędność dotyczy głównie powtarzanych widoków wysyłanych do modelu.

**Odrzucenia.** W A państwa zgłosiły 1238 dotacji i 1262 zmiany podatku. W I było to odpowiednio 575 i 1925. Skrypt wybierający pierwszą kwotę częściej zużywa skarbiec przy siatce procentowej. Gdy zabraknie dotacji, skrypt ponawia zmianę podatku. Po pierwszej udanej zmianie Rust odrzuca kolejną w tej samej decyzji. Analogiczne konflikty dotyczą publikacji i czyszczenia rynku. Możliwość złożenia poprawnej komendy w V3 nie gwarantuje jej zastosowania. Nie należy przenosić wyniku na politykę, która wcześniej wybiera STOP.

### Obciążenia specjalistyczne przy celu pięciu

Każdy wiersz obejmuje wyłącznie badaną rolę. W obu wariantach pozostałe role też decydowały. Pokazujemy pomiary A → I.

| Próba | Żądania | Bajty żądań | Wykonane | Koszt umowny USD |
|---|---:|---:|---:|---:|
| Budowa, osady | 11 740 → 11 740 | 23 209 111 → 21 519 017 | 2708 → 2708 | 6,84 → 6,41 |
| Obsada, osady | 30 000 → 20 100 | 50 245 515 → 35 602 722 | 2080 → 2080 | 15,02 → 13,57 |
| Handel, osady | 150 000 → 40 688 | 277 568 894 → 61 733 967 | 2688 → 2688 | 81,00 → 18,69 |
| Magazyn, osady | 260 000 → 20 000 | 645 759 400 → 40 646 450 | 2000 → 2000 | 181,39 → 11,81 |
| Podatek, państwa | 20 000 → 5000 | 43 204 000 → 4 603 750 | 500 → 500 | 12,38 → 1,55 |
| Subsydia, państwa | 15 000 → 5000 | 21 727 975 → 5 171 140 | 2480 → 1040 | 6,58 → 1,85 |

Dostępność komend ogranicza interpretację. Próba budowy wykorzystała 880 pól, a potem skrypt przeszedł do czyszczenia ofert. W próbie obsady złożono 9900 zmian pracowników, w mieszanej ani jednej. Przy obsadzie liczba pytań wzrosła z 30 000 do 69 600 mimo spadku liczby żądań. Skrypt specjalistyczny może wielokrotnie wybierać ten sam cel.

## Wspólne otwarcia i utracone możliwości

Na 81 tych samych obserwacjach i 405 propozycjach liczba żądań spadła z 5330 do 1309 (75,44%), a bajty z 10 620 474 do 2 322 095 (78,14%). Wyniki wszystkich wariantów znajdują się w sekcji `snapshots` pliku danych. Nie przypisujemy tym propozycjom statusu wykonania.

- Dla 42 pól osady 0 próba [formatów](../../../ml_brain/tests/test_compression.py) dała 5666 B dla obiektów JSON, 2937 B dla wektorów kolumnowych, 2907 B dla TSV z komórkami JSON i 2209 B dla wierszy ze wspólnymi nagłówkami. Jest to porównanie bajtów.
- W otwarciu osady 0 osiem profili dało siedem różnych permutacji. Przy braku niedoboru `scarcity_first` pokrył się z `default`. Zamiast pełnej permutacji agent może wskazać najwyżej osiem priorytetów. Traci możliwość ręcznego ustalenia dowolnej pary sąsiadujących materiałów.
- Maksymalna liczba przedstawianych pól spadła z 50 do 8. Test na 48 legalnych polach zachował 8 z 10 najlepszych przy remisie. Pominięte pola mogą mieć zalety niewidoczne w przybliżeniu biomu.
- Przy 50 miejscach pracy znika np. obsada 15. Podatek 15% i stawki powyżej 50% są niedostępne. Limit kupna 4 trzeba zastąpić 3 lub 5, co może uniemożliwić dopasowanie lub zwiększyć rezerwację. Jednoczesna sprzedaż drewna i zakup kamienia w tej samej ofercie znika. Testy kontrolne zachowują oba materiały w pełnym V3.
- W przebiegach nie napotkano pustej domeny ani błędu dekodowania. Testy sprawdziły izolację aktorów, maskowanie niedostępnych prefiksów, stabilne indeksy RL, ponowne odtworzenie śladu i trwałość priorytetów. Nie stanowi to wyczerpującego dowodu dla wszystkich konfiguracji katalogu i stanów.

## Estymacja i granice wnioskowania

Przy pięciu komendach na aktora wariant I daje około 16,76 mln tokenów wejścia i 0,64 mln wyjścia przy przeliczniku 4 B/token. Dla niezależnych stawek za milion koszt można oszacować jako **16,76 × stawka wejścia + 0,64 × stawka wyjścia**. Przy przykładowych 1 i 5 USD to 19,95 USD wobec 115,40 USD w A. Koszt umowny próby handlowej osad spadł o 76,92%. Wszystkie trzy progi procentowe zostały przekroczone w symulacji według [metody](stage-2-methodology.md). Nie potwierdzono żadnego progu kosztowego w rozliczeniu dostawcy.

**Pozostaje do zbadania** rzeczywista tokenizacja, opóźnienia, błędy odpowiedzi i jakość strategii Jeva. Wymaga to osobnej zgody na płatne próby. Nie mierzono jakości wytrenowanej polityki RL, długoterminowej wartości pominiętych decyzji ani zmian płynności rynku w wielu niezależnych światach. Trening wykracza poza ten etap. Jedna mapa i skrypt jednoelementowych ofert nie pozwalają ocenić tych efektów. Nie zmieniano silnika Rust, zasad magazynowania, aktywacji agentów ani limitu pięciu komend.

## Weryfikacja i pliki

Przeszły 162 testy Pythona z mostem Rust release, w tym odtworzenie czterech tur z zapisaną konfiguracją `discrete-v1` i bez wywoływania dostawcy podczas replayu. Stary benchmark A odtworzył 550 żądań i prefiks skrótu `a661d40da47dd10f`. Porównanie jednego i czterech wykonawców ze sztucznym opóźnieniem 0 ms dało identyczne kroki i 18 wykonanych komend.

| Obszar | Pliki względem `8b85cce` |
|---|---|
| Konfiguracja i Jev | `ml_brain/__main__.py`, `ml_brain/backends/jev.py`, `ml_brain/backends/jev_plan.py` |
| Polityki w `ml_brain/policies/` | `space.py`, `discretization.py`, `profiles.py`, `candidates.py`, `numeric.py`, `rl.py`, `observations.py` |
| Pomiary w `ml_brain/scripts/` | `actor_benchmark.py`, `decision_benchmark.py`, `episode_usage.py` |
| Testy w `ml_brain/tests/` | `test_brains_jev_demo.py`, `test_episode_usage.py`, `test_compression.py`, `test_discretization.py`, `test_policy_rl.py`, `test_profiles.py`, `test_stage_two_benchmark.py`, `test_stage_two_jev.py` |
| Dokumentacja | `docs/planning/ml-brains/cli.md` oraz w `docs/research/agent-infrastructure/` pliki `research-to-design.md`, `stage-2-design.md`, `stage-2-methodology.md`, `stage-2-results.md` |
