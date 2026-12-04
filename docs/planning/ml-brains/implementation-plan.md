# ML Brains — plan wdrożenia

Historyczny plan wdrożenia. Bieżące polecenia są w [przewodniku CLI](cli.md).

[Architektura i protokół](architecture.md) · [Indeks kart](tasks/README.md)

Bazą jest lokalna `feature/ml-brains` od `develop`
`659ee090dc4b165855d624006306d79263e3f294`. Zakres obejmuje dwa typy decydentów
i porównywalne przebiegi headless. Armie i karawany korzystają z komend
istniejących ról. IPPO i MAPPO pozostają poza wdrożeniem.

## Kolejność i bramki

| Fala | Praca | Warunek przejścia |
| --- | --- | --- |
| 1 | [ML-01](tasks/ML-01.md) — wspólny krok, rozszerzenie scenariusza i JSONL v2 | Testy Rust na jednonarodowym scenariuszu oraz próbki JSONL obu wersji. To pierwsze zadanie do rozpoczęcia. |
| 2 | Równolegle [ML-02](tasks/ML-02.md) — adapter procesu, i [ML-03](tasks/ML-03.md) — kontrakty agentów, przypisania i orkiestrator | ML-02 testuje prawdziwy most i awarie na procesie testowym. ML-03 testuje jeden krok na adapterze testowym. Właścicielem Python DTO jest ML-02. ML-03 może pracować przeciw uzgodnionym DTO i fixture'owi bez modyfikowania plików adaptera. |
| 3 | [ML-04](tasks/ML-04.md) — pierwsza wspólna tura w Rust przez Python | Jedna nacja, dwie osady, trzy jawne przypisania i po jednej kontrolowanej akcji na aktora. Wariant kontrfaktyczny bez subsydium potwierdza odrzucenie karawany. Stara ścieżka v1 działa na tej samej nowej binarce. |
| 4 | Po bramce ML-04 równolegle [ML-05](tasks/ML-05.md) — metryki i parowanie, [ML-06](tasks/ML-06.md) — dziennik i replay, [ML-07](tasks/ML-07.md) — heurystyki, [ML-08](tasks/ML-08.md) — Falcon oraz [ML-09](tasks/ML-09.md) — OpenAI | Każdy worker posiada inny zestaw plików. ML-05 i ML-06 uzgadniają format wierszy metryk przed publikacją. Adaptery modeli testują wspólny port z ML-03 i dostarczają osobne kontrole uruchomienia. |
| 5 | [ML-10](tasks/ML-10.md) — niezależna weryfikacja zintegrowanej ścieżki | Kompletna para przebiegów, replay bez modeli, regresja v1, oddzielne dowody uruchomienia Falcona i OpenAI. |

```mermaid
flowchart TD
    A["ML-01 Rust v2"] --> B["ML-02 Adapter Python"]
    A --> C["ML-03 Orkiestrator"]
    B --> D["ML-04 Wspólna tura"]
    C --> D
    D --> E["ML-05 Metryki"]
    D --> F["ML-06 Replay"]
    D --> G["ML-07 Heurystyki"]
    D --> H["ML-08 Falcon"]
    D --> I["ML-09 OpenAI"]
    E --> J["ML-10 Weryfikacja"]
    F --> J
    G --> J
    H --> J
    I --> J
```

## Przebieg minimalny

Scenariusz `scenarios/ml-brains-smoke.toml` ma limit 1, dwie osady z ID
wynikającymi z kolejności loadera, pierwszy ośrodek jako stolicę oraz 3
złota w skarbcu wspólnej nacji. Osada A ma 0 złota, a B jest osiągalnym
partnerem handlowym. Oba ID osad i ID nacji uzyskuje się z obserwacji resetu
w teście (w szczególności ID 0 jest poprawne). Trzy odrębne testowe przypisania
odbierają wyłącznie swój widok z tury 0:

1. Nacja proponuje `subsidize` dla A z `gold: 3` i pustym `resources`.
2. Osada A składa `order_caravan` do B z ofertą kupna jednej jednostki
   `Wood` za 3 złota. Polityka testowa robi to mimo widocznego salda 0.
3. Osada B składa `clear_market_offers`.

