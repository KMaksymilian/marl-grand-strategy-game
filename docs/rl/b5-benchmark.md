# Batch B.5A — koszt decyzji i skalowanie ART

Ryzen 9 7950X, OMP_NUM_THREADS=1 dla tensorów, RTX 4070 Ti SUPER,
sterownik 610.88, PyTorch 2.14.1+cu130, float64. Czasy w ms.
Procesy testowe współdzieliły komputer. Każda seria ma jedną rozgrzewkę.
Pomiary ścienne obejmują powrót wyniku na host i synchronizację CUDA.
RSS to stan całego procesu po serii, VRAM to pamięć PyTorch.
Nie należy sumować kolumn zawierających nakładające się etapy.

## Powtórzenie w PowerShell

Potrzebne psutil i PyTorch z CUDA. Uruchom z katalogu repozytorium.
Argument --checkpoint wskazuje archiwalny model v1, którego skrypt nie modyfikuje.
Do testu przenoszone są kategorie, konfiguracja i licznik aktualizacji.
Zapis dotyczy kopii pomiarowej EVAL, nie pełnego stanu eksperymentu.

```powershell
$env:OMP_NUM_THREADS='1'
git archive -o target/b5base.zip fd88d10 ml_brain
Expand-Archive target/b5base.zip target/b5base
Copy-Item ml_brain/scripts/b5_benchmark.py target/b5base/ml_brain/scripts/
$baseline="import sys; sys.path.insert(0,'target/b5base'); from ml_brain.scripts.b5_benchmark import main; main()"
python -c $baseline --repeats 3
python -c $baseline --repeats 3 --checkpoint target/b0/cp-50/model.json
python -m ml_brain.scripts.b5_benchmark --device python --checkpoint target/b0/cp-50/model.json --repeats 3
foreach ($d in 'cpu','cuda') {
    python -m ml_brain.scripts.b5_benchmark --device $d --repeats 5
    python -m ml_brain.scripts.b5_benchmark --device $d --checkpoint target/b0/cp-50/model.json --repeats $(if ($d -eq "cpu") {20} else {100})
}
```

## Model po 50 epizodach

Pierwszy wybór osady, reference-trade, seed 7, Compact 188/46, limit 3,
16 reprezentantów, 10 legalnych opcji, 9477 kategorii. A i B używają
fd88d10 w EVAL z pełnym trace i pustym odbiornikiem (A) oraz bez odbiornika
(B). CPU i GPU mierzą tę samą decyzję bez odbiornika. Po 3 próbki
A/B i B.5A Python, 20 CPU i 100 GPU (p99 4,042 ms). Wiersze obejmują kodowanie, wybór i ewentualny trace.
Pomiar jest izolowany od JSONL i czasu symulacji Rust.

| wariant | mediana | średnia | p95 | decyzje/s | wobec A | kodowanie | bootstrap | RSS MiB |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
|A|406.452|406.236|-|2.46|1.00×|0.316|156.712|206.5|
|B|155.833|155.864|-|6.42|2.61×|0.316|156.712|206.5|
|B.5A Python|118.420|125.710|-|7.95|3.43×|0.182|152.056|206.0|
|CPU|6.318|6.441|7.9545|155.27|64.33×|0.296|6.238|758.2|
|CUDA|3.426|3.377|3.9533|296.11|118.62×|0.345|3.872|1104.0|

Zapis/odczyt modelu JSON w ms (pojedyncze pomiary, odczyt źródłowego v1):
python 1570/1550,
cpu 1867/2276,
cuda 1809/2775,
dla CUDA wagi i wynik na cuda:0, torch.float64.
Pamięć GPU 34.1 MiB, szczyt 68.3 MiB.
CUDA Events dla samego fuzzy AND i redukcji stanu w VRAM
dały medianę 0.0993 ms. Ten pomiar powtarza operacje
kanału stanu poza decyzją, nie obejmuje oceny akcji ani transferów.

