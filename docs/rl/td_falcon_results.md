# Kontrole syntetyczne TD-FALCON

> Eksperyment historyczny na rewizji `d75fd18`. Aktualny trening opisuje [instrukcja batch](batch.md).

Uruchomienie z katalogu repozytorium poleceniem
`python -m ml_brain.scripts.td_falcon_experiments`. Wyniki dla Python 3.13.5.
Każdy wiersz to osobny model, 600 epizodów treningu i 300 epizodów
jednostajnej polityki losowej z osobnym generatorem o tym samym ziarnie.
W kolumnach „Przed” i „Po” podano średnią nagrodę zamrożonej polityki
EVAL po jednym przebiegu na każdy kontekst. Środowiska i EVAL są
deterministyczne, powtórzenie nie zmienia wyniku. Remis wygrywa pierwsza
legalna akcja w porządku BCA. Liczba kategorii dotyczy końca treningu.

- A ma jeden stan i stałe wypłaty 0,1 / 0,4 / 0,9 dla A / B / C.
- B ma trzy równomiernie rotujące konteksty. Nagrodę 1 daje odpowiednio
  B / C / A, pozostałe działania dają 0.
- C wymaga dwóch różnych akcji. Tylko CB daje 1 na końcu. Pierwszy krok
  otrzymuje 0 i uczy się z maksimum Q następnego stanu, zamrożonego
  przed aktualizacjami epizodu. Początkowa preferencja B musi się zmienić.
- D ma wypłaty ABC 1, ACB 0,3, BAC 0,5, BCA 0,1, CAB 0,2, CBA 0.
  Ostatni krok jest wymuszony. Obie strategie używają tego samego
  `training_batch`, który scala wymuszony koniec. TURN_RETURN przypisuje
  wypłatę obu wyborom, ONE_STEP_TD wycenia pierwszy przez bootstrap.

Stan ma trzy bity kontekstu i dwa uporządkowane pola po trzy bity
historii. Akcje są kodowane one-hot, bez powtórzeń. W przejściach
syntetycznych wektory zastępują obiekty gry. Użyto dyskonta 1 wewnątrz
epizodu, 0 na końcu i skali identycznościowej. Czujność stanu 1 izoluje
konteksty. Epsilon maleje od 0,65 do 0,05 w 600 wyborach, bez decyzji
wymuszonych. Większa eksploracja początkowa służy pokryciu permutacji.


| Problem | Strategia | Seed | Losowa | Przed | Po | Akcje przed -> po | Kategorie |
|---|---|---:|---:|---:|---:|---|---:|
| A | ONE_STEP_TD | 7 | 0.469 | 0.400 | 0.900 | B -> C | 3 |
| A | ONE_STEP_TD | 23 | 0.469 | 0.400 | 0.900 | B -> C | 3 |
| A | ONE_STEP_TD | 41 | 0.444 | 0.400 | 0.900 | B -> C | 3 |
| A | ONE_STEP_TD | 79 | 0.467 | 0.400 | 0.900 | B -> C | 3 |
| A | ONE_STEP_TD | 101 | 0.455 | 0.400 | 0.900 | B -> C | 3 |
| B | ONE_STEP_TD | 7 | 0.307 | 0.333 | 1.000 | B/B/B -> B/C/A | 9 |
| B | ONE_STEP_TD | 23 | 0.363 | 0.333 | 1.000 | B/B/B -> B/C/A | 9 |
| B | ONE_STEP_TD | 41 | 0.300 | 0.333 | 1.000 | B/B/B -> B/C/A | 9 |
| B | ONE_STEP_TD | 79 | 0.353 | 0.333 | 1.000 | B/B/B -> B/C/A | 9 |
| B | ONE_STEP_TD | 101 | 0.350 | 0.333 | 1.000 | B/B/B -> B/C/A | 9 |
| C | ONE_STEP_TD | 7 | 0.153 | 0.000 | 1.000 | BC -> CB | 9 |
| C | ONE_STEP_TD | 23 | 0.187 | 0.000 | 1.000 | BC -> CB | 9 |
| C | ONE_STEP_TD | 41 | 0.170 | 0.000 | 1.000 | BC -> CB | 9 |
| C | ONE_STEP_TD | 79 | 0.157 | 0.000 | 1.000 | BC -> CB | 9 |
| C | ONE_STEP_TD | 101 | 0.173 | 0.000 | 1.000 | BC -> CB | 9 |
| D | TURN_RETURN | 7 | 0.362 | 0.100 | 1.000 | BCA -> ABC | 9 |
| D | TURN_RETURN | 23 | 0.350 | 0.100 | 1.000 | BCA -> ABC | 9 |
| D | TURN_RETURN | 41 | 0.344 | 0.100 | 1.000 | BCA -> ABC | 9 |
| D | TURN_RETURN | 79 | 0.345 | 0.100 | 1.000 | BCA -> ABC | 9 |
| D | TURN_RETURN | 101 | 0.351 | 0.100 | 1.000 | BCA -> ABC | 9 |
| D | ONE_STEP_TD | 7 | 0.362 | 0.100 | 1.000 | BCA -> ABC | 9 |
| D | ONE_STEP_TD | 23 | 0.350 | 0.100 | 1.000 | BCA -> ABC | 9 |
| D | ONE_STEP_TD | 41 | 0.344 | 0.100 | 1.000 | BCA -> ABC | 9 |
| D | ONE_STEP_TD | 79 | 0.345 | 0.100 | 1.000 | BCA -> ABC | 9 |
| D | ONE_STEP_TD | 101 | 0.351 | 0.100 | 1.000 | BCA -> ABC | 9 |

| Kategorie | Predykcja [us] | Uczenie [us] |
|---:|---:|---:|
| 1 | 4.3 | 11.8 |
| 10 | 9.2 | 16.4 |
| 100 | 59.0 | 67.6 |
| 500 | 287.9 | 289.5 |

Czasy to mediany z pięciu serii po 20 wywołań, przeliczone na jedno
wywołanie w mikrosekundach. Stan i akcja mają po jednym wymiarze.
Mierzymy dopasowanie istniejącej kategorii, bez kosztu budowania bazy.
Wyniki zależą od sprzętu i obciążenia.

Wszystkie 25 treningów zakończyło się optymalnym wyborem. W D powstały
3 kategorie pierwszego wyboru i 6 drugiego. Obie strategie osiągnęły
ABC dla 5/5 ziaren. Wynik końcowy nie rozstrzyga o szybkości uczenia.
Te małe zadania z pełnym rozróżnieniem kontekstów nie weryfikują
generalizacji ani zachowania przy szumie środowiskowym.

