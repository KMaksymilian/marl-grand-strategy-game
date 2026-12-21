# MARL i niezależny TD-FALCON

Zacznij od [planu prac i kolejności czytania plików](plan-prac.md).
[Raport EVAL-01](evaluation-report.md) zawiera pomiary i stan testu US-07.

[Scenariusz referencyjny](../../scenarios/continental-training.toml) rozpoczyna
się z 20 osadami należącymi do pięciu państw. Partia trwa 100 tur. Każde
aktywne państwo wybiera jeden plan na turę. Otrzymuje jedną nagrodę po
potwierdzeniu rozliczenia przez Rust. Do uruchomienia gry i treningu wystarczą
lokalny most oraz Python z NumPy.

- [Plan i zakres prac](roadmap.md)
- [EVAL-01 · Zadanie dla kolejnego agenta i plan pełnej ewaluacji RL, MARL i HRL](evaluation-next.md)
- [Wyniki treningu i zamrożonych porównań](results.md)
- [Metoda i porównanie z Adaptive Resonance Lib](science.md)
- [Bibliografia](references.md)
- [Kalibracja nagrody i kryteria sukcesu](calibration.md)
- [ADR 0008 o planach frakcji](../decisions/0008-faction-plans.md)

## Uruchomienie w PowerShell

W katalogu głównym repozytorium zbuduj aktualny most. Starsza wersja może
nie zwracać popytu z chwili konsumpcji. Poniższe polecenia wykorzystują
`uv` i Python 3.12. Jeśli masz już środowisko `.venv`, pomiń jego tworzenie.

~~~powershell
cargo build --release -p simulation_core --bin simulation_bridge
uv venv --python 3.12 .venv
$py = '.venv/Scripts/python.exe'
uv pip install --python $py -r ml_brain/requirements-td.txt
$bridge = 'target/release/simulation_bridge.exe'
$out = '.ai/runs/td-demo'
~~~

Wybierz osobny katalog wynikowy dla każdej serii. Pliki mają stałe nazwy.
Jedna pełna partia Random przeciw Random sprawdza komunikację z mostem.

~~~powershell
& $py -m ml_brain evaluate --bridge $bridge --output "$out/random" --seed 99
~~~

Trening jednego modelu przeciw czterem agentom Random rozpoczyna się na
miejscu 0. Po każdym epizodzie model przechodzi na kolejne miejsce modulo 5.
`--episodes` określa liczbę **dodatkowych** epizodów. Po wykonaniu obu
poleceń model będzie miał za sobą pełną rotację.

~~~powershell
& $py -m ml_brain train --bridge $bridge --output "$out/solo" --seed 42 --episodes 2
& $py -m ml_brain train --bridge $bridge --output "$out/solo" --resume "$out/solo/checkpoint-2.json" --episodes 3
~~~

W self-play każdy z pięciu modeli zachowuje własne kategorie i generatory
losowe. Wszystkie cele TD powstają przed pierwszą aktualizacją w turze.
`--workers` ustala równoległość wyboru planów w ramach partii.

~~~powershell
& $py -m ml_brain train --bridge $bridge --output "$out/self" --self-play --episodes 1 --workers 3
& $py -m ml_brain evaluate --bridge $bridge --output "$out/self-eval" --checkpoint "$out/self/checkpoint-1.json"
& $py -m ml_brain evaluate --bridge $bridge --output "$out/solo-eval" --checkpoint "$out/solo/checkpoint-5.json" --seat 2 --baseline reference --seed 99
~~~

W ocenie ε wynosi zero. Remisy rozstrzyga osobny generator. `--seat`
ustala miejsce pierwszego modelu, a `--baseline` obsadza pozostałe
miejsca agentami Random lub heurystyką. Przy pięciu modelach wszystkie
miejsca są już zajęte. Domyślna mapa ma seed 2114, świat 2026.
`--world-seed` zmienia seed świata, `--map-seed` steruje generatorem
terenu, a `--seed` w ocenie steruje losowaniem planów i remisów.
Ocena na mapie treningowej jest kontrolą integracji. Do wnioskowania
o generalizacji użyj rozłącznych map.

## Jak odczytać artefakty

