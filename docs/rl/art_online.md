# Pomiar wyszukiwania ART

Z katalogu repozytorium po zbudowaniu mostu w trybie debug:

```powershell
$env:SIMULATION_BRIDGE=(Resolve-Path target/debug/simulation_bridge.exe).Path
python -m ml_brain.scripts.semantic_benchmark --bridge $env:SIMULATION_BRIDGE --repeats 3 > target/semantic.json
python -m ml_brain.scripts.art_benchmark --bridge $env:SIMULATION_BRIDGE > target/art_grid.json
python -m unittest ml_brain.tests.test_art_batch
```

Przed edycją modelu wykonano semantic_benchmark oraz pełną siatkę z jednym
powtórzeniem. Dla Compact i 500 losowych kategorii mediana trzech wyborów
otwierających z kodowaniem w semantic_benchmark zmieniła się z 52,775 do
5,875 ms dla osady (7,60 MB) oraz z 23,000 do 3,459 ms dla państwa (5,68 MB).
Wcześniejszy wynik 35,13 ms dla państwa nie powtórzył się na tej maszynie.

## Kontrolowane porównanie w jednym procesie

Poniżej wycinek drugiego pomiaru. Obie ścieżki używają tych samych kategorii.
Przed oznacza oryginalną pętlę predict_q, po oznacza select_index w EVAL.
Realne otwarcia Compact z mostu, seed 7, progi 0,999, jedna kategoria
dokładnie odpowiadająca stanowi i pozostałe losowe. Akcje otwarcia są
powtarzane cyklicznie dla zadanej szerokości. To test korzystnej selektywności
filtra stanu. Nie prognozuje przyspieszenia całej gry. Mediany trzech pomiarów
po rozgrzewce w ms, bez mostu i kodowania semantycznego. JSON zawiera medianę
i p95 w µs dla 50 kombinacji. Przy trzech próbach p95 jest maksimum.
Pamięć trwała kategorii w MB dziesiętnych według category_bytes, bez
tymczasowej listy wyników i bez RSS. Akcje współdzielą część obiektów,
stąd inny koszt niż w semantic_benchmark. Dla 1 i 10 kategorii pomiar przed
rozgrzewką learn różnił się o 32 B na kategorię od pomiaru po niej,
więc skrypt teraz mierzy oba po rozgrzewce.

Rola | Kategorie | Akcje | Przed | Po | Prędkość × | MB przed / po | Q i indeks
---|---:|---:|---:|---:|---:|---:|---
osada | 1 | 16 | 1,610 | 0,391 | 4,1 | 0,013 / 0,013 | zgodne
osada | 10 | 16 | 3,696 | 0,528 | 7,0 | 0,143 / 0,143 | zgodne
osada | 100 | 16 | 24,653 | 1,426 | 17,3 | 1,41 / 1,41 | zgodne
osada | 500 | 2 | 18,072 | 5,842 | 3,1 | 7,06 / 7,06 | zgodne
osada | 500 | 8 | 66,228 | 6,303 | 10,5 | 7,06 / 7,06 | zgodne
osada | 500 | 16 | 139,135 | 5,957 | 23,4 | 7,06 / 7,06 | zgodne
osada | 500 | 32 | 256,827 | 6,127 | 41,9 | 7,06 / 7,06 | zgodne
osada | 500 | 64 | 507,769 | 6,756 | 75,2 | 7,06 / 7,06 | zgodne
osada | 1000 | 16 | 266,015 | 10,909 | 24,4 | 14,11 / 14,11 | zgodne
państwo | 500 | 16 | 99,032 | 4,159 | 23,8 | 5,14 / 5,14 | zgodne
państwo | 1000 | 16 | 201,890 | 8,468 | 23,8 | 10,27 / 10,27 | zgodne

Dla osady 500/8 predykcja pojedyncza kosztowała 8,808 ms, maksimum 5,728 ms,
learn 9,031 ms. Izolowane koszty obliczeń dla stanu wyniosły 0,041 ms za
dopełnienie, 5,778 ms za sumy minimów i 1,293 ms za normy prototypów
do aktywacji. Sam odczyt pól stanu do listy kosztował 0,007 ms.
Składowe pochodzą z osobnych prób i nie należy ich sumować.

W obrębie score_actions stan przechodzi jedno kodowanie dopełniające.
Przy stałych progach odrzucamy niedopasowane stany przed obliczeniem
aktywacji. Wśród dopasowanych par wygrywa pierwsze maksimum w kolejności
kategorii, równoważne sortowaniu według ujemnej aktywacji i indeksu.
Tracking wymaga zachowania odrzuconych kategorii i używa pełnego search.
Learn również zachowuje search dla licznika odrzuceń. Brak trwałego cache.
Testy porównują zwycięzców, Q, RNG poprzez zapis checkpointu i ścieżkę uczenia.

Następny kandydat do pomiaru to zwarte tablice float64 i wektorowe minimum,
ponieważ dominuje liczenie przecięcia. Zmiana kolejności sumowania względem
fsum może przesunąć próg lub remis, a float32 dodatkowo zaokrągla wejścia.
Oba warianty wymagają odrębnych testów granicznych przed wdrożeniem.