Runner wysyła jeden `step_v2` i kończy epizod po turze 1. Wszystkie trzy
wyniki mają indeks 0 w swojej liście i status `applied`. W identycznym
scenariuszu bez subsydium jedyna zmiana oczekiwanego rozstrzygnięcia komend to
`insufficient_gold` dla akcji A. Rust potwierdza rezerwację w komendzie
karawany. Faktyczne zawarcie transakcji zależy od dalszego przebiegu handlu.

## Zgodność i punkty integracji

- Rust zachowuje `reset`, `step`, błędy tekstowe i v1 DTO. Testy mostu
  porównują próbki historycznych kopert z odpowiedzią nowej binarki.
  Istniejące pliki TOML nadal zakładają osobne nacje. V2 używa jawnych
  operacji i ma niezależne testy zgodności.
- `SettlementEnvironment`, jego kodowanie cech, CLI referencji i IPPO oraz
  v1 metryki i artefakty zachowują publiczny kontrakt. Nowe wejście
  `python -m marl_env.brains` docelowo udostępnia `run`, `compare` i
  `replay`. Backendy są zależnościami opcjonalnymi i wybieranymi z konfiguracji.
- Integracje po ML-01 pracują z dwoma plikami przykładowych odpowiedzi
  resetu i kroku, próbką odrzucenia przed mutacją oraz schematem z architektury.
  Po ML-04 zamrożone są nazwy akcji, DTO oraz port `ModelBackend`. Zmiana
  koperty po tej bramce wraca do właściciela kontraktu i wszystkich testów
  zgodności.
- ML-03 zapewnia port odbioru zapisu i port metryk w runnerze oraz adapter
  testowy. ML-05 i ML-06 dostarczają ich implementacje. ML-10 jest pierwszym
  miejscem na seryjne spięcie w CLI, po zakończeniu równoległych zmian.

Komendy weryfikacji ML-04 w PowerShell:

```powershell
cargo test -p simulation_core --lib --bins --test turn_contract_tests --test turn_contract_v2_tests --test nation_tests --test scenario_tests
cargo build -p simulation_core --bin settlement_bridge
$env:PYTHONPATH = (Resolve-Path ml_brain/src).Path
$env:SETTLEMENT_BRIDGE = (Resolve-Path target/debug/settlement_bridge.exe).Path
python -m unittest discover -s ml_brain/tests -v
```

Jeżeli ustawiono `CARGO_TARGET_DIR`, wskaż binarkę z tego katalogu.
Na POSIX ustaw ścieżkę bez `.exe` i użyj zmiennych eksportowanych.
Pełna suita Pythona obejmuje IPPO i wymaga PyTorch z
`ml_brain/src/requirements.txt`. Kontrole
integracyjne używają binarki z bieżącej rewizji i wymagają zera pominięć. Testy backendów na odpowiedziach atrap i testy
na rzeczywistych dostawcach mają osobne wyniki.

## Otwarte decyzje

| Decyzja | Domyślne założenie planu | Wpływ |
| --- | --- | --- |
| Rewizja wag i środowisko Falcona | Kandydat 7B Instruct i lokalny worker. ML-08 mierzy pamięć, czas i udokumentuje przypięcie. | Dostępność sprzętu i modelu blokuje odbiór rzeczywistej pracy Falcona. ML-01–07 mogą postępować niezależnie. |
| Model, konto i budżet API | OpenAI Responses i model obsługujący Structured Outputs wskazany w konfiguracji. | ML-09 wymaga dostępu i akceptowanego budżetu do dymnego wywołania. Testy HTTP na atrapach nie wymagają sekretów. |
| Scenariusze i seedy do pomiaru właściwego | Testy techniczne używają scenariusza 1N/2S oraz scenariusza kontrolnego z dłuższym horyzontem. Bazowa konfiguracja nie dodaje seeda wojny. | Dobór scenariuszy wpływa na wnioski o generalizacji. Niezależne sterowanie RNG wojny jest osobnym rozszerzeniem z regresją v1. |
| Jeff | Kandydat po potwierdzeniu tożsamości i API. | Wpływa na kolejny adapter, bez zależności pierwszego wydania. |
| Druga faza decyzyjna i osobne jednostki | Wspólny stan otwarcia. Armiami steruje nacja, a karawany zleca osada. | Ewentualna zmiana wprowadza nową semantykę i wersję protokołu, testy uprawnień, scenariusze i osobny przebieg migracji. |
