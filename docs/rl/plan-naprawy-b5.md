# Batch B.5 — plan naprawy treningu Sequential TD-FALCON

Punkt odniesienia to lokalny fd88d10, [diagnoza pilota](PM-PROBLEMY.md) i [krótki test vigilance](batch_vigilance.md). Dokument opisuje plan. Progi i warianty poniżej są propozycjami do sprawdzenia. Najważniejszy wynik to poprawa dobrobytu w zamrożonej walidacji przy znanym koszcie treningu.

## Kolejność i zależności

| Etap | Zależy od | Co oddajemy |
|---|---|---|
| 0 | — | Zapis stanów, decyzji, wyników i kosztu wersji odniesienia |
| 1A | 0 | Trening bez diagnostyki i powtórnych wyszukiwań |
| 1B | 0 | Kontrolowany test osiągalności poprawy dobrobytu |
| 2 | 1B | Audyt informacji, kandydatów i ręczne wektory kontekstowe |
| 3 | 1A | Wektorowy silnik CPU zgodny z referencją |
| 4 | 2, 3 | Osobne pomiary wpływu reprezentacji i vigilance |
| 5 | 3, próbki z 2 | Opcjonalny silnik GPU i próg opłacalności |
| 6 | 4, porównanie z 5 | Próba 100 tur × 25 agentów i decyzja o dalszym treningu |
| 7 | 6 | Opcjonalne uczenie znaczenia grup cech |

Równolegle prowadzić 1A i 1B, następnie 2 i 3. Przy jednej osobie zacząć od 1B. Nie uzależniać badań jakości od dostępności GPU. Jeśli kontrola gospodarki nie przejdzie, kontynuować pomiary techniczne, wstrzymać długie treningi.

## 0. Ustalić warunki porównania

- Zapisać SHA, lokalne różnice, konfigurację świata, seedy TRAIN i walidacji, wersje bibliotek, sprzęt i tryb mostu Rust. Oddzielić koszt debug/release mostu od kosztu diagnostyki Pythona. Do pomiarów docelowych użyć release po porównaniu wyników logicznych.
- Zachować oryginalny profil Compact, progi 0,999/0,999, TURN_RETURN, Scale(100), limit 3 poleceń i obecny harmonogram epsilon jako kontrolę. Nie używać końcowego TEST do strojenia.
- Zebrać legalne zestawy kandydatów i stany z początku, środka i końca rozgrywki, w tym eksplorację, remisy, brak rezonansu, wymuszenia oraz decyzje z dużą domeną. Zachować przykładowe modele z różną liczbą kategorii. Rejestrować liczbę kandydatów przed i po ograniczeniach.
- Rozróżnić 50 pól na mapie, 50 legalnych lokalizacji i 50 kandydatów faktycznie ocenianych. Sprawdzić rank_sites i top_k dla budowy. Liczba reprezentantów dyskretyzacji nie określa automatycznie liczby lokalizacji.

## 1B. Czy da się poprawić gospodarkę?

1. Na tych samych stanach początkowych porównać brak poleceń, zamrożony model z pilota oraz ręczną sekwencję legalnych decyzji. Zachować identyczną politykę pozostałych aktorów. Zacząć od osady 0 w reference-trade. Powtórzyć na 25 i 100 turach.
2. Prześledzić dla jednej niezaspokojonej potrzeby dostępne receptury, surowce, budynki, pracowników i handel. Zbudować najkrótszy dostępny łańcuch zaopatrzenia. Dla każdej komendy zapisać wybór, przyjęcie, wykonanie, zmianę zapasów, konsumpcję i wpływ na szczęście, populację oraz złoto. Sprawdzić, czy polityka po redukcji domeny nadal może wykonać tę sekwencję.
3. Dla magazynu odtworzyć ten sam stan z dwiema kolejnościami przyjęcia. Kontrola ujemna to dostawa mieszcząca się w całości. Kontrola dodatnia to konkurencja dwóch materiałów o ostatnie miejsca. Zmierzyć odrzucone ilości według materiału, zaspokojenie potrzeb i późniejszy dobrobyt. Zmiana priorytetu nie usuwa już składowanych zapasów. Oddzielić test mechaniki na przygotowanym stanie od częstości takich sytuacji w normalnym scenariuszu.
4. Porównać różnice dobrobytu końcowego i zwrotu na sparowanych seedach. Pokazać też przebieg dobrobytu w turach, czas do pierwszego efektu oraz częstość sytuacji, w których zmiana kolejności zmienia skład przyjętej partii.

**Decyzja.** Jeżeli poprawa pojawia się tylko po 25. turze, wydłużyć horyzont oceny. Jeżeli ręczna strategia działa przez symulator, lecz jest niedostępna dla agenta, naprawić domenę kandydatów. Jeżeli produkcja rośnie bez poprawy celu, prześledzić konsumpcję i składniki nagrody. Jeżeli żadna próba nie pomaga, zbadać scenariusz i reguły przed strojeniem. Nieudana heurystyka nie dowodzi nieosiągalności celu.

## 1A. Wyłączyć zbędne obliczenia

