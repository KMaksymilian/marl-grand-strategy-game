# Wyniki pilotażu z 16 grudnia 2026

Wszystkie partie wykonano lokalnie przez most release na Windows, Python 3.12.16,
NumPy 2.2.6. Scenariusz bazowy pozostał bez zmian. Profil `faction-v2`
pomija widocznie zablokowane lub niepokryte zasobami zlecenia karawan.
W poprzednim profilu na dwóch mapach kalibracyjnych Random napotkał 1387
odrzuceń na 9914 poleceń. Po zmianie powtórzono [kalibrację](calibration.md)
i przeprowadzono porównanie na nowych mapach bez zmiany progów.

## Integracja na mapie 2114

Świat 2026. Pełny Random z seedem polityki 99 dał 500 przejść i 4103
polecenia. Osiem poleceń zostało odrzuconych w trakcie rozliczenia.
Wszystkie 100 tur silnik potwierdził. Średnia r po pięciu miejscach wyniosła
0,06777. Średnie G/N/P wyniosły 0,83305 / 0,12096 / 0,69537.

Trening jednego modelu z seedem 42 przeciw Random dał po 100 aktualizacji
na miejsce. Czas decyzji obejmuje kodowanie i wybór z gotowej listy,
bez symulacji i budowy listy. Zależy od obciążenia komputera.

| Miejsce | Kategorie po | Nieznane pary / kandydaci | Średnia r | Zwrot zdyskontowany | Średnie Q | Średnia δ | ms / decyzję |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 0 | 91 | 687 / 849 | 0,072005 | 4,8413 | 0,4996 | −0,0257 | 1,23 |
| 1 | 176 | 608 / 861 | 0,065309 | 4,8363 | 0,4972 | −0,0236 | 1,95 |
| 2 | 262 | 574 / 864 | 0,079460 | 5,4229 | 0,4990 | −0,0247 | 2,65 |
| 3 | 350 | 503 / 852 | 0,061610 | 4,7301 | 0,5000 | −0,0266 | 3,52 |
| 4 | 440 | 459 / 852 | 0,061619 | 4,7307 | 0,5006 | −0,0267 | 6,71 |

Nie odnotowano kolizji wektorów w obrębie pojedynczego wyboru w tej serii.
Po pięciu epizodach ponad połowa propozycji wciąż nie miała dopasowania.
Szybki przyrost kategorii i niewielkie odchylenia od Q początkowego
ograniczają wnioski o generalizacji. Kontrola `--bounded` przez pierwsze
dwa epizody dała te same średnie nagrody i liczby kategorii.

Checkpoint po pięciu epizodach miał ten sam SHA-256 w treningu ciągłym
i po wznowieniu 2 + 3 ze zmianą liczby wątków z 3 na 1.
Lokalna wartość wynosiła
`3fc753299b5e6c6c40f2251644722a21cbb6ae6409f57e42fb315cbcdb123a5d`.
Zależy też od bajtów plików i kompilacji mostu. W ocenie na miejscu 0
model uzyskał r = 0,06807 i zachował 196 z początkowych 400 mieszkańców.

W niezależnym self-play pięć modeli po 100 aktualizacjach miało
89, 93, 88, 90 i 87 kategorii. Zamrożona gra między nimi dała średnio
r = 0,07241, N = 0,13245 i 49% początkowej populacji. Wszystkie państwa
przetrwały, żadne nie osiągnęło sukcesu gospodarczego. Przetrwanie do
limitu tur nie jest zwycięstwem.

## Porównanie poza mapą treningową

Każdy z czterech wariantów trenował przez dwa epizody dla każdego z dwóch
seedów (42 i 43). Miejsca 0 i 1 rotowano również podczas walidacji i testów.
Pula treningowa obejmuje 2114 i mapy kontrolne 2115 oraz 2118. Walidacja
na 2122 wybrała checkpointy według sukcesu, potem średniego N i najwcześniejszego
epizodu. Przed testem zapisano wybór epizodów dla 42 / 43 odpowiednio
balanced 2 / 2, gold 2 / 1, sum 1 / 2, geometric 1 / 2.