| Plik | Znaczenie |
|---|---|
| `train-0.jsonl` | Jeden wiersz na aktywne państwo i turę pierwszego epizodu. Zawiera plan, wyniki poleceń, składniki nagrody i diagnostykę. |
| `summary-0.json` | Podsumowanie pierwszego epizodu. Pole `learners` wskazuje miejsca uczonych modeli, a `factions` zawiera metryki według miejsc. |
| `checkpoint-1.json` | Stan po pierwszym epizodzie. Zawiera parametry, wagi, liczniki, stany generatorów losowych, historię i identyfikatory zgodności. |
| `evaluation.jsonl`, `evaluation.json` | Przejścia oraz podsumowanie zamrożonej partii. `known_map` porównuje skrót mapy z historią wczytanego modelu. |

[Runner](../../ml_brain/episodes/training.py) wznawia pracę na granicy
epizodów. Sprawdza zgodność skrótów kodu, mostu, scenariusza i reguł,
schematu oraz ustawień. Dla wznowienia zachowaj te same pliki wejściowe.
Przy porównywaniu przebiegów użyj wag, liczników i stanów generatorów.
Czas wyboru decyzji zależy od obciążenia maszyny. Modele i logi pozostają
lokalne.

## Eksperyment porównawczy

[Macierz eksperymentów](../../ml_brain/episodes/td_experiment.py) wymaga
co najmniej dwóch różnych seedów treningu dla cross-play. Krótki pilotaż
można uruchomić poniższym poleceniem.

~~~powershell
& $py -m ml_brain.episodes.td_experiment --binary $bridge --output "$out/pilot" --seeds 42 43 --episodes 2 --validation 2122 --test 2123 2124 --rotations 1 --jobs 2
~~~

`--jobs` steruje liczbą procesów dla niezależnych partii. Aby porównać
cztery definicje nagrody, dodaj `--modes balanced gold sum geometric`.
Pełna rotacja wymaga `--rotations 5`. Każdy dodatkowy seed, wariant
nagrody, mapa i miejsce zwiększają koszt. Przed dużą serią zmierz czas
pilotażu. Podaj osobne listy seedów dla walidacji i testu. Generator może
odrzucić wariant, jeśli stolica wypadnie poza granicami swojej prowincji.

1. `design.json` zapisuje podział, progi i skróty rzeczywistego terenu
   oraz granic. Pula treningowa obejmuje także mapy z kalibracji.
   Powtórzenie seeda lub skrótu mapy przerywa eksperyment.
2. `validation.json` zawiera oceny kolejnych checkpointów. Dla każdej
   pary wariantu i seeda wygrywa najwyższy odsetek sukcesów gospodarczych,
   potem wyższe średnie N, a przy remisie wcześniejszy checkpoint.
   `selected.json` utrwala wybór przed testem.
3. `test.json` zawiera wyniki dla tych samych map i miejsc. `random`
   oznacza pięciu agentów Random. `before`, `trained` i `reference`
   umieszczają odpowiednio model początkowy, model po treningu lub
   heurystykę przeciw czterem agentom Random. `cross` zestawia na
   sąsiednich miejscach dwa modele z różnych seedów treningu i trzech
   agentów Random. W `against_reference` wytrenowany model gra przeciw
   czterem heurystykom. Heurystyka wybiera własne pakiety poza
   ograniczonym profilem planów.
4. `paired.json` zawiera różnice metryk dla dopasowanych miejsc.
   [Bootstrap](../../ml_brain/episodes/td_metrics.py) uśrednia rotacje,
   losuje bloki seedów treningowych, a wewnątrz nich mapy. Przy niewielu
   mapach i seedach przedziały 95% mają charakter eksploracyjny.
   Porównuj G, N, końcowe P i sukces między wariantami nagrody.
   Zwroty obliczane według różnych wzorów mają różną interpretację.

## Kontrakt i ograniczenia

[Adapter MARL](../../ml_brain/episodes/marl.py) korzysta z istniejącego
`DualRoleEnvironment`. Z jednego otwarcia zbiera decyzje obu ról,
a następnie przesyła jeden `TurnRequest` V3. Odrzucenie pojedynczego
polecenia podczas rozliczenia pozostaje w wynikach. Błąd całego żądania
nie dostarcza przejścia. Eliminacja kończy uczenie danej frakcji
w tym epizodzie. Przy eliminacji i na końcu tury 100 przyszła wartość
wynosi zero. Techniczne ucięcie przez `cutoff` w API Pythona zachowuje
ostatnią obserwację oraz kandydatury do obliczenia celu TD.

