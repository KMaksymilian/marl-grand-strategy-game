# Pełny epizod na kontynencie

Osada 0 podejmuje decyzje przez 100 tur w scenariuszu `continental-training.toml`, przy referencyjnych politykach pozostałych aktorów. Punktem odniesienia jest ta sama fizyczna osada w pełnym epizodzie. Sprawdzamy końcowy dobrobyt, liczbę mieszkańców, złoto, braki i pakiety decyzji. Model TD-FALCON używa `economic_v2` i SARSA(λ) na CUDA. Polecenia odtworzenia zawiera [instrukcja treningu](04-trening.md).

## Czułość środowiska

W każdej parze porównawczej seedy świata i polityk były takie same. Trzy seedy walidacyjne świata (1124355416, 1110450253, 1440012434) dały po jednym identycznym przebiegu dla każdej z czterech polityk. Sprawdzono skróty obserwacji osady oraz wspólnych decyzji i wyników w każdej turze. Scenariusz ustala seed mapy na 2114. Te pomiary opisują powtarzalność na jednym kontynencie.

| Polityka osady 0 | Dobrobyt końcowy | Złoto | Populacja | Tury z brakiem drewna | Tury z brakiem chleba |
|---|---:|---:|---:|---:|---:|
| Bezczynność | 0,220380658 | 154 520 | 65 | 90 | 90 |
| Heurystyka referencyjna | 0,220380493 | 154 500 | 65 | 90 | 90 |
| Sprzedaż nadwyżki ziarna | 0,220380658 | 154 520 | 65 | 90 | 90 |
| Obóz drwali i 50 pracowników | 0,432488423 | 1 121 060 | 248 | 0 | 90 |

Oferta sprzedaży ziarna po 3 złota nie znalazła nabywcy. W próbie produkcyjnej symulator przyjął dwa polecenia. Osada zbudowała obóz na polu o dodatniej dostępności i przydzieliła pracowników w następnej turze. Od drugiej zakończonej tury obóz produkował po 5000 drewna, łącznie 495 000. Przez pierwsze 10 tur dobrobyt był taki sam jak przy bezczynności. Po 11. turze przewaga wyniosła 0,09847, po 100. turze 0,21211. Końcowe szczęście wzrosło z 0 do 50. To przykład działania z opóźnionym skutkiem przy dziesięcioturowym horyzoncie śladów w konfiguracji ucznia.

## Decyzja o produkcji drewna

Po 10 epizodach CUDA model miał 7444 kategorie i 11 797 aktualizacji. Checkpointy 0, 1 i 10 uzyskały na każdym z trzech seedów walidacyjnych dokładnie 0,220380658436214 dobrobytu. W treningu osada wydała 317 poleceń budowy i ani jednego przydziału pracowników. W walidacji checkpoint 10 wydał na pierwszym seedzie trzy polecenia budowy, trzy zmiany kolejności magazynowania i jedno wystawienie ofert. Zakończyliśmy ten eksperyment po 10 epizodach.

Obie decyzje są osiągalne przez interfejs ucznia. Pole (19, 32) znalazło się wśród ośmiu lokalizacji dostępnych po ograniczeniu listy. Po budowie interfejs oferował przydział 0, 10, 20, 30, 40 lub 50 pracowników. Wymuszenie obu decyzji przez ten interfejs odtworzyło końcowy dobrobyt 0,432488423.

Na pierwszym seedzie walidacyjnym checkpoint 5 w pierwszej turze wybrał piekarnię (Q = 0,500681), oceniając obóz na początkowe Q = 0,5. Po podstawieniu decyzji o budowie obozu każdy legalny poziom zatrudnienia otrzymał Q = 0,5. Reguła rozstrzygania remisu wybrała 0 pracowników. Samo poszerzenie listy lokalizacji budowy nie usuwa tej przyczyny. Eksperyment mierzy skutek kombinacji lokalizacji, budowy i obsady.
