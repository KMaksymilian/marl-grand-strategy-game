# EVAL-01 — podsumowanie, plan prac i kolejność czytania plików

**Stan na 21 grudnia 2026 r.** Gałąź `feature/td-falcon-marl` zawiera implementację
RL, MARL frakcji, niezależnych agentów osad i hierarchii państwo–osada.
Działa trening, zapis, wznowienie i zamrożona ocena przez most Rust V3.
Zachowano referencję 20 osad, 5 państw, 100 tur i limit 5 komend na aktora.
Dla pracy inżynierskiej powstał niezależny profil 500 tur. Zmiany w Rust
dotyczą raportowania transakcji. Reguły symulacji pozostały bez zmian.

**Najważniejszy wniosek.** Legalne działania pozwalają odnawiać drewno i chleb.
W badanych próbach modele nie nauczyły się regularnie odtwarzać tego łańcucha.
Wyniki rozwojowe nie wykazały przewagi o przyjętej wielkości ΔN ≥ 0,05.
Końcowe porównanie US-07 pozostaje otwarte. Zapisano 13 ze 100 gier testowych.

## Co zrobiono i co z tego wynika

| Etap | Rezultat | Ograniczenie |
|---|---|---|
| E0. Protokół | Rust sprawdził 39 otwarć. Wydzielono 20 map testowych dla 500 tur i osobne zbiory treningu, kalibracji oraz walidacji. | Aneks ogranicza rotacje do jednej na mapę. Każde z pięciu miejsc występuje na czterech mapach. |
| E1. Gospodarka | W archiwalnym Random 286 z 798 budów anulowano w tym samym pakiecie. Nowy profil wyeliminował takie anulowania. W osadzie 18 uzyskano 396 000 drewna i 200 600 chleba przez 100 tur. | Tylko 29 z 880 sondowanych pól miało dodatnią produktywność. Sekwencja działała na znanych polach mapy 2114. |
| E2. Pomiar | Dziennik atomowy, eksport JSON i CSV, identyfikatory modeli, pomiar strat i wolumenu handlu. Wznowienie zachowało 13/13 wyników próbnej macierzy bez ponownej symulacji. | Ta kontrola wznowienia dotyczy osobnej próby E2. |
| E3. RL | Obniżenie progów dopasowania zmniejszyło udział nieznanych par z 78,93% do 46,25%. | W treningu 500-tur 487 z 500 nagród było zerowych. |
| E4. MARL frakcji | Dwa zespoły po pięć modeli, pełne składy i cross-play. Sprawdzono użycie wszystkich indeksów, rotacje i obliczanie celów przed aktualizacjami. | Pięć modeli w zespole stanowi jeden trening. |
| E5. Osady | 20 niezależnych modeli, 2000 decyzji w 100 turach, 1386 kategorii. Zmiana właściciela kończy poprzednie przypisanie. | Na walidacji osady wyprodukowały 158 100 drewna i zero chleba. |
| E6. HRL | Pięciu menedżerów wybiera cel co pięć tur. Uczony cel zmienił 5 z 20 pierwszych decyzji. Oba poziomy dały się zamrozić i odtworzyć. | Wariant z uczonym celem osiągnął 6 z 75 celów. Wszystkie już w pierwszej turze odcinka, więc wpływu celu nie da się oddzielić od zapasów. |
| E7. Odbiór | Ukończono trzy niezależne treningi po 500 tur, 15 modeli po 500 decyzji i pięć gier walidacyjnych. Zamrożono checkpointy przed otwarciem testu. | Kompletne są mapy 3017 i 3018, na 3019 zapisano trzy gry. Brakuje 87 gier. |

## Jak czytać wyniki

N mierzy pokrycie potrzeb mieszkańców w skali 0–1, uśrednione po horyzoncie.
Wyższy wynik jest lepszy. W każdym wierszu poniżej obowiązuje wspólny wariant
oceny dla podanych polityk. Między wierszami zmieniają się obsady, ziarna lub
horyzont, więc nie należy tworzyć z tej tabeli jednego rankingu.

| Próba | N po zamrożeniu | Wniosek |
|---|---|---|
| Solo, 100 tur, mapa 2119 | Niższe progi 0,11857, domyślne 0,10537, początkowy 0,09467 | Poprawa najlepszego wariantu o 0,02390 była poniżej przyjętego progu. |
| Solo, 500 tur, mapa 3014 | Po treningu 0,01941, początkowy 0,01655 | Średnia nagroda spadła z 0,01425 do 0,01196. |
| Pełne składy, 100 tur, mapa 2119 | Self-play 0,11094, Random 0,15770, heurystyka 0,18711 | Obie kontrole osiągnęły wyższe N. |
| Niezależne osady, 100 tur, mapa 2119 | 0,09080 | Populacja końcowa stanowiła 57,3% początkowej. |
| HRL, te same wagi osad, 100 tur | Bez celu 0,10467, drewno 0,09314, chleb 0,10125, losowy 0,08235, uczony 0,10488 | Różnica uczony minus brak celu wyniosła +0,00021. Krytyczne niedobory wzrosły z 91,4% do 93,4%. |
| Zespoły, walidacja 500 tur, mapa 3014 | Seedy 1001/1002/1003 odpowiednio 0,02329 / 0,02304 / 0,02268, Random 0,02135, heurystyka 0,19008 | Żadna strategia nie osiągnęła sukcesu gospodarczego. Końcowych statystyk testowych jeszcze nie ma. |

**Weryfikacja.** Przeszły formatowanie Rust, Clippy z ostrzeżeniami jako
błędami i testy workspace. Na Windows przeszło 270 testów Pythona z mostem
Rust, a następnie dwa dodatkowe testy CLI hierarchii. Zamrożona polityka
działała na CPU dla 10 osad. Trzy przebiegi heurystyki po 500 tur dały
identyczną końcową obserwację V3 i metryki bez czasów wykonania.
Pełny stan wewnętrzny Rust, Linux i benchmark B1 pozostają do sprawdzenia.

[Szczegółowy raport](evaluation-report.md) zawiera identyfikatory checkpointów,
pomiary czasu oraz wyniki poszczególnych prób. Modele, logi i macierze
pozostają lokalnie w `.ai/runs/eval-01/`.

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