| Mapa | SHA-256 terenu i granic |
|---|---|
| 2114 | `b4d634fcf286e4b08941c668c952e2d7ab39afe1939a106258c6553a894df857` |
| 2115 | `542a377146f0fb1d6ceb57fc5f4d22599c66b674545aed7ce4d097c8de5a4409` |
| 2118 | `ed00092ab3551554b68191216a63140b802ee413b720e25c23910975a12f3958` |
| 2122 | `04517af3ebe50599f55b2186eaf9788b78788c4a81420f04d117d6eb931efb19` |
| 2123 | `810849242d9c12888684957ec71a80f0e87fe8be879a9caf5f4c29846ba78805` |
| 2124 | `a64ef34cbbf47ee5d38a22ff631923b289f0f1e355736a9c44dd91511cfa8083` |

Wykonano 16 treningowych, 32 walidacyjne i 192 testowe partie po 100 tur.
Testy dały 96 000 przejść. Kontrola zamrożenia porównywała stany modeli
przed każdą partią i po niej. Na 960 wystąpień państw wszystkie przetrwały,
żadne nie spełniło kryterium sukcesu. Tych wystąpień nie wolno traktować
jako 960 niezależnych replikacji. Poniżej średnie dla obserwowanego
miejsca z ośmiu partii na wiersz w wariancie balanced. SD to odchylenie
standardowe N między partiami. Deficyt oznacza odsetek tur z pokryciem
najgorszego dobra poniżej 0,5.

| Obserwowana polityka / przeciwnicy | r | G | N | Mediana N | SD N | P końcowe | Populacja / start | Deficyt | Złoto końcowe | Happiness |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Random / Random | 0,07090 | 0,801 | 0,1385 | 0,1377 | 0,0184 | 0,408 | 0,490 | 86,38% | 289704 | 6,68 |
| Przed treningiem / Random | 0,06567 | 0,856 | 0,1170 | 0,1148 | 0,0178 | 0,442 | 0,530 | 88,38% | 463492 | 8,87 |
| Po treningu / Random | 0,07616 | 0,825 | 0,1430 | 0,1506 | 0,0223 | 0,425 | 0,510 | 85,88% | 335907 | 7,25 |
| Cross-play i trzech Random | 0,07554 | 0,835 | 0,1419 | 0,1546 | 0,0236 | 0,432 | 0,519 | 85,88% | 372934 | 8,02 |

Osobno oceniono heurystykę korzystającą z własnego generatora. Przeciw
Random osiągnęła N = 0,10182, populację końcową 65% i średnie happiness
10,30. Model po treningu przeciw czterem heurystykom osiągnął N = 0,14733,
populację 50,88% i happiness 8,12. Żadne obserwowane miejsce nie utraciło
osady. Początkowa polityka losuje remisy innym strumieniem niż Random.

| Nagroda w treningu przeciw Random | G | N | P końcowe | Populacja / start | Deficyt |
|---|---:|---:|---:|---:|---:|
| G | 0,8515 | 0,1247 | 0,4448 | 0,534 | 88,0% |
| Suma ważona | 0,7727 | 0,1520 | 0,4083 | 0,490 | 85,0% |
| Geometryczna | 0,8272 | 0,1270 | 0,4583 | 0,550 | 87,4% |
| Geometryczna z minimum | 0,8248 | 0,1430 | 0,4250 | 0,510 | 85,9% |

Sparowana różnica N między modelem balanced i Random to +0,00449
z przedziałem bootstrap 95% [−0,02348, +0,02298]. Dla G wynosi
+0,02419 [−0,01555, +0,08949]. Dane nie potwierdzają przewagi.
Dwa seedy i dwie mapy dają mało różnych bloków do losowania.
Przy pięciu seedach, 20 mapach i pełnej rotacji sam test czterech
wariantów i sześciu zestawień wymagałby 12 000 partii. Wyniki pilotażu
mają charakter eksploracyjny.

## Odtworzenie

Po [konfiguracji](README.md) wykonaj w nowych katalogach wynikowych
polecenia z przewodnika oraz poniższy zestaw. Wartości czasów nie będą
identyczne. Dane surowe i checkpointy pozostają lokalne.

~~~powershell
& $py -m ml_brain.scripts.verify_td --bridge $bridge
& $py -m ml_brain train --bridge $bridge --output "$out/continuous" --episodes 5
& $py -m ml_brain train --bridge $bridge --output "$out/control" --bounded --episodes 2
& $py -m ml_brain evaluate --bridge $bridge --output "$out/frozen" --checkpoint "$out/continuous/checkpoint-5.json"
& $py -m ml_brain.episodes.td_experiment --binary $bridge --output "$out/ablation" --seeds 42 43 --episodes 2 --validation 2122 --test 2123 2124 --rotations 2 --modes balanced gold sum geometric --jobs 14
~~~
