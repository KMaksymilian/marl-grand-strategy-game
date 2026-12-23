# B.5B — weryfikacja modeli i wznowienia

Weryfikacja obejmuje rzeczywisty most Rust w wersji release oraz zapisane wyniki etapu A z target/b5b2/A. Dwa testy przeszły zarówno przy uruchomieniu wznowienia na CUDA, jak i w wariancie Python. Nie wykonywano zbioru TEST.

## Porównanie 15 końcowych modeli

W każdym profilu porównano trzy realizacje tego samego treningu seeda 42 (Python, tensor CPU, CUDA), po dwa epizody po trzy tury. Sprawdzono integralność plików i odczyt na hoście. Dla porównania JSON pominięto wyłącznie digest zależny od metadanych, config.backend, config.device i numeric.backend. Pozostały wszystkie prototypy w kolejności tworzenia, Q, stan RNG, liczniki, błędy, układ partycji i konfiguracja numeryczna. Równość skrótów dotyczy całego tak przygotowanego modelu. Równe były też logiczne ślady decyzji, tur aktora, aktualizacji i bootstrapu z wyłączeniem czasu, seedy, końcowy dobrobyt i zdyskontowany zwrot dwóch epizodów TRAIN i obu EVAL.

| Profil | Aktualizacje | Kategorie | Początek wspólnego SHA-256 |
|---|---:|---:|---|
| compact | 17 | 17 | 2299d4ba16a2a9df |
| enriched | 17 | 17 | 33dc7c92aecebd21 |
| contextual | 17 | 17 | 2280f51e980fcc93 |
| relative | 11 | 11 | 897703e27c7365bf |
| partitioned | 11 | 11 | 2e3ae26549c87813 |

W tych krótkich seriach każda aktualizacja tworzyła kategorię. Próba nie rozstrzyga o zgodności długich serii z licznymi adaptacjami ani o poprawie dobrobytu.

## Wznowienie M4 w nowym procesie

Osada 0 w reference-trade, seed treningowy 43, walidacyjny 42, trzy epizody po cztery tury. Po pierwszym epizodzie osobna EVAL nie zmieniła żadnego bajtu istniejących plików, miała zerowe epsilon i nie zmieniła liczników. Jej ślad był zgodny z automatyczną walidacją tego checkpointu. Następnie nowy proces Pythona wznowił trening. Przebieg ciągły i wznowiony w obrębie każdego backendu dały identyczne ślady logiczne oraz identyczny SHA-256 całego pliku model.json, 30 aktualizacji i 27 kategorii. Dla CUDA uzyskano 02ecc3650b40f59d4bd0096949e09c6be2bf4538ea0396ef53f689a91d2e0662. Zmiana identyfikatora schematu w tymczasowej kopii manifestu z ponownym obliczeniem sumy kontrolnej spowodowała odrzucenie wznowienia. To odrębna kontrola od wykrywania błędnej sumy kontrolnej.

## Odtworzenie w PowerShell

Uruchomić po przygotowaniu etapu A i mostu release. Zmienna B5B_STAGE_A wskazuje katalog etapu z piętnastoma seriami. Bez niej test zapisanych artefaktów jest jawnie pomijany.

~~~powershell
$env:SIMULATION_BRIDGE = "target/release/simulation_bridge.exe"
$env:B5B_STAGE_A = "target/b5b2/A"
$env:PYTHONPATH = (Resolve-Path .local/gpu)
$env:B5B_BACKEND = "cuda"
python -m unittest -v ml_brain.tests.test_b5b_resume
$env:B5B_BACKEND = "python"
python -m unittest -v ml_brain.tests.test_b5b_resume
~~~