- W scripts/batch.py i policies/td_online.py domyślnie wyłączyć trace. W trybie zwykłym zero dodatkowych inspect_action i recognizes_state. Oddzielić dane wymagane przez BatchMetrics od logów. Przekazywać parametr, indeks, wymuszenie, wielkość domeny i liczniki duplikatów z dostępnych obiektów. Zachować różnicę między powtórzeniami legalnych opcji i kolizjami ich kodowania.
- Zwracać dane zwycięzcy już obliczone przy wyborze. Przy eksploracji oznaczać brak pomiaru. Udostępnić tanie liczniki bez get_metrics skanującego wszystkie Q. Pełne statystyki wykonywać na koniec epizodu. Debug włączać jawnie, ewentualnie próbkować bez użycia RNG agenta.
- Oddzielić skrót logicznych decyzji od pól diagnostycznych i czasu. Wersjonować zmianę formatu. Mierzyć całe select_action do powrotu po emit, osobno kodowanie, wyszukiwanie, aktualizacje, bootstrap, most, checkpoint i EVAL.
- **Odbiór** — te same akcje, nagrody, RNG i wagi dla debug on/off, poprawne liczniki kolizji, izolacja EVAL i identyczne wznowienie. Porównać medianę, p95 i czas epizodu.

## 2. Ręczna abstrakcja stanu

Zacząć od wyboru strategii magazynu. Zachować szerszy kontekst podczas wyboru rodzaju polecenia. Użyć wspólnego modelu z rozdzieleniem kategorii według rodzaju decyzji i wersji schematu. Nie porównywać różnych kontekstów przez przypadkowo identyczne pozycje wektora. Dla każdej grupy liczyć dopasowanie wyłącznie na aktywnych wymiarach, z właściwym mianownikiem i parami complement coding. Sprawdzić zgodność ścieżek wyboru, bootstrap i learn. Nowy schemat wymaga nowego treningu oraz odrzucenia niezgodnego RESUME.

| Etap wyboru | Ręczny zestaw startowy |
|---|---|
| Polecenie lub STOP | Niezaspokojone potrzeby, produkcja, zatrudnienie, presja magazynu, projekty, handel, pozostały budżet poleceń i historia bieżącego pakietu |
| Magazyn | Wolne miejsce, kolejność, zapasy, straty, potrzeby, oczekujące dostawy, zużycie i produkcja według materiału |
| Budynek i obsada | Wolna siła robocza, obecna i żądana obsada, limity, dostępność wejść i deficyt produktu |
| Receptura | Wejścia i wyjścia, dostępność surowców, przepustowość, potrzeby i aktualna receptura |
| Budowa i pole | Cel budowy, koszt i braki, aktywne projekty, dopasowanie konkretnego pola do budynku, ograniczenia i czas realizacji |
| Handel | Nadwyżki i deficyty, ceny, koszty, dostępny transport, czas dostawy i złoto |

- Dla każdej cechy prześledzić źródło Rust → obserwacja → Compact → wektor. Użyć wyłącznie danych dostępnych aktorowi przed wyborem. Wykorzystać istniejące lost według materiału i storage_order. Sprawdzić obecność materiałów z zerowym zapasem. Oddzielić brak danych od zera. Nie ograniczać magazynu do historycznych strat.
- Dodać względne pokrycie potrzeb, wolne miejsce względem spodziewanej dostawy i zmianę pozycji materiału po zastosowaniu strategii. Osobno kodować brak popytu, pusty zapas i przekroczenie progu wystarczalności. Porównywać skutki kandydatów w ramach bieżącego stanu. Nie ujawniać przyszłych wyników symulatora.
- Testy parami: zmiana nieistotnego pola pozostawia lokalny wektor bez zmian. Zamiana strat chleba na straty kamienia przy tej samej sumie zmienia reprezentację. Dwie różne lokalizacje o różnych skutkach muszą być rozróżnialne. Weryfikować także przypadki, kiedy lokalne decyzje mają różny długoterminowy skutek mimo identycznego wektora.
- Najpierw porównać sam magazyn z kontrolą. Jeżeli sytuacje konfliktu są rzadkie, priorytet dalszej pracy nadać etapowi, który ogranicza ręczną strategię z 1B. Dodawać kolejne konteksty pojedynczo.

## 3 i 5. Wektoryzacja CPU i GPU

