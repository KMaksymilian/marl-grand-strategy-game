# Handel w profilu economic_v2

W M2 wybór odbiorcy poprzedzał wybór zasobu i nie pozwalał porównać
konkretnych ofert. Teraz głowa opportunity ocenia trójkę partner, materiał
i nasza strona. Token JSON służy wyłącznie do odtworzenia komendy.
PolicyPacket rozwija go przez CandidatePacket i nadal pozwala wybrać
ilość, cenę i kolejne pozycje tej samej karawany. Ograniczenia V3 dotyczą
każdego pola. Własne oferty zachowują etap publikacji i edycję wielu pozycji.

Generator odrzuca zabronione relacje. Uwzględnia finansowanie, zapasy,
zarezerwowane pozycje, pozostałą ładowność i limity kursów. Dla
PolicySpace(version="economic-v2", single_offer=False, trade_limit=12)
wybiera do pięciu zakupów w deficycie, czterech sprzedaży nadwyżek, dwóch
alternatyw i jednego nieznanego rynku. Usuwa duplikaty, uzupełnia pulę
i rozstrzyga remisy semantyczne przez identyfikator. Ustawienie trade_limit=None
zachowuje pełną pulę finansowalnych trójek. Dalsza dyskretyzacja cen
i ilości ma własne ograniczenia. Siatka uwzględnia znane limity, wolumeny,
prognozowane niedobory i nadwyżki oraz wartości domyślne bez notowań.

Dwie flagi rozróżniają nieznany rynek, migawkę bez oferty i widoczną ofertę.
Osobna flaga wskazuje przeciwną stronę. Kodujemy materiał, stronę,
wiek, limit, wolumen i ich względne wartości, ranking i liczbę alternatyw,
pokrycie potrzeb, możliwości finansowania, złoto, zapasy, pojemność,
produkcję, konsumpcję, bilans, czas pokrycia, dostępne kursy i ładunek.
Dla publikacji dostępne są też parametry poprzedniej oferty, warunkowy
zapas i wartość przy limicie. Szacunek dla zgodnych limitów to dodatnia
średnia całkowita zaokrąglona w dół jak w core/src/trade/book/matching.rs.
Migawka może być stara, podział środków i wykonanie należą do Rust.
Nie szacujemy kosztu ani czasu trasy bez takich danych w obserwacji.

## Eksperyment D

Uruchom z katalogu repozytorium po zbudowaniu simulation_bridge.

~~~powershell
python -m unittest ml_brain.tests.test_p1_trade ml_brain.tests.test_discretization
python -m ml_brain.scripts.p1_trade
~~~

Trzy osady na mapie autorskiej. Oba rynki rozpoznano karawanami.
Dla każdej alternatywy Rust wykonał sprzedaż do jednego z dwóch
równoległych odbiorców. Trening TD-FALCON na dwóch parach, 24 powtórzenia
obu działań, 96 aktualizacji na przebieg, z rzeczywistym czteroturowym
zwrotem SettlementReward i dyskontem 0,99. Jest to test pojedynczej
decyzji z pełnym pokryciem, bez uczenia pozostałych parametrów karawany.

Przy seedach 42–44 CPU i CUDA dały identyczne wybory. Oprócz rangi ceny
model widzi, czy ilość jest największa oraz czy jest najmniejsza w grupie.
Pozwala to odróżnić remis od przewagi podażowej. W pierwszej kolejności
odbiorców M2 i v2 osiągnęły 12/12, najwyższa cena 9/12, losowanie 6/12.
Wszystkie pary walidacyjne premiowały pierwszą pozycję lub dawały remis.
Po odwróceniu listy M2 uzyskał 3/12, v2 9/12. W obu kolejnościach v2
poprawnie zmienił odbiorcę w 6/6 zamian. Jedna nowa para cen i ilości
pozostaje wrażliwa na kolejność. Wektory zlewały się w 6/6 przypadków
w M2 i w 0/6 w v2. Liczba kategorii wzrosła z 1 do 4, ponowne użycia
wyniosły 92/96, nasycenie 0. Zakupy i deficyty sprawdzono na poziomie
cech, bez oddzielnego eksperymentu uczenia. Porównanie dwóch ofert
nie mierzy zdolności znalezienia ich w całej przestrzeni karawan.
