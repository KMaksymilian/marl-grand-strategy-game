# Ciągłość produkcji po rozruchu

Punkt odniesienia to `8530fd1` na `feature/game-balancing`. Odtworzono dziewięć przebiegów po 500 tur zgodnych z wynikami poprzedniego badania w obu oknach pomiaru. `mix-150` służy wyłącznie do diagnozy. Ślad każdej osady zawiera otwarcie tury przed komendami, decyzje i ich wyniki, produkcję netto oraz rozliczenie zapasów. Zużycie produkcyjne to zużyty wsad po odliczeniu zwrotów. W przydziale uwzględniono rezerwacje i zwroty handlowe, które są osobnymi przepływami. Most pokazuje zużycie zagregowane po dobru, więc szczegóły pojedynczej receptury można wywnioskować tylko wtedy, gdy jest jedynym odbiorcą tego wsadu. [Skrypt śladu](continuity_trace.py) · [Dane otwarcia](throughput-starts.json) · [Wyniki 9 przebiegów](../../../target/continuity-trace/summary.json)

## Pierwsze braki w każdej osadzie

Trójki w kolumnie braków oznaczają pierwszą turę, w której konsumpcja nie pokryła obserwowanych na otwarciu potrzeb zboża, chleba i drewna. Trójki w kolumnie rozruchu oznaczają pierwszą zaakceptowaną budowę obozu, plantacji i piekarni. Kreska oznacza brak takiej tury. W `asymmetric` budynki były gotowe na otwarciu. Potrzeby odczytano przed decyzjami obu agentów. Na tej mapie rekrutacja w tej samej turze może obniżyć populację i wynikający z niej przydział przed konsumpcją.

| Mapa i reguły | Prowincja | Brak G / B / D | Rozruch O / P / B | Populacja t500 |
| --- | ---: | --- | --- | ---: |
| 30023 baza | 3 | 4 / 4 / — | 1 / 142 / 145 | 100 |
| 30023 baza | 5 | 4 / 4 / 220 | 1 / 139 / 142 | 129 |
| 30023 zapisany | 3 | 4 / 4 / 31 | 1 / — / — | 99 |
| 30023 zapisany | 5 | 4 / 4 / 21 | 1 / — / — | 99 |
| 30023 mix-150 | 3 | 4 / 4 / 10 | — / 1 / 4 | 49 |
| 30023 mix-150 | 5 | 4 / 4 / 10 | — / 1 / 5 | 49 |
| 30142 baza | 2 | 4 / 4 / — | 1 / 16 / 29 | 99 |
| 30142 baza | 5 | 4 / 4 / 25 | 1 / 22 / 33 | 309 |
| 30142 zapisany | 2 | 4 / 4 / 148 | 1 / 16 / 25 | 258 |
| 30142 zapisany | 5 | 4 / 4 / 22 | 1 / 19 / 25 | 351 |
| 30142 mix-150 | 2 | 4 / 4 / — | 1 / 16 / 25 | 100 |
| 30142 mix-150 | 5 | 4 / 4 / 22 | 1 / 19 / 25 | 375 |
| asymmetric baza | 0 / 1 | 5 / 5 / 5 · 2 / 2 / 3 | gotowe | 881 / 802 |
| asymmetric zapisany | 0 / 1 | 5 / 5 / 5 · 2 / 2 / 3 | gotowe | 988 / 891 |
| asymmetric mix-150 | 0 / 1 | 4 / 4 / 4 · 2 / 2 / 2 | gotowe | 1404 / 970 |

### 30023, rotacja 0

`mix-150` wydaje w turze 1 drewno na plantację. W obu osadach otwarcie tury 2 ma 19 840 drewna wobec kosztu obozu 25 000, nawet bez rezerwy mieszkańców. Pole pod obóz pozostaje dostępne również po budowie piekarni. Mnożnik wydajności 0,21 daje około 1 777 drewna netto przy pełnej obsadzie na zapisanych regułach, poniżej potrzeb rzędu 2 000 na turę. Na bazie obóz daje 2 250 netto i z czasem gromadzi budulec. Na zapisanym kandydacie obóz powstaje w turze 1, lecz łańcuch żywnościowy się nie uruchamia. [Ślady 30023](../../../target/continuity-trace)

