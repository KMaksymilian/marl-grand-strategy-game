# Etap II · metoda porównania

[Projekt](stage-2-design.md) · [Wyniki](stage-2-results.md) · [Metoda pilotażu](methodology.md) · [Hipotezy projektu](hypotheses.md) · [Bibliografia](references.bib)

## Dwie próby offline

Punktem odniesienia jest otwarty [PR #83](https://github.com/KMaksymilian/marl-grand-strategy-game/pull/83), HEAD `8b85cce`. W tym badaniu A oznacza jego **domyślną adaptacyjną** konfigurację bez siatki. Oznaczenia z pilotażu zachowują dawne znaczenie w poleceniach bez `--stage-2`. Nie należy łączyć obu serii po literze wariantu.

1. [Migawki](../../../ml_brain/scripts/decision_benchmark.py) zamrażają te same otwarcia po pustych krokach. W evaluation są to tury 0 i 3, w continental 0, 25 i 75. Razem 81 decyzji na wariant przy celu pięciu komend. Pomiar izoluje zmianę prezentacji i wyboru parametrów. Propozycje nie trafiają do symulacji.
2. [Pełne epizody](../../../ml_brain/scripts/actor_benchmark.py) obejmują 100 kroków Rust. Scenariusz [continental-training](../../../scenarios/continental-training.toml), seed 2026, 20 osad i 5 państw, kontrakt V3, limit 5. Terytoria otwarcia mają 40–50 pól, średnio 44, co przyjęliśmy jako przybliżenie 48. Oddzielny test syntetyczny ma dokładnie 48 pól. Każdy aktor otrzymuje własne otwarcie w każdej turze. Po każdej turze stan zależy już od wcześniejszych wyborów wariantu.

W obu próbach skrypt dostaje serializację żądania Jeva. Zastępuje wysyłkę synchroniczną odpowiedzią Choice w pamięci. Nie korzysta z klucza, modelu ani HTTP. Dla kontroli zgodności testujemy osobno adapter współbieżny i replay. Platforma pomiarów to Windows, Python 3.13.5 i most release. Równolegle wykonywano niezależne procesy porównań. Czas na jednym hoście jest orientacyjny.

## Odtworzenie

Z katalogu repozytorium w PowerShell, po zainstalowaniu zależności Rust, wykonaj poniższe polecenia. Migawki dla limitu pięciu mają osobny katalog.

Każdy przebieg zapisuje osobne pliki JSONL i migawki w nowym katalogu `$run`. Czasy zależą od sprzętu i obciążenia.

```powershell
cargo build --offline --release --bin simulation_bridge
$env:SIMULATION_BRIDGE = (Resolve-Path target/release/simulation_bridge.exe).Path
python -m unittest discover -s ml_brain/tests
$run = ".local/experiments/agent-infrastructure/stage-2/$([guid]::NewGuid())"
New-Item -ItemType Directory -Path $run | Out-Null
python -m ml_brain.scripts.decision_benchmark "$run/states" --stage-2 --capture $env:SIMULATION_BRIDGE --packets 5 | Out-File "$run/snapshots.jsonl" -Encoding utf8
python -m ml_brain.scripts.actor_benchmark $env:SIMULATION_BRIDGE --stage-2 --variants A B C D E F G H I --packets 1 3 5 | Out-File "$run/episodes.jsonl" -Encoding utf8
python -m ml_brain.scripts.actor_benchmark $env:SIMULATION_BRIDGE --stage-2 --variants A I --packets 5 --workload trade construction storage workers tax subsidies | Out-File "$run/workloads.jsonl" -Encoding utf8
python -m ml_brain.scripts.actor_benchmark $env:SIMULATION_BRIDGE --delay-ms 0 | Out-File "$run/no-delay.jsonl" -Encoding utf8
```

Skrypty emitują po jednym rekordzie JSON na próbę. Porównuj klucze `workload`, `target`, `variant` i rolę. Warianty pełnej gry zawierają skrót SHA-256 kolejnych żądań kroku silnika, a próby sparowane skrót propozycji. Brak zgodności skrótów może wynikać z różnych wartości, kolejności lub dalszej ewolucji świata.

## Kontrole i skrypt decyzji

| Wariant | Zmiana |
|---|---|
| A | Pełny V3, adaptacyjny planer, kompaktowy widok i pamięć katalogu |
| B | A z poziomami semantycznymi, podatkiem do 50% i ograniczeniami zasobów |
| C | B ze skalą cen 1–100 |
| D | C z jedną pozycją i automatycznym zakończeniem listy |
| E | D z próbą łączenia parametrów handlowych |
| F | E z profilami magazynu |
| G | F z kompresją widoku |
| H | F z rankingiem ośmiu pól |
| I | F z kompresją i rankingiem |

Dla porównań lokalnych użyj różnic B–A, C–B, D–C, E–D, F–E, G–F i H–F. I–G i I–H sprawdzają oba ostatnie efekty warunkowo. Nie jest to pełny plan czynnikowy.

Wariant mieszany rotuje typy według ID, tury i liczby zapisanych poleceń. Osada próbuje budowy, obsady, publikacji, karawany i magazynu, państwo podatku i subsydium. Gdy typu brakuje, skrypt próbuje kolejnego. Przy celu 1 lub 3 po osiągnięciu liczby komend wybiera STOP. Przy 5 kończy go limit. Kolejność i odrzucenia zachowujemy, w tym konflikty powtarzanych celów. Pierwszy wariant budowy bywa niemożliwy do ukończenia z początkowych zapasów, dlatego osobny scenariusz obsady najpierw preferuje plantację, obóz drwali lub ranczo. W próbach specjalistycznych zmienia się rotacja jednej roli.

Skrypt preferuje 20% podatku, cenę 1, jeśli ją rozpoznaje, i jedną pozycję handlową, poza tym zwykle pierwszy dostępny wybór. Wąskie domeny i pary mogą zmienić znaczenie pierwszej opcji. Kontrola również kończy listę po jednym materiale. Różnica C–D mierzy głównie koszt sterowania listą. Utrata jednoczesnych kwotowań wymaga osobnego eksperymentu strategicznego.

## Jak czytać pomiary

- `commands` liczy ukończone komendy przed wykonaniem. W epizodach suma `applied` i `rejected` musi się z nim zgadzać. `target_met` liczy pakiety o zadanej długości. Liczbę żądań na komendę obliczamy po zsumowaniu liczników.
- `requests` liczy symulowane wywołania. `questions` obejmuje także pytania o niewybrane gałęzie. `candidates` sumuje rozmiary odwiedzonych domen, także zakresów indeksowanych leniwie. `automatic_fraction` obejmuje jednoelementowe etapy widoczne w przestrzeni polityki. Ukryte przejścia listy i rozwinięcie profilu nie tworzą osobnych etapów. `max_sites` jest maksimum dla wyboru pola.
- `observation_bytes` mierzy pełne otwarcie aktora raz na decyzję. `context_bytes` mierzy sumę wysyłanych stanów. `request_bytes` obejmuje całe ciała JSON UTF-8 z pytaniami i escapingiem, bez nagłówków. `response_bytes` pochodzi ze skryptu.
- `preparation_s` to czas decyzji według klienta po odjęciu transportu lokalnego, z kodowaniem, planowaniem i dekodowaniem. `peak_bytes` mierzy szczyt alokacji Pythona w pierwszej decyzji danej roli przez tracemalloc. Opcja `--trace` poszerza próbę do wszystkich decyzji. Pomiar nie obejmuje RSS Rusta ani pamięci GPU.
- Przybliżamy wejście i wyjście oddzielnie przez liczbę bajtów podzieloną przez 4. Koszt ilustracyjny w USD to suma iloczynów obu estymat i ich stawek podzielona przez milion. Przyjęto 1 USD za milion wejścia i 5 USD za milion wyjścia, zmienne przez `--input-rate` oraz `--output-rate`. Są to umowne stawki do analizy wrażliwości. Nie znamy tokenizacji, sposobu naliczania kosztu Choice ani rzeczywistej taryfy. [episode_usage](../../../ml_brain/scripts/episode_usage.py) raportuje osobno potwierdzone użycie i braki według roli.

Progi 40% żądań, 30% bajtów i 50% kosztu handlu oceniamy na łącznych sumach A i I w mieszanym pakiecie pięciu oraz na roli osady w próbie handlowej. Jeden seed i jeden skrypt nie wystarczają do wnioskowania o jakości. Kolejny eksperyment wymaga osobnej zgody na koszt, wersjonowania modelu, ustalenia taryfy oraz powtórzeń na niezależnych mapach i seedach zgodnie z [metodą pilotażu](methodology.md).
