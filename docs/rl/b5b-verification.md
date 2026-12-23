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

## Kontrola po integracji

Wariant Compact z etapu D, seed 42, na CUDA po 50 epizodach ma dokładnie 13 498 aktualizacji, 9477 kategorii i 4021 adaptacji. Porównanie całych słowników model.json z archiwalnym target/b5-final/cp-50 wypadło identycznie po usunięciu jedynie config.device i digest. Historycznie urządzenie podano jako cuda:0, a w macierzy użyto urządzenia domyślnego CUDA. Zachowano wszystkie prototypy, RNG i liczniki. Rzeczywisty import M4 z A przy CUDA_VISIBLE_DEVICES=-1 wykonał na CPU kolejny epizod z 49 nowymi aktualizacjami, 60 łącznie. Wznowienie wykorzystuje inny, ścisły tryb odczytu.

Błąd graniczny z audytu przed zmianą odtworzono na GPU. Dla progu 0,6391126034383168 implementacja referencyjna i CPU zwróciły drugą kategorię, CUDA nie znalazła żadnej. Po poprawce oba tryby rank zaliczyły test na CPU i CUDA. Testy obejmują także bezpośrednich sąsiadów sześciu progów eksperymentalnych. Czas select_ns w statystykach obejmuje wywołanie emit. Zdarzenie po jego wysłaniu nie może wstecznie dopisać kosztu serializacji, więc osobny odbiornik selection_finished uzupełnia pomiar. Rozbicie obejmuje state_ns, actions_ns i search_ns. Dla ContextEncoder przygotowanie rekordów kandydatów jest częścią budowy całego widoku w state_ns. Samo actions_ns nie wycenia pełnego kosztu przygotowania opcji.

Na Windows z Pythonem 3.13.5, PyTorch 2.14.1+cu130, RTX 4070 Ti SUPER i cargo 1.96.1 przeszło 316 testów standardowej kolekcji Pythona bez pominięć, dodatkowy test projekcji magazynu oraz 13 testów Rust w trzech wskazanych zestawach. Pełnej przestrzeni roboczej Cargo nie testowano. Nie wykonano odpłatnych zapytań ani końcowego TEST.

## Zachowane próby nieudane

- Pierwsza próba czasu decyzji zmieniała porządek zdarzeń śladu. Zamiast dodatkowego zdarzenia zastosowano odbiornik zakończenia. Diagnostyki w .local/b5b-audit-tests*.log.
- Pierwsza seria A w target/b5b zatrzymała się na Enriched. Pola logiczne nie były akceptowane jako liczby przez walidator ART. Po konwersji do float przeszło 15 przypadków. Log .local/b5b-A.log.
- Wczesny przesiew B w target/b5b1 zatrzymał się po rozszerzeniu schematu cech. Wykryto niezgodność, log .local/b5b-B.log. Serie A–F raportowane tutaj pochodzą z target/b5b2 po ponownym uruchomieniu od początku.
- Próba zbiorcza wykazała cztery błędy Git po globalnym przywróceniu zmiennych środowiska przez atrapę. Na Windows znikała pusta zmienna GIT_CONFIG_VALUE_0. Test ogranicza teraz podmianę do obiektu os.environ. Zachowano .local/b52-tests.log i wynik ponownego standardowego uruchomienia .local/b52-integrated.log.
- Pierwsza diagnostyka pominięć nie obsługiwała braku wiersza osady przy pustym pakiecie. Po poprawce brak wiersza akceptowany jest tylko wtedy, gdy lista poleceń jest pusta. Wyniki używają poprawionej wersji.
