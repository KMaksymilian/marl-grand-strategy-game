# 4. Trening jednej osady

Jedna osada uczy się w pierwszym okresie kontroli. Po przejęciu przechodzi pod kontrolę polityki referencyjnej. Domyślna konfiguracja korzysta z CPU, enkodera `economic_v2` i SARSA(λ). Do treningu na CUDA potrzebujesz zgodnego wydania PyTorch i opcji `--backend cuda`.

## Uruchomienie

Z głównego katalogu repozytorium w PowerShell wykonaj:

~~~powershell
python -m pip install torch==2.12.0
cargo build --locked --bin simulation_bridge
$env:SIMULATION_BRIDGE = (Resolve-Path target/debug/simulation_bridge.exe).Path
python -m ml_brain.scripts.batch train target/pilot --until 1
python -m ml_brain.scripts.batch resume target/pilot
python -m ml_brain.scripts.batch eval target/pilot
~~~

Podaj nowy katalog eksperymentu. `--until 1` zatrzymuje domyślny plan po pierwszym epizodzie, a `resume` go kontynuuje. Aby zaplanować dokładnie jeden epizod, przekaż plik JSON z `{"episodes": 1}` przez `--config`. Parametry definiuje [klasa Plan](../../ml_brain/training/batch.py).

## Odczyt wyniku

`config.json` zawiera plan, `episodes.jsonl` wyniki epizodów, a `latest` wskazuje ostatni kompletny checkpoint. Ewaluacja zapisuje wyniki w `validation-N.jsonl`. Porównuj zwroty, dobrobyt i liczbę aktualizacji na tych samych scenariuszach i seedach.

~~~powershell
python -m ml_brain.scripts.batch info target/pilot
python -m ml_brain.scripts.batch_report target/pilot
python -m ml_brain.scripts.batch_verify target/restart --episodes 2 --turns 5
~~~

Ostatnie polecenie sprawdza wznowienie i izolację ewaluacji w osobnym, nowym katalogu. Zgodne wagi można zaimportować przez `fine-tune`; `replay` odtwarza przebieg w osobnym katalogu.