| Prowincja, tura, mix-150 | Pop. otw. → zamk. | Potrzeby G / B / D | Zapas otw. G / B / D | Obsada P / B | Netto G / B | Konsumpcja G / B / D | Wsad G | Rezerwacja G / B | Straty |
| --- | ---: | --- | --- | ---: | --- | --- | ---: | --- | ---: |
| 3 i 5, 4 | 114 → 113 | 8550 / 2850 / 2280 | 250 / 2750 / 15400 | 25 / — | 6750 / 0 | 250 / 2750 / 2280 | 0 | 0 / 0 | 0 |
| 3, 10 | 116 → 116 | 8700 / 2900 / 2320 | 6750 / 2045 / 1620 | 25 / 25 | 6750 / 2057 | 4624 / 2045 / 1620 | 2126 | 0 / 0 | 0 |
| 3, 27 oraz 5, 28 | 100 → 99 | 7500 / 2500 / 2000 | 6750 / 2257 / 0 | 25 / 25 | 6750 / 2272 | 4402 / 2257 / 0 | 2348 | 0 / 0 | 0 |
| 3, 28 | 99 → 98 | 0 / 0 / 1980 | 6750 / 2272 / 0 | 1 / 4 | 270 / 620 | 0 / 0 / 0 | 640 | 6110 / 2272 | 0 |
| 5, 29 | 99 → 98 | 0 / 0 / 1980 | 6750 / 2272 / 0 | 1 / 21 | 270 / 3251 | 0 / 0 / 0 | 3360 | 3390 / 2272 | 0 |

Produkcja 6 750 netto sama nie pokrywa 7 500 zboża dla 100 mieszkańców. Przy zapotrzebowaniu na 2 500 chleba, recepturze 40:43 i podatku 10% potrzeba łącznie około 10 084 zboża netto. Do tego znika drewno i nie ma lokalnej produkcji piwa. Populacja spada przez 67 i 69 kolejnych tur od tur 11 i 10. Utrata bieżącego popytu po zejściu poniżej 100 zmniejsza obsadę i uruchamia oferty z nadwyżek. Stały koszyk nadal wymaga 8 100 zboża i 2 700 chleba na osadę. Ostatnie zboże powstaje w turze 37. Obie osady kończą z populacją 49 oraz zerową produkcją zboża i chleba w ostatnich 100 turach. W żadnej z nich handel zbożem ani magazyn nie spowodował pierwszego spadku. [Progi potrzeb](../../../settlement_needs.toml)

### 30142, rotacja 0

Pierwszy niedobór zboża przy dodatniej rezerwacji występuje w prowincji 2 w turze 22 na wszystkich trzech regułach. W prowincji 5 przypada na turę 32 u zapisanego kandydata, 39 w `mix-150` i nie występuje na bazie. Tury 27–31 pokazują, jak prowincja 2 z zapasem wyższym od popytu traci dostęp do zboża. W turze 27 przy 99 mieszkańcach agent publikuje na sprzedaż cały zapas. W turze 28 po powrocie potrzeb kolejność magazynowania i trzy zmiany obsady wypełniają limit czterech akcji. Aktualizacja rynku wypada z żądania. Rust ponownie finansuje poprzednią ofertę przed przydziałem surowców. [Kolejność tury](../../../core/src/settlement/model/turn/mod.rs) · [Limit akcji](../../../ml_brain/policies/codec.py)

