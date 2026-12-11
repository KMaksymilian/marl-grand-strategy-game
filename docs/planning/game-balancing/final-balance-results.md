# Końcowy wybór reguł balansowania

**Decyzja: zachować bazowe reguły.** Ich SHA-256 to `ea59113845683cafa63b5a43cbef1469e633c94964ca816d16026b284fc7a139`. Zapisany kandydat `6ed93aac16f87a929717c812977585b8f28b2bcbc8961f6e50c3b572ca326f81` nie spełnia 10 z 17 progów. Największy spadek końcowego pokrycia żywności to 49,41 pp przy limicie 5 pp. Dotyczy seeda `34284` w obu rotacjach (49,41% → 0%). W rotacji 0 populacja spadła z 256 do 198. `mix-150` pozostaje odrzuconym przebiegiem historycznym.

Porównanie wykorzystuje 40 istniejących par po 500 tur z polityką `7a43941` (`results.proposed`). Sprawdzono skróty polityki, mostu, reguł i źródeł map oraz zgodność prowincji, seedów, rotacji, otwarć i przypisań. Bank obejmuje 8 seedów z polem w obu osadach, 4 seedy bez pola i 4 mapy autorskie (`development`, `shortage`, `asymmetric`, `recovery`) z seedami 35001 i 35007. Każdy start ma obie rotacje. Skan bazy odnotował 4060 błędów `NoCapitalSite` w 4199 próbach resetu, a audyt kandydata 0 w 12 próbach na wybranych startach. Osobno, w 8 parach bez pola końcowe pokrycie żywności wyniosło 0% dla obu reguł.

Na startach z polami baza → kandydat: pełny stały koszyk 41,88% → 35,98%, końcowe 100 tur 44,54% → 36,24%, końcowa żywność 40,27% → 25,86%, populacja 348,94 → 335,06. Średni wykonany handel przez 500 tur wyniósł 14,81 → 22,06 transakcji i 5718 → 7107 jednostek. Straty zapasów i odrzucenia przez walidator wyniosły 0 na obu regułach w całym banku.

Na `recovery` wschodnia osada zaczyna bez piekarni, a zapis pokazuje siedem tur bez piekarni i pierwszy własny wypiek w turze 8 we wszystkich ośmiu epizodach. Potwierdza to odtworzenie produkcji po niedoborze. Na `asymmetric` wystąpił handel (średnio 4,5 → 15 transakcji), lecz zapis gospodarczy nie pozwala ustalić, czy doszło do rekrutacji, dyplomacji, wojny, bitew lub zniszczeń. Odbudowa po walce pozostaje niezweryfikowana.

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

PowerShell w katalogu repozytorium. Polecenie liczy progi bez nowych epizodów z istniejącego pliku `target/command-priority-integrated/continuity-validation.json`. Pochodzenie pliku opisuje [raport walidacji polityki](command-priority-results.md#odtworzenie).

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
    pairs.setdefault(key, {"results": {}})["results"][mode] = row["results"]["proposed"]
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

W tym batchu zweryfikowano dane i komplet progów bez nowych epizodów. Poprzednia walidacja polityki raportuje 590 testów Rust i 79 testów Python. Kod się nie zmienił, więc zestawów nie uruchamiano ponownie.
