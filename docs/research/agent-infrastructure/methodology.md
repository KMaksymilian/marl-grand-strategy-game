# Metoda pomiaru

Pilotaż 13 grudnia 2026, Windows AMD64, Python 3.13.5, debugowy `simulation_bridge`, seedy scenariuszy 2026, kontrakt V3. Polecenia PowerShell wykonuje się z katalogu głównego. Nie wymagają kluczy ani połączeń z usługami modeli.

Każdy przebieg zapisuje osobne pliki JSONL i migawki w nowym katalogu `$run`. Czasy zależą od sprzętu i obciążenia.

```powershell
cargo build --offline --bin simulation_bridge
$bridge = "target/debug/simulation_bridge.exe"
python -m unittest discover -s ml_brain/tests
$run = ".local/experiments/agent-infrastructure/pilot/$([guid]::NewGuid())"
New-Item -ItemType Directory -Path $run | Out-Null
python -m ml_brain.scripts.bridge_benchmark --binary $bridge --repeat 7 | Out-File "$run/bridge.jsonl" -Encoding utf8
python -m ml_brain.scripts.decision_benchmark "$run/states" --capture $bridge | Out-File "$run/capture.jsonl" -Encoding utf8
python -m ml_brain.scripts.decision_benchmark "$run/states" | Out-File "$run/repeat.jsonl" -Encoding utf8
python -m ml_brain.scripts.actor_benchmark $bridge | Out-File "$run/actors.jsonl" -Encoding utf8
python -m ml_brain.scripts.actor_benchmark $bridge --trace | Out-File "$run/trace.jsonl" -Encoding utf8
python -m ml_brain.scripts.actor_benchmark $bridge --scenario scenarios/continental-training.toml --delay-ms 2 | Out-File "$run/continental.jsonl" -Encoding utf8
```

## Próby sparowane

1. **Most i reprezentacje.** [bridge_benchmark](../../../ml_brain/scripts/bridge_benchmark.py) wykonuje puste kroki i mierzy otwarcia 0, 3, 5 na mapie z dwiema osadami oraz 0, 25, 75 na mapie z dwudziestoma. Czas kroku obejmuje Rust, potoki, wątek I/O, odczyt i sprawdzenie danych. Ponowne kodowanie odpowiedzi w Pythonie, walidacja i koszt trwałego zapisu są oddzielnymi próbami. Nie należy dodawać ich do czasu kroku. Długość tekstu to liczba znaków po kompaktowym JSON bez ASCII escaping. Tabele i TSV terytorium opisują te same pola, pozostałe widoki mają różną treść.
2. **Migawki.** [decision_benchmark](../../../ml_brain/scripts/decision_benchmark.py) zapisuje stany 0 i 3 oraz 0, 25 i 75 po pustych krokach. Powtórzenie bez `--capture` czyta te same pliki. Parametr `--repeats` powtarza zbiór w ramach instancji danego wariantu. W pilotażu po jednym przejściu, limit 4 poleceń, seed polityki 17. Skrypt wybiera budowę lub podatek, pierwszą opcję parametrów, potem STOP. Lokalny zamiennik połączenia korzysta z parsera HTTP, bez TLS i rzeczywistej sieci. Zliczamy bajty UTF-8 stanu i całego JSON żądania bez nagłówków. Skrót kolejnych decyzji wykrywa różnice. Migawki nie rozstrzygają akcji w silniku.
3. **Pełne gry.** [actor_benchmark](../../../ml_brain/scripts/actor_benchmark.py) porównuje 1 i 4 wykonawców, z limitem dwóch poleceń, 11 punktami siatki, seedem polityki 2026 i tym samym skryptem. Opóźnienie 10 lub 2 ms jest narzucone na żądanie. Przepustowość obejmuje reset oraz wszystkie kroki, bez uruchomienia procesu i zapisu dziennika. Jeden krok środowiska odpowiada turze. Skrypt przerywa przy błędzie aktora albo różnicy poleceń, końcowego stanu lub liczby wyników. `--trace` mierzy szczyt alokacji Pythona w osobnym przebiegu, bez RSS Rust i pamięci GPU.

## Kontrole i ablacje

A odtwarza zachowanie sekwencyjne demonstracji w nowym kliencie, bez skrótu i puli. Opisy podatku podają ułamki. B włącza kontekst kompaktowy, C dodaje do B pamięć katalogu. D, E, F i G oddzielnie dodają do A siatkę 9 punktów, grupowanie, planowanie adaptacyjne lub utrzymanie połączenia. H bada wyłącznie harmonogram podczas gier. I łączy kompaktowy stan, katalog, 9 punktów, adaptację i pulę na zapisanych obserwacjach. Ablacje I wyłączają kolejno siatkę, adaptację, skrót, pamięć katalogu i ponowne używanie połączeń. Izolację domen sprawdzają [testy](../../../ml_brain/tests/test_numeric.py), w tym dwie instancje Rust na seedach 2026 i 2027.

## Rozliczenie i wnioskowanie

Percentyle są statystykami pozycyjnymi o randze zaokrąglonej w górę. Próby czasowe pochodzą z jednego hosta, bez losowania kolejności. Wyniki służą wyborowi dalszych prób. W badaniu potwierdzającym należy rozdzielić mapy do strojenia i ewaluacji, losować kolejność wariantów, powtarzać pary i obliczać przedziały ufności przez bootstrap na poziomie gier lub seedów. Aktorzy tej samej gry są zależni.

[episode_usage](../../../ml_brain/scripts/episode_usage.py) weryfikuje sumę dziennika i agreguje przypisania Jeva po roli, ID i turze. Zużycie rozlicza raz na żądanie. Sumy potwierdzonych tokenów są dolnym ograniczeniem przy niepełnych danych. Wskaźniki tokenów na decyzję i zastosowane polecenie to suma wejścia i wyjścia podzielona przez liczebność odpowiedniej grupy, przy brakach lub zerowym mianowniku wynik to `null`. Tokeny cache stanowią oddzielny licznik. Transport mierzy czas od wysyłki do odpowiedzi wraz z narzutem klienta. Brakuje wiarygodnego oddzielnego czasu inferencji. Dane uwierzytelniające nie trafiają do telemetrii.

Płatne badanie wymaga ustalenia limitu kosztu, wersji modelu, taryfy i zasad zatrzymania przed uruchomieniem. Należy uwzględnić żądania niewidoczne w potwierdzonym zużyciu po timeoutach. Szczegóły konfiguracji zawiera [przewodnik CLI](../../planning/ml-brains/cli.md).
