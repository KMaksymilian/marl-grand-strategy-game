# Przekazanie ML-05–ML-09

Historyczny zapis wdrożenia i weryfikacji. Bieżące polecenia są w
[przewodniku CLI](cli.md).

## Weryfikacja wspólnej binarki

Uruchom w katalogu głównym checkoutu.

```powershell
cargo test -p simulation_core --lib --bins --test turn_contract_tests --test turn_contract_v2_tests --test nation_tests --test scenario_tests --quiet
cargo build -p simulation_core --bin settlement_bridge
$env:PYTHONPATH = (Resolve-Path ml_brain/src).Path
$env:SETTLEMENT_BRIDGE = (Resolve-Path target/debug/settlement_bridge.exe).Path
python -m unittest discover -s ml_brain/tests -v
```

Przeszły 372 testy Rust i 73 testy Pythona bez pominięć. Oba przebiegi
ML-04 potwierdziły tę samą kolejność rozstrzygnięć. Z subsydium karawana
została przyjęta, a bez niego Rust zwrócił `insufficient_gold`.
Przeszły też v1 i IPPO z treningiem, zapisem i pełnym epizodem na CPU.
Do testów Pythona użyto Python 3.13, PyTorch 2.12.0+cpu i binarki
`settlement_bridge.exe` o SHA-256
`5572e9cbbff08e662d766cebc45f6a1c4cb953732b7e1d20233793326f739e5d`.

## ML-05 · Metryki i pary

`TurnEvaluator()` jest portem `evaluator` w `EpisodeOrchestrator`.
Wiersz ma pola `turn,scope,actor_id,metric,material,value`. Tura oznacza
zamknięcie. JSON `null` i pusta komórka CSV oznaczają brak wartości.
`0` jest wartością. Wielkości materiałowe używają wewnętrznych jednostek Rust.
Wiersz `material_series:<metryka>` oznacza, że pominięty materiał ma ilość 0.

`PairedExperimentRunner.from_toml(..., revision=...)` generuje plany z
[konfiguracji porównania](../../../ml_brain/tests/fixtures/brains/paired-evaluation.toml).
Wywołanie `compare(split, run, metrics)` oddaje różnice wariant bazowy minus
alternatywa na zamknięciu pełnych par wraz z licznością dla każdej metryki.
Fixture z jedną podmianą przypisania nacji obejmuje trzy pełne pary spośród
czterech. Na scenariuszu `smoke` dla seeda 2027 subsydium dało różnicę −1
odrzuconej komendy i +3 złota subsydium. Niepewny krok wyklucza parę.

`market_trades` i `market_trade_units` pochodzą z rynku gospodarza.
`trade_received` rejestruje oddzielnie zwroty handlowe, w tym ładunek i
zwolnione rezerwacje łącznie, zgodnie z projekcją v2. Po zaniku nacji brakujące
wartości zamknięcia pozostają puste, a potwierdzone efekty komend są dostępne.
Pomiary operacyjne obejmują opóźnienie i dostępne liczby tokenów.

## ML-06 · Artefakt i replay

Podaj ten sam scenariusz, binarkę, seedy i przypisania do
`EpisodeJournal(destination, binary_path=..., scenario_path=..., revision=...,
scenario_seed=..., policy_seed=..., assignments=...)` oraz do orkiestratora.
`journal.artifact_path` wskazuje katalog dziennika. Po pełnym horyzoncie
katalog zawiera `manifest.json`, `turns.jsonl` i `metrics.csv`.

`EpisodeReplay(journal.artifact_path, binary_path=...).run()` uruchamia świeży
most Rust, sprawdza reset, wysyła dokładne bajty potwierdzonych kroków i
porównuje pełne wyniki. Przykład pełny potwierdza jedną turę. Po utracie
odpowiedzi drugiej tury `run(mode="confirmed-prefix")` potwierdza turę 1
i raportuje oczekujące żądanie z otwarcia tury 1 ze statusem `step_unknown`.

