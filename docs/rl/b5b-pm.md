# B.5B · Raport dla PM

[Architektura, przepływ i mapa cech](b5b.md) · [Odtworzenie](b5b-run.md) · Wykresy HTML (`b5b-results/index.html`) · Statystyki (`b5b-results/summary.csv`) · Modele i seedy (`b5b-results/runs.csv`) · Epizody (`b5b-results/episodes.csv`)

## Odpowiedź na pytanie badawcze

**W reference-trade nie wykazaliśmy wzrostu dobrobytu po wprowadzeniu kontekstu.** Przy 25 turach M4 z progiem 0,990 częściej korzysta z kategorii utworzonych we wcześniejszych epizodach. Model podejmuje więcej decyzji, także takich, które nie zmieniają obserwowanego stanu. Priorytetem kolejnego eksperymentu jest sprawdzenie, dlaczego polityka nie utrwala skutecznego łańcucha sprzedaży. Osiągalność potwierdza ręczna strategia na tej samej domenie.

## Fakty potwierdzone kodem

Bazą jest `4a579a83f53ae0395c6bea94e6a7c80c0805b936`. Gałąź `fix/falcon-info-representation` korzysta z oddzielnego worktree .local/srl. Końcowy SHA raportu i pełną listę commitów zwraca poniższe polecenie wykonane na tej wersji gałęzi. SHA publikacji podano w wiadomości przekazującej raport.

~~~powershell
git rev-parse HEAD
git log --reverse --oneline 4a579a8..HEAD
~~~

| Commit | Zakres |
|---|---|
| 54c16fd | Granica vigilance, import wag, czas wyboru |
| 3e168bb | Banki ART i audyt obserwacji Rust |
| bc2cb46 | Kontrola gospodarcza z cp-50 |
| 56410c5 | Wspólne cechy, TD-FALCON, JEV i OpenAI |
| 5d31ec3 | Macierz, resume, skalowanie, diagnostyka dopasowań |
| 9bf1777 | Kontrole kontekstu, zatrudnienia i magazynu |
| a582cbd | Skutki poleceń, scenariusz pięciu aktorów, weryfikacja metryk |
| 8970e74 | Kontrakty, odtworzenie i wyniki weryfikacji |

[Audyt Rust](b5b-rust.md) potwierdził obecność last_turn.lost według materiału. Rozszerzenie schematu Rust nie było potrzebne. [Wspólny kursor](b5b.md) kieruje do ośmiu banków jednego agenta. Reguły symulacji, nagroda, Scale(100), kolejność działań i domena treningowa pozostały wspólne. Porównywane warianty różnią się także liczbą współrzędnych. To może samo w sobie wpływać na dopasowanie przy stałym progu.

## Testy

[Weryfikacja](b5b-verification.md) opisuje 316 testów Pythona bez pominięć, dodatkowy test projekcji oraz 13 testów Rust. Po naprawie granicy wszystkie 15 krótkich modeli A było zgodnych między Python, CPU i CUDA w obrębie profilu po odjęciu technicznych metadanych. Sprawdzono rzeczywisty restart M4 i izolację EVAL, a w D również zgodność pełnego historycznego Compact po 50 epizodach. Przeniesienie wag CUDA na CPU działa bez widocznej karty. Nie sprawdzono całej przestrzeni Cargo ani płatnego działania usług. [Atrapy JEV i OpenAI](b5b-text.md) wykonały polecenie w Rust. Łączna wielkość 10 próbek wyniosła 389 492 i 389 322 bajty żądań. To pomiar serializacji. Nie wyznacza liczby tokenów ani opłat.

## Eksperymenty

### Kontrole gospodarcze

| Polityka | Dobrobyt po 25 | Po 100 | Złoto po 25 / 100 |
|---|---:|---:|---:|
| STOP, Random Legal, zamrożony cp-50 | 0,0804023 | 0,0784023 | 450 / 450 |
| Heurystyka referencyjna | 0,0941097 | 0,1215466 | 610 / 1110 |
| Sprzedaż ziarna po 3 | 0,0978514 | 0,1333458 | 660 / 1410 |

[30 przebiegów kontrolnych](b5b-control.md) potwierdza poprawę przez złoto. W walidacji 1124355416 dla każdej z pięciu polityk skumulowana niezaspokojona potrzeba drewna i chleba wynosiła odpowiednio 16 900 i 17 000 w 25 turach oraz 53 860 i 53 960 w 100 turach. To suma potrzeb otwarcia pomniejszona o rzeczywistą konsumpcję mieszkańców. Sprzedaż nie rozwiązała niedoborów. Pierwsza transakcja następuje kilka tur po wystawieniu oferty.

