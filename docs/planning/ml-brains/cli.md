# CLI ML Brains

Polecenia uruchamiaj w głównym katalogu checkoutu. CLI wymaga Pythona 3.11
lub nowszego i binarki `simulation_bridge`. Referencje i replay działają
bez kluczy API oraz bibliotek backendów modelowych.

```powershell
cargo build -p simulation_core --bin simulation_bridge
$env:SIMULATION_BRIDGE = (Resolve-Path target/debug/simulation_bridge.exe).Path
$revision = git rev-parse HEAD

python -m ml_brain run scenarios/experiments/ml-brains-reference-run.toml --bridge $env:SIMULATION_BRIDGE --output target/ml-brains/reference-run --revision $revision
python -m ml_brain compare scenarios/experiments/ml-brains-reference-compare.toml --split validation --bridge $env:SIMULATION_BRIDGE --output target/ml-brains/reference-compare --revision $revision
python -m ml_brain replay target/ml-brains/reference-compare/smoke/2026/reference --bridge $env:SIMULATION_BRIDGE --mode full
python -m ml_brain replay target/ml-brains/reference-compare/smoke/2026/idle-nation --bridge $env:SIMULATION_BRIDGE --mode full
```

Wybierz nowe katalogi wyjściowe przy każdym uruchomieniu. `--revision`
podaje rewizję kodu zapisywaną w manifeście i raporcie porównania.
Test integracyjny z politykami referencyjnymi obu ról uruchamia polecenie
`python -m unittest discover -s ml_brain/tests -p test_brains_smoke.py`.

## Konfiguracja TOML

[Przykład run](../../../scenarios/experiments/ml-brains-reference-run.toml) i
[przykład compare](../../../scenarios/experiments/ml-brains-reference-compare.toml)
zawierają komplet ustawień referencyjnych.

| Pole | Znaczenie |
| --- | --- |
| `version` | Wersja konfiguracji, obecnie `1`. |
| `policy_seed` | Całkowity seed polityk. Przypisania wyprowadzają z niego seed osobno dla roli, aktora i tury. |
| `actor_timeout_s` | Dodatni, skończony limit czasu pojedynczej decyzji w sekundach. |
| `turn_decision_timeout_s` | Dodatni, skończony wspólny limit zbierania decyzji dla tury w sekundach. |
| `bridge_timeout_s` | Dodatni, skończony limit pojedynczej wymiany z Rustem w sekundach. |
| `[decision_contract]` | Włącza kontrakt kandydatów. Domyślnie `version = 3`. Można jawnie wybrać `version = 1` lub `version = 2`. Opcjonalne `command_limit` to limit komend na aktora i turę, domyślnie 4. Wartość 0 pozwala na abstencję. |
| `[agents.<klucz>]` | Wybiera typ decydenta. Klucz służy do przypisań. |
| `[assignment.nation]`, `[assignment.settlement]` | Mapy dziesiętnych ID aktorów na klucze agentów, osobne dla każdej roli. |
| `[assignment.defaults]` | Opcjonalne klucze `nation` i `settlement` dla aktorów bez jawnego przypisania. |

Dla `run` podaj `scenario` jako ścieżkę bezwzględną lub względną od
katalogu roboczego, `scenario_seed` jako nieujemną liczbę całkowitą z
zakresu 64 bitów i `expected_turn_limit` zgodny z `turn_limit` scenariusza.
Opcjonalne `variant` domyślnie ma wartość `baseline`.

