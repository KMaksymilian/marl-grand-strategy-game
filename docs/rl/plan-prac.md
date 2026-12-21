# EVAL-01 — plan prac i kolejność czytania plików

**Zacznij od [raportu](evaluation-report.md)**, jeśli chcesz poznać wyniki.
Jeśli chcesz prześledzić decyzję agenta, zacznij od punktu 3 poniżej.
Priorytetem jest dokończenie zamrożonej serii US-07. W ostatnim sprawdzonym
zapisie było 13 ze 100 gier. Do tego czasu wyniki walidacji pozostają wstępne.

## Kolejność czytania

| Krok | Pliki po kolei | Na co zwrócić uwagę |
|---|---|---|
| 1. Cel pracy | [MoSCoW](../thesis/moscow.md) → [US-06–08 i NFR](../thesis/specyfikacja-wymagan-i-zakres-projektu.md) → [zadanie EVAL-01](evaluation-next.md) | Samodzielne osady są wymagane. Hierarchia państwa jest rozszerzeniem. |
| 2. Projekt doświadczenia | [Protokół z aneksem](protocol.md) → [konfiguracja](evaluation-config.json) → [walidacja podziału](../../ml_brain/episodes/eval_protocol.py) | Porównaj profile [100 tur](../../scenarios/continental-training.toml) i [500 tur](../../scenarios/continental-evaluation.toml). Sprawdź ziarna, geometrię map i próg ΔN ≥ 0,05. |
| 3. Jedna tura | [Kontrakt V3](../../ml_brain/contracts.py) → [most](../../ml_brain/environment.py) → [adapter](../../ml_brain/episodes/marl.py) | W metodach reset, choose i step odszukaj wspólne otwarcie, pojedynczy TurnRequest oraz potwierdzony wynik Rust. |
| 4. Przestrzeń działań | [CandidatePacket](../../ml_brain/policies/candidates.py) → [plany frakcji](../../ml_brain/policies/plans.py) → [profil gospodarczy](../../ml_brain/policies/economic.py) → [diagnostyka](../../ml_brain/scripts/eval_economy.py) | Porównaj pakiet możliwy w V3 z pakietem proponowanym przez generator. Funkcja witness pokazuje, jak osada 18 uruchomiła piekarnię. |
| 5. Nagroda i metryki | [Kalibracja](calibration.md) → [reward.py](../../ml_brain/episodes/reward.py) → [td_metrics.py](../../ml_brain/episodes/td_metrics.py) | G oznacza rezerwę złota na osobę, N pokrycie potrzeb, P znormalizowaną populację. Sprawdź różnicę między P i populacją/P0, a także między zwrotem a sukcesem. |
| 6. Pojedynczy TD-FALCON | [Metoda](science.md) → [kodowanie](../../ml_brain/policies/td_encoding.py) → [pamięć i TD](../../ml_brain/policies/td_falcon.py) → [trening](../../ml_brain/episodes/training.py) | Prześledź score, wybór akcji, cel TD, barierę aktualizacji i zapis modelu. Terminal zeruje przyszłą wartość, techniczne ucięcie zachowuje bootstrap. |
| 7. Porównanie modeli | [Strojenie](../../ml_brain/scripts/eval_rl_sweep.py) → [macierz](../../ml_brain/episodes/td_experiment.py) → [dziennik](../../ml_brain/episodes/td_matrix.py) → [składy frakcji](../../ml_brain/episodes/faction_marl.py) | Jeden self-play to jeden trening pięciu modeli. Sprawdź identyfikatory wszystkich indeksów, rotacje i ponowne użycie tych samych gier kontrolnych. |
| 8. Osady i HRL | [Adapter osad](../../ml_brain/episodes/local_marl.py) → [lokalne TD](../../ml_brain/policies/local_td.py) → [model państwa](../../ml_brain/policies/hrl.py) → [koordynator](../../ml_brain/episodes/hrl.py) | Prześledź zmianę właściciela, cel na pięć tur i rozliczenie rzeczywistej długości odcinka. Porównaj pięć trybów celu na tych samych zamrożonych wagach osad. |
| 9. Odbiór | [Runner US-07](../../ml_brain/episodes/us07.py) → [statystyki](../../ml_brain/episodes/eval_summary.py) → [raport](evaluation-report.md) | Sprawdź kompletność siatki, zgodność seedów, średnie po miejscach i wspólne losowanie bloków treningów oraz map. |

## Jak prześledzić jeden przykład