## Siatka syntetyczna

Jeden dokładnie pasujący stan, pozostałe to odwrócone wektory.
Kandydaci cyklicznie z legalnego zbioru. Mediany select_index dla pięciu
szerokości (bez kodowania semantycznego), mediana i średnia pełnej
decyzji bez trace dla 10 opcji, mediana learn oraz aktualizacje/s
z czasu średniego. Python fd88d10 po trzy próbki, tensory po pięć.
Pliki JSONL generowane przez skrypt zawierają też osobne score_actions.
Przy tak małej próbie nie wyznaczamy percentyli.

|backend|N|1|5|16|50|100|decyzja|średnia|learn|akt./s|RSS MiB|szczyt GPU MiB|
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
|python|100|0.860|0.930|1.149|1.793|2.747|1.212|1.223|1.553|645.5|30|0.0|
|python|500|3.960|3.992|4.279|4.824|5.764|4.251|4.262|6.696|149.4|35|0.0|
|python|1000|7.945|7.837|8.181|8.858|9.671|8.199|8.209|13.135|75.6|42|0.0|
|python|5000|38.864|38.764|38.934|39.580|40.321|39.431|39.956|63.502|15.7|87|0.0|
|python|10000|77.691|77.548|78.634|80.443|81.083|78.626|78.636|128.407|7.8|147|0.0|
|python|25000|307.983|368.490|361.250|375.098|349.316|202.047|201.081|619.406|1.7|313|0.0|
|python|50000|601.170|782.849|760.343|674.644|720.821|704.628|710.542|928.296|1.0|595|0.0|
|cpu|100|0.309|0.396|0.614|1.291|2.361|0.700|0.700|0.542|1855.8|514|0.0|
|cpu|500|0.359|0.441|0.666|1.345|2.596|0.754|0.759|0.713|1379.9|523|0.0|
|cpu|1000|0.549|0.656|0.865|1.686|2.856|0.998|1.002|1.001|1000.3|536|0.0|
|cpu|5000|2.224|2.317|2.601|3.860|5.373|2.896|2.967|3.371|297.4|623|0.0|
|cpu|10000|4.908|5.272|5.312|7.203|10.397|5.680|6.466|7.319|136.2|701|0.0|
|cpu|25000|13.337|12.468|13.595|17.193|23.247|13.480|15.512|18.018|55.3|962|0.0|
|cpu|50000|22.073|26.105|21.605|29.745|30.341|23.767|27.279|28.220|35.4|1415|0.0|
|cuda|100|0.898|1.704|1.893|2.770|4.533|1.288|1.307|1.684|582.7|923|7.6|
|cuda|500|1.177|1.318|1.781|2.920|5.140|1.942|1.940|1.068|867.5|931|34.7|
|cuda|1000|1.228|1.339|1.575|3.018|6.009|1.811|1.847|1.664|582.3|939|38.7|
|cuda|5000|1.521|1.510|1.829|6.650|12.665|1.867|1.910|1.633|607.3|1001|55.0|
|cuda|10000|1.147|2.371|3.774|12.064|22.360|2.732|2.802|1.671|585.7|1079|90.1|
|cuda|25000|1.422|4.875|15.639|42.464|92.343|6.545|6.620|2.133|463.3|1211|216.1|
|cuda|50000|1.405|3.241|8.109|23.459|45.987|5.697|5.677|1.668|596.1|1670|450.3|

Przy 10 opcjach CPU wygrywa do 1000 kategorii, CUDA od 5000.
Dla 100 opcji w tej rzadkiej pamięci CPU wygrywa w całej siatce.
CPU filtruje stany przed kanałem akcji. Na GPU koszt zależy też od liczby
bloków kandydatów i synchronizacji. Spadek czasu między 25 a 50 tys.
wymaga dalszych pomiarów w izolacji. Nie można z tej siatki wywnioskować
uniwersalnego progu przełączenia ani przyspieszenia pełnego treningu.