1. Zachować referencyjny algorytm Python. W art.winners przy wyłączonym tracking dopasowanie stanu jest już współdzielone przez kandydatów. Utrzymać tę własność.
2. CPU — ciągłe macierze wag, sumy aktualizowane po zmianie kategorii, wektorowe minimum i redukcje, najpierw filtr stanu, potem ocena akcji blokami. Unikać ogromnego tensora wszystkich agentów × akcji × kategorii × cech. Osobno testować search podczas nauki. Dla tracking zachować ścieżkę referencyjną do wykazania zgodności.
3. GPU — opcjonalny backend CUDA na RTX 4070 Ti SUPER. Utrzymywać wagi na urządzeniu, przesyłać zestawy kandydatów wspólnie, ograniczyć synchronizacje. Grupować niezależne decyzje tylko z zachowaniem kolejności aktualizacji i obserwacji. Nie współdzielić wag agentów bez osobnego eksperymentu.
4. Porównać Python, wektorowy CPU i GPU dla rzeczywistych rozmiarów pamięci, kontekstów oraz 1, 16 i około 50 kandydatów tam, gdzie domena pozwala. Mierzyć po rozgrzewce z synchronizacją GPU, uwzględnić transfer, czas całej tury, RAM i VRAM. Osobno zmierzyć start i zapis modelu.
5. Sprawdzić progi rezonansu, remisy z pierwszym maksimum i przypadki graniczne względem math.fsum. Zacząć od float64. Przy niepewnym porównaniu użyć dokładnego przeliczenia referencyjnego. Nie deklarować równoważności przy rozbieżnych decyzjach. Zachować jawny wybór CPU/GPU, zapisać backend i precyzję w metadanych. GPU ustawić domyślnie tylko w zakresie, gdzie poprawia czas pełnego przebiegu i przechodzi testy zgodności.

## 4. Eksperyment jakości

| Próba | Zmiana względem poprzedniej kontroli |
|---|---|
| A | Compact 0,999 jako kontrola |
| B | Compact z uzupełnionymi brakującymi informacjami, ten sam próg |
| C | Te same informacje co B, ręczny dobór cech kontekstowych, ten sam próg |
| D | C z cechami względnymi |
| E | D oraz kontrolny Compact z progami stanu 0,99 i 0,95 |

Próg akcji utrzymać na 0,999. Punkt startowy dla obniżonego progu stanu to 0,99. Po zmianie wymiarów porównać rozkłady dopasowań według kontekstu. Dopiero potem rozważyć osobne progi. Nie zakładać, że niższy próg zmniejszy liczbę kategorii.

Przesiewowo użyć 3 niezależnych seedów treningu na wariant, wspólnego zestawu seedów walidacji i zamrożonej oceny przed treningiem i po równych budżetach tur. Dla finalistów zwiększyć liczbę niezależnych treningów zależnie od rozrzutu. Raportować sparowane różnice i niepewność między treningami. Powtórne EVAL jednego modelu nie powiększa liczby niezależnych treningów.

Główna miara to końcowy dobrobyt w EVAL względem Compact i braku poleceń. Dodatkowo pokazać zwrot, potrzeby, straty, wykonane polecenia, odsetek zmian bez skutku, nowe kategorie na 1000 dobrowolnych wyborów i użycie kategorii z wcześniejszych epizodów. Spadek liczby kategorii bez poprawy jakości jest wynikiem wydajnościowym. Jeżeli kontrola ręczna działa, lecz uczenie stoi, osobno sprawdzić pokrycie udanych sekwencji przez eksplorację i opóźnienie nagrody przed zmianą credit assignment.

## 6. Skala docelowa

Kolejne próby: 1 agent × 25 tur, 1 × 100, 5 × 100, 25 × 100. Najpierw jeden uczący się agent i ustalone pozostałe polityki. Osobno zweryfikować obsługę 25 niezależnych modeli, przypisania aktorów, izolację RNG i checkpointów. Równoczesne uczenie wszystkich wprowadza zmieniających się przeciwników i wymaga osobnego porównania.

100 × 25 = 2500 tur agentów przy jednej aktywacji każdego na turę. Przy jednym wyborze spośród 50 pól daje to 125 000 ocen kandydatów. Faktyczna liczba zależy od liczby poleceń, etapów, wymuszeń i redukcji domen. Zapisać rozkład rzeczywistych rozmiarów domen, p95/p99 czasu decyzji i tury, pamięć na model i łącznie, timeouty, koszt EVAL oraz wznowienia. Po timeout zabronić dalszego użycia modelu do bezpiecznego odzyskania własności. Nie rozpoczynać długiego treningu przed udaną próbą 100 tur bez nielegalnych decyzji i z poprawnym wznowieniem.

## 7. Hybryda dopiero po ręcznym wariancie

Zachować ręcznie wskazany rdzeń cech. Na danych treningowych testować odłączanie opcjonalnych grup i dobierać ich znaczenie osobno dla kontekstów. Najpierw porównać stałe zestawy po selekcji z ręcznym wariantem na walidacji. Uczenie wag online wymaga osobnego projektu dla rezonansu, aktualizacji ART i zgodności wcześniejszych kategorii.

## Podstawy

- [Dietterich, State Abstraction in MAXQ](https://papers.neurips.cc/paper_files/paper/1999/hash/e5a4d6bf330f23a8707bb0d6001dfbe8-Abstract.html) uzasadnia badanie abstrakcji podzadań. Gwarancje MAXQ nie przenoszą się automatycznie na TD-FALCON.
- [Tan i in., TD-FALCON](https://pubmed.ncbi.nlm.nih.gov/18269955/) stanowi odniesienie dla mechanizmu uczenia.
- [Agarwal i in., metodologia ewaluacji RL](https://proceedings.neurips.cc/paper_files/paper/2021/file/f514cec81cb148559cf475e7426eed5e-Paper.pdf) uzasadnia raportowanie niepewności przy niewielu treningach.