W [kontrolowanej osadzie](b5b-storage.md) utrata 18 jednostek chleba zamiast 18 kamienia obniżyła zaspokojenie potrzeb w kolejnej turze ze 100% do zera. W [sondzie](b5b-probe.md) M1–4 zachowują tożsamość traconego materiału. M0 ją pomija. Pominięto współrzędne pól o tych samych widocznych właściwościach terenu, co pozostawia 10 nierozróżnialnych par na pięciu lokalizacjach w otwarciu. Jedna tura nie pozwala potwierdzić równoważności ich odległych skutków.

### Metoda i niepewność

Osada 0, reference-trade, trzy sparowane seedy treningowe 42–44 na wariant w B–E. Walidacje o indeksach 0–2 pochodzą ze wspólnej bazy 42. Różne seedy walidacyjne dały identyczne otwarcie. Model w EVAL jest zamrożony. Dla każdej konfiguracji agregujemy najpierw walidacje danego modelu, potem trzy treningi. SD jest odchyleniem próbkowym, SE sparowanej różnicy to SD różnic podzielone przez √3. Checkpointy nie powiększają liczby niezależnych treningów. Zerowe SD nie świadczy o braku niepewności na innych mapach. Zbioru TEST nie używano.

Macierz A–E objęła 66 uruchomień, 900 epizodów treningowych, 444 walidacje i 28 590 tur TRAIN. Z tego 56 uruchomień, 28 530 tur i 391 239 aktualizacji wykonano na CUDA. Żadna decyzja treningowa osady nie uruchomiła fallbacku. M4 0,999 w B i C ma trzy identyczne pary skrótów modelu dla tych samych seedów. Tych powtórzeń nie należy łączyć w próbę sześciu niezależnych modeli.

Pierwsze uruchomienia A i B powstały w worktree z gotowym kodem przed jego commitem 56410c5. Manifesty zapisują HEAD chwili startu, więc sam SHA z manifestu nie odtwarza tych plików. Podczas dalszych serii wchodziły commity narzędzi i dokumentacji. Do odtworzenia użyj końcowej wersji gałęzi. Raport sprawdza sumy modelu, manifestu, plan i integralność metryk. Plik runs.csv zawiera identyfikatory schematów i sumy modeli.

Miary użycia kategorii dotyczą aktualizacji, bez wymuszonych decyzji. Użycie wcześniejsze wymaga, aby kategoria istniała przed rozpoczęciem epizodu. Wyniki to średnie udziałów per trening. To miara transferu w powtarzanych warunkach, bez dowodu transferu na nowe scenariusze.

### B · 10 epizodów po 25 tur

| Profil | Decyzje i aktualizacje, średnio | Kategorie | Nowe / 1000 | Powtórne | Z wcześniejszych epizodów | TRAIN s |
|---|---:|---:|---:|---:|---:|---:|
| M0 | 2248 | 1657 | 702 | 29,76% | 18,99% | 8,81 |
| M1 | 3540 | 2526 | 716 | 28,45% | 19,71% | 22,69 |
| M2 | 2413 | 1850 | 766 | 23,38% | 19,85% | 16,72 |
| M3 | 2094 | 1279 | 607 | 39,32% | 34,57% | 13,88 |
| M4 | 2070 | 1228 | 592 | 40,83% | 35,45% | 12,81 |

Wszystkie końcowe EVAL dały 0,0804023. M3 poprawił użycie pamięci względem M2. Dodatkowy zysk M4 względem M3 był mały. Do C wybrano M4 ze względu na najwyższą średnią ponownego użycia między epizodami przy remisie dobrobytu.

### C · Próg stanu w M4, próg akcji 0,999

| Próg | EVAL | Kategorie | Użycie wcześniejsze |
|---|---:|---:|---:|
| 0,999 | 0,0804023 | 1228 | 35,45% |
| 0,990 | 0,0804023 | 2048 | 44,58% |
| 0,975 | 0,0804023 | 1773 | 32,86% |
| 0,950 | 0,0804023 | 986 | 32,60% |
| 0,900 | 0,0674344 | 495 | 53,21% |
| 0,850 | 0,0674344 | 468 | 64,89% |

