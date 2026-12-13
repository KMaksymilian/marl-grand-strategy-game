# Jev Stage II krok po kroku

Zacznij w głównym katalogu repozytorium. Potrzebujesz Pythona 3.12 lub
nowszego, Git i do symulacji narzędzi Rust z Cargo lub gotowego
`simulation_bridge`. Jev korzysta z biblioteki standardowej Pythona.
Pierwsza kompilacja może pobrać zależności Cargo.

## 1. Sprawdź projekt bez opłat

Uruchom jedno z poleceń odpowiednio w PowerShell lub Bash.

```powershell
.\scripts\jev-smoke.ps1
```

```bash
bash scripts/jev-smoke.sh
```

Domyślny tryb `Offline` buduje bridge w profilu release i uruchamia testy
z lokalnymi odpowiedziami Jeva. Nie wymaga klucza i nie łączy się z TypeSafe.
Jeśli ustawisz `SIMULATION_BRIDGE`, skrypt użyje wskazanej binarki.

## 2. Skonfiguruj klucz prywatnie

Wybierz jeden sposób. Zmienna procesu ma pierwszeństwo, nawet gdy jest
pusta. Tylko przy jej braku rzeczywisty backend szuka pliku `.env`
w katalogu głównym projektu.

- **Plik lokalny.** Skopiuj [.env.example](../../../.env.example) jako
  `.env`, jeśli plik jeszcze nie istnieje. W prywatnym edytorze wpisz wartość
  po `TYPESAFE_API_KEY=` i zapisz plik w UTF-8. Użyj jednego przypisania,
  bez komentarza na końcu wiersza. Loader nie wykonuje poleceń powłoki.
  Sprawdź ignorowanie pliku przez `git check-ignore .env`.
- **PowerShell.** Wpisz sekret w ukrytym polu odczytu.

```powershell
$secret = Read-Host "TypeSafe API key" -AsSecureString
$env:TYPESAFE_API_KEY = [System.Net.NetworkCredential]::new("", $secret).Password
$secret.Dispose()
```

- **Bash.** Wpisz sekret po wyświetleniu pytania.

```bash
read -rsp "TypeSafe API key: " TYPESAFE_API_KEY
export TYPESAFE_API_KEY
echo
```

Po pracy usuń zmienną przez `Remove-Item Env:TYPESAFE_API_KEY` w PowerShell
lub `unset TYPESAFE_API_KEY` w Bash. Nie publikuj klucza w czacie, TOML,
argumentach CLI, raportach ani w Git. Ignorowanie pliku nie usuwa sekretu
z historii. W razie ujawnienia unieważnij klucz i wygeneruj nowy.
Jeśli kiedyś dodasz testy płatne w CI, użyj GitHub Actions Secrets
w ręcznie uruchamianym zadaniu na zaufanym kodzie. Nie udostępniaj sekretu
niezaufanym zmianom ani nie uruchamiaj testów płatnych przy każdym pushu lub PR.

## 3. Wybierz pojedynczy test płatny

**Każde polecenie z poniższej tabeli może spowodować opłatę.** Wybierz
jedną komórkę. Zacznij od łączności i sprawdź wynik przed dalszymi próbami.

| Cel | PowerShell | Bash | Maks. żądań |
| --- | --- | --- | ---: |
| Łączność bez Rust | `.\scripts\jev-smoke.ps1 -Mode Connection` | `bash scripts/jev-smoke.sh Connection` | 1 |
| Osada 0 | `.\scripts\jev-smoke.ps1 -Mode Settlement` | `bash scripts/jev-smoke.sh Settlement` | 40 |
| Państwo 0 | `.\scripts\jev-smoke.ps1 -Mode Nation` | `bash scripts/jev-smoke.sh Nation` | 40 |

`Connection` wysyła jedno pytanie z opcjami `produce_food` i `produce_wood`.
Oba identyfikatory są poprawne. `RESULT: PASS` potwierdza łączność
i dekodowanie. Próba nie ocenia jakości strategii. Raport pokazuje status
HTTP, czas odpowiedzi i dostępne metadane tokenów. Kody wyjścia to 0
dla sukcesu, 1 dla nieudanej próby oraz 2 dla błędu konfiguracji lub argumentów.

