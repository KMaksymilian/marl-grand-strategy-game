# Stan dynamiczny i kandydaci

Moduł dynamic.py przyjmuje migawkę DecisionState i zdekodowaną obserwację
aktora. Kolejność cech podaje Encoder.schema(). Skala liczników to
numeric._scale, czyli log1p(x)/log1p(2⁶⁴−1) dla wielkości nieujemnych.
Flagi mają wartości 0 i 1. Kody kategorii to pozycja od 1 w zamrożonym
słowniku, 0 oznacza brak, następna pozycja po końcu oznacza kategorię
spoza słownika. Bity czytamy od najmłodszego. Kompromisem są nierówne
odległości Hamminga pomiędzy klasami.

## H

Kursor zachowuje wszystkie Selection w kolejności wraz z domenami,
duplikatami i wyborami jednoelementowymi. Replay korzysta z tych danych.

Compact ma dwa sloty, Detailed cztery (domyślny limit kontraktu).
Wybór type otwiera kolejny slot. Po wyczerpaniu slotów ostatni
przyjmuje dalsze polecenia i zapala się history.overflow.
history.length mierzy liczbę wszystkich kroków w skali logarytmicznej.
Każdy slot ma 11 liczb. Aktualizacja właściwego kanału to
x ← (x + v)/2, od zera, w kolejności decyzji.

- type0..4 przyjmuje bity rodzaju polecenia z ACTION_TYPES.
- field i category przyjmują kod parametru oraz kod wartości
  słownikowej podzielone przez rozmiar odpowiedniego słownika plus 1.
- quantity przyjmuje ilość w skali danego parametru. last_quantity zapisuje ostatnią taką wartość bez uśredniania.
- local przyjmuje pozycję obiektu od 1 podzieloną przez długość
  domeny lokalnej. Pozycja może się zmienić wraz z maską.
- singleton dla każdego kroku przyjmuje flagę jedynej opcji polityki.
  Przyczynę wymuszenia odczytuje się z oryginalnego Decision.

Wspólny prefiks zachowuje swoje sloty do przepełnienia. W obrębie
slotu nowsze wybory ważą więcej. To projekcja stratna. Przykładowo
dla dwóch historii z ilościami 0→3→1 i 3→1→1
współrzędna ilości pierwszej i drugiej historii jest identyczna
w arytmetyce rzeczywistej, ponieważ log(4) = 2 log(2).
Długi ciąg może również utracić najstarsze składniki wskutek zaokrąglenia.

## B i D

commands.left/completed, turns.left oraz domain.size są licznikami,
turns.known oddziela brak horyzontu od zera. budget.known oznacza
dostępność salda państwa z kursora. gold, reserved_gold i stock
opisują bieżące złoto, różnicę względem otwarcia i sumę pozostałych
materiałów (nasycenie na u64). Osada nie ma równoważnego dokładnego
salda w kursorze. Dla budów, pracowników i karawan ograniczenia wynikają
z dostępnej domeny i prefiksu. Nie odejmujemy przewidywanych wydatków.

domain.raw_singleton, profile_singleton, singleton opisują
kolejno pojedynczy wybór przed profilem, po profilu i po siatce.
restricted wykrywa zmniejszenie liczby opcji. first/last kodują
krańce kolejności numerycznej domeny polityki, dla innych parametrów zero.
command i parameter to po pięć bitów bieżącego polecenia i etapu.
Prefiks pochodzi z ostatniego type. Przejście more resetuje kontekst
pozycji listy, pozostawiając stałe parametry polecenia.

## Kontekst wspólny dla D i akcji

W stanie uwzględniamy wyłącznie prefiks, w akcji dodatkowo rozważaną
wartość. Pola spoza danego kontekstu są zerowe.

- resource koduje rodzaj (5 bitów), obecność w zapasach lub potrzebach,
  zapas, potrzeby, niedobór jako flagę i dostępny zapas z kursora państwa.
- target zawiera widoczność osady, populację, złoto i wolną pojemność.
  Detailed dodaje flagę ataku i liczebność garnizonu.
- building zawiera typ (6 bitów), żądanych pracowników i limit.
  Detailed dodaje czas budowy, poziom, widoczność kosztu i flagę braku
  materiałów na otwarciu. site opisuje wybrzeże oraz w Detailed możliwość
  budowy. recipe w Detailed wskazuje aktualną recepturę, niedobór
  składników i obecność brakującego dobra w produktach.
- offer zawiera ilość i stronę (2 bity). Detailed dodaje zadeklarowane
  złoto subsydium i market z ostatniego widocznego raportu odbiorcy
  (obecność raportu i oferty, limit ceny i ilość).

Akcja dodaje flagi stop, zero, sześć bitów kategorii, wartość i rangę
lokalną od 0 do 1 dla liczb (0 dla singletonu). rate_bits przechodzi
przez model_value, procenty dzielimy przez 100, reszta to liczniki.
Dla identyfikatorów ranga i wartość są zerowe. Łączenie po ID służy
odszukaniu obiektu. Dwa cele o identycznym opisie, różne nierozpoznane
typy lub różne jednostki bez widocznego opisu mogą dać identyczne akcje.
Test test_targets_budget_and_exact_prefix mierzy taki przypadek
(3 cele, 2 wektory). Polityka zachowuje pozycję wyboru i mapuje ją na
Head.valid_indices. Sam wektor nie wystarcza do rekonstrukcji.
