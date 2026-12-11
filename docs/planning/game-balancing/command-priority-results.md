# Priorytety w limicie czterech komend

Punktem odniesienia był `8530fd1` na `feature/game-balancing`. Wariant zmienia wybór komend, kiedy stara oferta sięga zapasu potrzebnego na bieżącą konsumpcję mieszkańców, a odświeżenie oferty wypada z limitu. Najpierw odkłada aktualizację kolejności magazynowania, w razie jej braku ostatnią inną komendę poza zaplanowaną plantacją. Kolejność pozostałych komend jest zachowana. [Zamrożony protokół](command-priority-protocol.md) · [Łata badawcza](command-priority.patch)

## Próby na identycznych otwarciach

Porównano obecną politykę, poprzedni wariant wypychający ostatnią komendę i nowy wariant. Próba jednorazowa używała obecnej polityki do wskazanej tury, zmieniała wyłącznie decyzję jednej osady i wracała do obecnej polityki. Odtworzono też przebiegi, w których wariant działał przez pełne 500 tur. [Skrypt](command_priority_control.py) · [Ślady z mostu](../../../target/command-priority-control)

| Przypadek | Polityka obecna | Poprzedni wariant, jedna tura | Nowy wariant, jedna tura |
| --- | --- | --- | --- |
| `30142/0`, zapisany, p2 t28 | Zarezerwowane 14 106 zboża. Konsumpcja 0. | Rezerwacja 0. Konsumpcja 7 500. Wypada obsada glinianki. | Rezerwacja 0. Konsumpcja 7 500. Obie plantacje i glinianka zachowują obsadę. |
| `30142/0`, `mix-150`, p2 t28 | Zarezerwowane 16 926 zboża. Konsumpcja 0. | Rezerwacja 0. Konsumpcja 7 500. Wypada obsada glinianki. | Rezerwacja 0. Konsumpcja 7 500. Obie plantacje i glinianka zachowują obsadę. |
| `32309/0`, zapisany, p0 t22 | Zarezerwowane 5 626 z 6 526 zboża. Konsumpcja 900. Rusza plantacja na (27,20). | Rezerwacja 0. Konsumpcja 6 526. Wypada komenda budowy plantacji. | Rezerwacja 0. Konsumpcja 6 526. Most przyjmuje budowę plantacji na (27,20). |

W obu badanych turach nowy wariant wysłał cztery komendy i most przyjął wszystkie. W `30142` zboże netto po interwencji pozostaje na 5 554 na zapisanych regułach i 6 666 w `mix-150`. W `32309` most przyjmuje równocześnie zwolnienie pracowników obozu, obsadę plantacji, budowę drugiej plantacji i aktualizację oferty. Na zamknięciu obu tur po interwencji populacja wzrasta z 98 do 101.

Po 500 turach w `32309/0` na zapisanych regułach nowy wariant utrzymał 655 100 zboża netto w końcówce i 259 mieszkańców. Poprzedni wariant kończył z 251 678 zboża i 200 mieszkańcami. Na bazowych regułach tego samego seeda pełny przebieg nowego wariantu zmniejszył populację z 235 do 226 oraz końcową produkcję netto obu dóbr z 528 171 do 513 303. W jednorazowej próbie na bazie populacja wyniosła 238. Między jednorazowym a stałym wariantem pierwsza różnica w decyzji wystąpiła w drugiej osadzie w turze 58. Na zapisanym `30142/0` końcowa produkcja zboża i chleba oraz populacja utrzymały wartości odniesienia (3 099 700, 441 000, 609). [Wyniki 25 przebiegów kontrolnych](../../../target/command-priority-control/summary.json)

## Świeża walidacja

Osiem świeżych seedów z rozłącznym, produktywnym łańcuchem w obu osadach, cztery starty z brakiem pola i cztery mapy autorskie, każde w obu rotacjach na bazie i zapisanych regułach, dały 80 sparowanych porównań po 500 tur. Zmieniły się wyniki 23 par. We wszystkich parach straty zapasów i odrzucenia decyzji przez walidator Python wyniosły zero. W 16 parach bez pola przebiegi były identyczne i produkcja zboża i chleba wyniosła zero. [Wszystkie pary](../../../target/command-priority-validation/continuity-pairs.tsv) · [Wyniki progów](../../../target/command-priority-validation/continuity-decision.json)

W tabeli podano politykę obecną → nową. Zboże i chleb mierzone są w turach 401–500 względem stałego koszyka otwarcia. Koszyk i pozostałe potrzeby obejmują całe 500 tur. Ostatnia kolumna podaje najsłabszą parę i jej łączne stałe pokrycie zboża i chleba w końcówce. Pełny eksport zawiera też produkcję netto wszystkich dóbr, pokrycie bieżących potrzeb i oba okna obserwacji.

