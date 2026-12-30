# Rozkłady dopasowań ART

Diagnostyka działa po zapisaniu modeli. Nie włącza trace w treningu,
nie zapisuje do katalogu eksperymentu i nie wybiera nowych progów.
W PowerShell, z katalogu repozytorium i po wykonaniu etapu C, uruchom

```powershell
$env:SIMULATION_BRIDGE = 'target/release/simulation_bridge.exe'
$env:PYTHONPATH = '.local/gpu'
python -m ml_brain.scripts.b5b_matches target/b5b2/C --csv docs/rl/b5b-results/matches.csv
```

Skrypt przyjmuje również ścieżkę pojedynczego treningu zamiast całego
etapu. Sprawdza integralność checkpointu, zgodność planu, schematu
i scenariusza. Zakres obejmuje reference-trade z osadą 0 i 16 koszykami.

## Dwie populacje zapytań

- `eval` zawiera wyłącznie dobrowolne decyzje wybrane przy ponownym
  wykonaniu walidacji o indeksie 0 na końcowym modelu w trybie EVAL.
  Skrypt sprawdza liczbę decyzji, zwrot zdyskontowany i seed pozostałych
  agentów względem zapisanej EVAL. Nie zakłada równości śladów na tej
  podstawie. Pomija konteksty, których polityka nie odwiedziła.
- `opening` obejmuje wszystkie indeksy, także wymuszone, z pierwszych
  głowic dla par kontekst–parametr na ośmiu ścieżkach z b5b_probe.
  Używa stanu początkowego tej samej walidacji. Porównanie pomiędzy
  progami na tej próbie oddziela dopasowania od różnic trajektorii.
  Jedno otwarcie nie pozwala ocenić transferu na inne scenariusze.

Skrypt sprawdza niezmienność liczników i RNG. Wywołuje inspect_action
z rzeczywistego modelu. W M4 uwzględnia to routing do banku, pominięcie
prefiksu w dopasowaniu i globalne identyfikatory zwycięzców.

## Odczyt CSV

Każdy wiersz opisuje jeden trening, próbę i kontekst. `seed` oznacza
seed treningowy, `validation` seed środowiska, `rho` vigilance stanu.
Model raportuje `hits` trafień na `queries` zapytań. `active` to liczba
różnych zwycięzców, a `top_hits` to liczba trafień najczęstszego.
Kwantyle p10, p50 i p90 kanału stanu oraz akcji wyznaczono metodą
najbliższej rangi, tylko dla zwycięzców. Brak wartości oznacza zero
trafień. Rozkład warunkowy trzeba interpretować wraz z pokryciem.

`multi_state` zlicza zwycięzców dopasowanych do kilku różnych wektorów
stanu, a `multi_option` zwycięzców wspólnych dla różnych par parametr
i surowa opcja. Częste współdzielenie może odzwierciedlać sensowny
transfer albo nadmierną agregację. W szczególności odmienne indeksy pól
mogą być równoważne dla bieżącej receptury.

Dla otwarcia w kontekstach polecenia i magazynu skrypt dodatkowo tworzy
syntetyczne pary. Dwa egzemplarze tej samej głowicy i opcji różnią się
stratą 12 Bread albo 12 Stone w podstawionym raporcie. To sprawdzian
wrażliwości reprezentacji, bez tezy o osiągalności tych stanów.
`pairs` podaje liczbę par, `equal_state` liczbę identycznych wektorów
stanu, `both_hit` liczbę par z trafieniami po obu stronach, a
`same_winner` liczbę takich par ze wspólnym zwycięzcą. Podwójne
niedopasowanie nie potwierdza rozróżnienia przez ART. Trafienie do
jednej kategorii pomimo różnicy wejść wskazuje ryzyko pominięcia
informacji. O szkodzie dla gospodarki można mówić dopiero po porównaniu
skutków w symulacji.

## Sprawdzenie na krótkiej serii A

Dla M4 przy ρ = 0,999, seedzie 42 i dwóch epizodach po trzy tury,
diagnostyka CUDA i Python dała te same 10 wierszy poza nazwą próby.
Przy ponownym wykonaniu EVAL żaden z 12 wybranych indeksów nie miał
dopasowania. W otwarciu z 147 indeksów trafiły dwa w kontekście
polecenia. W 37 parach strat wektory różniły się, lecz żadna para nie
miała obustronnego trafienia. Ten krótki pomiar nie rozstrzyga kwestii
nadmiernej agregacji.

## Przesiew C na CUDA

Pełne wyniki (`b5b-results/matches.csv`) zawierają 178 wierszy. Sumy poniżej łączą zapytania trzech modeli na progu. Są miarą aktywności ważoną liczbą zapytań. Długie sekwencje magazynowania mają duży udział w kolumnie EVAL.

| ρ stanu | Wybrane w EVAL, trafienia / próby | Otwarcie, trafienia / próby | Wspólny zwycięzca / pary z dwoma trafieniami |
|---:|---:|---:|---:|
| 0,999 | 72/126 | 57/441 | brak podwójnych trafień |
| 0,990 | 362/568 | 171/441 | 41/41 |
| 0,975 | 481/1502 | 183/441 | 70/70 |
| 0,950 | 898/1690 | 282/441 | 67/67 |
| 0,900 | 2113/2588 | 268/441 | 106/106 |
| 0,850 | 2172/2588 | 267/441 | 106/106 |

W każdym zestawie 111 par zamiana utraconego chleba na kamień zmieniła wektor we wszystkich parach. Gdy oba warianty znajdowały kategorię, zawsze była ona wspólna. Koder zachował różnicę, ale próg i wcześniejsze doświadczenia nie wystarczyły, żeby przełożyć ją na inny wybór kategorii. To syntetyczny kontrast, bez oceny optymalnej akcji. Rzeczywisty wpływ kolejności na konsumpcję badano oddzielnie w [kontroli magazynu](b5b-storage.md).

Dla seeda treningowego 43 przy progach 0,900 i 0,850 polityka w 25 turach EVAL wybierała 38 ulepszeń i 37 anulowań projektu. Po 25 turach miała 131 zamiast 450 złota. Powtórka 0,900 (`b5b-results/loop.csv`) potwierdziła zastosowanie wszystkich 75 poleceń, a pominięcie każdego z nich osobno zmieniało lokalną obserwację po danej turze. Tylko dla jednego pominięcia zmienił się natychmiastowy dobrobyt. Nie przypisujemy pętli przyczynowo samej abstrakcji strat.
