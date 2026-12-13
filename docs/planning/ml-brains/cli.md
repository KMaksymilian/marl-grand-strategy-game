# CLI ML Brains

Polecenia uruchamiaj w głównym katalogu checkoutu. Projekt wymaga Pythona 3.12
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
| `actor_workers` | Opcjonalna liczba równoległych pracowników w `run` i `compare`, od 1 do 64. Domyślna wartość 1 zachowuje kolejność sekwencyjną. |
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
z nazwą dostawcy jako argumentem pozycyjnym i `--bridge` sprawdza po jednej
decyzji modelowej dla każdej roli na obserwacji z Rust. Opcja `--provider jev`
wykonuje jedno płatne żądanie bez Rust.
Opcje pokazuje `python -m ml_brain.scripts.ml_brains_provider_probe --help`.

### Jev i budżet wywołań

Pierwsze uruchomienie opisuje [Jev Stage II krok po kroku](jev-smoke.md).
Znajdziesz tam bezpłatny tryb domyślny, próbę łączności i dwa eksperymenty
z limitem 40 żądań każdy.

[Scenariusz demonstracyjny](../../../scenarios/experiments/ml-brains-jev-demo.toml)
przypisuje Jeva do osady 0 na cztery tury. Pozostali aktorzy używają
polityk referencyjnych. Jev wymaga sekcji `[decision_contract]` z wersją 3.
Limit jednej komendy w przykładzie dotyczy akcji gry. Wybór jej typu
i parametrów może wymagać kilku żądań.

Uruchomienie `run` z tym plikiem lub diagnostyki dostawcy `jev` wysyła
płatne żądania do TypeSafe. Przed takim eksperymentem ustal budżet
i ustaw `TYPESAFE_API_KEY` w środowisku procesu lub lokalnym pliku `.env`.
Przykładowa zmiana tabeli w kopii pliku demonstracyjnego ogranicza
każdą decyzję do sześciu żądań, czyli maksymalnie 24 dla tej jednej osady
w czterech turach.

```toml
[backends.jev]
kind = "jev"
model = "jev-1.14.0"
strategy = "adaptive"
compact = true
keep_alive = true
max_connections = 4
max_requests = 6
```

| Ustawienie | Działanie |
| --- | --- |
| `model` | Domyślnie `jev-1.14.0`. Zapisz też identyfikator zwrócony przez dostawcę, zwłaszcza gdy używasz aliasu. |
| `strategy` | `sequential` wybiera kolejno, `batch` grupuje wybrane pytania warunkowe, a domyślne `adaptive` może dodatkowo przedstawić małą grupę par parametrów jako pojedynczy wybór. Jednoznaczne etapy rozstrzyga klient. |
| `bins` | Starsza siatka od 2 do 65536 punktów, wyklucza się z `space`. Pominięcie obu ustawień zachowuje pełne domeny V3. |
| `space` | Opcjonalna tabela konfiguracji przestrzeni decyzji Stage II. Wersja i rozwinięte ustawienia trafiają do metadanych backendu. |
| `compact` | Domyślnie `true`. Klient buduje skrót przy wyborze typu akcji i dobiera szczegóły do pytania. |
| `keep_alive`, `max_connections` | Domyślnie klient ponownie używa połączeń i obsługuje do 4 żądań równocześnie na instancję backendu. Dozwolony limit wynosi 1–64. |
| `max_requests` | Opcjonalna dodatnia liczba całkowita. Jeśli następny etap wymagałby przekroczenia limitu, aktor kończy z `backend_error` i traci cały pakiet. Bez pola nie ma dodatkowego limitu liczby żądań. |

