# Kontrola osiągalności na reference-trade

W osadzie 0 sprzedaż ziarna poprawia końcowy dobrobyt względem STOP.
Poprawa wynika ze złota. W żadnym z tych przebiegów nie osiągnięto
dobrobytu otwarcia 0,176667 ani poprawy końcowego szczęścia.

|Polityka|Dobrobyt 25|Złoto 25|Dobrobyt 100|Złoto 100|Transakcje 25 / 100|
|---|---:|---:|---:|---:|---:|
|STOP|0,0804023|450|0,0784023|450|0 / 0|
|Random Legal|0,0804023|450|0,0784023|450|0 / 0|
|ReferenceSettlementAgent|0,0941097|610|0,1215466|1110|8 / 33|
|Sprzedaż Grain po 3|0,0978514|660|0,1333458|1410|7 / 32|
|Zamrożony Compact cp-50|0,0804023|450|0,0784023|450|0 / 0|

[CSV z wynikami](b5b-control.csv) zawiera zwroty, liczniki i wszystkie
30 uruchomień. Puste pole voluntary oznacza heurystykę zwracającą pełne
polecenia bez sekwencji. Pozostałe polityki korzystają z CandidatePacket,
16 przedziałów oraz limitu 3 poleceń. Losowanie jest jednostajne na
każdym legalnym etapie. Silnik wciąż może odrzucić złożone polecenie.
Na przykład dla pierwszego seeda po 25 turach Random Legal wysłał 55,
Rust zastosował 44 i odrzucił 11. Pozostali aktorzy stosują polityki
referencyjne. Walidacyjne seedy 1124355416, 1110450253 i 1440012434
dały ten sam skrót obserwacji otwierającej i identyczne ślady osady
dla każdej polityki deterministycznej. Dla każdej komórki dobrobytu
średnia i mediana są równe, rozstęp wynosi zero. To jeden układ gospodarczy.
Nie można z tych powtórzeń ocenić niepewności przenoszenia na inne mapy.

## Wąskie gardło gospodarki

W turze 0 potrzeba 800 Wood i 800 Bread, dostępne są 100 Wood i 100 Grain.
Plantacja zatrudnia 25 z 50 możliwych pracowników i wytwarza 2500 Grain.
Po podatku 250, dodaniu początkowych 100 i odrzuceniu 1850 zostaje
500 Grain. Mieszkańcy konsumują 100 Wood i zero Bread. Zaspokojenie
100/1600 daje 6,25% i szczęście 6,25 przy neutralnym podatku 10%.
Populacja spada z 80 do 79, dochód po podatku to 450, dobrobyt 0,1071523
i nagroda −0,0695144. W turze 1 konsumpcja potrzeb i szczęście spadają
do zera. Po 25 i 100 turach populacja wynosi odpowiednio 55 i 49.

Katalog przewiduje przetworzenie 5000 Grain na 5000 Bread przez piekarnię
przy pełnej obsadzie 50. W osadzie jej nie ma. Budowa wymaga 1000 Planks
oraz 1000 StoneBricks. Obu brakuje, sama pojemność magazynu to 500,
a construct nie występuje w domenie otwarcia. Obóz drwali wymaga 2500 Wood.
Samo zwiększanie zatrudnienia na plantacji nie zapewnia materiałów
potrzebnych mieszkańcom. Heurystyka podnosi obsadę do 50 już w turze 0.

## Od wyboru do wyniku

Ręczna polityka wybiera publikację oferty sprzedaży dostępnego Grain za 3
i kończy pakiet. W turze 0 wysyła 100, a od tury 1 po 500 jednostek.
Rust potwierdza publikację efektem market_offers_published. Sama publikacja
nie daje przychodu. Pierwsza transakcja następuje w turze 4, obejmuje
10 Grain i 30 złota oraz nagrodę za całą turę +0,00246257. Dalsze transakcje
następują co trzy tury. Po 25 turach różnica względem STOP to +0,0174491,
po 100 turach +0,0549435. W otwarciu ograniczenie domeny zmniejszyło liczbę
ilości z 800 do 16 i cen z 4294967296 do 16. Dla pierwszego seeda oba
pełne ślady ręcznej strategii bez projekcji były identyczne z projektowanymi.

## Odtworzenie

Z katalogu worktree z lokalną instalacją CUDA i release mostu Rust.
Archiwalny katalog musi zawierać metryki oraz latest wskazujące cp-50.
Pominięcie opcji --checkpoint daje cztery polityki bez historycznego modelu.
Wyniki i ślady trafiają do nowego katalogu wyjściowego.

~~~powershell
$env:SIMULATION_BRIDGE = "target/release/simulation_bridge.exe"
$env:PYTHONPATH = ".local/gpu"
$env:OMP_NUM_THREADS = "1"
python -m ml_brain.scripts.b5b_control target/control-new --checkpoint target/b5-final
python -m unittest ml_brain.tests.test_b5b_control
~~~
