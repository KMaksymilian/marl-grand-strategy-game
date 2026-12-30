# Trening osady z TD-FALCON — instrukcja i podsumowanie Batch B

## 1. Aktualny trening i środowisko

Wymagany jest **PyTorch 2.12** i skompilowany most Rust (`simulation_bridge`). Domyślnie trening działa na CPU; dla GPU zainstaluj PyTorch z CUDA i dodaj `--backend cuda` do polecenia `train`.

```powershell
python -m pip install torch==2.12.0
cargo build --locked --bin simulation_bridge
$env:SIMULATION_BRIDGE=(Resolve-Path target/debug/simulation_bridge.exe).Path

# Trening, wznowienie i ewaluacja
python -m ml_brain.scripts.batch train target/pilot --until 1
python -m ml_brain.scripts.batch resume target/pilot
python -m ml_brain.scripts.batch eval target/pilot

# Inspekcja, transfer wag, replay i test deterministyczności
python -m ml_brain.scripts.batch info target/pilot
python -m ml_brain.scripts.batch fine-tune target/import --source target/pilot --until 1
python -m ml_brain.scripts.batch replay target/replay --source target/pilot --until 1
python -m ml_brain.scripts.batch_verify target/restart --episodes 2 --turns 5

```

* **Konfiguracja:** Katalog eksperymentu musi być wolny. `--until 1` zatrzymuje domyślny plan po 1. epizodzie (z możliwością `resume`); pełny plan 1-epizodowy wymaga `--config` z `{"episodes": 1}`. Nadpisania przyjmują pola klasy `Plan` z [suspicious link removed] i trafiają do `config.json`.
* **Architektura:** Uczy się jedna osada w pierwszym okresie kontroli (reszta aktorów i osada po przejęciu używają polityk referencyjnych). Enkoder `economic_v2` korzysta z prognozy Rust, legalnych opcji i indeksów lokalnych; ranking pól uwzględnia pełną legalną domenę przed obcięciem do 8 pól. Algorytm to `SARSA(λ)` na tensorach ART `float64`.
* **Checkpointy:** `cp-N/` przechowuje `model.json` (wagi, RNG, liczniki) oraz `manifest.json` (pozycja dziennika, parametry, wersjonowany kontrakt); wskaźnik `latest` wskazuje ostatni domknięty zapis. `resume` weryfikuje spójność i wznawia od granicy zapisu, `eval` zapisuje wyniki w `validation-N.jsonl`, a `fine-tune` importuje zgodne wagi z nowym harmonogramem eksploracji.
* **Migracja z `d75fd18`:** Historyczne eksperymenty i checkpointy z manifestem v1 należy odtwarzać na rewizji `d75fd18`. Aktualna projekcja `economic_v2` liczy 5 pól piekarni zamiast 6 (usunięto pole zajęte przez plantację), co zmienia cechy i wagi prototypów. Próbki odniesienia: [suspicious link removed]; szczegóły: [economic-migration.md](https://www.google.com/search?q=economic-migration.md).

---

## 2. Raportowanie i metryki

Polecenie `python -m ml_brain.scripts.batch_report target/b0 [...]` generuje lokalny plik `curves.html` z 12 interaktywnymi wykresami SVG na podstawie `episodes.jsonl` (dla wielu katalogów dodaje serię średnią na wspólnych epizodach oraz osobne 20-przedziałowe histogramy końcowego Q o szerokości 0,05).

* **`BatchMetrics`:** Zbiera dane jednego okresu kontroli. Nagroda z `SettlementReward` naliczana jest raz na rozliczoną turę; zwrot dyskontowany zaczyna się od wykładnika 0 (przy brakach sygnałów test teleskopowania = `null`). Po eliminacji dobrobyt końcowy = 0.
* **Definicje:** `stop_first` = dobrowolny STOP w pustym pakiecie, `stop_after` = po wydaniu poleceń. Koszt wyboru obejmuje kodowanie i wyszukiwanie. Pamięć ART szacuje wyłącznie kategorie (bez RSS Pythona i mostu). Współczynnik `reuse` = 0 przy braku aktualizacji. `digest` pomija czasy, obejmując decyzje ucznia, rozliczenia, bootstrap i aktualizacje.

---

## 3. Eksperymenty historyczne — Batch B (rewizja `d75fd18`)

Wszystkie poniższe pomiary wykonano na rewizji `d75fd18` w trybie debug `simulation_bridge`, scenariusz `reference-trade`, osada 0 przeciwko politykom referencyjnym.

### 3.1. Pilotaż (50 epizodów × 25 tur)

* **Protokół:** [batch.json](https://github.com/KMaksymilian/marl-grand-strategy-game/blob/d75fd18/docs/rl/batch.json), seed główny `42`, 3 stałe seedy walidacyjne (`1124355416`, `1110450253`, `1440012434`), bez zbioru TEST. Po przekroczeniu domyślnego limitu 30 s (`UnsafeDecisionError` w ep. 30) wznowiono trening od `cp-20` z `--actor-timeout 300`; powtórzone ep. 21–29 były zgodne co do `digest`, poleceń, nagród i liczników.
* **Wyniki zbiorcze:** 1250 tur TRAIN, 13 498 wyborów i aktualizacji, 4021 ponownych użyć kategorii (29,79%), 358 eksploracji, $\epsilon \to 0{,}02$, końcowe Q w zakresie `0,499719–0,500058` (bez nasycenia). Zero nielegalnych decyzji i fallbacków, potwierdzone teleskopowanie nagród w 68 epizodach (łącznie z 450 turami EVAL). Czas: TRAIN 4837,3 s, EVAL 612,2 s.
* **Jakość i zasoby:** Mimo zmian wydawanych poleceń, w EVAL dobrobyt (`0,08040230`) i zwrot (`-0,09514949`) pozostały identyczne z pustym modelem. Końcowa liczba kategorii to **9477** (123,36 MiB szacunkowo vs **433,66 MiB** RSS Pythona, maks. 435,32 MiB; 1–3 wątki, 0 procesów potomnych). Średni czas wyboru wzrósł **9,4×** między pierwszą a ostatnią dziesiątką epizodów.

| Okres (epizody) | Nowe ART | Łącznie ART | Aktualizacje | Reuse % | ms/wybór (TRAIN) | TRAIN s | EVAL: wybory / ms / s | Checkpoint MiB |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0 (bazowy) | — | 0 | — | — | — | — | 25,0 / 0,95 / 1,2 | 0,01 |
| 1–10 | 1311 | 1311 | 1685 | 22,20 | 14,08 | 116,3 | 65,0 / 29,32 / 19,2 | 3,73 |
| 11–20 | 2203 | 3514 | 2860 | 22,97 | 46,28 | 611,5 | 383,0 / 59,20 / 182,9 | 10,11 |
| 21–30 | 1620 | 5134 | 2425 | 33,20 | 49,50 | 592,1 | 391,0 / 74,83 / 233,1 | 14,80 |
| 31–40 | 2081 | 7215 | 3113 | 33,15 | 95,99 | 1409,0 | 65,0 / 110,81 / 71,8 | 20,81 |
| 41–50 | 2262 | 9477 | 3415 | 33,76 | 132,80 | 2108,5 | 76,0 / 143,35 / 104,0 | 27,39 |

### 3.2. Audyt kolizji reprezentacji (100 tur)

Odtworzenie: `python -m ml_brain.scripts.td_falcon_online --seed 7 --policy-seed 7 --turns 100 --output target/metric-check` (profil `Compact`).

| Parametr | Głowy z kolizją | Nadmiar wektorów (`collisions`) | Powtórzone wartości legalne (`legal_duplicates`) |
| --- | --- | --- | --- |
| `site` | 7 | 27 | 0 |
| `project_id` | 5 | 7 | 0 |

* **`site`:** Kolidujące pola (0, 2, 3, 4, 5) miały identyczne cechy (puste, dostępne, śródlądowe, równinne, normalna wilgotność, brak złoża) i różniły się wyłącznie pozycją.
* **`project_id`:** Kolizje dotyczyły realnie różnych decyzji gospodarczych (np. piekarnie o koszcie 1000 Planks/StoneBricks i 0 tur vs kuźnia o koszcie 2000 Planks/Steel i 4 turach) oraz projektów powstających wewnątrz pakietu bez pełnego opisu w obserwacji.
* **Skutek:** Identyczne wektory dają identyczne Q, a `select_index` bierze pierwsze maksimum (kolejność opcji wpływa na eksploatację, a aktualizacje nie rozdzielają ich wartości). Uniknięto kodowania surowych ID jako cech ART; docelowo należy kodować typ celu, czas i pozostałe nakłady w wersjonowanym schemacie.

### 3.3. Weryfikacja deterministyczności (B2/B3)

Odtworzenie: `python -m ml_brain.scripts.batch_verify target/verified --episodes 20 --turns 3` + `python -m unittest ml_brain.tests.test_batch_verify` (seed 42, 4 osobne procesy Pythona).

* **Zgodność:** Warianty *20 z EVAL*, *10 + 10 (resume) z EVAL* oraz *20 bez EVAL* dały identyczne wyniki (60 tur TRAIN, 401 wyborów/aktualizacji, 372 kategorie, 59 eksploracji, $\epsilon = 0{,}12782$) oraz identyczny plik `cp-20/model.json` o SHA-256 `100770f5ad12fd25e773be3e2784fdfa5b664d7253e3e94902b427e4ac542b4e` (potwierdzone też na `f075b5f` z pełnym śladem aktorów).
* **Pamięć:** Wznowiony przebieg raportował wyższe `category_bytes` od 11. epizodu (`5 164 264 B` vs `4 659 160 B`) mimo identycznych wag — prawdopodobnie przez brak współdzielenia referencji obiektów CPython po deserializacji JSON. RSS procesu rósł od 32,35 MB (ep. 1) do 58,10 MB (ep. 20) przy 4 wątkach i 0 procesach potomnych — wymaga profilowania alokacji pod kątem retencji pamięci.

### 3.4. Wpływ progu rezonansu stanu $\rho$ (B5)

Odtworzenie: `python -m ml_brain.scripts.batch_vigilance .local/experiments/vig-b` (5 ep. × 8 tur, seedy `42`, `43`, `44`, próg akcji `0,999`, `Compact`, `context 16`, `Scale(100)`, $\gamma = 0{,}99$, limit 3 poleceń). Poniżej średnie z 3 seedów (0 fallbacków i 0 nielegalnych decyzji w 792 turach):

| $\rho$ stanu | EVAL 0 | EVAL koniec | ART | Aktualizacje | Reuse % | MiB | Wybór ms | Puste % | TRAIN s | EVAL s | Razem s |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **0,999** | 0,086069 | 0,086037 | 238,67 | 241,33 | 1,21 | 2,80 | 3,23 | 20,83 | 4,39 | 19,60 | 24,15 |
| **0,99** | 0,086069 | 0,086069 | 320,67 | 429,67 | 25,43 | 3,97 | 5,29 | 13,33 | 9,88 | 4,42 | 14,47 |
| **0,95** | 0,086069 | 0,085556 | 232,33 | 656,33 | 61,77 | 3,00 | 5,64 | 16,67 | 12,65 | 4,97 | 17,78 |

* **Wnioski:** Obniżanie $\rho$ wyraźnie zwiększa `reuse` oraz liczbę aktualizacji; `0,99` wygenerowało najwięcej kategorii na epizod (64,1 vs 47,7 dla `0,999` i 46,5 dla `0,95`). Żaden wariant nie poprawił średniego dobrobytu (zbyt krótkie epizody).

---

## 4. Rekomendacje przed Batch C

1. **Wydajność i pamięć:** Sprofilować skalarny ranking ART, ponowne wyszukiwanie dla diagnostyki oraz alokacje Pythona (rozbieżność między kosztem kategorii a RSS).
2. **Protokół ewaluacji:** Dodać budżet wyborów obok budżetu tur oraz zróżnicowane scenariusze walidacyjne (różne seedy w jednym scenariuszu nie różnicowały warunków ekonomicznych).
3. **Hiperparametry i cechy:** Zachować $\rho_{\text{stan}} = 0{,}999$ jako bazę i `0,99` jako wariant porównawczy (przy $\rho_{\text{akcja}} = 0{,}999$), zweryfikować wpływ cech dynamicznych na transfer oraz domknąć pełną semantykę `project_id` z mostem.