## ML-07 · Referencje

Zarejestruj `ReferenceNationAgent()` i `ReferenceSettlementAgent()` z
`marl_env.brains.reference` w rejestrach właściwych ról. Na prawdziwym
moście, dla seeda 2026, Rust przyjął subsydium 3 złota i dwie oferty rynkowe.

## ML-08 · Falcon

Sześć testów atrapy workera pokrywa obie fasady, niepoprawny JSON, zamknięcie procesu,
timeout odczytu i zapisu oraz wznowienie na kolejnym wywołaniu.
Mały losowo zainicjalizowany model sprawdził wykonywanie inferencji przez
Transformers 5.8.1 i PyTorch 2.12.0 na CPU. Dwa wywołania zużyły po 2 tokeny
wejścia i 3 wyjścia. Zimne wywołanie zajęło 8,614 s, ciepłe 0,011 s,
a szczyt pamięci procesu wyniósł odpowiednio 443 375 616 i 443 453 440 bajtów.

Próba z docelowymi wagami wymaga lokalnej kopii `tiiuae/falcon-7b-instruct`
w rewizji `8782b5c5d8c9290412416618f36a133653e85285`. Próba offline
zakończyła się błędem przed inferencją dla obu ról. Cache nie zawierał
konfiguracji ani żadnego z dwóch plików wag. Dostępne było około 8,9 GiB RAM i
6922 MiB VRAM, a zainstalowana kompilacja PyTorch używała CPU.
[Przypięta rewizja wag](https://huggingface.co/tiiuae/falcon-7b-instruct/tree/8782b5c5d8c9290412416618f36a133653e85285)

```powershell
python -m pip install -r ml_brain/src/requirements-falcon.txt
python -c "from huggingface_hub import snapshot_download; snapshot_download('tiiuae/falcon-7b-instruct', revision='8782b5c5d8c9290412416618f36a133653e85285', allow_patterns=['*.json','*.safetensors'])"
python ml_brain/scripts/ml_brains_provider_smoke.py falcon --bridge $env:SETTLEMENT_BRIDGE --device cpu --dtype bfloat16 --max-output-tokens 512 --deadline-s 180
```

Pierwszy deadline obejmuje start i ładowanie modelu. Wynik zawiera czas
całego wywołania, czas inferencji i maksimum RSS procesu. Dla `--device cuda`
oraz kompatybilnego PyTorch raport zawiera też szczyt rezerwacji PyTorch na GPU.

## ML-09 · OpenAI Responses

Dziewięć testów transportu korzysta z atrapy HTTPS. Sprawdza Structured Outputs dla obu
ról, odmowę, deadline, błędy HTTP i wadliwe odpowiedzi. Każda próba wysyła jedno
żądanie. Raport nie zawiera treści żądania ani odpowiedzi.

W środowisku testowym brakowało `OPENAI_API_KEY` i zatwierdzonego budżetu.
Po udostępnieniu obu poniższa próba wysyła do dwóch żądań. Limit wynosi 512
tokenów wyjścia na żądanie. Raport zawiera model zwrócony przez dostawcę,
tokeny wejścia i wyjścia, czas oraz status dla każdej roli.
[Model GPT-5.4 mini](https://developers.openai.com/api/docs/models/gpt-5.4-mini) · [Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs)

```powershell
python ml_brain/scripts/ml_brains_provider_smoke.py openai --bridge $env:SETTLEMENT_BRIDGE --model gpt-5.4-mini-2026-03-17 --max-output-tokens 512 --deadline-s 30
```

Obie próby zaczynają od tego samego resetu Rust i używają seedów scenariusza
2026 i polityk 17. Wykonują po jednej decyzji dla nacji i dla pierwszej osady
przez publiczne fasady. Zintegrowane komendy eksperymentu są opisane w
[ML-10](tasks/ML-10.md).
