# ML Brains — architektura

[Plan wdrożenia](implementation-plan.md) · [Karty zadań](tasks/README.md)

Punkt odniesienia to `659ee090dc4b165855d624006306d79263e3f294` z `develop`,
potwierdzony w lokalnym checkoutcie i na GitHubie. Wyszukanie `feature/ml-brains`
nie zwróciło gałęzi na GitHubie, a odczyt commitu po tej nazwie zwrócił brak
rewizji. Dokumentacja powstała na lokalnej `feature/ml-brains` w osobnym
checkoutcie tej rewizji. Powiązania sprawdzono w źródłach po zapytaniu Graphify,
które nie zwróciło węzłów dla badanego wejścia mostu.

## Co działa w rewizji bazowej

| Obszar | Istniejące wejścia i granice |
| --- | --- |
| Rust, most i v1 | [settlement_bridge.rs](../../../core/src/bin/settlement_bridge.rs) obsługuje trwały proces JSONL, `reset` i `step`, z odpowiedzią `ok/result` albo `ok/error`. [TurnRequestV1 / observe / step](../../../core/src/application/turn_contract.rs) wystawiają wyłącznie stan i wyniki osad. Błędna koperta i nieudany preflight nie przesuwają tury. |
| Rust, decyzje | [NationDecision / NationAction](../../../core/src/application/commands/nation/contract.rs) obejmują podatki, subsydia, dekrety, dyplomację i armie. [SettlementDecision / SettlementAction](../../../core/src/application/commands/settlement/contract.rs) obejmują m.in. budowę, pracowników, receptury, rynek i zlecenia karawan. Osobne wyniki i powody odrzuceń znajdują się w [odpowiedziach nacji](../../../core/src/application/commands/nation/response.rs) i [odpowiedziach osad](../../../core/src/application/commands/settlement/response.rs). |
| Rust, obserwacje | [NationObservation](../../../core/src/application/queries/nation_observation.rs) zawiera m.in. skarbiec, zapasy, własne osady, dyplomację, dekrety i wojsko. [SettlementObservation](../../../core/src/application/queries/observation.rs) udostępnia lokalne dane o potrzebach, produkcji, zapasach, rynku i właścicielu (`nation.nation_id`). [Simulation](../../../core/src/application/simulation/mod.rs) udostępnia `observe_all_nations`, `observe_all` i osobne kolejkowanie decyzji nacji. [SimulationTurnReport](../../../core/src/application/simulation/turn_report.rs) ma wyniki decyzji obu ról oraz raporty końcowe. |
| Scenariusze | [ScenarioConfig](../../../core/src/application/scenario.rs) zakłada osady przez `World::found_settlement`. Każda założona w taki sposób osada dostaje własną nację. Scenariusz 1N/2S wymaga rozszerzenia konfiguracji startowej. |
| Python | [SettlementEnvironment / TurnResult](../../../ml_brain/src/marl_env/environment.py) wystawiają v1, kodowanie cech oraz blokujące JSONL. `agent_ids` jest ustalane przy resecie. [run_episode](../../../ml_brain/src/marl_env/reference_run.py) używa tej samej polityki wszystkich osad. [record_episode](../../../ml_brain/src/marl_env/experiment.py) przyjmuje callback dla lokalnych obserwacji w v1. [Polityki referencyjne](../../../ml_brain/src/marl_env/policies.py) zawierają `FixedRulePolicy` i `ShortageAwarePolicy`. |
| Ewaluacja | [summarize_turn](../../../ml_brain/src/marl_env/metrics.py) zakłada stały, niepusty zbiór osad. [ExperimentProtocol](../../../ml_brain/src/marl_env/experiment_protocol.py) planuje macierz przebiegów. [RunArtifactWriter / validate_artifacts](../../../ml_brain/src/marl_env/experiment_artifacts.py) publikują i sprawdzają kompletne `metrics.csv` oraz `metadata.json` z pochodzeniem i sumami kontrolnymi. Brakuje dziennika wejść mostu umożliwiającego odtworzenie całego epizodu. |

## Wejście Pythona po ML-04

Pakiet `marl_env.brains` eksportuje `DualRoleEnvironment`,
`AssignmentPolicy` i `EpisodeOrchestrator`. Uruchomienie zaczyna się od
`EpisodeOrchestrator(...).run_episode(seed=2026)`. Konfiguracja wskazuje
osobne mapy agentów i przypisań dla nacji i osad. `EpisodeSummary` zawiera
potwierdzony stan końcowy, intencje wysłanych tur oraz ich wyniki lub błąd.
Przykład z trzema niezależnymi przypisaniami jest w [teście integracyjnym
ML-04](../../../ml_brain/tests/test_brains_smoke.py).

