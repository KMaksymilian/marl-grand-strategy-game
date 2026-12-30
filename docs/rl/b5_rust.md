# Batch B.5A — trening z symulacją Rust

Polecenia odtwarzają historyczny eksperyment na rewizji `d75fd18`. Bieżący trening opisuje [instrukcja batch](batch.md).

Polecenia w PowerShell z katalogu worktree, po instalacji PyTorch. Każdy świeży
trening wymaga nowego katalogu. Ścieżka `.local/gpu` dotyczy lokalnej instalacji
przez pip z opcją `--target`. Przy instalacji w środowisku pomiń PYTHONPATH.

```powershell
cargo build --release --bin simulation_bridge
$env:SIMULATION_BRIDGE = "target/release/simulation_bridge.exe"
$env:PYTHONPATH = ".local/gpu"
$env:OMP_NUM_THREADS = "1"
python -m ml_brain.scripts.batch train target/cpu --backend cpu --config docs/rl/batch.json --until 1
python -m ml_brain.scripts.batch train target/gpu --backend cuda --device cuda:0 --config docs/rl/batch.json --until 10
python -m ml_brain.scripts.batch resume target/gpu
python -m ml_brain.scripts.batch eval target/gpu
python -m ml_brain.scripts.batch_report target/gpu
python -m ml_brain.scripts.batch_verify target/control-cpu --backend cpu --episodes 2 --turns 3
python -m ml_brain.scripts.batch_verify target/control-gpu --backend cuda --episodes 2 --turns 3
```

W JSON planu można ustawić `backend` i `device`. Domyślnie działa referencja
`python`. Jawny backend CLI zastępuje oba pola planu, wznowienie odczytuje
je z checkpointu. `curves.html` podsumowuje czas epizodów TRAIN i EVAL
oraz przepustowość decyzji dobrowolnych i aktualizacji. Czasy obejmują
most i polityki pozostałych aktorów. Poza nimi pozostaje m.in. zapis checkpointów,
ładowanie bibliotek i inicjalizacja modelu. VRAM oznacza alokacje PyTorch
w procesie, szczyt jest liczony od startu procesu. RSS odczytano na końcu epizodu.

## Testy i pomiary

Użyto release, reference-trade, jednej uczącej się osady, seeda 42
i parametrów z [planu Batch B](https://github.com/KMaksymilian/marl-grand-strategy-game/blob/d75fd18/docs/rl/batch.json). Bez końcowego TEST.
W próbie 2 × 3 tury, walidacja co epizod z jednym seedem, oba backendy
po pierwszym epizodzie zakończyły proces i wznowiły z cp-1. CPU zużył
0,218 s TRAIN i 0,215 s EVAL, CUDA 0,440 s i 0,193 s. Mała próba obejmuje
pierwsze wywołania. Stan cp-2 po wyłączeniu metadanych wykonania i sumy
kontrolnej był identyczny, w tym 17 kategorii, 17 aktualizacji i stan RNG.

Odrębny batch_verify z pełnym śladem potwierdził dla CPU i CUDA zgodność
przebiegu ciągłego, po restarcie i bez EVAL, łącznie z decyzjami i modelem.
Odtworzenie pierwszego epizodu z historycznego cp-0 serii vig-b/42-0.999
dało 24 aktualizacje w 8 turach.

Próba 1 × 100 tur CUDA bez walidacji trwała 3,339 s. Uzyskano 716 aktualizacji,
415 kategorii, 254 decyzje wymuszone i średnio 33,09 ms na turę. Szczyt
VRAM wyniósł 9,53 MiB, RSS 932 MiB. Na tej podstawie przed długim biegiem
oszacowano 60–180 s dla 50 × 25 z EVAL, uwzględniając wzrost pamięci.
Prosta ekstrapolacja 25 × 3,339 daje około 83 s dla 25 niezależnych
zimnych modeli po 100 tur wykonywanych szeregowo. To przybliżenie powiela
też koszt mostu i botów. Nie określa czasu przy większym zbiorze kandydatów,
rozrośniętych wagach lub innych interakcjach. Liczba pól nie wyznacza liczby akcji.

## Pełny przebieg CUDA float64

Plan batch.json, bez --until, cuda:0. W tle przez część czasu trwały
inne testy. Wyniki są pomiarem całego rozwiązania na tej maszynie.

| faza | epizody | suma s | średnia s | mediana s | dobrowolne | wymuszone | dobrowolne/s | wybór ms | tura ms |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| TRAIN | 50 | 76,277 | 1,526 | 1,447 | 13498 | 6744 | 176,96 | 2,648 | 59,89 |
| EVAL | 18 | 22,749 | 1,264 | 1,379 | 3015 | 2493 | 132,53 | 2,692 | 29,37 |

TRAIN wykonał 13498 aktualizacji (średnio 1,342 ms), w tym 4021 ponownych
użyć (29,79%), 358 eksploracji. Końcowy epsilon 0,02. Maksymalny RSS 1093 MiB,
szczyt VRAM 148,08 MiB. Zero timeoutów, fallbacków i błędnych decyzji.
Wszystkie EVAL zachowały liczniki, średni dobrobyt końcowy pierwszej
i ostatniej trójki był ten sam (0,0804023).

Historyczne target/b0 i nowe target/b5-50 dały zgodne seedy, początkowe
i końcowe metryki modelu, sumy nagród, zdyskontowane zwroty i końcowy
dobrobyt we wszystkich 68 wierszach. Po pominięciu digest, numeric oraz
config.backend i config.device zawartość obu cp-50/model.json była
identyczna, włącznie z 9477 kategoriami i RNG. Łącznie 99,026 s wobec
5449,491 s historycznie (55,03×). Porównanie obejmuje też diagnostykę
oraz warunki wykonania mostu, więc nie izoluje wpływu GPU.
