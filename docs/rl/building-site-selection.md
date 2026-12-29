# Wybór lokalizacji w economic_v2

> Eksperyment historyczny na rewizji `d75fd18`. Aktualny trening opisuje [instrukcja batch](batch.md).

CandidatePacket przekazuje legalne pola wybranego typu budynku. PolicySpace
z wersją economic-v2 ogranicza ich liczbę parametrem top_k (8, None dla
pełnej kontroli). Profil M2 zachowuje wcześniejszy ranking biomu.

Pierwsze cztery miejsca zajmują pola o najwyższym iloczynie dostępności
wyznaczonej przez Rust i wydajności biomu z katalogu. Dwa kolejne miejsca
preferują pola bez złóż i wybrzeża. Kolejne pole ma najlepsze dojście,
ostatnie maksymalizuje minimalną odległość L1 od zachowanych opisów pól.
Wolne miejsca uzupełnia ranking. Dla budynków bez produkcji ranking
chroni rzadkie lokalizacje i preferuje dostępność. Pozycja rozstrzyga
remisy, indeks służy do odtworzenia komendy. Nie ma losowania.

Oprócz cech M2 (wysokość, wilgotność, wybrzeże i typ złoża) model widzi
biom, koszt trasy i dostępność z flagami wiedzy, efektywność, względną
wydajność i rangę według liczby różnych poziomów produktywności, liczbę alternatyw, odwrotności liczby złóż i wybrzeży,
konkurencyjne typy budynków według masek V3, minimalną liczbę ich
alternatyw oraz unikatowość. Rzadkość liczona jest na polach budowlanych
obserwacji otwierającej. Alternatywy pomijają zajęte w planie pozycje.
Wskaźnik produkcji zakłada największą sumę wyjść jednej receptury, pełną
obsadę i brak ograniczeń materiałowych. Pomija podatki, zaokrąglenia
oraz dodatkowe modyfikatory. Wynik wykonania określa Rust.

## Eksperyment C

Po zbudowaniu simulation_bridge uruchom z katalogu repozytorium
`python -m unittest ml_brain.tests.test_p1_sites` i
`python -m ml_brain.scripts.p1_sites`. Skrypt generuje dwa poziome pasy
lasu, buduje obóz drwali na każdym legalnym polu, przydziela 15 osób
i mierzy pięć tur SettlementReward z dyskontem 0,99. TD-FALCON dostaje
cztery przejścia przez 32 wyniki treningowe w losowej kolejności jako
cele zwrotu. Walidacja ma 33 pola i stolicę na przeciwnym końcu.
To izolowany pomiar rozróżniania lokalizacji, bez uczenia całej sekwencji.

Na CPU i CUDA dla seedów 42–44 pełna lista po przetasowaniu i odwróceniu
dała 4/6 trafień M2 oraz 6/6 economic_v2 na każdym urządzeniu. Top 8,
pierwsze pole rankingu i trzy wylosowane wybory dały po 3/3. Dokładna
szansa losowego trafienia wynosiła 16/33. Selekcja zachowała 7 z 16
równorzędnych najlepszych pól. Udział nadmiarowych wektorów (1 minus liczba
unikatowych przez liczbę wszystkich) spadł z 96,97% do 0%. Liczba
kategorii wzrosła z 1 do 21. Pierwsza wersja bez dodatkowego kodowania
dostępności łączyła sąsiednie poziomy w szerokie prototypy. Po zmianie
rozmiaru mapy część słabych pól nie osiągała rezonansu i uzyskiwała
początkowe Q wyższe od wyuczonych wartości. Dodano przedziały co 5 pp.
przy niezmienionym vigilance 0,999. Wynik jest diagnostyczny, gdyż
te same mapy posłużyły do analizy problemu. Testy złóż i wybrzeży
sprawdzają reprezentację i selekcję. Korzyść gospodarcza z ich ochrony
wymaga odrębnego długiego eksperymentu.
