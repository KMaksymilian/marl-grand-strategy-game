# Raport po wdrożeniu automatycznego balansowania

**Decyzja: zachować bazowe reguły.** Ich SHA-256 to `ea59113845683cafa63b5a43cbef1469e633c94964ca816d16026b284fc7a139`. Zapisany kandydat `6ed93aac16f87a929717c812977585b8f28b2bcbc8961f6e50c3b572ca326f81` nie spełnia 10 z 17 progów. Największy spadek końcowego pokrycia żywności to 49,41 pp przy limicie 5 pp. Dotyczy seeda `34284` w obu rotacjach (49,41% → 0%). W rotacji 0 populacja spadła z 256 do 198. `mix-150` pozostaje odrzuconym przebiegiem historycznym.

### Zmiany w TOML

Bazowe pliki reguł mają tę samą zawartość co na `develop` z commita
`c18c95b`. Dodano pięć TOML scenariuszy do badań: rozwój, niedobór,
asymetrię, odbudowę i mapę generowaną. Scenariusze zawierają własne
ustawienia mapy, startów osad i horyzontu. [Pliki scenariuszy](../../../scenarios/game-balancing)

Poniższe wartości dotyczą historycznego kandydata testowanego w kopii reguł.
Wartości w repozytorium pozostają takie jak w kolumnie „Baza”.
[Zapisane nadpisania](configuration.json)

| Plik | Parametr | Baza | Kandydat testowy |
|---|---|---:|---:|
| `buildings.toml` | Zboże z plantacji | 100 | 125 |
| `buildings.toml` | Zboże w recepturze piekarni | 50 | 52 |
| `buildings.toml` | Chleb z piekarni | 50 | 43 |
| `buildings.toml` | Zboże w recepturze browaru | 50 | 42 |
| `buildings.toml` | Drewno w recepturze browaru | 50 | 47 |
| `buildings.toml` | Piwo z browaru | 50 | 51 |
| `buildings.toml` | Drewno z obozu drwali | 100 | 94 |
| `buildings.toml` | Wydajność obozu drwali na wzgórzach | 25% | 21% |
| `configuration.toml` | Limit karawan osady przed premiami | 2 | 3 |

### Dodane funkcjonalności

- Python udostępnia inwentaryzację 780 pól konfiguracji, w tym 388 z zakresem
  strojenia, izolowane kopie reguł, równoległe i wznawialne eksperymenty,
  analizę wrażliwości, wybór wielokryterialny oraz turnieje z rotacją pozycji.
  CLI obsługuje `inventory`, `search`, `tournament` i `materialize`.
  [Instrukcja uruchomienia](README.md)
- Dodano dziewięć profili heurystycznych państw i osad, w tym kontrole
  pasywną i losową. Osady oceniają produktywność stanowisk, planują obsadę
  w granicach popytu i dostępnej siły roboczej oraz potrafią zaktualizować
  ofertę sprzedaży zagrażającą zapasom żywności z zachowaniem polecenia
  budowy plantacji. [Polityki agentów](../../../ml_brain/balancing/policies.py)
- Backend Rust przekazuje agentom dokładny mnożnik dojazdu do pola budowy
  i publiczne położenie obcych osad. Scenariusze generowane obsługują wybór
  legalnego miejsca stolicy przez silnik w zadanej prowincji. Wzory i reguły
  rozgrywki działają jak wcześniej. [Scenariusze bez GUI](../../architecture/implementation/headless_scenarios.md)

## Wyniki walidacji

Porównanie wykorzystuje 40 par po 500 tur z polityką `7a43941` (`results.proposed`). Sprawdzono skróty polityki, mostu, reguł i źródeł map oraz zgodność prowincji, seedów, rotacji, otwarć i przypisań. Zbiór obejmuje osiem seedów z rozłącznymi produktywnymi polami dla całego łańcucha w obu osadach, cztery seedy z brakiem produktywnego pola pod plantację w co najmniej jednej osadzie oraz cztery mapy autorskie (`development`, `shortage`, `asymmetric`, `recovery`) z seedami 35001 i 35007. Każdy start ma obie rotacje. Skan bazy odnotował 4060 błędów `NoCapitalSite` w 4199 próbach kombinacji seeda i pary prowincji. Wszystkie 12 resetów kandydata na tych już wybranych startach powiodło się. W ośmiu parach ze startami bez pola końcowe pokrycie żywności wyniosło 0% dla obu reguł.

Na startach z polami baza → kandydat: pełny stały koszyk 41,88% → 35,98%, końcowe 100 tur 44,54% → 36,24%, końcowa żywność 40,27% → 25,86%, populacja 348,94 → 335,06. Średni wykonany handel przez 500 tur wyniósł 14,81 → 22,06 transakcji i 5718 → 7107 jednostek. Straty zapasów i odrzucenia przez walidator wyniosły 0 na obu regułach w całym banku.

Na `recovery` wschodnia osada zaczyna bez piekarni, a zapis pokazuje siedem tur bez piekarni i pierwszy własny wypiek w turze 8 we wszystkich ośmiu epizodach. Potwierdza to odtworzenie produkcji po niedoborze. Na `asymmetric` wystąpił handel (średnio 4,5 → 15 transakcji), lecz zapis gospodarczy nie pozwala ustalić, czy doszło do rekrutacji, dyplomacji, wojny, bitew lub zniszczeń. Odbudowa po walce pozostaje niezweryfikowana.

## Otwarte problemy i możliwe rozwiązania