| Wariant, prowincja 2 | Pop. otw. → zamk. | Potrzeby G / B / D | Zapas G / B / D | Obsada P + P / B | Netto G / B | Przydział G mieszkańcy / wsad / rynek | Straty |
| --- | ---: | --- | --- | ---: | --- | --- | ---: |
| mix-150, t27 | 99 → 100 | 0 / 0 / 1980 | 16926 / 0 / 6243 | 0 + 0 / — | 0 / 0 | 0 / 0 / 16926 | 0 |
| mix-150, t28 | 100 → 98 | 7500 / 2500 / 2000 | 16926 / 0 / 6294 | 25 + 25 / — | 6666 / 0 | 0 / 0 / 16926 | 0 |
| mix-150, t31 | 100 → 98 | 7500 / 2500 / 2000 | 21832 / 1541 / 12876 | 25 + 25 / 25 | 6666 / 0 | 0 / 0 / 21832 | 0 |
| zapisany, t28 | 100 → 98 | 7500 / 2500 / 2000 | 14106 / 0 / 6294 | 25 + 25 / — | 5554 / 0 | 0 / 0 / 14106 | 0 |

Zgłoszona obsada piekarni 25 w turze 31 daje zerowy wypiek, bo rezerwacja zabiera cały wsad. Zerowe przydziały przy pełnym zapasie powtarzają się po powrocie do 100 mieszkańców. Zapisany kandydat osiąga trwałą produkcję w obu osadach. W `mix-150` prowincja 2 ma wspólną produkcję w 50 ze 100 ostatnich tur, wobec 100 u zapisanego kandydata. Łączna produkcja obu osad w tym oknie to 1 563 050 / 221 400 zboża i chleba wobec 3 099 700 / 441 000. To skutek pełnej trajektorii decyzji. Jednoturowa próba niżej potwierdza bezpośrednio ubytek wywołany decyzją o kolejności komend.

### asymmetric, 31001, rotacja 1

Wybrano większą z obserwowanych strat chleba. Wynik rotacji 1 jest taki sam dla 31007. Obie prowincje produkują zboże i chleb przez wszystkie 500 tur, a całe 3 806 079 strat chleba w `mix-150` przypada na prowincję 1. Pierwsza strata dowolnego dobra występuje w turze 50 (1 717 kamienia), magazyn pozostaje pełny od tury 67, a pierwsza strata chleba przypada na turę 82. Na bazie i zapisanych regułach straty wynoszą zero.

| Tura, prowincja 1 | Pop. otw. | Potrzeby G / B | Zapas G / B przy otwarciu | Obsada piekarni | Netto G / B | Konsumpcja G / B | Wsad G | Rynek G / B | Strata B |
| --- | ---: | --- | --- | --- | --- | --- | ---: | --- | ---: |
| 82 | 952 | 71400 / 23800 | 215597 / 12094 | 25 + 25 + 25 | 87075 / 12094 | 71400 / 12094 | 12160 | 0 / 0 | 1534 |
| 401 | 970 | 72750 / 24250 | 226640 / 3032 | 25 + 25 + 25 | 85050 / 12094 | 72750 / 3032 | 12000 | 0 / 0 | 9362 |

W turze 82 do magazynu trafia 219 112 zboża po odjęciu konsumpcji i wsadu oraz dodaniu produkcji netto. Po doliczeniu zachowanych 8 000 desek i 2 328 cegieł kamiennych zostaje miejsce na 10 560 chleba. Kolejność przyjęć przesuwa 1 534 chleba poza pojemność. W kontrpróbie zmieniono tylko kolejność magazynu w turze 82, przenosząc chleb przed zboże. Przy tym samym otwarciu, handlu, produkcji i konsumpcji strata 1 534 chleba zamieniła się na stratę 1 534 zboża. Do końca 500 tur strata chleba spadła do zera, a pokrycie bieżącego chleba w ostatnich 100 turach wzrosło z 22,20% do 30,16% przy spadku pokrycia zboża z 90,77% do 82,91%. To odrębna decyzja o priorytetach przepełnionego magazynu. [Rozliczenie zapasów](../../../core/src/settlement/model/turn/mod.rs) · [Kontrpróba](continuity_storage_control.py)