`contracts.py` przechowuje role i DTO, a `environment.py` odpowiada za
JSONL, korelację odpowiedzi i zamknięcie procesu przy niepewnym wyniku.
Odpowiedzialność za zbieranie decyzji w ścieżce dwóch ról ma
`orchestrator.py`. Przydział według roli i ID należy do `assignment.py`.
Istniejące wejścia `reference_run`, `experiment`, `benchmark` i `ippo`
nadal korzystają z `marl_env.SettlementEnvironment`, łącznie z kodowaniem
cech i rozliczeniem v1.

Adaptery dostawców zaczynają od publicznego portu `ModelBackend` i jego
typów `ModelRequest`, `ModelReply` oraz `BackendIdentity`. Jeden obiekt
backendu można przekazać do `NationModelAgent` i `SettlementModelAgent`.
Fasady przekazują obserwację własnej roli i absolutny deadline zegara
monotonicznego. `DecisionCodec` sprawdza kształt wyboru i parametry
transportowe. Rust rozstrzyga legalność, koszty i skutki. Po upływie
deadline'u orkiestrator pomija spóźniony wybór. Dopóki to wywołanie trwa,
orkiestrator pomija kolejne wywołania tego samego agenta lub backendu.

## Semantyka tury

[Koordynator Rust](../../../core/src/application/simulation/turn_coordinator.rs)
wykonuje preflight, decyzje nacji według rosnących ID, utrzymanie dekretów,
utrzymanie armii i rozstrzygnięcia wojny, w tym podboje i oblężenia. Dalej
wykonuje decyzje osad według rosnących ID, początek handlu, przygotowanie,
alokację, konsumpcję, budowę, produkcję, podatki i aktualizacje ekonomiczne.
Domyka handel, rekrutację, garnizony, obserwację wojsk, timery i raporty.
W ramach pojedynczej decyzji zachowuje kolejność akcji.

| Wariant | Subsydium i konsekwencje |
| --- | --- |
| Wspólny stan otwarcia — rekomendacja | Nacja widzi swój skarbiec, a osada swój stan sprzed subsydium. Obie wybierają na podstawie stanu po `t` ukończonych turach. Rust może wypłacić subsydium przed rozliczeniem wcześniej wybranej akcji osady. Przykład: osada wybrała zlecenie karawany za 3 złota przy saldzie 0, a nacja niezależnie przyznała 3. Rust może przyjąć zlecenie, jeżeli pozostałe warunki są spełnione. Agent osady może też odłożyć akcję do następnej tury. Wymaga jednego batcha i jednego wywołania mostu. |
| Dwie fazy decyzyjne | Osada wybiera po otrzymaniu obserwacji ze skutkami decyzji nacji, więc może zareagować na faktycznie wypłacone 3 złota. Trzeba określić punkt po decyzjach nacji albo po całej fazie przed decyzjami osad, włączając utrzymanie i podboje. Wymaga to protokołu otwarcia/domknięcia i zasad dla timeoutu, wznowienia po awarii oraz zmian właściciela pomiędzy fazami. |

V2 używa pierwszego wariantu. Stan zwrócony przez krok `t → t+1` zasila
decyzje w następnej turze. Python przekazuje agentowi tylko obserwację jego
roli i ID. Wynik należy do powiązania z chwili otwarcia, nawet jeśli
właściciel osady zmienił się w czasie rozstrzygnięć. Rust rozstrzyga akcję
osady według stanu w fazie osad, w tym aktualnego właściciela.

## Wersjonowany kontrakt mostu

Ten sam proces i binarium. Proces po poprawnym resecie utrzymuje wybraną
wersję aż do kolejnego poprawnego resetu. W v2 obowiązują nowe operacje
`reset_v2` i `step_v2`. Istniejące operacje i format v1 zostają zachowane.
V2 nie przełącza po cichu klienta na v1. Sesja bez poprawnego resetu,
mieszanie wersji i nieobsługiwane wersje mają jawny błąd.