Sekcja `[decision_contract]` działa w `run` i `compare`. V3 obejmuje 10 typów
akcji osad i 16 typów akcji państw. Runner zapisuje wersję i limit w dzienniku,
a `replay` przywraca je przy resecie. Odtworzenie istniejącego artefaktu
wymaga bridge’a o haszu zapisanym w manifeście.
[Kontrakt decyzji V3](../../architecture/implementation/turn_contract.md#decision-candidates-v3)

Dla `compare` podaj co najmniej jedno `[[scenarios]]` z polami `id`,
`path` i `expected_turn_limit` oraz `[seeds]` z rozłącznymi, niepustymi
listami unikatowych seedów `validation` i `test`. Obowiązuje ten sam
zakres seedów scenariusza co w `run`. Opcjonalne `baseline_id` ma wartość
domyślną `baseline`. Ścieżki scenariuszy macierzy są względne od
katalogu pliku macierzy i mogą być bezwzględne. Tabela `[alternative]` z
polami `id`, `role`, `actor_id` i `agent` zmienia jedno przypisanie
wariantu bazowego. Każde `[[metrics]]` wybiera serię na zamknięciu
ostatniej tury przez `metric`, opcjonalne `scope` (domyślnie `scenario`)
i opcjonalne `material`. Zakresy `nation` i `settlement` wymagają
`actor_id`, a `scenario` i `operations` go pomijają. Identyfikatory
scenariuszy i wariantów składają się z liter ASCII, cyfr, `_` i `-`.
Różnice są liczone jako wariant bazowy minus alternatywa.

### Agenci i backendy

`kind = "reference_nation"` i `kind = "reference_settlement"` wybierają
referencję odpowiedniej roli. `kind = "abstain"` wymaga pola `role` i
zwraca świadomy brak akcji. `kind = "model"` wymaga pola `role` oraz
klucza `backend` wskazującego tabelę `[backends.<klucz>]`. Rola ma wartość
`nation` lub `settlement`. Przypisz agenta modelowego do aktora lub ustaw
jego klucz jako wartość domyślną dla roli.

```toml
[agents.model_nation]
kind = "model"
role = "nation"
backend = "local_falcon"

[backends.local_falcon]
kind = "falcon"
device = "cpu"
dtype = "bfloat16"
max_new_tokens = 512
local_files_only = true
```

Falcon używa przypiętej rewizji `tiiuae/falcon-7b-instruct`. Powyższe
wartości są domyślne. Dozwolone urządzenia to `cpu` i `cuda`, a typy
danych to `bfloat16`, `float16` i `float32`. Przy `local_files_only = true`
wagi muszą już znajdować się w cache. Zależności backendu zawiera
[`ml_brain/requirements-falcon.txt`](../../../ml_brain/requirements-falcon.txt).
Rewizja wag jest przypięta w [kodzie backendu](../../../ml_brain/backends/falcon.py).

```toml
[agents.model_settlement]
kind = "model"
role = "settlement"
backend = "responses"

[backends.responses]
kind = "openai"
model = "gpt-5.4-mini-2026-03-17"
max_output_tokens = 512
```

OpenAI Responses wymaga jawnego modelu obsługującego Structured Outputs
i klucza `OPENAI_API_KEY` w środowisku. Domyślny limit wyjścia to 512
tokenów. Fasada korzysta z deadline’u decyzji i wykonuje żądanie bez ponowień.
Każdy przebieg tworzy własne instancje użytych agentów i backendów.
Porównanie sprawdza ustawienia aktywnych backendów obu wariantów oraz
wymagane poświadczenia przed rozpoczęciem przebiegów. Walidacja ich
konstruktorów nie wykonuje inferencji. Nieużywane backendy nie są
uruchamiane.

[Diagnostyka dostawcy](../../../ml_brain/scripts/ml_brains_provider_probe.py)
sprawdza po jednej decyzji modelowej dla każdej roli na obserwacji z Rust.
Opcje pokazuje `python -m ml_brain.scripts.ml_brains_provider_probe --help`.

### Demo Jev

[Konfiguracja dema](../../../scenarios/experiments/ml-brains-jev-demo.toml)
przypina `jev-1.14.0`, kontrakt V3, N=1 i seedy 2026 oraz 17. Jev
prowadzi osadę 0 przez cztery tury. Drugą osadę i państwo prowadzą
polityki referencyjne. Backend wysyła pytania Choice do System One.
Jeden limit czasu obejmuje wszystkie pytania w danej decyzji.
[Modele TypeSafe](https://docs.typesafe.ai/models) · [API System One](https://docs.typesafe.ai/api/system-one)

Ustaw `TYPESAFE_API_KEY` w środowisku procesu uruchamiającego probe i demo.
Wykonaj polecenia z katalogu repozytorium i użyj tej samej binarki
`simulation_bridge` do probe, dema i replay. Wybierz nowy katalog docelowy
dla każdego przebiegu.

```powershell
$revision = git rev-parse HEAD
$episode = "target/ml-brains/jev-demo"
python -m ml_brain.scripts.ml_brains_provider_probe jev --bridge $env:SIMULATION_BRIDGE --deadline-s 30 --command-limit 1
if ($LASTEXITCODE -ne 0) { throw "Probe Jev nie przeszedł dla obu ról" }
python -m ml_brain run scenarios/experiments/ml-brains-jev-demo.toml --bridge $env:SIMULATION_BRIDGE --output $episode --revision $revision
if ($LASTEXITCODE -ne 0) { throw "Demo Jev nie ukończyło rozgrywki" }
python -m ml_brain replay $episode --bridge $env:SIMULATION_BRIDGE --mode full
if ($LASTEXITCODE -ne 0) { throw "Full replay nie potwierdził dema" }

$events = Get-Content "$episode/turns.jsonl" | ForEach-Object { ConvertFrom-Json -InputObject $_ }
$outcomes = $events | Where-Object kind -eq result | ForEach-Object {
    $_.result.settlement_decisions | Where-Object settlement_id -eq 0 | ForEach-Object { $_.results.outcome }
}
if (-not ($outcomes | Where-Object status -eq applied)) { throw "Rust nie zaakceptował żadnej komendy Jev" }
$events | Where-Object kind -eq intent | ForEach-Object {
    $_.choices | Where-Object { $_.role -eq 'settlement' -and $_.entity_id -eq 0 } |
        Select-Object status, provider
} | ConvertTo-Json -Depth 4
```

Wynik probe obejmuje model z odpowiedzi dostawcy, tokeny, liczbę wywołań
i czas decyzji osobno dla obu ról. Te same pomiary dla decyzji Jev w
demie zapisują się w polu `provider` zdarzenia `intent`. Manifest zapisuje
model skonfigurowany dla przebiegu. Pusty pakiet po STOP daje `abstain`,
błąd dostawcy daje `backend_error`, a odrzuconą przez Rust komendę widać
jako `rejected` w zdarzeniu `result`. Full replay odtwarza z dziennika
wszystkie cztery potwierdzone tury bez klucza TypeSafe.

## Artefakty i kody wyjścia

`run` publikuje `manifest.json`, `turns.jsonl` i `metrics.csv` pod
`--output` po potwierdzeniu całego horyzontu przez Rust. Sekcja
`execution` manifestu zapisuje wariant, ustawienia trzech limitów czasu
i konfigurację użytych agentów wraz z kluczami backendów agentów modelowych.
`compare` zapisuje przebiegi pod
`<output>/<scenario-id>/<scenario-seed>/<variant-id>/` i raport
`<output>/comparison.json`. Raport ma ścieżki przebiegów, przyczyny
nieukończeń, liczniki pełnych i wykluczonych par oraz wyniki metryk z
mianownikami. Para z niepełnym przebiegiem nie wchodzi do estymacji
różnic. Rozpoczęty, niepełny przebieg zostaje w katalogu
`.staging-<wariant>-<sufiks>` obok docelowego katalogu.

`replay` uruchamia świeży Rust, sprawdza hasze wejść i reset oraz
odtwarza zapisane bajty potwierdzonych kroków. `full` wymaga opublikowanego
artefaktu. Tryb `confirmed-prefix` akceptuje katalog roboczy i raportuje
ostatnią potwierdzoną turę, oczekujący krok i dostępną przyczynę przerwania.
Jeśli przeniesiono scenariusz, podaj `--scenario` ze ścieżką do kopii o
zgodnych haszach. `--bridge-timeout-s` nadpisuje limit replay równy
domyślnie 30 sekund.

Do odtworzenia artefaktów sprzed ujednolicenia kontraktu użyj rewizji
runnera i binarki bridge’a zapisanych dla tamtego przebiegu.

Ustaw `$stagingArtifact` na `artifact_path` przerwanego przebiegu z raportu
`run` lub z wpisu w `pairs[].runs[]` w raporcie `compare`.

```powershell
python -m ml_brain replay $stagingArtifact --bridge $env:SIMULATION_BRIDGE --mode confirmed-prefix
```

Raport JSON trafia na standardowe wyjście, a błędy wejścia i weryfikacji
na standardowe wyjście błędów. Kod `0` oznacza udane wykonanie
wybranego trybu, także poprawne odtworzenie niepełnego prefiksu. Kod `1`
oznacza nieukończony `run` albo co najmniej jedną wykluczoną parę w
`compare` i zachowany raport. Kod `2` oznacza błąd wywołania, wejść lub
weryfikacji, w tym odrzucenie pełnego replay niepełnego artefaktu.
