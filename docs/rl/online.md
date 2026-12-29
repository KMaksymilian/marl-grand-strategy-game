# Batch A — uczenie osady w grze

> Eksperyment historyczny na rewizji `d75fd18`. Aktualny trening opisuje [instrukcja batch](batch.md).

## Odtwarzanie

Z katalogu głównego worktree feature/sequential-rl-infrastructure, baza dc34c69.
W PowerShell po ustawieniu zmiennej mostu:

```powershell
cargo build --locked --bin simulation_bridge
$env:SIMULATION_BRIDGE=(Resolve-Path target/debug/simulation_bridge.exe).Path
python -m unittest discover -s ml_brain/tests -p "test_*.py"
python -m ml_brain.scripts.sequential_demo --bridge $env:SIMULATION_BRIDGE
python -m ml_brain.scripts.td_falcon_experiments
python -m ml_brain.scripts.semantic_probe --bridge $env:SIMULATION_BRIDGE
python -m ml_brain.scripts.semantic_benchmark --bridge $env:SIMULATION_BRIDGE
python -m ml_brain.scripts.td_falcon_online --save target/online/model.json
python -m ml_brain.scripts.td_falcon_online --mode eval --load target/online/model.json --output target/frozen
python -m ml_brain.scripts.td_falcon_online --load target/online/model.json --output target/resume --save target/resume/model.json
python -m ml_brain.scripts.art_benchmark --bridge $env:SIMULATION_BRIDGE > target/art_grid.json
python -m ml_brain.scripts.online_pilot
```

Weryfikacja lokalna obejmowała 263 testy Python z mostem (0 pominiętych),
cztery starsze skrypty i powyższe eksperymenty. Nie zmieniano Rust.
Wyniki są lokalne. Pilot odtwarza TRAIN dwukrotnie, porównuje skrót decyzji,
poleceń, wyników, nagród, targetów i Q oraz bajty checkpointu. Następnie
porównuje zapis po EVAL z TRAIN z pominięciem pola trybu i sumy kontrolnej.
Generuje target/pilot/growth.svg z JSONL i opcjonalnego art_grid.json
(PowerShell 7, UTF-8). Wykresy ART mają osobne skale pionowe.

## Granice odpowiedzialności

* run_episode otwiera świat, AssignmentPolicy rozwiązuje role i ID.
  resolve((rola, ID), okres) zwraca Controller z learner i mode albo agent
  ze zwykłym decide. Bez resolvera działa stara fabryka. Okres zaczyna się
  od 0, po transferze lub utracie aktora rejestr zwalnia kontroler.
  Raport grupuje trajektorie po aktorze, a Transition zawiera episode_id
  i control_period. Nie wolno łączyć okresów w training_batch.
* CLI pobiera próbkę schematu przez dodatkowy reset z tym samym seedem.
  Osada 0 w pierwszym okresie używa własnego modelu. Po zmianie kontroli
  oraz dla pozostałych aktorów działają ReferenceSettlementAgent
  i ReferenceNationAgent. Nie trenujemy państw. Identyfikator nie ładuje
  wag automatycznie. Instancja TDFalcon przechowuje wiedzę i RNG.
  reset_episode resetuje licznik obserwacji. Nowy model dostaje policy-seed.
* Kursor buduje pakiet z obserwacji otwarcia. TDFalconLearner koduje stan
  i legalne opcje już przygotowane przez DomainConfig. select_index zwraca
  pozycję, valid_indices odwzorowuje ją na indeks, a kursor odczytuje
  dokładną wartość. Identyczne wektory nie wymagają odwracania kodowania.
  Orkiestrator może zastąpić wadliwy pakiet wstrzymaniem. Runner wyklucza
  taki ślad z uczenia, CLI zgłasza błąd dla kontrolowanej osady.
* Po wspólnym step Rust runner liczy SettlementReward raz na aktora.
  training_batch zamraża wszystkie targety przed zmianą wag. W TURN_RETURN
  Y = R + 0,99 max Q_raw kolejnego otwarcia. ONE_STEP_TD używa kolejnej
  decyzji z dyskontem wewnętrznym 1. Wymuszenia pozostają w replay.
  Terminal, eliminacja i transfer zamykają kontrolę bez bootstrap.
  Techniczny limit tur zachowuje bootstrap. Błąd step przerywa epizod.
