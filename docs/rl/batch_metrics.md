# Metryki i kolizje Sequential TD-FALCON

> Eksperyment historyczny na rewizji `d75fd18`. Aktualny trening opisuje [instrukcja batch](batch.md).

Polecenie `python -m ml_brain.scripts.batch_report target/b0` czyta
`episodes.jsonl` i zapisuje lokalny `curves.html` z 12 wykresami SVG.
Po najechaniu na punkt widać dokładną wartość. Kolejne argumenty to katalogi
niezależnych treningów tej samej konfiguracji. Ostatnia seria na wykresach
z osią epizodu przedstawia średnią dla wspólnych numerów epizodów.
EVAL uśrednia najpierw dostępny dobrobyt na stałych seedach walidacyjnych.
Każdy trening ma osobny histogram końcowego Q w 20 przedziałach szerokości
0,05. Przy nierównych budżetach porównaj też liczbę kategorii.
Koszt wyboru obejmuje kodowanie i wyszukiwanie, a oś X podaje liczbę kategorii
na końcu epizodu. Pamięć obejmuje oszacowanie kategorii ART, bez RSS mostu
i procesu Python. Współczynnik reuse wynosi zero przy braku aktualizacji.

`BatchMetrics` zbiera dane jednego okresu kontroli. Nagroda pochodzi z
SettlementReward raz na rozliczoną turę. Zwrot dyskontowany zaczyna się
z wykładnikiem 0. Przy brakach sygnałów test teleskopowania ma wartość null.
Po eliminacji dobrobyt końcowy wynosi zero, a przy częściowej widoczności
może być niedostępny. Braki i produkcja w economy_end dotyczą ostatniego
raportu tury. stop_first oznacza dobrowolny STOP w pustym pakiecie,
stop_after po wydaniu poleceń. Tryb oszczędny ogranicza zapis szczegółów,
zachowując obliczenia dopasowań. Digest pomija czasy, obejmuje decyzje
ucznia, rozliczenia jego pakietów, bootstrap i aktualizacje.

## Audyt 100 tur

Odtworzenie z katalogu repozytorium

```
python -m ml_brain.scripts.td_falcon_online --seed 7 --policy-seed 7 --turns 100 --output target/metric-check
```

W events.jsonl zsumowano duplicates dla event=decision według parameter.
Porównano także unikalność options. W przebiegu Compact reference-trade
odtworzono wszystkie 34 nadmiarowe wektory.

| parametr | głowy z kolizją | nadmiar wektorów | powtórzone wartości legalne |
| --- | ---: | ---: | ---: |
| site | 7 | 27 | 0 |
| project_id | 5 | 7 | 0 |

W Batch B odpowiadają temu pola collisions oraz legal_duplicates.
W dodatkowym podglądzie DecisionState.observation przy wyborze site
pola 0, 2, 3, 4, 5 były puste, dostępne, śródlądowe, równinne,
o normalnej wilgotności, bez widocznego złoża. Różniła je pozycja.
Nie ma dowodu na różnicę bieżącej produktywności ani na równoważność
przyszłych konsekwencji. Compact koduje cechę coastal, Detailed
uwzględnia też buildable. Dla tej grupy dodanie wysokości, wilgotności
i złóż nie zmieniłoby wyniku.

Dla projektów 3 i 4 widoczne były piekarnie z pozostałym kosztem po 1000
Planks i StoneBricks oraz 0 tur. Projekt 5 był kuźnią z kosztem po 2000
Planks i Steel oraz 4 turami. To różne decyzje gospodarcze.
W innym pakiecie dostępne projekty 1 i 2 miały w obserwacji tylko opis 1.
Sam lookup projektu po ID nie daje pełnej semantyki. Kolejny etap powinien
uzgodnić z mostem opis projektów powstających wewnątrz pakietu i kodować
typ celu, czas oraz pozostałe nakłady w wersjonowanym schemacie.
Zachowano schemat Batch A i uniknięto użycia identyfikatorów jako cech ART.

Przy tym samym stanie identyczne wektory dają identyczne Q. select_index
wybiera pierwsze maksimum, więc kolejność opcji wpływa na eksploatację.
Eksploracja nadal może wybrać każdy legalny indeks. Aktualizacje skojarzone
z tym samym wektorem nie pozwalają rozdzielić wartości tych opcji.