W [teście pakietów](../../ml_brain/tests/test_eval_economy.py) znajdź otwarcie
osady 18. Następnie w funkcji witness porównaj tury 1, 5 i 9. Tartak zwalnia
produktywne pole dla kamieniarza, a kamieniarz dla piekarni. W turze 11 kończy
się zapas początkowy chleba. W turze 12 powstaje 5000 nowych jednostek.
Wszystkich 77 niepustych pakietów tej osady zabrakło w propozycjach faction-v2.
To wyjaśnia, dlaczego samo zwiększenie liczby epizodów nie gwarantuje
odnalezienia tej sekwencji.

Przy debugowaniu sprawdź kolejno [barierę frakcji](../../ml_brain/tests/test_faction_marl.py),
[izolację obserwacji osad](../../ml_brain/tests/test_local_marl.py),
[cele i ucięcia](../../ml_brain/tests/test_hrl.py) oraz
[blokadę przedwczesnego testu](../../ml_brain/tests/test_us07.py).

## Plan dalszych prac

1. **Dokończyć E7 bez zmiany modelu.** Zachować dotychczasowe identyfikatory,
   podział map, wersje źródeł i program mostu. Trzy zespoły oraz dwie kontrole
   mają zagrać na tych samych 20 mapach. Jedna wspólna rotacja na mapę daje
   po cztery mapy na każdą rotację. Nie włączać wyników testu do strojenia.
2. **Odtworzyć tabelę niezależnie.** Po 100 grach zweryfikować 500 wierszy
   miejsc w CSV, zgodność skrótów i kompletność telemetrii. Raportować
   średnią, medianę, odchylenie i sparowane przedziały 95%. Dla jednego
   zespołu obserwacją jest średnia pięciu miejsc w grze.
3. **Zamknąć luki techniczne.** Sprawdzić czystą instalację na Linux,
   pełny stan końcowy Rust dla NFR-04 oraz odrębne pomiary B1. Obecny test
   trzykrotnie porównuje projekcję V3 i metryki bez czasów wykonania.
4. **Dopiero w kolejnym eksperymencie** rozszerzyć generator o legalne
   ponowne wykorzystanie pól i produkcję chleba. Na mapach treningowych
   mierzyć pokrycie pakietów, zużycie dóbr po wyczerpaniu zapasów i odsetek
   zerowych nagród. Porównać Random i model na tej samej liście opcji.
5. **Powtórzyć MARL osad i HRL na nowych mapach.** Zachować jednakowy budżet
   lokalnych decyzji. Osobno raportować wpływ wyznaczenia celu i stan zapasów
   w chwili jego wyboru. Do nowego testu zarezerwować świeże mapy.

## Polecenia w PowerShell

Po [instalacji zależności](README.md) uruchom w katalogu głównym repozytorium.
Dla nowych prób wybierz nieużywane katalogi wyjściowe.

~~~powershell
$py = '.venv/Scripts/python.exe'
$env:EVAL_BRIDGE = 'target/release/simulation_bridge.exe'
cargo build --release -p simulation_core --bin simulation_bridge
& $py -m ml_brain.episodes.eval_protocol --binary $env:EVAL_BRIDGE
& $py -m unittest discover -s ml_brain/tests
& $py -m ml_brain.scripts.eval_economy --bridge $env:EVAL_BRIDGE --mode witness --output .ai/runs/proba-witness
& $py -m ml_brain.scripts.eval_hierarchy --method local --output .ai/runs/proba-osady
& $py -m ml_brain.scripts.eval_hierarchy --method hrl --output .ai/runs/proba-hrl
~~~

### Wznowienie bieżącego US-07

Tylko w pierwotnym katalogu roboczym z zachowanym programem mostu, rewizją
bazową e2a8cd5, niezmienionymi źródłami eksperymentu oraz lokalnym dziennikiem.
Nie uruchamiaj dwóch kontrolerów na tym samym katalogu. Zmiana rewizji Git
zmienia metadane doświadczenia. W przypadku odmowy wznowienia zachowaj
oryginalny manifest i ustal przyczynę rozbieżności.

~~~powershell
& $py -m ml_brain.episodes.us07 --output .ai/runs/eval-01/US07 --jobs 4 --test
~~~

W nowym klonie surowych wyników i checkpointów nie ma. Próbę treningu
i walidacji można wykonać z nowym katalogiem i bez przełącznika --test.
Wynikiem ukończonej serii testowej są test/results.csv, test/results.json
oraz summary.json. Nie wyciągaj wniosków o skuteczności z niepełnej macierzy.
