# Kolizje reprezentacji B.5B

Polecenie `python -m ml_brain.scripts.b5b_probe` odtwarza
[wyniki JSON](b5b-probe.json) z Rust. Używa scenariusza
`reference-trade`, osady 0 i ziarna walidacyjnego 1110450253.
Diagnostyka działa poza treningiem. Obejmuje pierwsze wystąpienie
każdej pary kontekst–parametr na ośmiu ścieżkach budowania poleceń
w jednym otwarciu. Nie jest pełnym przeglądem przestrzeni stanów.

## Akcje i ograniczanie dziedzin

Spośród 16 sprawdzonych głowic sześć wymusza wybór. Żadna nie zawierała
technicznego powtórzenia tej samej wartości. Wszystkie pięć profili dało
10 kolizji par różnych identyfikatorów w głowicy pola budowy piekarni.
Pozostałe głowice nie miały takich kolizji.

Pięć pól ma te same widoczne właściwości poza współrzędnymi. W dwóch
osobnych resetach Rust przyjął konstrukcję na (0,0) i (2,1). Po jednej
turze różniły się pozycje zarezerwowanych pól. Pozostały po 2 tury
budowy, 1000 Planks i 1000 StoneBricks. Produkcja, straty i zapasy
były identyczne. Agregacja odpowiada tym krótkoterminowym wynikom,
ale utrata położenia może zmienić skutki późniejszych decyzji. Nie ma
dowodu pełnej równoważności. Przy remisie model preferuje pierwszy
indeks. Po syntetycznym oznaczeniu pierwszego pola jako nadmorskiego
liczba kolizji maleje do sześciu, czyli pozostają pary wśród czterech
jednakowych pól.

Przy limicie reprezentantów top_k równym 8, 2 i 1 pozostaje odpowiednio
5, 2 i 1 z pięciu legalnych pól. Osiem badanych strategii magazynowania
tworzy osiem różnych porządków. Dla zwykłego DomainConfig siatka
redukuje 51 wartości zatrudnienia, 800 ilości i 4 294 967 296 cen do
16 opcji w każdej głowicy. Odrzucone opcje nie są liczone jako kolizje.
Skutki zatrudnienia rzeczywiście się różnią. Przy zerze pracowników
brak produkcji i strat, w magazynie pozostaje 100 Grain. Przy 50
pracownikach Rust raportuje 5000 Grain produkcji, 4100 straty i 500
zapasu. Pozostali aktorzy nie wydali poleceń.

## Pary kontrolowane i ablacja

Po otwarciu Rust modyfikujemy **kopie obserwacji**, bez wysyłania ich do
symulacji. Dla pomocniczej reguły „chroń najpierw tracony materiał”
zamiana 12 Wood na 12 Grain wymaga różnych wyborów. Compact scala te
stany. Wszystkie cztery nowe profile zmieniają dwie współrzędne grupy
`loss` i odróżniają 12 od 24 Wood. Po usunięciu grupy strat różnice
znikają. `changed_without` mierzy dokładnie liczbę pozostałych różnic
po usunięciu każdej grupy, która odróżnia parę. Jest to test informacji
na wejściu. Nie mierzono polityki po ponownym treningu z ablacją.

Zmiana samej populacji przy stałych potrzebach i zasobach zmienia jedną
cechę Compact oraz jedną Enriched. Trzy warianty kontekstowe w etapie
magazynowania zachowują identyczny wektor. Ta równoważność zależy od
założenia o stałych potrzebach. Na etapie wyboru polecenia żaden profil
nie odróżnia 2^63 od 2^63+1 złota. To skrajny test ograniczonej precyzji
float64 i skali logarytmicznej, bez oceny częstości w grze.