| Element v2 | Ustalony format |
| --- | --- |
| Reset | `{"op":"reset_v2","seed":2026}` (seed opcjonalny według dotychczasowych reguł) → `{"ok":true,"result":TurnStateV2}`. Scenariusz i limit wybierane jak w istniejącym procesie. |
| Krok | `{"op":"step_v2","request":{"version":2,"turn":0,"nation_decisions":[],"settlement_decisions":[]}}` → `{"ok":true,"result":TurnResponseV2}`. Obie tablice są wymagane. Wpis zawiera odpowiednio `nation_id` lub `settlement_id` i uporządkowaną listę `actions` zgodną z typem Rust danej roli. Pominięcie wpisu oznacza brak komend. ID na drucie są liczbami w decyzjach i tekstowymi kluczami map. |
| Stan | `version`, `turn` (ukończone tury), `turn_limit`, `episode_ended`, `nation_observations`, `settlement_observations`, `nation_action_types`, `settlement_action_types`. Mapy obserwacji używają istniejących DTO Rust z uwzględnieniem ich widoczności. Zbiór ID wyznaczają mapy w każdym stanie. |
| Wynik | `state` (następny stan), `nation_decisions` i `settlement_decisions` z istniejącymi odpowiedziami komend (ID, indeks, rodzaj i efekt albo powód odrzucenia). Do tego `lifecycle` z posortowanymi `owner_changes: [{settlement_id,from_nation_id,to_nation_id}]` i `extinct_nation_ids: [id]` wynikającymi z różnicy otwarcie–zamknięcie. Lista opisuje stan końcowy po turze. Raporty ekonomiczne są w istniejącym `last_turn` obserwacji. |
| Błąd potwierdzony | Dla rozpoznanej operacji v2 `{"ok":false,"error":{"code":"invalid_batch","message":"…","turn":0}}`. Kody to `invalid_request`, `unsupported_version`, `wrong_session`, `stale_turn`, `episode_ended`, `invalid_batch`, `preflight_failed`. Pole `turn` ma wartość `null` bez aktywnego epizodu. Most najpierw rozpoznaje op, następnie dekoduje typowaną kopertę. Koperta, nieznane ID aktora i duplikat w obrębie roli są odrzucane przed mutacją. Niepoprawny JSON bez rozpoznawalnej operacji może mieć dotychczasową odpowiedź mostu. |
| Rozstrzygnięcie | Legalność komendy jest sprawdzana w momencie wykonania. Poszczególny błąd domenowy daje odrzucenie w wyniku i dalsze rozstrzygnięcia. Rust przyjmuje efemeryczny batch obu ról po walidacji koperty i pełnym preflight, bez wprowadzania decyzji mostu do trwałej kolejki. W wejściach symulacji używających kolejki, w ramach ID wcześniej zaakceptowana decyzja poprzedza decyzję z batcha. Sesja mostu v2 ładuje własny świat bez kolejek decyzji i bez skryptów otwarcia. Odpowiedź zawiera dokładnie wyniki batcha mostu. Istniejące wejścia symulacji delegują do wspólnej ścieżki z pustym dodatkowym batchem nacji. |

Granica zaufania jest przy moście i procedurach domenowych. Python sprawdza
strukturę odpowiedzi modelu, dozwolone typy i granice rozmiaru. Orkiestrator
sam nadaje ID z przypisania. Agent może wskazywać cele akcji, a Rust sprawdza
ich legalność, uprawnienia i zasoby. Typ z listy `action_types` jest dostępny
w kontrakcie i może być w danej sytuacji nielegalny.

## Projekt klas i typów

Diagram pokazuje typy proponowane, istniejące i rozszerzane. Interfejsy
decyzyjne obu ról są osobne, a połączenie z generatorem tekstu jest wspólne.