## Przewidziana poprawka i kryteria odbioru

W próbie `once` dla 30142 zmienia się wyłącznie kolejność jednej komendy przed rozliczeniem tury 28 w prowincji 2. Gdy stara oferta sięga zapasu potrzebnego na bieżącą konsumpcję i odświeżenie wypadłoby poza limit, odświeżenie otrzymuje pierwsze miejsce. W t28 zajmuje miejsce ostatniej zmiany obsady, bez zmiany produkcji netto zboża. Wypada obsada glinianki i jej produkcja w tej turze. Zapisany kandydat rezerwuje 14 106 → 0 zboża, a `mix-150` 16 926 → 0. W obu przebiegach konsumpcja zboża rośnie z 0 do 7 500, a zamknięcie tury zmienia się z 98 na 101 mieszkańców. Po jednorazowej zmianie `mix-150` dostarcza 3 029 100 zboża i 408 500 chleba w końcówce, przy ciągłej produkcji w obu osadach. Zapisany pozostaje blisko wyniku odniesienia (3 099 700 zboża, 440 400 chleba). Wariant `persistent` stosuje tę samą kolejność za każdym razem, gdy wystąpią podane warunki. [Kontrola](continuity_control.py) · [Dane kontroli](../../../target/continuity-control/summary.json)

Przed walidacją zamrożono jedną zmianę kolejności w `SettlementHeuristic.decide`. Dobór startów korzystał wyłącznie z resetu i geometrii. Kryteria sprawdzano osobno na bazie i zapisanych regułach, w każdej grupie. Na mapach wykonalnych średnia stałego pokrycia żywności, koszyka i sumy produkcji netto zboża i chleba w turach 401–500 musi być co najmniej równa odniesieniu. Najsłabsza para może stracić najwyżej 5 pp stałego pokrycia żywności. Średnie i najgorsze spadki pozostałych potrzeb i całego koszyka mają limity 2 i 5 pp w obu oknach (średnia końcowego koszyka na wykonalnych startach ma próg 0 pp). Średni i najgorszy iloraz populacji końcowej mają dolne progi 95% i 90%. Średni udział strat żywności w jej produkcji netto może wzrosnąć o 5 pp. Nie dopuszczono wzrostu liczby odrzuconych decyzji Python. Porównanie obejmuje deterministyczne profile scenariuszy. W profilu losowym zmiana kolejności listy może zmienić pojedynczą losowaną akcję i tego profilu nie badano. [Manifest świeżych seedów](continuity-starts.json) · [Zamrożone progi](continuity-gates.json)

## Walidacja sparowana przez 500 tur

Wykonano 80 par (160 epizodów) na bazie i zapisanych regułach. Osiem świeżych seedów miało produktywny, rozłączny łańcuch w obu osadach. Cztery inne seedy miały co najmniej jedną osadę bez produktywnego pola pod plantację. Na czterech mapach autorskich użyto seedów 33001 i 33007. Każdy start sprawdzono w obu rotacjach. Zmienione wyniki wystąpiły w 35 parach. W całej walidacji straty magazynowe wyniosły zero. [Pełny eksport 160 epizodów](../../../target/continuity-validation/continuity-pairs.tsv) · [Wyniki progów](../../../target/continuity-validation/continuity-decision.json)

W tabelach zapisano politykę obecną → próbę. G/B to stałe pokrycie zboża i chleba w turach 401–500. Produkcja netto dotyczy tego samego okna. Koszyk i pozostałe potrzeby obejmują całe 500 tur. Eksport zawiera także pokrycie względem bieżących potrzeb, oba okna dla koszyka i strat oraz populację w każdym oknie.

### Średnie

