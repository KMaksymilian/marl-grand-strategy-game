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