```mermaid
classDiagram
direction TB
class EpisodeOrchestrator {
  +run_episode(config) EpisodeSummary
  +run_turn(opening) TurnResponseV2
}
class AssignmentPolicy {
  +resolve(state, previous) AgentBinding[]
}
class AgentBinding {
  +role
  +entity_id
  +agent_key
  +policy_seed
}
class NationAgent {
  <<interface>>
  +decide(NationObservation, DecisionContext) NationChoice
  +on_outcome(NationDecisionResult)
}
class SettlementAgent {
  <<interface>>
  +decide(SettlementObservation, DecisionContext) SettlementChoice
  +on_outcome(SettlementDecisionResult)
}
class NationModelAgent {
  +decide(NationObservation, DecisionContext) NationChoice
  +on_outcome(NationDecisionResult)
}
class SettlementModelAgent {
  +decide(SettlementObservation, DecisionContext) SettlementChoice
  +on_outcome(SettlementDecisionResult)
}
class ReferenceNationAgent {
  +decide(NationObservation, DecisionContext) NationChoice
  +on_outcome(NationDecisionResult)
}
class ReferenceSettlementAgent {
  +decide(SettlementObservation, DecisionContext) SettlementChoice
  +on_outcome(SettlementDecisionResult)
}
class DecisionCodec {
  +build_prompt(observation, context) ModelRequest
  +decode_nation(reply) NationChoice
  +decode_settlement(reply) SettlementChoice
}
class ModelBackend {
  <<interface>>
  +generate(request, deadline) ModelReply
  +identity() BackendIdentity
  +close()
}
class FalconBackend {
  +generate(request, deadline) ModelReply
}
class OpenAIBackend {
  +generate(request, deadline) ModelReply
}
class DualRoleEnvironment {
  +reset(seed) TurnStateV2
  +step(request) TurnResponseV2
  +close()
}
class TurnRequestV2 {
  +version
  +turn
  +nation_decisions
  +settlement_decisions
}
class TurnStateV2 {
  +turn
  +turn_limit
  +episode_ended
  +nation_observations
  +settlement_observations
}
class TurnResponseV2 {
  +state
  +nation_decisions
  +settlement_decisions
  +lifecycle
}
class NationObservation
class SettlementObservation
class NationDecision
class SettlementDecision
class SettlementBridge {
  <<Rust binary>>
  +serve()
}
class TurnContractV2 {
  <<Rust module>>
  +observe_v2(simulation, limit) TurnStateV2
  +step_v2(simulation, limit, request) TurnResponseV2
}
class Simulation {
  +step_with_role_decisions(nations, settlements) SimulationTurnReport
  +observe_all_nations()
  +observe_all()
}
class SimulationTurnReport
class TurnEvaluator {
  +evaluate(opening, result, statuses) MetricRow[]
}
class EpisodeJournal {
  +append_intent(opening, bindings, choices, batch)
  +append_result(result, metrics)
  +append_failure(error)
  +finalize()
}
class EpisodeReplay {
  +replay(path, environment) ReplaySummary
}
class PairedExperimentRunner {
  +run(matrix) PairedSummary
}
PairedExperimentRunner "1" --> "1..*" EpisodeOrchestrator : creates per run
EpisodeOrchestrator "1" --> "1" AssignmentPolicy
AssignmentPolicy "1" --> "0..*" AgentBinding
AgentBinding "0..*" --> "0..1" NationAgent : nation role
AgentBinding "0..*" --> "0..1" SettlementAgent : settlement role
NationModelAgent ..|> NationAgent
SettlementModelAgent ..|> SettlementAgent
ReferenceNationAgent ..|> NationAgent
ReferenceSettlementAgent ..|> SettlementAgent
NationModelAgent "0..*" --> "1" ModelBackend
SettlementModelAgent "0..*" --> "1" ModelBackend
NationModelAgent "0..*" --> "1" DecisionCodec
SettlementModelAgent "0..*" --> "1" DecisionCodec
FalconBackend ..|> ModelBackend
OpenAIBackend ..|> ModelBackend
EpisodeOrchestrator "1" --> "1" DualRoleEnvironment
EpisodeOrchestrator "1" --> "0..1" TurnEvaluator
EpisodeOrchestrator "1" --> "0..1" EpisodeJournal
EpisodeReplay "1" --> "1" DualRoleEnvironment
EpisodeReplay "1" --> "1" EpisodeJournal : reads
DualRoleEnvironment "1" --> "1" SettlementBridge : JSONL process
DualRoleEnvironment ..> TurnRequestV2
DualRoleEnvironment ..> TurnResponseV2
TurnResponseV2 "1" *-- "1" TurnStateV2
TurnStateV2 "1" *-- "0..*" NationObservation
TurnStateV2 "1" *-- "0..*" SettlementObservation
TurnRequestV2 "1" *-- "0..*" NationDecision
TurnRequestV2 "1" *-- "0..*" SettlementDecision
SettlementBridge "1" --> "1" TurnContractV2 : v2 session
TurnContractV2 "1" --> "1" Simulation : per session
Simulation "1" --> "0..1" SimulationTurnReport : latest completed turn
```

Aktywne powiązanie wskazuje dokładnie jednego agenta odpowiedniej roli.
Brak przypisania jest osobnym statusem. Pojedynczy backend może obsługiwać obie
role. Pamięć decydenta jest osobna dla powiązania i epizodu. Domyślne on_outcome jest puste. Hook otrzymuje wyłącznie wyniki własnych akcji z otwierającego powiązania. Błąd hooka po potwierdzonym kroku ma osobny status operacyjny i nie cofa tury. Ewaluator i dziennik są obowiązkowe dla publicznego CLI, a test minimalny może użyć portów pustych. Pierwsze wydanie
pracuje bez pamięci między turami. Nazwy DTO na diagramie są wspólne dla
odpowiadających sobie reprezentacji po obu stronach JSONL.