[Konfiguracja osady](../../../scenarios/experiments/ml-brains-jev-smoke.toml)
i [konfiguracja państwa](../../../scenarios/experiments/ml-brains-jev-nation-smoke.toml)
używają [mapy demonstracyjnej](../../../scenarios/ml-brains-jev-demo.toml)
z jednym państwem i dwiema osadami. Jev steruje jednym aktorem, pozostali
stosują polityki referencyjne. Jedno państwo nie ma partnera do traktatu,
więc test offline sprawdza dyplomację na dodatkowych danych. Model
`jev-1.14.0` figuruje w [katalogu TypeSafe](https://docs.typesafe.ai/models).
Dostęp konkretnego konta sprawdzisz przez `Connection`.

Silnik zbiera decyzje sekwencyjnie w kontrakcie V3. Jev używa `adaptive`
i przestrzeni `discrete-v1` z `top_k = 8`. Każdy aktor może wydać jedną
komendę na turę albo zakończyć wybór przez `stop`. Limit Jeva wynosi
10 żądań na decyzję × 4 tury × 1 aktor = 40 żądań na epizod przy stałej
obsadzie. Uruchomienie wszystkich trzech trybów po jednym razie oznacza
maksymalnie 81 żądań. Symulacje nie wykonują dodatkowej próby łączności.
**Liczba żądań nie ogranicza tokenów ani kosztów.**

## 4. Sprawdź wynik i zużycie

Skrypty symulacji wypisują ścieżkę `Episode directory` z unikalnym
identyfikatorem pod `target/ml-brains/` i raport JSON po ukończeniu epizodu.
Zachowaj tę ścieżkę jako `$out` do poniższych poleceń. Przy ponownym
uruchomieniu ręcznym wybierz nową nazwę. CLI odrzuca istniejący katalog.

| Plik | Co sprawdzić |
| --- | --- |
| `manifest.json` | Rewizję Git w `revision`, model i przestrzeń w `backends.jev`, seedy, kontrakt i przypisania. Rewizja HEAD nie opisuje niezapisanych w commicie zmian. |
| `turns.jsonl` | W zdarzeniu `intent` sprawdź `choices[].actions`, status, czas decyzji i `provider.calls`. W `result` odszukaj aktora w `nation_decisions` lub `settlement_decisions`, a w `results[].outcome` wynik komendy i przyczynę odrzucenia. |
| `metrics.csv` | W sekcji `operations` sprawdź liczbę wywołań, pytań i brakujących pomiarów. |

Raport `episode_usage` obejmuje aktorów Jeva i grupuje ich według roli
w `by_role`. Sprawdź `turns`, `decisions` (pakiety), `requests`, `questions`,
`applied`, `rejected`, `timeouts`, `backend_errors` i `invalid_outputs`.
Jedno żądanie może zawierać wiele pytań. `decision_seconds` sumuje dostępne
czasy decyzji backendu, a `transport_seconds` czasy transportu. Porównaj je
z licznikami `timed_decisions` i `timed_requests`. Pojedyncza odmowa Rust
lub `stop` nie przesądza o awarii komunikacji. Samo ukończenie czterech tur
również nie potwierdza sukcesu Jeva. Skrypt sprawdza dodatkowo błędy,
timeouty i liczniki decyzji oraz żądań.

`confirmed_input_tokens`, `confirmed_output_tokens` i `confirmed_cached_tokens`
obejmują metadane podane przez dostawcę. Sprawdź również `unknown_*_calls`,
`unreported_decisions` i `usage_complete`. Brak pomiaru (`unknown` lub `null`)
nie oznacza braku opłaty. Przy pełnych danych wejścia i wyjścia można podać
obie stawki w USD za milion tokenów. `estimated_usd` wykorzystuje te dwie
stawki bez osobnego rabatu za cache. Nie dodawaj tokenów cache do wejścia.
`billed_usd` pozostaje `null`. Ostateczną kwotę sprawdź u dostawcy.

## 5. Alternatywa bez skryptów

Przygotowanie i testy offline w PowerShell

```powershell
cargo build --release --bin simulation_bridge
$env:SIMULATION_BRIDGE = (Resolve-Path target/release/simulation_bridge.exe).Path
python -m unittest discover -s ml_brain/tests
```

Przygotowanie i testy offline w Bash na Linux lub macOS

```bash
cargo build --release --bin simulation_bridge
export SIMULATION_BRIDGE="$PWD/target/release/simulation_bridge"
python3 -m unittest discover -s ml_brain/tests
```

Jeśli używasz innego katalogu docelowego Cargo, dostosuj ścieżkę.
Samodzielna **płatna** próba łączności bez bridge’a w PowerShell
(w Bash użyj `python3` zamiast `python`)

```powershell
python -m ml_brain.scripts.ml_brains_provider_probe --provider jev
```

Zachowaj `--provider`. Pozycyjny argument `jev` z `--bridge` uruchamia
starszy test dwóch ról, który może wykonać wiele żądań.

Jeden **płatny** epizod osady w PowerShell. Dla państwa zmień wartość
`$variant` na `jev-nation-smoke` przed wykonaniem bloku.

```powershell
$variant = "jev-smoke"
$out = "target/ml-brains/$variant-$([guid]::NewGuid().ToString('N'))"
python -m ml_brain run "scenarios/experiments/ml-brains-$variant.toml" `
    --bridge $env:SIMULATION_BRIDGE --output $out --revision (git rev-parse HEAD)
```

Odpowiednik w Bash. Dla państwa ustaw `variant=jev-nation-smoke`.

```bash
variant=jev-smoke
out="target/ml-brains/$variant-$(python3 -c 'import uuid; print(uuid.uuid4().hex)')"
python3 -m ml_brain run "scenarios/experiments/ml-brains-$variant.toml" \
    --bridge "$SIMULATION_BRIDGE" --output "$out" --revision "$(git rev-parse HEAD)"
```

Raport i replay ukończonego epizodu działają offline, bez klucza i bez nowych
zapytań. Użyj tej samej binarki bridge’a i niezmienionego scenariusza.
Opcjonalne ostatnie polecenie wymaga podania własnych stawek z kropką
dziesiętną w zmiennych `$inputRate` i `$outputRate`.

```powershell
python -m ml_brain.scripts.episode_usage $out
python -m ml_brain replay $out --bridge $env:SIMULATION_BRIDGE --mode full
python -m ml_brain.scripts.episode_usage $out --input-rate $inputRate --output-rate $outputRate
```

```bash
python3 -m ml_brain.scripts.episode_usage "$out"
python3 -m ml_brain replay "$out" --bridge "$SIMULATION_BRIDGE" --mode full
python3 -m ml_brain.scripts.episode_usage "$out" --input-rate "$inputRate" --output-rate "$outputRate"
```

## Diagnostyka

| Wynik próby łączności | Co sprawdzić |
| --- | --- |
| `TYPESAFE_API_KEY is missing.` lub błąd formatu | Źródło i format klucza. Dopuszczalne są drukowalne znaki ASCII bez spacji. |
| HTTP 401 | Ważność klucza. |
| HTTP 402 lub 403 | Saldo i uprawnienia konta do modelu. |
| HTTP 429 | Limity dostawcy. |
| HTTP 5xx | Stan usługi TypeSafe. |
| Timeout lub HTTP 408 | Limit czasu i dostępność usługi. |
| Błąd transportu | Sieć, DNS, certyfikaty TLS. |
| Niepoprawny JSON lub błąd wyboru | Strukturę odpowiedzi lub zgodność identyfikatora z opcjami. Sam HTTP 200 nie wystarczy. |

Transport nie ponawia automatycznie żądań. Po przerwaniu połączenia
dostawca mógł już naliczyć opłatę. Przed kolejnym uruchomieniem sprawdź
rozliczenie. Dla przerwanego epizodu zobacz [replay potwierdzonych tur](cli.md#artefakty-i-kody-wyjścia).