* max_q nie eksploruje, zwraca (2q−1)L. Adapter sprawdza cały batch
  i koduje Y jako 0,5 + Y/(2L), L=100. Przekroczenie zgłasza overflow
  przed zmianą wag. Uczenie od końca pakietu używa aktualnej prognozy
  każdej pary i wspólnego zamrożonego Y w TURN_RETURN. EVAL wyłącza
  eksplorację i aktualizacje.
* Od Batcha B przy `--load` powtórz wszystkie niestandardowe parametry uczenia
  i kodowania, również w EVAL. CLI wymaga pliku `.meta.json` v2 powiązanego
  sumą kontrolną z modelem. Sprawdza rolę, schemat, profil, domeny, limit
  poleceń, nagrodę, skalę, oba dyskonta, sposób przypisania zasługi i pełną
  konfigurację modelu wraz z eksploracją. Odtwarza RNG i liczniki. Sam model
  nie odtwarza świata ani kolejności epizodów.
* `--load model.json --fine-tune --epsilon 0.1` rozpoczyna nowy trening.
  Zachowuje prototypy, Q, sumę błędów i liczbę aktualizacji, zeruje licznik
  wyborów i odtwarza początkowy RNG z zadanego seeda. Pozwala zmienić
  konfigurację algorytmu, dyskonta i strategię TD przy zgodnej reprezentacji
  oraz skali. Starszych plików bez pełnego kontraktu CLI nie przyjmuje
  w żadnym trybie. Pozostaje odczyt przez API do inspekcji.
* --diagnostics trace zapisuje events.jsonl bez pełnych obserwacji.
  decision zawiera wybraną opcję, dopasowanie i predykcję, actor_turn
  zawiera domeny, składniki nagrody, polecenia i wyniki. bootstrap zapisuje
  surowe maksimum, update prognozy, target i kategorię, turn przyrost pamięci.
  W light pozostają wiersze tur i summary.json z agregatami. Statystyki
  czasów w ns obejmują średnią, medianę i p95. Trace dodatkowo sprawdza
  rezonans i rozmiar obiektów. get_metrics jest skumulowane od utworzenia
  modelu, counts dotyczy bieżącego uruchomienia. Log decyzji nie zastępuje
  pełnego replay. Do replay służy retain_trajectories=True i replay_trace.

## Wynik pilotażu

reference-trade.toml, 3 polecenia, Compact ciągły, context 16, oba progi
0,999, epsilon 0,2 → 0,02 przez 1000 wyborów, alpha TD 0,5, prior 0,5.
Oba seedy 7. Limit 10 tur jest technicznym przerwaniem.

| Przebieg | Polecenia | Aktualizacje | Kategorie na końcu | ΣR | Średnia tura ms |
|---|---:|---:|---:|---:|---:|
| TRAIN |9|49|49|−0,091264|27,41|
| Powtórzenie |9|49|49|−0,091264|26,30|
| EVAL po odczycie |1|0|49|−0,091264|17,02|
| ONE_STEP_TD |12|59|50|−0,091264|37,59|

Checkpoint TRAIN był identyczny w obu przebiegach. EVAL zachował wszystkie
kategorie, wagi, prototypy, RNG i liczniki. Rozmiar obiektów po deserializacji
wzrósł z 598376 do 750368 B. Pomiar zależy od współdzielenia obiektów.
Niezależna weryfikacja dla seedów środowiska 19 i polityki 3 dała 28 aktualizacji,
28 kategorii TURN_RETURN i 25 ONE_STEP_TD. Brak podstaw do rankingu strategii.

W turze nr 2 (od zera) osada miała 78 mieszkańców, 450 złota i szczęście 0.
Dostępne były STOP, budowa, czyszczenie ofert, rozbiórka, karawana, publikacja
ofert, receptura, obsada, kolejność magazynu i ulepszenie. Eksploracja wybrała
set_storage_order (indeks 21), Rust zwrócił applied/storage_order_set.
Populacja spadła do 77. R = 0,5 × (77−78)/1500 + 0 + 0 = −0,0003333333.
Bootstrap 0, Y = R, y = 0,4999983333. Pierwsza aktualizacja (świadomy STOP)
dała 0,5 + 0,5 × (y−0,5) × 0,5 = 0,4999995833. Kategorii przybyło z 2 do 29
po 27 dobrowolnych wyborach, 28 wymuszeń pominięto. Nie przypisujemy
zmiany populacji jednej komendzie. W turze 14 aktualizacja decyzji 14
utworzyła kategorię 85 z Q 0,4999995833. W turze 15 decyzja 30 bez eksploracji
wybrała Clay z tej kategorii (match stanu 0,9990288, akcji 1, to samo Q).