| Klasa lub typ | Moduł / ścieżka od korzenia | Odpowiedzialność | Status |
| --- | --- | --- | --- |
| `EpisodeOrchestrator` | `ml_brain/src/marl_env/brains/orchestrator.py` | Cykl życia i jeden batch na turę | proponowany |
| `AssignmentPolicy`, `AgentBinding` | `ml_brain/src/marl_env/brains/assignment.py` | Przypisania i ich aktualizacja | proponowane |
| `NationAgent`, `SettlementAgent`, `NationModelAgent`, `SettlementModelAgent` | `ml_brain/src/marl_env/brains/agents.py` | Typowane wejścia i wybory obu ról, delegacja generowania | proponowane |
| `DecisionCodec` | `ml_brain/src/marl_env/brains/codec.py` | Wersjonowany prompt, walidacja odpowiedzi | proponowany |
| `ModelBackend` | `ml_brain/src/marl_env/brains/backends/base.py` | Wspólny port generacji i identyfikacja konfiguracji | proponowany |
| `FalconBackend` | `ml_brain/src/marl_env/brains/backends/falcon.py` | Lokalny proces inferencji | proponowany |
| `OpenAIBackend` | `ml_brain/src/marl_env/brains/backends/openai.py` | OpenAI Responses API | proponowany |
| `ReferenceNationAgent`, `ReferenceSettlementAgent` | `ml_brain/src/marl_env/brains/reference.py` | Deterministyczne reguły i adapter istniejącej polityki osad | proponowane |
| `DualRoleEnvironment` | `ml_brain/src/marl_env/brains/environment.py` | Proces, deadline i typowane błędy v2 | proponowany |
| `TurnRequestV2`, `TurnStateV2`, `TurnResponseV2` | `ml_brain/src/marl_env/brains/contracts.py`, `core/src/application/turn_contract_v2.rs` | DTO transportu | proponowane |
| `NationObservation`, `NationDecision` | `ml_brain/src/marl_env/brains/contracts.py`, `core/src/application/queries/nation_observation.rs`, `core/src/application/commands/nation/contract.rs` | Dane i akcje nacji | istniejące w Rust, projekcja Python proponowana |
| `SettlementObservation`, `SettlementDecision` | `ml_brain/src/marl_env/brains/contracts.py`, `core/src/application/queries/observation.rs`, `core/src/application/commands/settlement/contract.rs` | Dane i akcje osady | istniejące w Rust, projekcja Python proponowana |
| `NationChoice`, `SettlementChoice`, `DecisionContext`, `NationDecisionResult`, `SettlementDecisionResult` | `ml_brain/src/marl_env/brains/contracts.py` | Wybór bez ID aktora, dozwolone typy, tura, seed, deadline i własne wyniki akcji | proponowane |
| `ModelRequest`, `ModelReply`, `BackendIdentity` | `ml_brain/src/marl_env/brains/backends/base.py` | Treść i schemat odpowiedzi, wynik generacji i metadane | proponowane |
| `SettlementBridge` | `core/src/bin/settlement_bridge.rs` | Istniejący proces `settlement_bridge` z dodatkowym protokołem | rozszerzany |
| `TurnContractV2` | `core/src/application/turn_contract_v2.rs` | Moduł Rust, walidacja i projekcja | proponowany |
| `Simulation`, `SimulationTurnReport` | `core/src/application/simulation/mod.rs`, `core/src/application/simulation/turn_report.rs` | Rozstrzyganie i wyniki obu ról | Simulation rozszerzana, raport istnieje |
| `TurnEvaluator`, `PairedExperimentRunner` | `ml_brain/src/marl_env/brains/metrics.py`, `ml_brain/src/marl_env/brains/evaluation.py` | Metryki i parowane porównanie | proponowane |
| `EpisodeJournal`, `EpisodeReplay` | `ml_brain/src/marl_env/brains/journal.py`, `ml_brain/src/marl_env/brains/replay.py` | Zapis, publikacja i odtworzenie | proponowane |

## Jedna tura

