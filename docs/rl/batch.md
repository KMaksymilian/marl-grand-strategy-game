# Trening wieloepizodowy Sequential TD-FALCON

## Uruchomienie

Z katalogu głównego worktree, Python 3.13 i PowerShell. Każdy nowy trening
wymaga wolnego katalogu. Ścieżki scenariuszy odnoszą się do katalogu roboczego.

~~~powershell
cargo build --locked --bin simulation_bridge
$env:SIMULATION_BRIDGE=(Resolve-Path target/debug/simulation_bridge.exe).Path
python -m ml_brain.scripts.batch train target/pilot --config docs/rl/batch.json --until 10
python -m ml_brain.scripts.batch info target/pilot
python -m ml_brain.scripts.batch resume target/pilot --actor-timeout 300
python -m ml_brain.scripts.batch eval target/pilot --actor-timeout 300
python -m ml_brain.scripts.batch_report target/pilot
python -m ml_brain.scripts.batch replay target/replay --source target/pilot --until 12 --actor-timeout 300
python -m ml_brain.scripts.batch fine-tune target/import --source target/pilot --config docs/rl/batch.json --until 1
~~~

Bez `--until` trening biegnie do końca planu. Wartość oznacza absolutny
numer epizodu. `turn_budget` skraca ostatni epizod do pozostałej liczby tur,
zero znosi ten limit. `--seconds 600` pozwala wznowić pracę w oknach czasowych.
To miękki limit pojedynczego wywołania. Runner dokończy bieżący epizod i jego
walidację, zapisze checkpoint i zwróci status `time_budget`. Okno może być
przekroczone o koszt całej takiej operacji. Po awarii przed zapisem należy
użyć resume. Przy dużych modelach podaj
`--actor-timeout 300` także przy wznowieniu, replay i EVAL. Domyślne
limity to 30 sekund na aktora oraz dwukrotność na całą turę. Limit techniczny
zapisuje się w metrykach epizodu. Katalog obsługuje jeden proces zapisujący naraz.

## Przepływ i własność

~~~mermaid
flowchart TD
    P[Plan i kontrakt] --> R[ModelRegistry]
    R --> V[Ocena początkowa na kopiach]
    V --> W[Nowy most i reset świata]
    W --> B[Przypisanie modelu do okresu kontroli]
    B --> T[run_episode i aktualizacje po turze]
    T --> U[Zwolnienie modelu i metryki]
    U --> E[Zaplanowane EVAL na kopiach]
    E --> C[Checkpoint na granicy epizodu]
    C --> W
    T -->|awaria| A[Porzucenie próby]
    A -->|resume| R
~~~

`episodes.model_registry` przechowuje niezależne modele pod nazwami.
Rejestr odrzuca aliasy obiektu, równoczesne przypisania, błędną rolę i schemat.
Koordynator przekazuje model przez bind_actor i zwraca przez release_actor.
reset_episode wymaga pustej mapy właścicieli. Snapshot kopiuje także RNG,
ustawia EVAL i znika po ocenie. Rejestr pozwala zmieniać aktora po zwolnieniu.
Runner utrwala jeden model i jedną jawną parę settlement–actor z planu.
Zmianę można wykonać przez import do nowego planu. Polityki referencyjne
obsługują pozostałe osady i państwa. Brak aktora na starcie przerywa próbę.

Każdy epizod tworzy środowisko, encoder i kontrolery. Pierwszy reset służy
weryfikacji schematu, run_episode ponownie resetuje świat tym samym seedem.
Historia pakietu jest lokalna. Klucz trajektorii obejmuje epizod, rolę, ID
i okres kontroli. Terminal, eliminacja i zmiana właściciela zamykają okres.
Nowy aktor lub powracający obiekt po okresie zero dostaje politykę referencyjną.
Techniczny limit używa istniejącego truncated i ostatniej obserwacji tego świata.
Brak potwierdzonego kroku mostu wyklucza uczenie na tym kroku. Po timeout
PacketLease blokuje spóźniony start i czeka do sekundy na trwającą decyzję.
Przekroczenie czasu ochronnego lub fallback osady przerywa próbę. Runner
nie zapisuje ani nie przydziela ponownie podejrzanego modelu.

## Plan, seedy i stan

