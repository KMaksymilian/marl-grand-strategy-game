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
| Osada 0 | `.\scripts\jev-smoke.ps1 -Role Settlement` | `bash scripts/jev-smoke.sh --role settlement` | 40 |
| Państwo 0 | `.\scripts\jev-smoke.ps1 -Role Nation` | `bash scripts/jev-smoke.sh --role nation` | 40 |

`Connection` wysyła jedno pytanie z opcjami `produce_food` i `produce_wood`.
Oba identyfikatory są poprawne. `RESULT: PASS` potwierdza łączność
i dekodowanie. Próba nie ocenia jakości strategii. Raport pokazuje status
HTTP, czas odpowiedzi i dostępne metadane tokenów. Kody wyjścia to 0
dla sukcesu, 1 dla nieudanej próby oraz 2 dla błędu konfiguracji lub argumentów.

W Pythonie wybierz jedno z **płatnych** poleceń. Tryb `live` bez roli
wybiera osadę. Uruchomienie modułu bez argumentów pozostaje offline.

```bash
python -m ml_brain.scripts.jev_smoke --role settlement
python -m ml_brain.scripts.jev_smoke --role nation
```

[Wspólna konfiguracja](../../../scenarios/experiments/ml-brains-jev-smoke.toml)
ustala seedy scenariusza 2026 i polityki 17. Dla państwa skrypt zmienia
przypisanie w pamięci, bez zapisu TOML. Obie role korzystają
z [mapy demonstracyjnej](../../../scenarios/ml-brains-jev-demo.toml)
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
identyfikatorem pod `.local/experiments/agent-infrastructure/smoke/` i raport JSON po ukończeniu epizodu.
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

Skrypt sprawdza sumę kontrolną dziennika i uwzględnia wyłącznie aktorów
przypisanych do TypeSafe w danej turze. Wskaźniki `tokens_per_decision`
i `tokens_per_applied_action` dzielą łączną liczbę tokenów wejścia i wyjścia
przez odpowiednio liczbę decyzji i liczbę komend zastosowanych przez Rust.
Przy niepełnych danych o zużyciu lub zerowym mianowniku wynik to `null`.
Pola `confirmed_*` pozwalają odczytać potwierdzoną część sum.

### Raport i replay offline

Jeśli skrypt zbudował bridge w profilu release, ustaw w PowerShell
`$env:SIMULATION_BRIDGE = (Resolve-Path target/release/simulation_bridge.exe).Path`.
Przy własnym `CARGO_TARGET_DIR` dostosuj ścieżkę.
Raport i replay ukończonego epizodu działają offline, bez klucza i bez nowych
zapytań. Użyj tej samej binarki bridge’a i niezmienionego scenariusza.
Opcjonalne ostatnie polecenie wymaga podania własnych stawek z kropką
dziesiętną w zmiennych `$inputRate` i `$outputRate`.

```powershell
python -m ml_brain.scripts.episode_usage $out
python -m ml_brain replay $out --bridge $env:SIMULATION_BRIDGE --mode full
python -m ml_brain.scripts.episode_usage $out --input-rate $inputRate --output-rate $outputRate
```

## Własne eksperymenty

W kopii [demonstracji](../../../scenarios/experiments/ml-brains-jev-demo.toml)
ustaw w `[backends.jev]` np. `max_requests = 6`. Przy jednej osadzie
i czterech turach daje to do 24 płatnych żądań. Diagnostyka dostawcy
ma własne ustawienia i nie czyta TOML. Sprawdź [cennik TypeSafe](https://typesafe.ai/pricing).

| Ustawienie | Działanie |
| --- | --- |
| `model` | Domyślnie `jev-1.14.0`. Zapisz też identyfikator zwrócony przez dostawcę, zwłaszcza gdy używasz aliasu. |
| `strategy` | `sequential` wybiera kolejno, `batch` grupuje wybrane pytania warunkowe, a domyślne `adaptive` może dodatkowo przedstawić małą grupę par parametrów jako pojedynczy wybór. Jednoznaczne etapy rozstrzyga klient. |
| `bins` | Starsza siatka od 2 do 65536 punktów, wyklucza się z `space`. Pominięcie obu ustawień zachowuje pełne domeny V3. |
| `space` | Opcjonalna tabela konfiguracji przestrzeni decyzji Stage II. Wersja i rozwinięte ustawienia trafiają do metadanych backendu. |
| `compact` | Domyślnie `true`. Klient buduje skrót przy wyborze typu akcji i dobiera szczegóły do pytania. |
| `keep_alive`, `max_connections` | Domyślnie klient ponownie używa połączeń i obsługuje do 4 żądań równocześnie na instancję backendu. Dozwolony limit wynosi 1–64. |
| `max_requests` | Opcjonalna dodatnia liczba całkowita. Jeśli następny etap wymagałby przekroczenia limitu, aktor kończy z `backend_error` i traci cały pakiet. Bez pola nie ma dodatkowego limitu liczby żądań. |

Jev wymaga kontraktu V3. Aby zbadać pakiety do pięciu komend,
ustaw `command_limit = 5` w `[decision_contract]` i sprawdź budżet
żądań, bo sześć wywołań może nie wystarczyć. Skopiuj tabelę
`[backends.jev.space]` z konfiguracji smoke. Wystarczy samo
`version = "discrete-v1"`, pozostałe wartości z przykładu są domyślne.
Ustaw `top_k = "all"`, aby wyłączyć ranking pól, lub podaj dodatnią
liczbę całkowitą. Do odtworzenia kontroli z PR #83 usuń tabelę
`space` i pole `bins`. Zobacz [definicje i ograniczenia Stage II](../../research/agent-infrastructure/stage-2-design.md).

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