```mermaid
sequenceDiagram
participant E as Orkiestrator
participant A as Agenci obu ról
participant R as Most i symulacja Rust
participant V as Ewaluator
participant J as Dziennik
Note over E,R: Stan t pochodzi z resetu albo poprzedniego kroku
E->>E: Ustal przypisania według stanu t
E->>A: Osobna obserwacja nacji lub osady ze stanu t
A-->>E: Wybory, brak akcji albo błąd
E->>E: Zwaliduj strukturę i zbuduj batch
E->>J: Utrwal intencję kroku i dokładny batch
E->>R: step_v2 z turn t
R->>R: Preflight, nacje, utrzymanie i wojna, osady, domknięcie
R-->>E: Stan t+1, wyniki obu ról, zmiany właścicieli
E->>J: Utrwal potwierdzony wynik
E->>V: Otwarcie, zamknięcie, statusy i wyniki
V-->>E: Metryki t+1
E->>J: Zapisz metryki
E->>E: Przekaż wynik otwierającym powiązaniom i zaktualizuj przypisania
```

## Przypisania, błędy i cykl życia

Konfiguracja runnera ma mapę `(role, entity_id) → agent_key` oraz opcjonalne
domyślne przypisanie dla każdej roli. `AssignmentPolicy` stosuje wpis jawny,
potem domyślny. Operator definiuje reguły przed resetem, orkiestrator stosuje je
na każdym otwarciu, a Rust wskazuje istniejących aktorów i właścicieli.
Brak jawnego lub domyślnego przypisania zostawia aktora bez komend. Nie następuje
automatyczne podstawienie heurystyki za badanego agenta.

| Sytuacja | Akcja i zapis |
| --- | --- |
| Brak przypisania | Pominięcie wpisu w batchu, status `unassigned`. |
| Świadomy brak akcji | Agent zwraca `{"kind":"abstain"}`. Runner pomija wpis i zapisuje status `abstain`. Dla akcji zwraca `{"kind":"actions","actions":[…]}` z niepustą listą. |
| Timeout, odmowa dostawcy lub awaria modelu | Limit jednostkowy 30 s i wspólny limit zbierania tury 60 s domyślnie, wcześniejszy deadline wygrywa. Pierwsza wersja inicjuje wywołania kolejno według roli (nacja, osada) i ID. Wywołania po wyczerpaniu budżetu i odpowiedzi późne pomija. Status `timeout` albo `backend_error`. Wywołania w turze nie są ponawiane. |
| Zły format | `invalid_output`, cały wybór aktora pominięty. Zakres v1 ML Brains to maks. 4 akcje na decydenta i 16 KiB odpowiedzi modelu, bez cichego przycinania. Limit elementów zagnieżdżonych wynika również z limitu bajtów. |
| Rust odrzuca akcję | Zapisz indeks, efekt lub kod odrzucenia z Rust, kontynuuj turę. Odrzucenie pojedynczej akcji pozostaje w liczniku złożonych komend. |
| Potwierdzony błąd kroku | Zapisz błąd i zakończ przebieg jako niekompletny. Brak automatycznej zmiany i ponownego wysłania batcha. |
| Niepewny wynik kroku | Timeout I/O, EOF, uszkodzona lub niespójna odpowiedź po wysyłce → `step_unknown`, zamknij proces, zatrzymaj epizod. Pozostaw intencję bez potwierdzenia, wyłącz przebieg z par ukończonych i raportuj awarię osobno. Odtworzenie na świeżym procesie obejmuje wyłącznie potwierdzony prefiks. Ponowny pomiar dostaje nowy identyfikator przebiegu i pełny reset. |
| Osada zmienia właściciela | Powiązanie należy do `SettlementId` i pozostaje takie samo w tej wersji. Wynik trafia do otwierającego powiązania, następny wybór bazuje na zamknięciu z aktualnym właścicielem. Późniejsze polityki oparte na właścicielu należą do `AssignmentPolicy`. |
| Nacja znika | Zachowaj jej wyniki z otwarcia oraz zdarzenie zaniku. Wycofaj powiązanie przed następną turą na podstawie braku obserwacji zamknięcia. Nowe ID rozpatruj według zwykłych reguł w następnym otwarciu. |

Armie pozostają celami i jednostkami dowodzonymi przez `NationAgent` za pomocą
`NationAction`. Karawany zleca `SettlementAgent` przez `order_caravan`, a Rust
obsługuje dalszy cykl życia. Samodzielny decydent wymaga później nowej roli w
rejestrze przypisań i osobnego kontraktu obserwacji, akcji i fazy rozstrzygania
w Rust. Wersja protokołu musi wtedy opisać rozstrzyganie konfliktu kompetencji
z właścicielem jednostki.

## Konfiguracja uruchomienia