[Profil faction-v2](../../ml_brain/policies/plans.py) krzyżuje trzy
warianty decyzji państwa z trzema wspólnymi wariantami dla aktualnie
posiadanych osad. Każdy aktor korzysta z własnej obserwacji i domen V3.
Warianty dopuszczają pusty pakiet, jedno polecenie albo do pięciu poleceń
na aktora. Generator przechodzi cyklicznie przez rodziny i parametry
zależnie od tury, ogranicza powtórzenia i wyklucza część kombinacji.
Preferuje małe ilości oraz siatkę stawek podatkowych co 0,25. Filtr
karawan sprawdza możliwość handlu, stan złota i zapasy w otwarciu tury.
Konkurujące rezerwacje rozstrzyga silnik. Generator nie wyczerpuje
wszystkich kolejności, wartości i niezależnych kombinacji osad. Po usunięciu
duplikatów pozostaje do dziewięciu planów. Random losuje jednostajnie po
nich. TD-FALCON ocenia ten sam zbiór przy wyborze i obliczaniu maksimum.

[Schemat continental-semantic-v1](../../ml_brain/policies/td_encoding.py)
koduje stan w 198 i plan w 203 cechach przed kodowaniem dopełniającym.
Stan obejmuje czas do końca, populację początkową, zasoby, potrzeby,
produkcję, szczęście i dostępność rodzin poleceń. Plan zawiera wskaźniki
rodzin, dóbr, budynków, ilości, kosztów i kontekstu celu. Maski odróżniają
brak danych od obserwowanego zera. Wiele wielkości skaluje funkcja
`x / (x + h)`, gdzie stała `h` wyznacza połowę skali. Agregacja bez
dopełniania list osad zerami może zatrzeć kolejność poleceń i różnice
między celami. Pole `collisions` zlicza nadmiarowe plany o identycznych
wektorach, a `unknown` kandydatury bez dopasowania do kategorii.

[RewardCalculator](../../ml_brain/episodes/reward.py) sumuje skarbiec
i złoto osad. G mierzy rezerwę na osobę względem 1000, P populację
względem 1,2 populacji początkowej. Obie wartości są ograniczone do
przedziału [0, 1]. N łączy średnią i minimum pokrycia dóbr. Dla
każdego dobra pokrycie waży się populacją osad z dodatnim popytem.
Rust przekazuje `population_required` i `population_consumed` z tego
samego rozliczenia. Wariant domyślny stosuje
`0.5 * G^0.30 * N^0.45 * P^0.25 + 0.5 * min(G,N,P)`.
`final_p` jest wartością znormalizowaną, `population_ratio` surowym
ilorazem populacji końcowej i początkowej. Po eliminacji średnie
znormalizowane uwzględniają zera do końca horyzontu. Przeżycie i sukces
gospodarczy są osobnymi miarami.

[Model](../../ml_brain/policies/td_falcon.py) ma trzy kanały Fusion ART.
Trening rozpoczyna się z Q równym 0,5 i progami dopasowania 0,96 dla
stanu, 0,99 dla akcji oraz 0 dla wartości. Eksploracja maleje liniowo
z 0,5 do 0,02 przez 500 decyzji danego modelu. Przy γ = 0,95 i α = 0,1
domyślna aktualizacja używa celu `(1−γ)r + γ max Q'`. Opcja
`--bounded` mnoży zmianę przez `1−Q` przy zachowaniu skali nagrody.
Szczegóły adaptacji opisuje [porównanie naukowe](science.md).

## Kontrola regresji

Po instalacji zależności testy jednostkowe działają lokalnie.
Porównanie z artlib ma osobne środowisko opisane w [science.md](science.md).

~~~powershell
& $py -m unittest discover -s ml_brain/tests -p 'test_td*.py'
& $py -m ml_brain.scripts.verify_td --bridge $bridge
cargo test -p simulation_core population
cargo test -p simulation_core --test settlement_needs_tests
~~~
