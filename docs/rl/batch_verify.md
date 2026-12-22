# Kontrola B2 i B3 z simulation_bridge

W katalogu worktree po kompilacji mostu uruchom w PowerShell poniższe polecenia.
Do kolejnej próby wybierz nowy katalog, aby nie nadpisać wyników.

```powershell
$env:SIMULATION_BRIDGE=(Resolve-Path target/debug/simulation_bridge.exe).Path
python -m ml_brain.scripts.batch_verify target/verified --episodes 20 --turns 3
python -m unittest ml_brain.tests.test_batch_verify
```

Skrypt zapisuje konfiguracje oraz uruchamia cztery osobne procesy Pythona.
Pierwszy trenuje bez przerwy. Drugi kończy pracę po 10 epizodach,
trzeci wznawia ten sam eksperyment, czwarty pomija EVAL. Dla próby
z oceną użyto jednego stałego seeda walidacji przed treningiem i po
10 oraz 20 epizodach. Seed główny to 42, scenariusz reference-trade.
To kontrola deterministyczności, nie pomiar jakości gospodarczej.

| Wariant | Tury TRAIN | Wybory i aktualizacje | Kategorie | Epsilon | Suma czasów epizodów TRAIN | Pamięć kategorii w B |
|---|---:|---:|---:|---:|---:|---:|
| 20 z EVAL | 60 | 401 | 372 | 0,12782 | 10,99 s | 4 659 160 |
| 10 + 10 z EVAL | 60 | 401 | 372 | 0,12782 | 10,09 s | 5 164 264 |
| 20 bez EVAL | 60 | 401 | 372 | 0,12782 | 10,86 s | 4 659 160 |

Wszystkie trzy pliki cp-20/model.json mają SHA-256
`100770f5ad12fd25e773be3e2784fdfa5b664d7253e3e94902b427e4ac542b4e`.
Identyczne są RNG, 59 eksploracji, prototypy, Q i liczniki. Porównanie
objęło seedy, decyzje, polecenia i ich wyniki, nagrody, bootstrap,
targety, aktualizacje i stan logiczny manifestu. Pominięto czasy,
pamięć, pozycję i sumę kontrolną pliku metryk zawierającego czasy
oraz zależną od nich sumę manifestu. W B3 wyrównano też pole eval_every.

Pierwsza wersja kontroli zgłosiła różnicę w polu bytes w 11. epizodzie.
Pomiar category_bytes liczy współdzielone obiekty CPython raz, a JSON
odtwarza wartości bez informacji o tożsamości referencji. Zmiana
współdzielenia jest prawdopodobnym wyjaśnieniem różnicy, mimo zgodnych
wag. To oszacowanie pamięci kategorii, bez RSS procesu. Po wyłączeniu
tego pola ponownie porównano trzy kompletne zestawy zapisanych śladów
i manifestów, uzyskując zgodność. Krótki test 2 × 2 przeszedł także
od początku w osobnych procesach.

Kontrolę powtórzono na f075b5f po rozszerzeniu trace o polecenia wszystkich
aktorów. Wcześniejsza próba uruchomiona w trakcie dodawania liczników
choices i updates do manifestu wykryła różnicę formatu. Na jednej wersji kodu
porównanie pełnych przebiegów przeszło bez pomijania tych pól.

W ósmym epizodzie na starcie było 71 kategorii. Przy decyzji 0 model
rozpoznał kategorię 29 i przewidział Q = 0,499913107. Był to wybór eksploracyjny.
Początkowy dobrobyt wrócił do 0,176667. Wszystkie pierwsze decyzje miały
indeks historii równy zero, a końcowe liczniki każdego epizodu odpowiadały
początkowym w kolejnym. W pełnym przebiegu RSS procesu Python po epizodach
1, 10 i 20 wynosił odpowiednio 32 350 208, 51 699 712 i 58 097 664 B.
Po zamknięciu środowiska we wszystkich 23 próbkach stwierdzono 4 wątki i 0
procesów potomnych. Wzrost RSS wykracza poza same kategorie. Alokator,
tymczasowe kopie i serializacja mogą zatrzymywać pamięć. Pomiary nie
rozstrzygają przyczyny ani nie wykluczają wycieku.