Publiczne CLI z ML-10 przyjmuje plik TOML. Dokładne polecenia, ustawienia
backendów i format wyjścia opisuje [przewodnik CLI](cli.md).
Argumenty `--bridge` i `--output`
określają binarkę i katalog wyników. `run` bierze jeden wariant i jeden seed.
`compare` enumeruje wybrany split i porównuje wskazane warianty.
`replay --mode full|confirmed-prefix` otrzymuje katalog przebiegu.

```toml
version = 1
scenario = "scenarios/ml-brains-smoke.toml"
scenario_seed = 2026
policy_seed = 17
expected_turn_limit = 1
actor_timeout_s = 30
turn_decision_timeout_s = 60
bridge_timeout_s = 30

[agents.nation_ref]
kind = "reference_nation"

[agents.settlement_ref]
kind = "reference_settlement"

[assignment.nation]
"0" = "nation_ref"

[assignment.settlement]
"0" = "settlement_ref"
"1" = "settlement_ref"
```

Ścieżki scenariuszy są względne wobec korzenia repozytorium. Klucze map
przypisań to dziesiętne ID w oddzielnych przestrzeniach ról. Opcjonalne
`assignment.defaults` zawiera klucze `nation` i `settlement`.
Nieznany klucz agenta i niedopasowana rola są błędami konfiguracji.
`expected_turn_limit` to kontrola zgodności z TOML scenariusza, a
horyzont nadal egzekwuje Rust. W trybie porównania macierz dodaje listy
seedów według splitu i scenariusze ze ścieżkami względem pliku macierzy.
Alternatywa nazywa jeden wariant i nadpisuje jedno przypisanie. Konfiguracja
agenta modelowego wskazuje rolę i klucz backendu.

## Backendy i heurystyka

- `ModelBackend.generate(request, deadline)` przyjmuje prompt z wersjonowanym
  schematem odpowiedzi i zwraca tekst oraz metadane czasu, tokenów i statusu,
  gdy są dostępne. `DecisionCodec` parsuje dokładnie jeden obiekt JSON według
  schematu roli. Walidacja działa też po odpowiedzi dostawcy z własnym
  mechanizmem schematu. Konfiguracja rejestruje wersję promptu, backendu, modelu
  i ustawienia generacji.
