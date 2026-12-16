# Zakres wdrożenia MARL

Punktem wyjścia jest lokalny develop `f281ff1` z 15 grudnia 2026.
Poniższa wersja łączy etapy z `rl-td-falcon-roadmap.md` z nadrzędnymi
ustaleniami `td-falcon-plan.md` i `td-falcon-method.md`.
[Instrukcja uruchomienia](README.md) i [wyniki](results.md) dotyczą tej gałęzi.

| Etap | Baza i decyzja | Sprawdzenie |
|---|---|---|
| A | `core/src/application/turn_contract.rs` oraz `ml_brain/contracts.py` obsługują wspólną turę V3. [ADR 0008](../decisions/0008-faction-plans.md) określa plan aktywnego państwa. | Otwarcie 20/5, 25 aktorów, przykład dwóch ról i dolne ograniczenie liczby kombinacji. |
| B | Backend `_falcon_worker.py` służy do generowania tekstu. Odrębny algorytm porównujemy z Adaptive Resonance Lib. | [Weryfikacja równań i eksperyment odniesienia](science.md). |
| C | `episodes/marl.py` korzysta z istniejącego `DualRoleEnvironment` i protokołu `EpisodeEnvironment`. Standardowy orchestrator wywołuje agentów osobno dla ról. Tu równoległość dotyczy całych frakcji. | `test_td_plans.py`, `test_td_marl.py`, `scripts/verify_td.py`. |
| D | `ConsumptionResult.required` w Rust przechowuje popyt z alokacji, gdyż rekrutacja może zmienić populację po otwarciu. Zmiana jest addytywna w raporcie. | `settlement_needs_tests.rs`, `test_td_reward.py`, [kalibracja](calibration.md). |
| E | `policies/td_encoding.py` korzysta z katalogu ACTION_TYPES, obserwacji aktorów i semantyki kosztów. | `test_td_encoding.py`, liczniki kolizji w każdym epizodzie. |
| F | `policies/td_falcon.py` oddziela aproksymację, wybór i aktualizację TD. | `test_td_falcon.py`, `reference_art/compare.py`. |
| G | `episodes/training.py` wykorzystuje skróty scenariusza i reguł z journal. Stan jest zapisywany po epizodzie. | `test_td_experiment.py`, porównanie wznowienia z ciągłym treningiem. |
| H | `episodes/td_experiment.py` wybiera checkpoint przed testem. `episodes/td_metrics.py` mierzy także kryteria niezależne od nagrody. | `test_td_metrics.py`, raport sparowanych różnic i lokalne artefakty JSON. |

Ścieżki Python podano względem `ml_brain/`, testy względem `ml_brain/tests/`.
Reguły rozliczeń, walidacja i kolejność wykonania pozostają w Rust.
Brak premii za budowę, handel, sam obrót złotem lub zakończenie partii.
Przy pełnym horyzoncie każde aktywne państwo otrzymuje najwyżej 100 sygnałów TD.

## Kolejne badania

Zwiększyć liczbę niezależnych seedów, map i rotacji po ocenie kosztu.
Sprawdzić wpływ progów ART na udział nieznanych par oraz pokrycie
przestrzeni decyzji przez większe profile. Zmiana generatora wymaga
nowego identyfikatora, kalibracji na train i ponownej walidacji.
Dalsze prace mogą zbadać inne skale nagród, shaping z potencjałem,
współpracę i generalizację poza 20/5. W tej wersji nie ma wspólnej
polityki, bufora doświadczeń, integracji LLM w treningu ani treningu
rozproszonego.
