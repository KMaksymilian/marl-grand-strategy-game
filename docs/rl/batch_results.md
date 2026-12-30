# Batch B. Wyniki pilotażu i odbiór

Polecenia odtwarzają historyczny eksperyment na rewizji `d75fd18`. Bieżący trening opisuje [instrukcja batch](batch.md).

## Protokół

Użyto [planu](https://github.com/KMaksymilian/marl-grand-strategy-game/blob/d75fd18/docs/rl/batch.json), simulation_bridge w trybie debug, osady 0
i polityk referencyjnych. Jeden trening z seedem głównym 42 obejmował
50 epizodów po 25 tur. Walidacja wykorzystywała 1124355416, 1110450253
i 1440012434. Nie wykorzystano TEST. Uruchomienie z katalogu worktree
po [zbudowaniu mostu](batch.md) w nowym katalogu wyników wygląda następująco.

~~~powershell
python -m ml_brain.scripts.batch train target/b0 --config docs/rl/batch.json --until 1
python -m ml_brain.scripts.batch resume target/b0 --actor-timeout 300
python -m ml_brain.scripts.batch_report target/b0
~~~

Pierwsza próba po pomiarze 1 × 25 użyła domyślnych 30 sekund na aktora.
W epizodzie 30 wystąpił UnsafeDecisionError. Nie przekazano modelu
kolejnemu kontrolerowi. Po dodaniu konfigurowalnego limitu wznowiono
od cp-20 z 300 sekundami. Porównanie z zachowanym dziennikiem wykazało
zgodność epizodów 21–29 pod względem digest, poleceń, seedów, nagród
i liczników początkowych oraz końcowych. Powtórzone epizody kosztowały
dodatkowo 544,3 s w pierwotnej próbie. Poniższe sumy obejmują tylko
zaakceptowane epizody, bez czasu przerwanej części epizodu 30,
powtórzeń i tworzenia checkpointów. Równoległe zadania wpływały na czasy.

Pilot rozpoczęto w trakcie prac lokalnych na bazie 0590269. SHA startu
w manifeście nie identyfikuje niezacommitowanych wtedy plików. Po wznowieniu
zastosowano wersję z dodatkowymi pomiarami procesu i limitem decyzji.
Matematyka uczenia i plan pozostały zgodne. Oddzielny [test procesowy](batch_verify.md)
wykonano na jednej wersji kodu. [Porównanie progów](batch_vigilance.md)
korzysta z krótszych epizodów i własnej wartości odniesienia.

## Wynik

W 1250 turach TRAIN było 13 498 wyborów i tyle samo aktualizacji.
Z nich 4021 dotyczyło istniejących kategorii (29,79%). Model eksplorował
358 razy. Epsilon spadło do 0,02. Końcowe Q mieściły się w zakresie
0,499719–0,500058, bez nasycenia. W 68 epizodach łącznie z 450 turami
EVAL potwierdzono teleskopowanie nagrody, brak nielegalnych decyzji
i fallbacków osady oraz zgodność liczników między epizodami.
TRAIN zajął 4837,3 s, EVAL 612,2 s. Z uwagi na koszt nie rozszerzano
treningu do 100 epizodów.

W EVAL zmieniły się polecenia, ale dobrobyt i zwrot pozostały na poziomie
pustego modelu. Różne seedy w jednym scenariuszu nie gwarantują różnych
warunków ekonomicznych. To jeden trening i powiązane pomiary tej samej
polityki. Nie ma podstaw do wnioskowania o przewadze nad heurystykami.

## Pamięć i dalsze badania

Kategorie zajęły szacunkowo 123,36 MiB. RSS Pythona po ostatnim TRAIN
wynosił 433,66 MiB. Maksimum z próbek po wznowieniu to 435,32 MiB.
W tych próbkach było 1–3 wątków i zero procesów potomnych. Nie utrzymujemy
pełnych trajektorii ani pamięci podręcznej wszystkich światów. Encoder
pamięta ostatnią obserwację, diagnostyka zbiera serie jednego epizodu.
Kopie EVAL, tymczasowe dane JSON i alokator mogą wpływać na RSS.
Potrzebne jest profilowanie alokacji, aby zmierzyć ich udział.

Wzrost liczby kategorii nie wykazał trwałego spowolnienia. Średni czas
wyboru w ostatniej dziesiątce był 9,4 razy większy niż w pierwszej.
Ponowne użycie wzrosło, choć liczba nowych kategorii wciąż przekraczała
2000 na ostatnie 10 epizodów. Zmieniały się też liczby wyborów. Sam
wpływ seedów wymaga kontroli z powtarzanym światem. ID aktora w kluczu
cache nie jest bezpośrednią cechą podobieństwa. Pozostałe tury oraz
uporządkowana historia są cechami dynamicznymi. Ich wpływ na transfer
wymaga osobnego eksperymentu.

Przed szerokimi porównaniami w Batch C warto sprofilować skalarny ranking
ART i ponowne wyszukiwanie na potrzeby diagnostyki, uwzględnić budżet
wyborów obok tur i dodać zróżnicowane scenariusze walidacyjne.
Zachować próg 0,999 jako odniesienie i 0,99 jako wariant, z akcją 0,999.
Sprawdzić semantykę projektów opisaną w [analizie kolizji](batch_metrics.md).

## Ewaluacja zamrożonej polityki

Średnie z trzech stałych seedów walidacyjnych. Czas obejmuje komplet trzech ocen. Rozmiar checkpointu obejmuje manifest i model.

| Po TRAIN | Dobrobyt | Zwrot | Polecenia | Wybory | ms/wybór | EVAL s | Zapis MiB |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 0 | 0.08040230 | -0.09514949 | 0.0 | 25.0 | 0.95 | 1.2 | 0.01 |
| 10 | 0.08040230 | -0.09514949 | 15.0 | 65.0 | 29.32 | 19.2 | 3.73 |
| 20 | 0.08040230 | -0.09514949 | 32.0 | 383.0 | 59.20 | 182.9 | 10.11 |
| 30 | 0.08040230 | -0.09514949 | 16.0 | 391.0 | 74.83 | 233.1 | 14.80 |
| 40 | 0.08040230 | -0.09514949 | 6.0 | 65.0 | 110.81 | 71.8 | 20.81 |
| 50 | 0.08040230 | -0.09514949 | 26.0 | 76.0 | 143.35 | 104.0 | 27.39 |

## Przyrost w kolejnych dziesiątkach epizodów

| Do epizodu | Nowe ART | Aktualizacje | Ponowne % | ms/wybór | TRAIN s |
|---:|---:|---:|---:|---:|---:|
| 10 | 1311 | 1685 | 22.20 | 14.08 | 116.3 |
| 20 | 2203 | 2860 | 22.97 | 46.28 | 611.5 |
| 30 | 1620 | 2425 | 33.20 | 49.50 | 592.1 |
| 40 | 2081 | 3113 | 33.15 | 95.99 | 1409.0 |
| 50 | 2262 | 3415 | 33.76 | 132.80 | 2108.5 |

## TRAIN po każdym epizodzie

Wybory i ponowne użycie dotyczą pojedynczego epizodu. ART, epsilon i pamięć kategorii pokazują stan końcowy. Zwrot uwzględnia dyskonto 0,99.

| Ep. | Dobrobyt | Zwrot | Wybory | ART | Ponowne % | Epsilon | MiB | s |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 0.0804023 | -0.0951625 | 249 | 177 | 28.9 | 0.15518 | 2.23 | 2.6 |
| 2 | 0.0806871 | -0.0960351 | 100 | 272 | 5.0 | 0.13718 | 3.70 | 2.0 |
| 3 | 0.0804023 | -0.0951528 | 215 | 443 | 20.5 | 0.09848 | 5.79 | 6.6 |
| 4 | 0.0804023 | -0.0951495 | 113 | 524 | 28.3 | 0.07814 | 6.75 | 5.4 |
| 5 | 0.0802118 | -0.0953039 | 399 | 868 | 13.8 | 0.02000 | 10.93 | 27.8 |
| 6 | 0.0804023 | -0.0951495 | 43 | 874 | 86.0 | 0.02000 | 11.00 | 4.1 |
| 7 | 0.0803071 | -0.0952281 | 99 | 942 | 31.3 | 0.02000 | 11.85 | 10.1 |
| 8 | 0.0804023 | -0.0953352 | 162 | 1056 | 29.6 | 0.02000 | 13.20 | 17.4 |
| 9 | 0.0804023 | -0.0951513 | 237 | 1279 | 5.9 | 0.02000 | 15.83 | 30.4 |
| 10 | 0.0804023 | -0.0951495 | 68 | 1311 | 52.9 | 0.02000 | 16.21 | 9.8 |
| 11 | 0.0804023 | -0.0951511 | 350 | 1603 | 16.6 | 0.02000 | 19.73 | 54.0 |
| 12 | 0.0804023 | -0.0951531 | 429 | 1922 | 25.6 | 0.02000 | 23.70 | 71.5 |
| 13 | 0.0802118 | -0.0953023 | 285 | 2182 | 8.8 | 0.02000 | 26.80 | 55.3 |
| 14 | 0.0804023 | -0.0951511 | 227 | 2320 | 39.2 | 0.02000 | 28.44 | 44.1 |
| 15 | 0.0804023 | -0.0951527 | 382 | 2642 | 15.7 | 0.02000 | 32.31 | 86.4 |
| 16 | 0.0801163 | -0.0953848 | 343 | 2914 | 20.7 | 0.02000 | 35.65 | 75.7 |
| 17 | 0.0804023 | -0.0951643 | 227 | 3042 | 43.6 | 0.02000 | 37.31 | 54.0 |
| 18 | 0.0803071 | -0.0952292 | 195 | 3202 | 17.9 | 0.02000 | 39.26 | 52.4 |
| 19 | 0.0804023 | -0.0951495 | 242 | 3400 | 18.2 | 0.02000 | 41.69 | 66.5 |
| 20 | 0.0804023 | -0.0951741 | 180 | 3514 | 36.7 | 0.02000 | 43.10 | 51.6 |
| 21 | 0.0772896 | -0.0976230 | 336 | 3668 | 54.2 | 0.02000 | 53.18 | 63.7 |
| 22 | 0.0804023 | -0.0951495 | 69 | 3685 | 75.4 | 0.02000 | 53.38 | 13.7 |
| 23 | 0.0804023 | -0.0951550 | 73 | 3721 | 50.7 | 0.02000 | 53.80 | 16.4 |
| 24 | 0.0804023 | -0.0951543 | 610 | 4236 | 15.6 | 0.02000 | 59.97 | 131.2 |
| 25 | 0.0804023 | -0.0951495 | 136 | 4276 | 70.6 | 0.02000 | 60.43 | 31.8 |
| 26 | 0.0804023 | -0.0951530 | 78 | 4318 | 46.2 | 0.02000 | 60.93 | 19.8 |
| 27 | 0.0802118 | -0.0953623 | 330 | 4610 | 11.5 | 0.02000 | 64.36 | 86.5 |
| 28 | 0.0804023 | -0.0951532 | 136 | 4627 | 87.5 | 0.02000 | 64.66 | 34.1 |
| 29 | 0.0804023 | -0.0951495 | 82 | 4635 | 90.2 | 0.02000 | 64.76 | 21.5 |
| 30 | 0.0804023 | -0.0951593 | 575 | 5134 | 13.2 | 0.02000 | 70.73 | 173.3 |
| 31 | 0.0804023 | -0.0951495 | 150 | 5140 | 96.0 | 0.02000 | 70.81 | 50.8 |
| 32 | 0.0753741 | -0.1000823 | 624 | 5650 | 18.3 | 0.02000 | 76.88 | 244.5 |
| 33 | 0.0804023 | -0.0951704 | 285 | 5886 | 17.2 | 0.02000 | 79.70 | 122.6 |
| 34 | 0.0804023 | -0.0951532 | 158 | 5994 | 31.6 | 0.02000 | 80.99 | 68.5 |
| 35 | 0.0804023 | -0.0953352 | 251 | 6139 | 42.2 | 0.02000 | 82.75 | 105.8 |
| 36 | 0.0804023 | -0.0952157 | 468 | 6460 | 31.4 | 0.02000 | 86.74 | 215.2 |
| 37 | 0.0804023 | -0.0951511 | 323 | 6668 | 35.6 | 0.02000 | 89.30 | 155.8 |
| 38 | 0.0804023 | -0.0951532 | 282 | 6849 | 35.8 | 0.02000 | 91.51 | 147.9 |
| 39 | 0.0804023 | -0.0951561 | 259 | 7047 | 23.6 | 0.02000 | 93.86 | 138.6 |
| 40 | 0.0804023 | -0.0952822 | 313 | 7215 | 46.3 | 0.02000 | 95.93 | 159.2 |
| 41 | 0.0800207 | -0.0963648 | 446 | 7446 | 48.2 | 0.02000 | 98.76 | 243.7 |
| 42 | 0.0804023 | -0.0952428 | 414 | 7772 | 21.3 | 0.02000 | 102.68 | 243.0 |
| 43 | 0.0804023 | -0.0951495 | 215 | 7889 | 45.6 | 0.02000 | 104.10 | 125.1 |
| 44 | 0.0802118 | -0.0953024 | 385 | 8209 | 16.9 | 0.02000 | 107.93 | 244.5 |
| 45 | 0.0804023 | -0.0953447 | 283 | 8397 | 33.6 | 0.02000 | 110.23 | 181.2 |
| 46 | 0.0804023 | -0.0951495 | 231 | 8531 | 42.0 | 0.02000 | 111.84 | 147.8 |
| 47 | 0.0804023 | -0.0952440 | 309 | 8707 | 43.0 | 0.02000 | 114.04 | 200.6 |
| 48 | 0.0804023 | -0.0953006 | 284 | 8914 | 27.1 | 0.02000 | 116.53 | 193.8 |
| 49 | 0.0804023 | -0.0951550 | 349 | 9098 | 47.3 | 0.02000 | 118.81 | 202.3 |
| 50 | 0.0804023 | -0.0951582 | 499 | 9477 | 24.0 | 0.02000 | 123.36 | 326.7 |