Przy dwóch najniższych progach seed 43 wpadał w cykl ulepszeń i anulowań. Mediana 0,0804023, zakres 0,0414987–0,0804023, SD 0,0224610, średnia sparowana zmiana −0,0129679 i SE 0,0129679. [Rozkłady dopasowań](b5b-matches.md) pokazują, że różne wektory strat mogą prowadzić do tego samego zwycięzcy. Wybrano 0,990 jako M5 ze względu na wcześniejsze użycie wśród konfiguracji bez spadku średniego dobrobytu i 0,999 jako konserwatywny punkt odniesienia.

### D · 50 epizodów po 25 tur, EVAL co 10

Wszystkie 162 pomiary EVAL miały dobrobyt 0,08040229885. Każdy wariant kończył przy 55 mieszkańcach, 450 złota i zerowym szczęściu. Średnia i mediana były identyczne. SD, rozstęp, różnice sparowane i ich SE wyniosły zero.

| Profil | Aktualizacje | Kategorie | Nowe / 1000 | Powtórne | Wcześniejsze | Zwrot EVAL | TRAIN / EVAL s |
|---|---:|---:|---:|---:|---:|---:|---:|
| M0 | 15 326 | 9164 | 596 | 40,41% | 34,43% | −0,0951512 | 71,8 / 21,3 |
| M4 0,999 | 13 199 | 8332 | 626 | 37,35% | 34,12% | −0,0951501 | 90,3 / 39,7 |
| M5 0,990 | 22 279 | 9182 | 420 | 57,96% | 51,00% | −0,0951495 | 155,9 / 58,4 |

M5 miał o 16,57 punktu procentowego większy udział użycia wcześniejszych kategorii od M0. Kosztował około 2,17 razy więcej czasu TRAIN i miał zbliżoną bezwzględną liczbę kategorii. Zmiana zwrotu rzędu 0,000002 nie jest przekonującą poprawą gospodarczą.

| Model | ms / decyzję | Decyzje / s | JSON MiB | RSS MiB | VRAM MiB |
|---|---:|---:|---:|---:|---:|
| M0 | 2,41 | 210 | 26,49 | 1109 | 131 |
| M4 | 3,87 | 148 | 39,59 | 1284 | 188 |
| M5 | 4,40 | 143 | 45,15 | 1348 | 195 |

Czasy treningu i walidacji obejmują epizody bez zapisu checkpointów. Wskaźnik decyzji na sekundę obejmuje całą pętlę treningu. RSS to największa próbka końca epizodu procesu Pythona. VRAM mierzy szczyt alokacji PyTorch. Część pomiarów pokrywała się z testami i diagnostyką, więc wyniki czasowe mają charakter orientacyjny.

Przydział kategorii (`b5b-results/contexts.csv`) sumowany dla trzech modeli na wariant przedstawia kontekst utworzenia. Dla M0 kategorie należą do jednej wspólnej pamięci.

| Model | Komenda | Magazyn | Praca | Receptura | Budowa | Lokalizacja | Handel | Inne |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| M0 | 3510 | 7412 | 100 | 0 | 1076 | 704 | 14 690 | 0 |
| M4 | 2506 | 8158 | 87 | 0 | 861 | 325 | 13 060 | 0 |
| M5 | 1212 | 17 074 | 178 | 0 | 696 | 334 | 8051 | 0 |

W pierwszej walidacji trzech końcowych modeli M0 Rust zastosował 114 ze 116 poleceń. Usunięcie pojedynczego polecenia zmieniło lokalną obserwację w 60 przypadkach i natychmiastowy dobrobyt w 3. Dla M4 odpowiednio 68 z 69, 45 i 1. Dla M5 odpowiednio 148 ze 164, 99 i 0. Pomiar obejmuje wpływ na skuteczność pozostałych poleceń w pakiecie. Nie mierzy odroczonych skutków.


### E · 10 epizodów po 100 tur

Każdy z dziewięciu nowych treningów miał trzy walidacje przed i trzy po. We wszystkich 54 przebiegach dobrobyt wyniósł 0,07840229885. Średnia i mediana były identyczne. SD i sparowane różnice z ich SE wyniosły zero. Na końcu było 49 mieszkańców, 450 złota i zero szczęścia. Do porównania długości epizodu służy etap B z 10 epizodami, przy czym E zwiększa też łączny budżet tur. Próg 0,990 ma odpowiednik w C.