## Wzrost w jednym ciągłym TRAIN

| Tury | Aktualizacje | Kategorie | Ponowne użycie | MB | Mediana wyboru ms, ostatnie 5 tur | ΣR |
|---:|---:|---:|---:|---:|---:|---:|
|10|49|49|0%|0,598|0,87|−0,091264|
|25|228|205|10,1%|2,578|3,67|−0,096264|
|50|291|242|16,8%|3,037|4,80|−0,098264|
|100|526|320|39,2%|4,174|7,43|−0,098264|

Po 25 turach tempo spadło do około 1,5 kategorii na turę. Nie ma dowodu
stabilizacji. 58 poleceń, 98 świadomych STOP, 329 wymuszeń, 0 fallbacków.
270 stanów miało dopasowanie kanału stanu, 206 wybranych par rezonowało,
320 nie. 60,8% aktualizacji tworzyło kategorię. Średnie Q 0,49999738.
Pamięć to estymacja osiągalnych obiektów kategorii CPython, około 13 kB
na kategorię na końcu, bez obserwacji, cache, procesu Rust i narzutu RSS.

| Czas ms w trace | Średnia | Mediana | p95 |
|---|---:|---:|---:|
|Stan|0,174|0,130|0,431|
|Kandydaci|0,305|0,270|0,660|
|ART z wyborem indeksu|4,012|4,469|7,169|
|Cały wybór|4,492|5,011|7,656|
|Domeny w pakiecie|1,024|0,618|3,758|
|Pakiet|64,320|15,319|433,690|
|Bootstrap|5,272|5,599|7,781|
|learn|5,103|5,433|9,399|
|Rust wraz z mostem|4,547|4,527|5,208|
|Tura przed pomiarem pamięci|108,781|39,078|666,956|

## Wrażliwość

Po 25 tur dla par seedów 7/7, 8/8, 9/9. Kolejność w komórkach odpowiada
seedom. Procent ponownego użycia liczony łącznie po aktualizacjach.

| Próg stanu | Kategorie | Aktualizacje | Użycie | Rozpoznane stany | Trafienia par | MB | Mediana wyboru ms |
|---|---|---|---:|---|---|---|---|
|0,90|69/153/75|144/545/1498|86,4%|143/544/1497|57/350/1368|0,99/2,15/1,05|2,31/4,11/4,53|
|0,95|73/175/57|148/377/97|51,0%|104/331/72|61/187/36|1,03/2,38/0,76|1,55/3,19/1,36|
|0,99|324/140/130|349/183/276|26,5%|81/68/165|24/40/140|4,04/1,83/1,80|3,45/1,67/2,19|
|0,999|205/115/140|228/136/155|11,4%|49/33/30|23/21/15|2,58/1,43/1,75|2,42/1,49/1,54|

ΣR od −0,106153 do −0,095980. Próg zmienia kolejne pakiety i liczbę
przykładów. Przy 0,90 seed 9 wykonał aż 1498 aktualizacji. Wysokie użycie
może oznaczać zlanie różnych decyzji. W 100 turach było 34 nadmiarowych
wektorów akcji, m.in. pięć opcji site [0,2,3,4,5] miało jeden wektor.
Model może trafić każdy indeks przez eksplorację, lecz ranking ich nie rozróżni.

Kod encodera używa ID jako klucza cache. Do wektora trafia logarytmiczny
czas pozostały. Zmiana 500 → 400 w jednej z 188 cech daje dla punktowego
prototypu spadek match około 0,000027, za mało, by samodzielnie przekroczyć
próg 0,999. Historia pakietu i gospodarka zmieniają wiele pól jednocześnie.
Ich udział wymaga ablacji. Nie zmieniano encodera. Warto osobno sprawdzić
próg akcji i cechy site. [Benchmark i ograniczenia optymalizacji ART](art_online.md).

Batch B może rozpocząć próby trwałości z Compact, context 16, L=100,
TURN_RETURN i progami 0,999/0,999 jako kontrolą oraz 0,99/0,999 jako wariantem.
Należy rozdzielić seedy treningu i oceny, kontrolować wzrost pamięci
oraz długie pakiety. Obecny checkpoint nie obejmuje świata ani trajektorii.