[Plan pilotażu](batch.json) jest płaskim JSON. Domyślne wartości uzupełnia
Plan, a wynik trafia do config.json i manifestu. Parametry ART, wymiary,
profil, domeny i wersje mieszczą się w identity.contract. Model używa
Compact z ciągłą obserwacją i domeną context 16. Harmonogram jest liniowy
od epsilon_start do epsilon_end przez epsilon_steps wyborów modelu.
Równe końce dają stałe epsilon. Wymuszenia omijają wybór. W TRAIN
reset kontrolera nie zmienia RNG ani licznika. TURN_RETURN i ONE_STEP_TD
korzystają z istniejącego settle i training_batch.

derive bierze 30 starszych bitów SHA-256 tekstu seed/stream/index.
Światy TRAIN numeruje od 1, walidację od 0, z osobnym prefiksem bitowym
dla validation i zarezerwowanego test. Seedy botów pochodzą ze strumieni
train-bots i eval-bots. AssignmentPolicy wyprowadza z nich seedy aktorów.
Seed modelu wyznacza osobny seed eksploracji. Jedyny trwały RNG modelu
trafia do model.json. EVAL używa tych samych światów przy każdym pomiarze.
eval_every=0 wyłącza automatyczną walidację. Samodzielny eval zapisuje
validation-N.jsonl, bez ingerencji w wykres treningu.

## Odporność i odtwarzanie

cp-N zawiera model.json oraz manifest.json. Folder tymczasowy trafia na
docelową nazwę przed atomową podmianą latest. Poprzednie generacje pozostają
na dysku. Manifest obejmuje numer kolejnego epizodu, tury, wybory i aktualizacje,
SHA kodu przy starcie, skrót scenariusza, konfigurację, stan liczników,
pozycję i SHA-256 zatwierdzonego prefiksu episodes.jsonl. Sumy wykrywają
przypadkowe uszkodzenia. Zapis zakłada lokalny system plików i nie gwarantuje
odporności na utratę zasilania. Przed resume runner sprawdza model, kontrakt
i log. Nadmiarowe rekordy po awarii są obcinane do granicy zapisu. Pliki
zdarzeń mają nazwy wynikające z numerów epizodów i są nadpisywane po powtórzeniu.
Po uszkodzeniu latest lub modelu można skopiować katalog do nowej lokalizacji
i ustawić latest na wcześniejszy poprawny numer. Zachować oryginał do diagnozy.
Replay kopiuje poprzedni checkpoint i prefiks metryk do osobnego katalogu,
po czym wykonuje kolejne epizody do wskazanego włącznie. Nie kopiuje starych
śladów decyzji. Używać tej samej wersji kodu i mostu. SHA służy do audytu,
sam brak zgodności SHA nie blokuje zgodnych kontraktów.

Fine-tune wymaga zgodnego schematu i Scale, przenosi prototypy, Q oraz
historyczne statystyki aktualizacji i błędu potrzebne modelowi. Nowy eksperyment
odlicza import_updates i zaczyna eksplorację od początku. Zasady importu
pojedynczego modelu opisano w [online](online.md).

## Pomiary i weryfikacja

episodes.jsonl zawiera wiersze TRAIN i EVAL. trace=true dodaje decyzje,
polecenia wszystkich aktorów i uczenie w plikach epizodów. Tryb lekki zachowuje
agregaty i zdarzenia tur. Opcjonalny psutil mierzy RSS procesu Pythona,
wątki i procesy potomne po zamknięciu środowiska. bytes mierzy same kategorie.
Koszt checkpointu na dysku to suma długości plików cp-N. Raport HTML
łączy surowe punkty, odrębnie pokazuje średnią walidacji. Agregować należy
tylko powtórzenia tej samej konfiguracji.

- [Kolizje, STOP i krzywe](batch_metrics.md)
- [Procesy, odtworzenie i izolacja EVAL](batch_verify.md)
- [Porównanie vigilance](batch_vigilance.md)
- [Wyniki długiego pilotażu](batch_results.md)

~~~powershell
python -m unittest discover -s ml_brain/tests -p "test_*.py"
foreach ($c in 'turn_return','one_step_td') {
  python -m ml_brain.scripts.sequential_demo --bridge $env:SIMULATION_BRIDGE --credit-assignment $c
  python -m ml_brain.scripts.td_falcon_online --turns 2 --credit-assignment $c --output "target/online-$c" --save "target/$c.json"
  python -m ml_brain.scripts.td_falcon_online --turns 2 --credit-assignment $c --output "target/eval-$c" --load "target/$c.json" --mode eval
}
~~~
