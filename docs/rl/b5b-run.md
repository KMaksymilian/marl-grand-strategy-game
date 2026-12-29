# Odtworzenie B.5B

> Eksperyment historyczny na rewizji `d75fd18`. Aktualny trening opisuje [instrukcja batch](batch.md).

Wykonuj z katalogu głównego checkoutu B.5B w PowerShell. Pomiary wykonano na Windows, Python 3.13 i RTX 4070 Ti SUPER. Potrzebny jest PyTorch z CUDA, opis instalacji w [B.5A](b5_rust.md). Ścieżka PYTHONPATH zakłada lokalną instalację do .local/gpu. Przy instalacji w środowisku pomiń tę linię. Duże pliki pozostają w ignorowanym target. Skrypty używają wyłącznie lokalnych danych. Usług JEV i OpenAI nie wywołuje żadne z poniższych poleceń.

~~~powershell
cargo build --release --offline --bin simulation_bridge
$env:SIMULATION_BRIDGE = "target/release/simulation_bridge.exe"
$env:PYTHONPATH = ".local/gpu"
python -c "import torch; print(torch.__version__, torch.cuda.get_device_name(0))"
~~~

## Pojedynczy eksperyment

[Plan](b5b.json) zawiera M4, 50 epizodów, 25 tur i 3 walidacje co 10 epizodów. Przykład używa nowego katalogu i dzieli trening między procesami.

~~~powershell
python -m ml_brain.scripts.batch train target/b5b-single --config docs/rl/b5b.json --backend cuda --until 10
python -m ml_brain.scripts.batch eval target/b5b-single
python -m ml_brain.scripts.batch resume target/b5b-single
python -m ml_brain.scripts.batch info target/b5b-single
~~~

Każdy z pięciu wariantów można też uruchomić oddzielnie. Poniższe polecenia odtwarzają po jednym treningu przesiewowym z trzema walidacjami przed i po. Opcja --dry-run pokazuje pełny JSON planu. W etapie B pominięcie --seeds włącza 42, 43 i 44.

~~~powershell
python -m ml_brain.scripts.b5b_matrix target/individual B --seeds 42 --profiles compact
python -m ml_brain.scripts.b5b_matrix target/individual B --seeds 42 --profiles enriched
python -m ml_brain.scripts.b5b_matrix target/individual B --seeds 42 --profiles contextual
python -m ml_brain.scripts.b5b_matrix target/individual B --seeds 42 --profiles relative
python -m ml_brain.scripts.b5b_matrix target/individual B --seeds 42 --profiles partitioned
~~~

## Kontrole i pełna macierz

Archiwalny cp-50 pochodzi z poprzedniego batcha. Jeśli katalog target/b5-final nie jest dostępny, pomiń --checkpoint wraz z argumentem. Otrzymasz cztery polityki kontrolne. Kontrola tworzy nowy katalog, istniejącego nie nadpisuje.

~~~powershell
python -m ml_brain.scripts.b5b_control target/control-new --checkpoint target/b5-final
python -m ml_brain.scripts.b5b_probe
python -m ml_brain.scripts.b5b_matrix target/b5b2 A --keep-checkpoints
python -m ml_brain.scripts.b5b_matrix target/b5b2 B --keep-checkpoints
python -m ml_brain.scripts.b5b_matrix target/b5b2 C --profiles partitioned --keep-checkpoints
python -m ml_brain.scripts.b5b_matrix target/b5b2 D --finalists partitioned:999 partitioned:990 --keep-checkpoints
python -m ml_brain.scripts.b5b_matrix target/b5b2 E --finalists partitioned:999 partitioned:990 --keep-checkpoints
python -m ml_brain.scripts.b5b_matrix target/b5b2 F --keep-checkpoints
python -m ml_brain.scripts.b5b_live target/b5b2/F/live
~~~

D i E automatycznie dodają Compact. Etap E zaczyna nowe treningi z pustymi wagami. F potrzebuje ukończonego B z M4 i seedem 42. Osobny skrypt live inicjuje po jednym nowym modelu w każdym scenariuszu. Po przerwaniu macierzy powtórz tę samą komendę z tym samym planem. Wymaga opublikowanego lokalnie wskaźnika latest. Ukończone serie są pomijane, więc do niezależnego powtórzenia podaj nowy katalog. Nie mieszaj wyników z różnych wersji schematu. Bez --keep-checkpoints macierz może usuwać pośrednie wagi świeżo wykonanej serii po zapisie metryk. W raportowanych seriach zachowano checkpointy.

## Raporty i diagnostyka

~~~powershell
python -m ml_brain.scripts.b5b_report target/b5b2 docs/rl/b5b-results
python -m ml_brain.scripts.b5b_matches target/b5b2/C --csv docs/rl/b5b-results/matches.csv
python -m ml_brain.scripts.b5b_effects target/b5b2/C/partitioned-v900-s43-cuda docs/rl/b5b-results/loop.csv
python -m ml_brain.scripts.b5b_effects target/b5b2 docs/rl/b5b-results/effects.csv
Copy-Item target/b5b2/F/scale.json docs/rl/b5b-results/
Copy-Item target/b5b2/F/live/live.json docs/rl/b5b-results/
~~~

b5b_effects odtwarza pierwszy seed walidacji końcowego modelu przy niezmienionych politykach. Dla każdej zastosowanej akcji odtwarza w Rust wcześniejsze pakiety i usuwa tylko tę akcję z bieżącego pakietu. Porównuje lokalną obserwację oraz dobrobyt tuż po turze. Kolejne akcje w tym samym pakiecie mogą wówczas zmienić skuteczność. Brak różnicy oznacza tylko brak obserwowalnej różnicy w tym horyzoncie. Nie przypisujemy w ten sposób indywidualnych nagród. Ta diagnostyka może być znacznie wolniejsza od jednej EVAL.

## Testy i przeniesienie wag

~~~powershell
cargo test --offline -p simulation_core --test observation_tests --test civilian_turn_regression_tests --test b5b_storage_tests
python -m unittest ml_brain.tests.b5b_storage_projection
$env:B5B_STAGE_A = "target/b5b2/A"
$env:B5B_BACKEND = "cuda"
python -m unittest discover -s ml_brain/tests -v
$env:B5B_BACKEND = "python"
python -m unittest -v ml_brain.tests.test_b5b_resume
~~~

Przykład importu wag CUDA M4 na CPU w osobnej sesji PowerShell z tym samym mostem i PYTHONPATH. Ustawienie CUDA_VISIBLE_DEVICES ukrywa kartę przed tym procesem. Import rozpoczyna nową eksplorację.

~~~powershell
$env:CUDA_VISIBLE_DEVICES = "-1"
$env:OMP_NUM_THREADS = "1"
python -m ml_brain.scripts.batch fine-tune target/b52-import --config target/b5b2/A/partitioned-v999-s42-cuda/config.json --backend cpu --source target/b5b2/A/partitioned-v999-s42-cuda --until 1
~~~
