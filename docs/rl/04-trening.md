# 4. Trening jednej osady

Jedna osada uczy się w pierwszym okresie kontroli. Po przejęciu przechodzi pod kontrolę polityki referencyjnej. Domyślna konfiguracja korzysta z CPU, enkodera `economic_v2` i SARSA(λ). Do treningu na CUDA potrzebujesz zgodnego wydania PyTorch i opcji `--backend cuda`.

## Kontynent i CUDA

Plan `scenarios/experiments/td-falcon-continental.json` trenuje osadę 0 na mapie `continental-training.toml`. Świat ma pięć państw i limit 100 tur. Pozostali aktorzy stosują polityki referencyjne. Po utracie kontroli nad osadą kończą się aktualizacje ucznia, a symulacja trwa do końca epizodu. Plan obejmuje 50 epizodów z checkpointem po każdym.

Uruchom polecenia w środowisku Pythona z PyTorch obsługującym CUDA. Pierwsze polecenie wyświetli nazwę urządzenia. Model TD-FALCON używa tensora pamięci na GPU, a symulacja Rust, kodowanie obserwacji i sterowanie epizodem działają na CPU.

~~~powershell
python -c "import torch; print(torch.cuda.get_device_name())"
cargo build --release --locked --bin simulation_bridge
$env:SIMULATION_BRIDGE = (Resolve-Path target/release/simulation_bridge.exe).Path
python -m ml_brain.scripts.batch train target/continental --config scenarios/experiments/td-falcon-continental.json --until 1
~~~

Po sprawdzeniu pierwszego epizodu użyj `python -m ml_brain.scripts.batch resume target/continental`, aby kontynuować ten sam plan. W `episodes.jsonl` sprawdź liczbę tur, powód zakończenia, urządzenie i liczbę aktualizacji.

Aby ocenić postęp przed dłuższym treningiem, zatrzymaj wznowienie po dziesiątym epizodzie i porównaj trzy zapisane modele na stałym zbiorze walidacyjnym. Checkpoint 0 zawiera model początkowy. Każda para obejmuje pełny przebieg z zamrożonym modelem i pełny przebieg referencyjny. Raporty zapisują również liczbę decyzji i skróty pakietów poleceń osady w poszczególnych turach.

~~~powershell
python -m ml_brain.scripts.batch resume target/continental --until 10
foreach ($epizod in 0,1,10) {
    python -m ml_brain.scripts.paired_continental target/continental --split validation --checkpoint $epizod --pairs 3 --seed 42 > "target/continental/validation-paired-$epizod.json"
}
python -m ml_brain.scripts.continental_controls target/continental-controls --seed 42
~~~

Porównaj zamrożony ostatni checkpoint z heurystyką w pełnych epizodach. Każda para używa tych samych seedów świata i polityk referencyjnych. Scenariusz zachowuje tę samą mapę kontynentu. Raport podaje końcowy dobrobyt osady w obu przebiegach, różnicę w każdej parze i średnią różnicę. Dodatnia różnica oznacza wyższy dobrobyt przy polityce wyuczonej.

~~~powershell
python -m ml_brain.scripts.paired_continental target/continental --pairs 3 --seed 42
~~~

## Pilotaż na reference-trade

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