`max_requests` nie ogranicza liczby tokenów ani kwoty wydatków.
[TypeSafe](https://typesafe.ai/pricing) rozlicza wspólny stan raz na
żądanie i dolicza wszystkie pytania. Diagnostyka dostawcy ma własne
ustawienia i nie czyta tabeli z pliku eksperymentu.

Aby równolegle zbierać decyzje, wpisz np. `actor_workers = 4` przed
pierwszą tabelą TOML. Aktorzy decydują na podstawie tego samego otwarcia
tury, każdy w granicach własnej widoczności. Współdzielony backend musi
jawnie obsługiwać współbieżność, jak Jev. Przy pracy równoległej oczekiwanie
w kolejce zużywa czas aktora. Orkiestrator przywraca kolejność ról i ID
przed wysłaniem jednego kroku do silnika.

### Stage II w konfiguracji eksperymentu

W kopii konfiguracji Jeva ustaw poniższe tabele. Zachowaj pozostałe
ustawienia backendu w tabeli nadrzędnej `[backends.jev]`. Jeśli klucz
backendu jest inny, wstaw jego nazwę zamiast `jev`.

```toml
[decision_contract]
version = 3
command_limit = 5

[backends.jev.space]
version = "discrete-v1"
quantities = true
prices = true
single_offer = true
trade_pairs = true
storage = true
compress = true
top_k = 8
```

W tabeli `space` wymagane jest tylko pole `version`. Pozostałe wartości
powyżej są domyślne. Kolejne przełączniki włączają poziomy ilości i podatku,
skalę cen, jedną pozycję handlową, planowanie par w handlu, profile magazynu
i dodatkową kompresję stanu. `strategy = "sequential"` wyłącza grupowanie.
`compact` steruje wcześniejszym doborem treści do pytania.
Ustaw `top_k = "all"`, aby wyłączyć ranking pól, lub podaj dodatnią liczbę
całkowitą. Do odtworzenia kontroli z PR #83 usuń tabelę `space` i pole
`bins`. Sprawdź budżet żądań osobno, bo sześć wywołań z przykładu
demonstracyjnego może nie wystarczyć do ukończenia pakietu.
[Definicje i ograniczenia Stage II](../../research/agent-infrastructure/stage-2-design.md)

### Weryfikacja offline

Po zbudowaniu bridge’a i ustawieniu `SIMULATION_BRIDGE` jak na początku
przewodnika uruchom poniższe polecenia bez klucza API.

```powershell
python -m unittest ml_brain.tests.test_brains_jev_demo ml_brain.tests.test_actor_scheduler
python -m ml_brain.scripts.bridge_benchmark --binary $env:SIMULATION_BRIDGE --repeat 1
python -m ml_brain.scripts.decision_benchmark target/ml-brains/states --capture $env:SIMULATION_BRIDGE
python -m ml_brain.scripts.actor_benchmark $env:SIMULATION_BRIDGE
```

Testy zastępują transport Jeva i sprawdzają m.in. odtworzenie demonstracji.
Pierwszy benchmark mierzy wymianę z Rustem i kodowanie danych. Drugi
zapisuje migawki do wskazanego katalogu i porównuje strategie na tych
samych danych. Wybierz nowy katalog, aby nie nadpisać poprzednich migawek.
Pomiń `--capture` wraz z argumentem, aby ponownie użyć zapisanych stanów.
Ostatni benchmark porównuje pełne rozgrywki z symulowanym czasem odpowiedzi.
Opcja `--trace` służy do osobnego pomiaru alokacji Pythona. Zobacz
[wyniki i ograniczenia pomiarów](../../research/agent-infrastructure/results.md).

Do porównania Stage II użyj osobnego katalogu migawek z limitem pięciu komend.
Pierwsze polecenie porównuje warianty A–I na tych samych stanach.
Drugie uruchamia krótką próbę z Rustem, a trzecie porównuje pełne epizody.
Wszystkie korzystają z lokalnych odpowiedzi skryptowych.

```powershell
python -m ml_brain.scripts.decision_benchmark target/ml-brains/states-stage-2 --stage-2 --capture $env:SIMULATION_BRIDGE --packets 1 3 5
python -m ml_brain.scripts.actor_benchmark $env:SIMULATION_BRIDGE --stage-2 --variants A I --packets 5 --turns 1 --workload trade
python -m ml_brain.scripts.actor_benchmark $env:SIMULATION_BRIDGE --stage-2 --variants A I --packets 1 3 5 --turns 100 --workload mixed
```

Opcja `--packets` podaje docelowe długości pakietów polityki skryptowej.
W każdym wariancie limit silnika wynosi pięć. Do wyboru są też obciążenia
`construction`, `workers`, `storage`, `tax` i `subsidies`.
`actor_benchmark --stage-2` używa domyślnie mapy `continental-training`
i seeda 2026. Parametry `--input-rate` i `--output-rate` określają hipotetyczne
stawki w USD za milion tokenów. Raport `episode_usage` dla zakończonych
epizodów CLI zawiera dodatkowy podział na role w `by_role`.

## Artefakty i kody wyjścia

`run` publikuje `manifest.json`, `turns.jsonl` i `metrics.csv` pod
`--output` po potwierdzeniu całego horyzontu przez Rust. Sekcja
`execution` manifestu zapisuje wariant, ustawienia trzech limitów czasu
i konfigurację użytych agentów wraz z kluczami backendów agentów modelowych.
Wartość `actor_workers` pojawia się w tej sekcji przy pracy równoległej.
W zdarzeniu `intent` w `turns.jsonl` pole `choices[].queue_s` opisuje
oczekiwanie aktora, a `choices[].provider.calls` zawiera dane poszczególnych
wywołań Jeva. W `metrics.csv` zakres `operations` rozdziela żądania
(`api_calls`) i pytania (`questions`). Sprawdź `unknown_input_calls`
i `unknown_output_calls` przed interpretacją sum tokenów. Po błędzie lub
przekroczeniu czasu suma może obejmować tylko potwierdzoną część zużycia.
Brak danych ma postać `null` w JSON i pustej komórki w CSV. Rozmiar
w bajtach nie określa liczby tokenów.

Zestawienie dla Jeva można policzyć offline z jednego lub kilku katalogów
ukończonych epizodów. Przykład zakłada artefakt pod `target/ml-brains/jev-demo`.

```powershell
python -m ml_brain.scripts.episode_usage target/ml-brains/jev-demo
```

Skrypt sprawdza sumę kontrolną dziennika i uwzględnia wyłącznie aktorów
przypisanych do TypeSafe w danej turze. Wskaźniki `tokens_per_decision`
i `tokens_per_applied_action` dzielą łączną liczbę tokenów wejścia i wyjścia
przez odpowiednio liczbę decyzji i liczbę komend zastosowanych przez Rust.
Przy niepełnych danych o zużyciu lub zerowym mianowniku wynik to `null`.
Pola `confirmed_*` pozwalają odczytać potwierdzoną część sum.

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
