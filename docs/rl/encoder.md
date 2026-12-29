# Etap 3 — encoder Sequential TD-FALCON

> Eksperyment historyczny na rewizji `d75fd18`. Aktualny trening opisuje [instrukcja batch](batch.md).

[Implementacja](https://github.com/KMaksymilian/marl-grand-strategy/blob/d75fd18830f80b3d0bd0d6c06ac7d307f36a87ae/ml_brain/policies/encoder.py) przyjmuje wyłącznie migawkę
DecisionState z bieżącego kursora. Nie czyta mostu, przejść, nagród ani wyników
rozliczenia. Za widoczność pól odpowiada kontrakt obserwacji aktora. Dodanie do
niej prywatnego pola zmieni skrót. Encoder nie służy do filtrowania stanu świata.

## Kontrakt sequential-v1

Wersję trzeba zachować obok checkpointu. Sam Config sprawdza wymiary, więc
nie wykryje zmiany znaczenia cech przy zachowaniu długości. Przykład dla
swobodnego wyboru o ograniczonej liczbie opcji, z istniejącym modelem i stanem s

```python
from ml_brain.policies.encoder import Encoder

enc = Encoder()
actions = enc.legal(s)
index = enc.resolve(s, model.select_action(enc.state(s), actions))
```

S = 76 i A = 19. Dopiero rdzeń wykonuje dopełnienie. Przy jednym legalnym
indeksie build_packet sam wykonuje krok i umieszcza go w historii. Encoder
pozwala zbadać taki krok, lecz nie zleca uczenia ani wyboru.

* Pierwsze 20 pól S obejmuje rolę, pozostałe polecenia, obecność i długość
  horyzontu, turę, złoto, ludność, sumę zapasów, dostępnych i żądanych
  pracowników, sumę potrzeb, liczby budów i karawan, złoto z poleceń dotacji,
  długości listy poleceń, historii i domeny, wymuszenie oraz wartości krańcowych
  opcji w kolejności głowicy. Brakujące wielkości mają wartość zero.
  Zasoby pochodzą z otwarcia. Liczniki dotyczą złożonych zleceń, również
  później anulowanych. Nie przewidują przyjęcia dotacji ani skutków tury.
* Kolejne 24 pola to po cztery liczby dla pary rola–ID, obserwacji,
  kandydatów otwarcia, uporządkowanych poleceń, bieżącej domeny i historii.
  Rezerwacje miejsc, zasobów i limitów są reprezentowane przez polecenia,
  prefiks i wynikową domenę. DecisionState nie udostępnia prywatnych liczników
  CandidatePacket. Każdy krok historii zawiera nazwę, surową wartość, indeks
  i domenę z maską, również dla wymuszeń i powtórzeń. Ostatnie 32 pola
  powtarzają bity pierwszego słowa skrótu historii od najmłodszego, zwiększając
  jej udział w odległości L1. To nie dodaje informacji.
* A zawiera cztery części oryginalnego indeksu od najstarszej, trzy skróty
  (rola i parametr wraz z mapą pozycji dla site, nieukończone polecenie od
  ostatniego type, surowa opcja), flagi STOP i typu int oraz wartość liczbową.
  Przy wyborze type prefiks jest pusty. W kolejnych krokach zawiera typ,
  cele i dotychczasowe parametry, łącznie z elementami ofert. Identyfikatory
  lokalne mają znaczenie w obrębie obserwacji. Zmiana numeracji może rozdzielić
  równoważne przypadki. Ten sam wybór w innych stanach może mieć wspólne A.

Liczności używają L(x) = log1p(x) / log1p(2⁶⁴−1). Dla opcji całkowitych
i bool stosujemy 0,5 + sign(x) L(|x|)/2, dla tekstu zero, dla rate_bits
wartość binary32 z przedziału [0,1]. Skrót surowej opcji rozróżnia m.in.
oba zera podatku. Liczności i moduły poza u64, błędne sloty lub stawki
są odrzucane. Bliskie duże liczby mogą mieć tę samą projekcję logarytmiczną.
Skróty BLAKE2b-128 z uporządkowanego JSON dzielimy na cztery słowa big-endian
przez 2³²−1. Migawki tekstowe korzystają z kanonicznego zapisu build_packet.
Skróty są stratne, mogą kolidować i nie zachowują podobieństwa. Nawet mała
zmiana prefiksu może zmienić wiele bitów. Identyczne domeny zapisane jako
lista i zakres mogą mieć różne skróty. Nie ma gwarancji generalizacji na nowe mapy.

Slot u64 dzielimy na cztery słowa przez 65535. resolve odtwarza indeks,
sprawdza legalność i cały wektor w podanym stanie. Różne legalne indeksy
nie kolidują nawet przy identycznej wartości. Kolejność pochodzi z valid_indices.
Zakresy i ich rozłączne sumy są opisywane przez granice i krok. Pojedyncze
action i resolve nie rozwijają zakresu. legal odmawia materializacji ponad
65 536 opcji, analogicznie do limitu maski Head. To limit pamięci pomocniczej,
nie zmiana zbioru legalnych akcji. Praca nad historią rośnie wraz z rozmiarem
jej jawnych domen. Pełne score_actions skaluje się z liczbą opcji i kategorii.

## Odtworzenie z katalogu worktree

```powershell
cargo build --locked --bin simulation_bridge
$env:SIMULATION_BRIDGE = (Resolve-Path target/debug/simulation_bridge.exe).Path
python -m unittest ml_brain.tests.test_encoder ml_brain.tests.test_td_falcon
python -m unittest discover -s ml_brain/tests -v
python -m ml_brain.scripts.benchmark_encoder --bridge target/debug/simulation_bridge.exe > docs/rl/encoder_results.json
```

[Skrypt](https://github.com/KMaksymilian/marl-grand-strategy/blob/d75fd18830f80b3d0bd0d6c06ac7d307f36a87ae/ml_brain/scripts/benchmark_encoder.py) i [wyniki](encoder_results.json)
dotyczą scenariusza ml-brains-evaluation, tury otwarcia, seedów 7 i 42,
odpowiednio osad 0 i 1. Państwo miało 4 opcje typu, osady po 6. Dla każdej
z 26 pozycji zasobu przy publikacji ofert odtwarzamy wybór strony. Etykieta
kontrolna nakazuje kupno dla parzystej pozycji i sprzedaż dla nieparzystej.
Obie opcje dostają po jednej aktualizacji z celem 1 lub 0, seed modelu 7.
Mierzymy odczyt na tych samych 52 stanach w EVAL. To test zapamiętywania,
bez pomiaru gospodarki lub jakości na nowych danych.

Wśród 1326 par liczymy najpierw identyczne S. Tylko dla różnych S liczymy
wspólną końcową kategorię na co najmniej jednej odpowiadającej opcji
oraz podzbiór z przeciwnymi etykietami. Pamięć obejmuje osiągalne obiekty
listy kategorii CPython liczone raz przez getsizeof, bez kluczy słowników,
reszty modelu i pamięci tymczasowej. Wiersze ze wspólnym wynikiem zgrupowano.

| Historia | ρ stanu | Równe S | Wspólne ART | Sprzeczne ART | Trafienia / 52 | Kategorie | Bajty |
|---|---:|---:|---:|---:|---:|---:|---:|
| S i A | 0,75 / 0,90 | 0 | 26 | 0 | 52 | 52 | 333688 |
| S i A | 0,95 / 1 | 0 | 0 | 0 | 52 | 104 | 557552 |
| tylko S | 0,75 | 0 | 39 | 26 | 30 | 46 | 295240 |
| tylko S | 0,90 | 0 | 26 | 0 | 52 | 52 | 333688 |
| tylko S | 0,95 / 1 | 0 | 0 | 0 | 52 | 104 | 557552 |
| brak | 0,75 / 0,90 | 650 | 676 | 338 | 26 | 2 | 12904 |
| brak | 0,95 / 1 | 650 | 0 | 0 | 26 | 4 | 25720 |

Ablacje usuwają history w wybranych kanałach. Czujność akcji pozostaje
równa 1. Do pilotażu proponujemy pełny schemat i 0,90, bo zachował
rozróżnianie także w kontroli ze wspólnymi akcjami, przy połowie kategorii
względem 0,95. W pełnym wariancie 0,75 wypadło równie dobrze. Domyślne
ustawienia rdzenia pozostają bez zmian.

## Koszt wyboru

Ostatnia osada i zasób, domyślne progi, EVAL, jedna rozgrzewka i 20 pomiarów.
Mediana / p95 w ms, p95 to 19. uporządkowana próbka. Kodowanie obejmuje
S i wszystkie A. Pełny wybór obejmuje też select_action i odtworzenie indeksu.
W sprawdzonych zestawach nie było kolizji A w obrębie głowicy.

| Domena | Kategorie | Kodowanie | Pełny wybór |
|---|---:|---:|---:|
| strona 2 | 1 | 0,22 / 0,23 | 0,33 / 0,35 |
| ilość 800 | 1 | 3,50 / 3,56 | 37,44 / 59,24 |
| ilość 800 | 8 | 3,53 / 3,62 | 70,97 / 97,14 |
| cena 256 | 1 | 1,29 / 1,41 | 12,16 / 12,41 |
| cena 1024 | 1 | 4,49 / 5,14 | 48,15 / 66,22 |
| cena 1024 | 8 | 4,50 / 4,69 | 91,83 / 105,83 |

Rzeczywista cena ma 4 294 967 296 opcji. Kodowanie ostatniej akcji zajęło
0,0158 / 0,0175 ms. Samo 19 liczb float64 na opcję to 608 GiB bez narzutu
Pythona. Nie zmierzono pełnej enumeracji. Wiersze cen obejmują całe stratne
siatki równomiernych rang discretize, przygotowane przed pomiarem. Indeks
siatki wraca przez wartość do oryginalnego zakresu. Siatki pomijają legalne
ceny i nie są częścią encodera. Przed pełnym etapem 4 trzeba ustalić sposób
wyboru w tak dużych domenach i osobno sprawdzić koszt przy większej bazie.