| Profil | Aktualizacje | Kategorie | Nowe / 1000 | Powtórne | Wcześniejsze | Zwrot EVAL | TRAIN / EVAL s |
|---|---:|---:|---:|---:|---:|---:|---:|
| M0 | 10 930 | 3010 | 269 | 73,08% | 36,54% | −0,0966686 | 55,6 / 13,1 |
| M4 0,999 | 12 722 | 4956 | 393 | 60,70% | 37,27% | −0,0966668 | 83,2 / 13,7 |
| M5 0,990 | 16 057 | 6090 | 372 | 62,76% | 38,38% | −0,0966668 | 120,2 / 30,6 |

Odtworzenia z pominięciem poleceń (`b5b-results/effects.csv`) dla pierwszej walidacji każdego modelu pokazują inny rozkład aktywności. M0 wysłał 401 poleceń, 304 zastosowano, 204 zmieniły obserwację. Dla M4 odpowiednio 444, 444 i 201. Dla M5 odpowiednio 307, 207 i 204. M5 dla seeda 43 wysłał 297 poleceń, a dla 42 i 44 po pięć. Na poziomie modeli rozrzut zachowań jest duży mimo identycznego końcowego dobrobytu.

### F · Obciążenie

Trzy scenariusze Rust (`b5b-results/live.json`) miały po jednym uczącym się M4 na CUDA i polityki referencyjne pozostałych aktorów. W każdym wykonano 2 × 5 tur treningu oraz EVAL przed i po. Na mapie odniesienia były 2 osady i 2 państwa. Kolejne scenariusze miały 3 osady i 2 państwa oraz 20 osad i 5 państw. Uzyskano odpowiednio 25, 25 i 263 aktualizacje w 0,41, 0,35 i 2,52 s TRAIN. Dla pierwszej osady i badanego typu budynku liczba legalnych i ocenionych pól wynosiła 5, 47 i 42. Osobne ograniczenie top_k do ośmiu dało 5, 8 i 8.

Pomiar kopii zamrożonych (`b5b-results/scale.json`) używa 25 głowic z dwóch resetów continental-training. Każda zawiera 40–50 legalnych lokalizacji, średnio 44 przed i po standardowej projekcji, osobno 8 przy top_k. Dziesięć powtórzeń po rozgrzaniu, szeregowo, na tych samych wejściach z pamięcią podręczną dało 220, 346 i 221 decyzji/s dla 1, 5 i 25 kopii oraz 8,5, 23,8 i 99,2 MiB szczytu alokacji z modelem źródłowym. Pomiar izoluje odczyt na powtarzanych głowicach. Nie mierzy równoległego uczenia 25 polityk ani pełnego kosztu odświeżenia obserwacji.

## Interpretacja i rekomendacja

**Najlepszy wynik gospodarczy** w kontrolach dała ręczna sprzedaż. Wśród finalistów brak zwycięzcy według głównego kryterium. Do kolejnych porównań zachowujemy M0 jako tańszy punkt odniesienia i M4 0,990 jako wariant do badania ponownego użycia. Zysk w użyciu wcześniejszych kategorii spadł z 16,57 punktu procentowego w D do 1,84 punktu w E. Przy 100 turach Compact ma więcej ponownych aktualizacji ogółem i niższy koszt.

**Hipoteza.** Korzyść ze sprzedaży ujawnia się po kilku turach, a TURN_RETURN przypisuje ten sam cel kilku decyzjom w pakiecie. Długie sekwencje magazynowania szybko zużywają wspólny harmonogram eksploracji liczony w decyzjach. W D przy M5 magazyn odpowiadał za 17 074 z 27 545 utworzonych kategorii. To przesłanki do zbadania eksploracji i przypisania zasługi. Eksperyment nie izolował ich wpływu ani wpływu samej nagrody. Nie dowodzi też, że wykryta agregacja jest główną przyczyną.

**Następny eksperyment.** Zliczać dotarcie do każdego kroku skutecznej sprzedaży, potwierdzenie oferty, pierwszą transakcję i odstęp do nagrody. Przy stałych seedach i niezmienionym koszcie porównać TURN_RETURN z ONE_STEP_TD. Następnie osobno zbadać tempo eksploracji względem liczby tur, efekty ograniczenia długich permutacji i kontrasty ofert przed wyborem rynku. Użyć różnych otwarć i map walidacyjnych oraz osobno zmierzyć transfer. Nie stroić na TEST.

**Gotowość.** Infrastruktura nadaje się do dalszych kontrolowanych doświadczeń z jednym uczącym się aktorem w świecie wieloagentowym. Nie ma jeszcze dowodów na wzrost jakości decyzji ani na skalowanie jednoczesnego treningu wielu niezależnych modeli. Przed takim krokiem warto ustalić skuteczność polityki gospodarczej w zróżnicowanych warunkach.