| Grupa | Pary | Stałe zboże / chleb % | Netto zboże / chleb | Koszyk % | Pozostałe potrzeby % | Populacja t500 | Najsłabsza para i końcowe pokrycie % |
| --- | ---: | --- | --- | --- | --- | --- | --- |
| Wykonalne, baza | 16 | 50,02 → 49,79 / 21,99 → 30,75 | 1 357 174 → 1 386 355 / 121 551 → 171 838 | 39,86 → 41,88 | 48,83 → 48,82 | 344,38 → 348,94 | 34044/0 · 15,05 → 15,05 |
| Wykonalne, zapisany | 16 | 29,87 → 34,48 / 12,09 → 17,24 | 823 741 → 1 130 892 / 66 272 → 93 881 | 33,55 → 35,98 | 46,63 → 46,75 | 284,06 → 335,06 | 34044/0 · 18,81 → 18,81 |
| Bez pola, baza | 8 | 0,00 → 0,00 / 0,00 → 0,00 | 0 → 0 / 0 → 0 | 20,84 → 20,84 | 40,99 → 40,99 | 185,50 → 185,50 | 34017/0 · 0,00 → 0,00 |
| Bez pola, zapisany | 8 | 0,00 → 0,00 / 0,00 → 0,00 | 0 → 0 / 0 → 0 | 20,58 → 20,58 | 40,46 → 40,46 | 185,50 → 185,50 | 34017/0 · 0,00 → 0,00 |
| development, baza | 4 | 100,00 → 100,00 / 92,96 → 93,12 | 5 118 800 → 5 118 800 / 569 550 → 570 400 | 86,16 → 86,19 | 75,17 → 75,18 | 942,00 → 940,50 | 35001/0 · 96,35 → 96,35 |
| development, zapisany | 4 | 100,00 → 100,00 / 88,97 → 88,97 | 5 027 450 → 5 027 450 / 493 690 → 493 690 | 85,38 → 85,38 | 75,22 → 75,22 | 937,50 → 937,50 | 35001/1 · 94,43 → 94,43 |
| shortage, baza | 4 | 100,00 → 100,00 / 86,22 → 86,22 | 2 925 000 → 2 925 000 / 465 600 → 465 600 | 97,09 → 97,09 | 99,95 → 99,95 | 606,50 → 606,50 | 35001/0 · 93,15 → 93,15 |
| shortage, zapisany | 4 | 100,00 → 100,00 / 79,20 → 79,20 | 3 656 400 → 3 656 400 / 427 704 → 427 704 | 95,69 → 95,69 | 99,95 → 99,95 | 742,00 → 742,00 | 35001/0 · 89,60 → 89,60 |
| asymmetric, baza | 4 | 98,31 → 98,31 / 67,48 → 67,48 | 10 546 900 → 10 546 900 / 1 788 050 → 1 788 050 | 41,32 → 41,32 | 29,00 → 29,00 | 1 676,50 → 1 676,50 | 35001/0 · 83,00 → 83,00 |
| asymmetric, zapisany | 4 | 100,00 → 100,00 / 66,64 → 66,64 | 13 183 700 → 13 183 700 / 1 765 200 → 1 765 200 | 41,49 → 41,49 | 28,99 → 28,99 | 1 880,00 → 1 880,00 | 35001/0 · 83,31 → 83,31 |
| recovery, baza | 4 | 100,00 → 100,00 / 86,43 → 86,43 | 3 346 900 → 3 346 900 / 554 122 → 554 122 | 84,82 → 84,82 | 75,22 → 75,22 | 599,50 → 599,50 | 35001/0 · 93,81 → 93,81 |
| recovery, zapisany | 4 | 100,00 → 100,00 / 82,60 → 82,60 | 3 586 100 → 3 586 100 / 528 350 → 528 350 | 83,94 → 83,94 | 75,01 → 75,01 | 583,50 → 583,50 | 35001/0 · 91,32 → 91,32 |

**Wdrożono w `7a43941`.** Na wykonalnych startach łączne stałe pokrycie żywności w ostatnich 100 turach wzrosło średnio o 4,27 pp na bazowych regułach i o 4,88 pp na zapisanych. Średnia suma produkcji netto obu dóbr wzrosła o 79 468 i 334 760 jednostek. Na najsłabszym świeżym seedzie `34044/0` pokrycie końcowe pozostało takie samo na obu zestawach reguł. Wszystkie zamrożone progi przeszły. Powtórzenie walidacji z kodem głównej polityki dało identyczny eksport wszystkich 160 epizodów. Test regresji przez interfejs `decide` i walidator akcji zawiódł na `8530fd1` i przeszedł na poprawce. Pełne zestawy obejmowały 590 testów Rust i 79 testów Python. [Test regresji](../../../ml_brain/tests/test_balancing_policies.py)

Predykat priorytetu używa bieżącego zapasu i opublikowanego wolumenu oferty. Przy obniżonym limicie rynku może przeszacować rezerwację, którą silnik rzeczywiście sfinansuje. Walidacja obejmowała deterministyczne profile w opisanych scenariuszach.

## Odtworzenie

PowerShell z katalogu repozytorium i Pythonem 3.12 lub nowszym. Polecenia zakładają checkout z przyjętą poprawką. Runner sam odczytuje poprzednią metodę z `8530fd1`.

```powershell
cargo build --locked --release -p simulation_core --bin simulation_bridge
$bridge = 'target/release/simulation_bridge.exe'
$docs = 'docs/planning/game-balancing'
$prior = 'target/continuity-candidate'
$rejected = "$prior/ml_brain/balancing/policies.py"
New-Item -ItemType Directory -Force "$prior/ml_brain/balancing" | Out-Null
git show 8530fd1:ml_brain/balancing/policies.py | Set-Content -Encoding utf8NoBOM $rejected
git apply --directory=$prior "$docs/continuity-offer-refresh.patch"

python -m docs.planning.game-balancing.command_priority_control --bridge $bridge --output target/command-priority-control --rejected-source $rejected --candidate-source ml_brain/balancing/policies.py
python -m docs.planning.game-balancing.command_priority_validation --bridge $bridge --output target/command-priority-integrated --starts "$docs/command-priority-starts.json" --method SettlementHeuristic.decide --gates "$docs/continuity-gates.json" --workers 12

cargo test --locked -p simulation_core
$env:SIMULATION_BRIDGE = (Resolve-Path $bridge).Path
python -m unittest discover -s ml_brain/tests -q
```