| Problem | Możliwy następny krok |
|---|---|
| Wiele kombinacji seeda i prowincji uniemożliwia założenie stolicy. | Ustalić zasady startu treningowego. Sprawdzić deterministyczny dobór pary lądowych prowincji i ograniczoną liczbę ponowień. Raportować skuteczność resetu oraz wpływ selekcji na różnorodność map. |
| Przy braku produktywnego pola pod plantację końcowe pokrycie żywności wyniosło 0% w badanej grupie. | Sprawdzić, na jakich mapach specjalizacja i handel wystarczą po zużyciu zapasów otwarcia. Ustalić, czy trening ma obejmować starty zależne od importu, zanim zostanie wprowadzone kryterium jakości terenu. |
| Wyższa wydajność w próbie kontrolowanej nie utrzymała przewagi w pełnych rozgrywkach. Historyczny kandydat i `mix-150` nie przeszły walidacji. | Przed kolejnym strojeniem ustalić, gdzie po rozruchu zanikają obsada i podaż. Porównywać warianty na stałym koszyku i stosować progi końcowego zaopatrzenia, populacji oraz strat także w najgorszym przebiegu. [Badanie przepustowości](throughput-results.md) |
| Odbudowa po walce i trwała konkurencyjność różnych strategii nie mają pełnej walidacji. | Przygotować sparowane scenariusze z potwierdzonymi zdarzeniami wojny, bitwy, zmiany właściciela i odbudowy. Powtórzyć turnieje na różnych mapach i startach, rejestrując skutki konfliktu i czas powrotu do produkcji. |

Bazowe reguły są punktem odniesienia do kolejnych eksperymentów. Gotowość
do treningu na reprezentatywnym zestawie map generowanych pozostaje otwarta.

## Sprawdzenie progów

Zastosowano progi z [continuity-gates.json](continuity-gates.json) do różnic kandydat minus baza lub do ilorazów populacji, zgodnie z manifestem. Poniżej wartości i granice na całym zakresie każdego progu. Pokrycia i udział strat są w pp, a ilorazy populacji w procentach.

| Próg | Wynik | Warunek | Ocena |
|---|---:|---:|---|
| tail.fixed_food.mean | −14,41 | ≥ 0 | nie |
| tail.basket.mean | −8,29 | ≥ 0 | nie |
| tail.net_food.mean | −333 419 | ≥ 0 | nie |
| tail.fixed_food.min | −49,41 | ≥ −5 | nie |
| full.basket.mean | −2,70 | ≥ −2 | nie |
| full.basket.min | −20,50 | ≥ −5 | nie |
| full.nonfood.mean | −0,95 | ≥ −2 | tak |
| full.nonfood.min | −5,45 | ≥ −5 | nie |
| full.food_loss_share.mean | 0 | ≤ 5 | tak |
| tail.basket.min | −27,43 | ≥ −5 | nie |
| tail.nonfood.mean | −0,91 | ≥ −2 | tak |
| tail.nonfood.min | −5,44 | ≥ −5 | nie |
| tail.food_loss_share.mean | 0 | ≤ 5 | tak |
| tail.basket.mean.controls | −0,64 | ≥ −2 | tak |
| final_population.mean | 100,41 | ≥ 95 | tak |
| final_population.min | 77,34 | ≥ 90 | nie |
| invalid_choices.max | 0 | ≤ 0 | tak |

## Odtworzenie

PowerShell w katalogu repozytorium. Jeśli brakuje wygenerowanego
`target/command-priority-integrated/continuity-validation.json`,
odtwórz epizody zapisanym manifestem:

```powershell
cargo build --locked --release -p simulation_core --bin simulation_bridge
$balanceDocs = 'docs/planning/game-balancing'
python -m docs.planning.game-balancing.command_priority_validation --bridge target/release/simulation_bridge.exe --output target/command-priority-integrated --starts "$balanceDocs/command-priority-starts.json" --method SettlementHeuristic.decide --gates "$balanceDocs/continuity-gates.json"
```

Przelicz progi porównujące oba zestawy reguł przy wdrożonej polityce:

```powershell
@'
import importlib, json
from pathlib import Path

v = importlib.import_module("docs.planning.game-balancing.continuity_validation")
rows = json.loads(Path("target/command-priority-integrated/continuity-validation.json").read_bytes())
pairs = {}
for row in rows:
    i = row["identity"]
    key = (i["group"], json.dumps(i["case"], sort_keys=True))
    mode = {"base": "current", "saved": "proposed"}[i["rules_label"]]
    results = pairs.setdefault(key, {"results": {}})["results"]
    assert mode not in results, (key, mode)
    results[mode] = row["results"]["proposed"]
assert len(pairs) == 40 and all(len(p["results"]) == 2 for p in pairs.values())
for gate in v.load_criteria(Path("docs/planning/game-balancing/continuity-gates.json")):
    changes = [v.pair_change(pair, gate["metric"], gate.get("comparison", "difference"))
               for (group, _), pair in pairs.items()
               if group in gate.get("groups", [group])]
    value = v.AGGREGATIONS[gate["aggregation"]](changes)
    passed = gate.get("minimum", float("-inf")) <= value <= gate.get("maximum", float("inf"))
    print(gate["name"], value, passed)
'@ | python -
```

W przeglądzie wdrożenia przeliczono 17 progów na zapisanych wynikach,
potwierdzając 40 kompletnych par. Ponownie przeszło 590 testów Rust
i 79 testów Python z mostem release.