| Grupa | Pary | Stałe G/B % | Netto G/B | Netto wszystkie dobra | Koszyk % | Pozostałe % | Populacja t500 |
| --- | ---: | --- | --- | --- | --- | --- | --- |
| Wykonalne, baza | 16 | 50,59 → 54,76 / 36,71 → 42,23 | 2 008 711 → 2 125 084 / 215 545 → 246 136 | 3 163 744 → 3 278 065 | 43,65 → 45,78 | 48,56 → 48,52 | 482,56 → 489,62 |
| Wykonalne, zapisany | 16 | 61,63 → 59,45 / 44,28 → 47,39 | 2 340 931 → 2 227 353 / 242 473 → 256 734 | 3 488 076 → 3 446 190 | 44,86 → 45,01 | 39,40 → 39,09 | 502,25 → 497,69 |
| Bez pola, baza | 8 | 7,00 → 7,00 / 0,00 → 0,00 | 113 325 → 113 325 / 0 → 0 | 321 195 → 321 195 | 14,30 → 14,32 | 24,58 → 24,59 | 153,00 → 153,00 |
| Bez pola, zapisany | 8 | 8,75 → 8,75 / 0,00 → 0,00 | 141 675 → 141 675 / 0 → 0 | 364 081 → 364 081 | 14,81 → 14,80 | 24,69 → 24,68 | 160,25 → 160,25 |
| development, baza | 4 | 100,00 → 100,00 / 92,96 → 93,12 | 5 118 800 → 5 118 800 / 569 550 → 570 400 | 7 544 895 → 7 543 660 | 86,16 → 86,19 | 75,17 → 75,18 | 942,00 → 940,50 |
| development, zapisany | 4 | 100,00 → 100,00 / 88,97 → 88,97 | 5 027 450 → 5 027 450 / 493 690 → 493 690 | 7 508 737 → 7 508 737 | 85,38 → 85,38 | 75,22 → 75,21 | 937,50 → 937,50 |
| shortage, baza | 4 | 100,00 → 100,00 / 86,22 → 86,22 | 2 925 000 → 2 925 000 / 465 600 → 465 600 | 5 149 855 → 5 149 855 | 97,09 → 97,09 | 99,95 → 99,95 | 606,50 → 606,50 |
| shortage, zapisany | 4 | 100,00 → 100,00 / 79,20 → 79,20 | 3 656 400 → 3 656 400 / 427 704 → 427 704 | 6 225 482 → 6 225 482 | 95,69 → 95,69 | 99,95 → 99,95 | 742,00 → 742,00 |
| asymmetric, baza | 4 | 98,31 → 98,31 / 67,48 → 67,48 | 10 546 900 → 10 546 900 / 1 788 050 → 1 788 050 | 16 680 900 → 16 680 900 | 41,32 → 41,32 | 29,00 → 29,00 | 1 676,50 → 1 676,50 |
| asymmetric, zapisany | 4 | 100,00 → 100,00 / 66,64 → 66,64 | 13 183 700 → 13 183 700 / 1 765 200 → 1 765 200 | 19 157 800 → 19 157 800 | 41,49 → 41,49 | 28,99 → 28,99 | 1 880,00 → 1 880,00 |
| recovery, baza | 4 | 100,00 → 100,00 / 86,43 → 86,43 | 3 346 900 → 3 346 900 / 554 122 → 554 122 | 4 987 608 → 4 987 608 | 84,82 → 84,82 | 75,22 → 75,22 | 599,50 → 599,50 |
| recovery, zapisany | 4 | 100,00 → 100,00 / 82,60 → 82,60 | 3 586 100 → 3 586 100 / 528 350 → 528 350 | 4 999 650 → 4 999 650 | 83,94 → 83,94 | 75,01 → 75,01 | 583,50 → 583,50 |

### Najsłabsza para w każdej grupie

Wybór według największego spadku końcowego stałego pokrycia żywności, a przy remisie według spadku całego koszyka. Wyniki progów obliczają również osobne minima poszczególnych metryk.