- Falcon lokalnie używa kandydata `tiiuae/falcon-7b-instruct` z przypiętą
  rewizją wag i zależnościami. Adapter utrzymuje osobny proces Transformers,
  ładuje model raz na uruchomienie i kończy proces po twardym timeoutcie,
  zanim uruchomi kolejną inferencję. Punkt startowy to deterministyczne
  dekodowanie zachłanne i limit 512 nowych tokenów. [Karta modelu](https://huggingface.co/tiiuae/falcon-7b-instruct)
- Adapter OpenAI korzysta z Responses API, wybranego jawnie modelu
  obsługującego Structured Outputs oraz `text.format`. Jeśli konkretny
  schemat roli przekracza dozwolony podzbiór JSON Schema, dostawca może
  wymuszać prostą kopertę z akcjami, a pełna walidacja pozostaje w kodeku.
  HTTP ma deadline i wyłączone ponowienia. Klucz pochodzi z `OPENAI_API_KEY`. Logi
  zawierają metadane i znormalizowane decyzje. [API](https://developers.openai.com/api/reference/resources/responses/methods/create)
- Referencja osad używa adaptera `ShortageAwarePolicy`. Referencja nacji
  proponuje subsydium do 3 złota dla własnej osady z najniższym saldem,
  rozstrzygając remis rosnącym ID, gdy saldo osady jest mniejsze niż 3
  i skarbiec wystarcza na różnicę. W pozostałych przypadkach wybiera
  `abstain`. Obie role mogą też użyć kontrolowanego decydenta testowego.
- Jeff jest kandydatem na kolejny adapter `ModelBackend`. Identyfikacja
  dostawcy, endpoint, autoryzacja, dialekt odpowiedzi, limity i koszty
  wymagają potwierdzenia przed dodaniem karty implementacyjnej. IPPO i MAPPO
  pozostają poza zakresem pierwszego wdrożenia.

## Metryki, artefakty i odtworzenie

| Poziom | Metryki i agregacja |
| --- | --- |
| Osada | Ludność, zmiana ludności, zaspokojenie potrzeb, zadowolenie, produkcja i zużycie według materiału, zapasy, saldo złota, podatek i handel wykonany. Handel liczony po stronie rynku, a powrót ładunku osobno. Liczniki wyborów, komend złożonych, przyjętych i odrzuconych oraz przyczyny. |
| Nacja | Skarbiec i zapasy końcowe dla żywych nacji, liczba własnych osad, populacja i przypisane podatki, subsydia według zastosowanego efektu, wydatki utrzymania, zmiany własności, zanik. Zanik ma zdarzenie i brak wartości końcowej, dawniejsze wyniki pozostają w szeregu. Akcje i koszty grupowane per nacja. |
| Scenariusz | Osady, populacja, średnia realizacja potrzeb po kohorcie początkowej, liczba żywych nacji na otwarciu i zamknięciu, liczba zmian własności i zaników, suma produkcji i handlu bez podwójnego liczenia. Średnie udziałów odrzuceń liczone jako suma odrzuceń / suma komend, przy zerze komend 0 z jawnym mianownikiem. |
| Operacje | Czas decyzji p50/p95, timeouty, wadliwe odpowiedzi, brak przypisania, świadomy brak akcji, awarie mostu, czas całej tury oraz tokeny i koszt, jeśli dostawca je raportuje. |

Czas metryk to numer tury zamknięcia. Nieobecny aktor ma puste wartości
ciągłe i osobny status obecności. Dla porównania realizacji potrzeb stała
kohorta startowa ma dla nieobecnej osady wkład 0, a średnia żywych osad i ich
liczebność są raportowane osobno. Potrzeby odnoszą się do stałego koszyka
scenariusza z udokumentowanymi jednostkami i mianownikiem. Jeśli scenariusz
nie ma kwalifikujących się potrzeb, wartość jest pusta. Atrybucję decyzji
wyznaczają aktor i powiązanie z otwarcia, a podatków właściciel zapisany
w raporcie Rust. Suma zasobów pozostaje per materiał.

Manifest dziennika v2 rejestruje wersje protokołu, formatu dziennika i metryk,
scenariusz i hasze plików wejściowych, rewizję i hasz binarium, horyzont,
seed scenariusza, efektywny seed wojny, ustawienia backendów, wersję promptów
i plan przypisań. V1 seed scenariusza wpływa na generowanie mapy, a mapa
autorska ma stały układ. Do czasu wprowadzenia osobnego ustawienia wojny
zapisywany jest efektywny domyślny seed Rust, 0. Seed polityki wyprowadza się
z SHA-256 kanonicznej krotki (seed polityk, rola, ID, tura) przez pierwsze
64 bity w kolejności big-endian. Parametry i odpowiedzi API mogą pozostać
niedeterministyczne. Odtworzenie korzysta z zapisanych decyzji.

`turns.jsonl` zawiera rekord otwarcia po resecie, rekord `intent` przed każdym
krokiem (przypisania, znormalizowane wybory, statusy, dokładne bajty żądania
JSONL) oraz `result` po walidacji (pełny wynik, numer kroku i SHA-256
kanonicznego wyniku). `metrics.csv` i manifest dopełniają artefaktu. Zapis
intencji i wyniku wykonuje flush i fsync. Meta i sumy kontrolne trafiają do
publikacji dopiero przy zakończeniu pełnego horyzontu, z atomowym przeniesieniem
katalogu roboczego na tym samym woluminie. Częściowy przebieg pozostaje w
katalogu roboczym z przyczyną. Klucze, surowe odpowiedzi modeli i prompty nie
wchodzą do dziennika. Kanonizacja ma posortowane klucze, JSON UTF-8 bez zbędnych
spacji i odrzucenie niefinitywnych liczb. Czasy i statystyki operacyjne
pozostają poza haszem wyniku symulacji.

Replay sprawdza wersje i hasze wejść oraz stan po resecie, wysyła zapisane
żądania w tej samej kolejności na świeżym procesie i porównuje wynik
kanoniczny każdej potwierdzonej tury. Weryfikacja obejmuje pełną projekcję mostu i wyniki komend. Pierwsza rozbieżność wskazuje turę
i pole. Tryb pełny wymaga kompletnego dziennika, a tryb prefiksu raportuje
ostatnią potwierdzoną turę. Replay nie tworzy agentów ani adapterów modeli.

Porównanie podmienia jedno przypisanie lub zdefiniowaną kohortę jednej roli,
przy stałych pozostałych aktorach i parametrach. Każda para ma identyczny
scenariusz, rewizję, seed świata, seed polityk, limit tur i wersję metryk.
Osobna konfiguracja wskazuje seedy walidacyjne i testowe. Uśredniaj różnice
A–B per para, pokazuj liczność oraz udział pełnych par i raportuj nieukończenia
i fallbacki dla obu konfiguracji. Porównania między scenariuszami nie mieszają
różnych jednostek i konfiguracji bez jawnej agregacji.
