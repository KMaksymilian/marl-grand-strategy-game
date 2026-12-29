# Trening osady z TD-FALCON

Uruchom polecenia z katalogu głównego repozytorium. Trening wymaga PyTorch
2.12 i mostu Rust. Domyślne urządzenie to CPU. Do pracy na GPU zainstaluj
wydanie PyTorch dla CUDA i dodaj `--backend cuda` do polecenia train.

~~~powershell
python -m pip install torch==2.12.0
cargo build --locked --bin simulation_bridge
$env:SIMULATION_BRIDGE=(Resolve-Path target/debug/simulation_bridge.exe).Path
python -m ml_brain.scripts.batch train target/pilot --until 1
python -m ml_brain.scripts.batch resume target/pilot
python -m ml_brain.scripts.batch eval target/pilot
~~~

`--until 1` zapisuje pierwszy epizod i pozwala kontynuować domyślny plan.
Aby zaplanować dokładnie jeden epizod, przekaż plik JSON z
`{"episodes": 1}` przez `--config`. Katalog nowego eksperymentu musi być wolny.
Konfiguracja przyjmuje nadpisania wartości z klasy Plan w
[batch.py](../../ml_brain/scripts/batch.py). Pełny plan trafia do config.json.

Jedna osada uczy się w pierwszym okresie kontroli. Pozostałe osady, państwa i
osada po przejęciu mają kontrolery referencyjne. Enkoder economic_v2 korzysta
z prognozy Rust, legalnych opcji i indeksów lokalnych. Ranking pól i cechy
budowy uwzględniają pełną legalną domenę przed ograniczeniem do ośmiu pól.
SARSA(λ) wykorzystuje kolejną wybraną akcję. Tensor ART ma precyzję float64.

## Zapis i odtworzenie

Katalog cp-N zawiera model.json z wagami, RNG i licznikami oraz manifest.json
z zatwierdzoną pozycją dziennika, parametrami i wersjonowanym kontraktem.
Wskaźnik latest udostępnia ostatni domknięty zapis. Resume sprawdza jego
spójność i odtwarza dziennik od zapisanej granicy. Eval używa migawki
i zapisuje wyniki w validation-N.jsonl. Import zgodnych wag przez fine-tune
rozpoczyna nowy harmonogram eksploracji.

~~~powershell
python -m ml_brain.scripts.batch info target/pilot
python -m ml_brain.scripts.batch fine-tune target/import --source target/pilot --until 1
python -m ml_brain.scripts.batch replay target/replay --source target/pilot --until 1
python -m ml_brain.scripts.batch_verify target/restart --episodes 2 --turns 5
~~~

Historyczne eksperymenty i checkpointy z manifestem wersji 1 odtwarzaj na
rewizji `d75fd18`. Dotyczy to również economic_v2. W kontrolowanym świecie
stara projekcja liczyła sześć pól piekarni, w tym pole zajęte przez plantację.
Aktualna liczy pięć. Zmiana dotyczy cech i wag prototypów budowy.
Próbki odniesienia dla sześciu komend i dwóch epizodów CPU znajdują się w
[teście zgodności](../../ml_brain/tests/test_economic_golden.py).

[Wyniki porównania na CPU i weryfikacja checkpointów](economic-migration.md)