| Grupa | Seed/rot. | Stałe G/B % | Netto G/B | Netto wszystkie dobra | Koszyk % | Pozostałe % | Populacja t500 |
| --- | ---: | --- | --- | --- | --- | --- | --- |
| Wykonalne, baza | 32309/0 | 30,58 → 30,69 / 2,96 → 2,55 | 511 939 → 511 433 / 16 232 → 13 975 | 998 565 → 978 554 | 32,36 → 32,42 | 48,32 → 48,31 | 235 → 228 |
| Wykonalne, zapisany | 32309/0 | 40,44 → 10,35 / 0,00 → 13,11 | 655 100 → 251 678 / 0 → 68 288 | 1 172 069 → 718 359 | 34,35 → 29,75 | 48,59 → 46,79 | 259 → 200 |
| Bez pola, baza | 32000/0 | 0,00 → 0,00 / 0,00 → 0,00 | 0 → 0 / 0 → 0 | 197 730 → 197 730 | 12,47 → 12,47 | 24,25 → 24,25 | 148 → 148 |
| Bez pola, zapisany | 32039/0 | 34,98 → 34,98 / 0,00 → 0,00 | 566 700 → 566 700 / 0 → 0 | 862 569 → 862 569 | 21,85 → 21,82 | 26,14 → 26,09 | 197 → 197 |
| development, baza | 33001/0 | 100,00 → 100,00 / 92,70 → 92,70 | 5 118 800 → 5 118 800 / 567 900 → 567 900 | 7 566 680 → 7 566 680 | 86,10 → 86,10 | 75,17 → 75,17 | 941 → 941 |
| development, zapisany | 33001/1 | 100,00 → 100,00 / 88,85 → 88,85 | 4 570 400 → 4 570 400 / 479 800 → 479 800 | 7 005 890 → 7 005 890 | 85,37 → 85,38 | 75,21 → 75,23 | 882 → 882 |
| shortage, baza | 33001/0 | 100,00 → 100,00 / 86,30 → 86,30 | 2 925 000 → 2 925 000 / 466 000 → 466 000 | 5 149 330 → 5 149 330 | 97,11 → 97,11 | 99,95 → 99,95 | 606 → 606 |
| shortage, zapisany | 33001/0 | 100,00 → 100,00 / 79,20 → 79,20 | 3 656 400 → 3 656 400 / 427 680 → 427 680 | 6 225 210 → 6 225 210 | 95,69 → 95,69 | 99,95 → 99,95 | 742 → 742 |
| asymmetric, baza | 33001/0 | 98,33 → 98,33 / 67,67 → 67,67 | 10 546 900 → 10 546 900 / 1 793 300 → 1 793 300 | 16 687 900 → 16 687 900 | 41,43 → 41,43 | 29,00 → 29,00 | 1 670 → 1 670 |
| asymmetric, zapisany | 33001/0 | 100,00 → 100,00 / 66,63 → 66,63 | 13 183 700 → 13 183 700 / 1 764 600 → 1 764 600 | 19 156 900 → 19 156 900 | 41,61 → 41,61 | 29,00 → 29,00 | 1 881 → 1 881 |
| recovery, baza | 33001/0 | 100,00 → 100,00 / 87,62 → 87,62 | 3 337 500 → 3 337 500 / 561 860 → 561 860 | 4 991 220 → 4 991 220 | 84,98 → 84,98 | 75,19 → 75,19 | 586 → 586 |
| recovery, zapisany | 33001/0 | 100,00 → 100,00 / 82,65 → 82,65 | 3 586 100 → 3 586 100 / 529 000 → 529 000 | 5 004 600 → 5 004 600 | 83,97 → 83,97 | 75,11 → 75,11 | 582 → 582 |

### Decyzja

**Odrzucono poprawkę.** Wykonalne starty na bazie i wszystkie grupy kontrolne przeszły progi. Na wykonalnych mapach zapisanych reguł średnia suma netto zboża i chleba w końcówce spadła o 99 317 jednostek. Najgorsze delty stałego pokrycia żywności i końcowego koszyka wyniosły −8,49 i −5,21 pp. Minimalny iloraz populacji wyniósł 77,22%.

W najsłabszej parze `32309/0` na zapisanych regułach, w turze 22 w prowincji 0, odświeżenie oferty chroniło zboże. Rezerwacja spadła z 5 626 do zera, konsumpcja wzrosła z 900 do 6 526, a populacja na zamknięciu z 98 do 101. Odświeżenie zajęło miejsce komendy budowy plantacji na (27,20). W następnej turze agent wybrał piekarnię na tym samym polu. Oba projekty zostały zaakceptowane w odpowiednich przebiegach. Pod koniec na tym polu wciąż stoi plantacja w przebiegu odniesienia i nieobsadzona piekarnia w próbie. W parze produkcja zboża w końcówce spadła z 655 100 do 251 678, chleb wzrósł z 0 do 68 288, a populacja spadła z 259 do 200. Jednoturowa korzyść ujawniła koszt przesunięcia komendy konstrukcji. [Ślad 32309](../../../target/continuity-holdout-worst)

Wynik 30142 uzasadnia kolejną celowaną próbę polityki zarządzającej limitem komend i starszymi ofertami, z ochroną krytycznej inwestycji. Dla 30023 potrzebna jest decyzja, czy do puli samowystarczalnych startów zaliczać mapę z trzema rozłącznymi polami, jeśli pełna obsada nie pokrywa bieżących potrzeb drewna i żywności. Alternatywą projektową jest traktowanie takich startów jako specjalizacji wymagającej zapewnionego handlu lub zmiana progu odblokowania potrzeb żywności. Na `asymmetric` potrzebna jest decyzja o priorytecie przyjęcia produktów przy pełnym magazynie i o kompromisie między chlebem a zbożem. Wyniki tego batcha nie uzasadniają dalszego strojenia TOML jako sposobu na usunięcie tych trzech objawów.

Regresję 30142 odtwarzają asercje skryptu kontrolnego. Polityka główna pozostała w `8530fd1`, więc szkic poprawki zapisano jako łatę badawczą i nie powstał commit wdrożeniowy. Zachowano wszystkie 17 wcześniejszych zmienionych lub nieśledzonych plików według SHA-256. Pliki wag, konfiguracji i domeny nie weszły do zmian. Kompilacja mostu release, 590 testów Rust i 78 testów Python przeszły.

## Odtworzenie

PowerShell z katalogu repozytorium i Pythonem 3.12 lub nowszym. Łata jest stosowana do kopii pliku w `target/`, skąd runner pobiera wyłącznie badany wariant metody.

```powershell
cargo build --locked --release -p simulation_core --bin simulation_bridge
$bridge = 'target/release/simulation_bridge.exe'
$docs = 'docs/planning/game-balancing'
$work = 'target/continuity-candidate'
$candidate = "$work/ml_brain/balancing/policies.py"
New-Item -ItemType Directory -Force "$work/ml_brain/balancing" | Out-Null
git show 8530fd1:ml_brain/balancing/policies.py | Set-Content -Encoding utf8NoBOM $candidate
git apply --directory=$work "$docs/continuity-offer-refresh.patch"

python -m docs.planning.game-balancing.continuity_trace --bridge $bridge --output target/continuity-trace
python -m docs.planning.game-balancing.continuity_control --bridge $bridge --output target/continuity-control --candidate-source $candidate
python -m docs.planning.game-balancing.continuity_storage_control --bridge $bridge --output target/continuity-storage-control
python -m docs.planning.game-balancing.continuity_validation --bridge $bridge --output target/continuity-validation --starts "$docs/continuity-starts.json" --method SettlementHeuristic.decide --candidate $candidate --gates "$docs/continuity-gates.json" --workers 12
python -m docs.planning.game-balancing.continuity_control --bridge $bridge --output target/continuity-holdout-worst --holdout-seed 32309 --candidate-source $candidate

cargo test --locked -p simulation_core
$env:SIMULATION_BRIDGE = (Resolve-Path $bridge).Path
python -m unittest discover -s ml_brain/tests -q
```
