# Wyniki automatycznego balansowania

Zapisana [konfiguracja kandydująca](configuration.json) przeszła porównanie
z regułami z `develop` z commita `c18c95b`. Jej przewaga dotyczy badanych
scenariuszy i kryteriów. Na odłożonych mapach utrzymują się poważne niedobory.
Konfiguracja nadaje się jako wersjonowany punkt odniesienia do kolejnych prób.

Dalsze pomiary opisują [diagnoza startu](bootstrap-diagnosis.md) oraz
[porównanie starej i poprawionej polityki](bootstrap-results.md).

## Zakres

- Strojenie objęło mapy `development` i `shortage`, seedy 177 i 251 i dwie
  rotacje obsady w epizodach po 36 tur. Oceniono bazę i 34 warianty, w tym 22
  pojedyncze perturbacje, 6 prób grupowych i 6 łączonych. Dodatkowo wykonano
  24 epizody kontrolne. Przed strojeniem średnie pokrycie koszyka przewyższyło
  wynik kontroli z pasywnymi osadami o 25,55 pp i wynik kontroli losowej
  o 6,40 pp. Aktywne państwa wykonały 210 komend.
- W walidacji jeden wybrany kandydat i baza wykonali po 12 epizodów po
  160 tur. Użyto map `asymmetric` i `recovery`, seedów 401, 509 i 601
  oraz dwóch rotacji profili militarnych, obronnych, zrównoważonych
  i ekspansywnych. W sumie program zapisał 328 kompletnych epizodów,
  wliczając próby strojenia, kontrole i walidację.
- Turniej objął wszystkie pary 9 profili, dwie mapy, dwie rotacje pozycji,
  seed 123 i horyzont 24 tur. W 144 epizodach każdy profil rozegrał 32
  spotkania. Najwyższy średni stan posiadania miał profil militarny
  (1,375 osady) i zależał od kontekstu. Na mapie rozwoju żaden profil
  nie przejął terytorium. Rozpiętość średniego pokrycia potrzeb profili
  aktywnych wyniosła od 66,58% do 67,44%, a wyniki kontroli losowej
  i pasywnej wyniosły 63,47% i 62,69%. Przypisanie tego samego profilu
  do obu ról mierzy ich wspólny efekt.
- Próba stabilności użyła tych samych map co walidacja, nowych seedów 701
  i 907, seeda polityk 103 i obydwu rotacji. Reguły bazowe i kandydat
  ukończyli po osiem epizodów po 500 tur bez naruszenia monitorowanych
  inwariantów. Średnie pokrycie wyniosło 38,34% dla bazy i 39,41% dla
  kandydata. Odnotowano odpowiednio 120 i 162 transakcje. W obu wariantach
  49,60% próbek miało pokrycie poniżej połowy koszyka, a najdłuższy
  taki ciąg trwał 498 tur.
- Na mapie `generated` baza i kandydat zakończyli po cztery epizody po
  500 tur. Użyto seedów 401 i 509 oraz dwóch rotacji profili
  zrównoważonych, dyplomatycznych i handlowych. Most zwrócił złoża w
  terytoriach osad dla seeda 401. Nie wykryto naruszeń monitorowanych
  inwariantów. Wynik pokrycia koszyka w obu wariantach wyniósł około
  1,23% dla seeda 401 i 13,57% dla seeda 509.

## Porównanie

| Metryka | Baza, strojenie | Kandydat, strojenie | Baza, walidacja | Kandydat, walidacja |
| --- | ---: | ---: | ---: | ---: |
| Średnie pokrycie koszyka | 91,02% | 93,60% | 43,08% | 46,31% |
| Średnia z 10. percentyli epizodów | 79,10% | 87,50% | 36,11% | 36,36% |
| Najsłabszy epizod | 85,88% | 88,76% | 27,18% | 31,47% |
| Próbki z pokryciem poniżej 50% | 0,69% | 0% | 48,75% | 48,75% |
| Najdłuższy ciąg poniżej 50% | 1 | 0 | 158 | 158 |
| Ukończone projekty | 8 | 8 | 12 | 12 |
| Wykonane transakcje | 62 | 60 | 180 | 213 |
| Uczestnictwa w bitwach | 0 | 0 | 78 | 78 |
| Zmiany właścicieli osad | 0 | 0 | 6 | 6 |
| Najmniejsza populacja świata względem startu | 100% | 100% | 98,11% | 95,19% |

W obu wariantach walidacji zarejestrowano po sześć upadków państw. Kandydat
przeszedł limity populacji, odrzuceń i magazynowania użyte w tej serii.
Odrzucenia komend wzrosły z 27 na 8139 w bazie do 36 na 7671 u kandydata.
Najczęstszą przyczyną był brak wolnego miejsca na dekret. W tych epizodach
monitorowane inwarianty zapasów nie wykazały naruszeń.

## Ograniczenia i otwarte problemy

- Na mapie asymetrycznej wysoki poziom potrzeb ujawnia brak rozwiniętych
  łańcuchów zaopatrzenia. W reprezentatywnym 160-turowym przebiegu konsumpcja
  ryb, mięsa, daktyli, narzędzi i mebli była niska względem koszyka startowego.
  Potwierdzenie przyczyn wymaga osobnych prób z dostępną produkcją,
  alternatywną polityką zakupów i inwestycjami tych branż.
- Średni wynik scenariusza odbudowy spadał między pierwszą a ostatnią
  trzecią częścią epizodu. Piekarnia może wznowić produkcję, ale zmierzone
  przebiegi nie potwierdziły trwałego powrotu do pełnego zaopatrzenia.
  Transakcje w tym scenariuszu spadły ze 180 do 57. Łączny wzrost transakcji
  pochodził z mapy asymetrycznej, gdzie pojawiło się ich 156.
- Turniej pokazał przejęcia na jednej mapie i brak przejęć na drugiej.
  Próba obejmowała dwie pozycje i jeden seed, więc pozostawia otwartą
  zależność między geografią, przewagą początkową a wynikiem. Profil handlowy
  korzysta z zachowawczego limitu karawan odziedziczonego po polityce
  referencyjnej.
- W pierwszym strojeniu wybrano 11 kluczy produkcji podstawowej oraz
  pojemności i liczby karawan. Rejestr i CLI obsługują pozostałe
  dopuszczone pola. Osobnych prób wymagają m.in. złoża, pozostałe jednostki,
  dekrety, zaawansowane budynki, opłacalność zastosowań każdego surowca oraz
  konsekwencje zmiany startów.
- Na mapie generowanej przy seedzie 401 w pierwszej rotacji ukończono dwa
  projekty i nie odnotowano obsadzenia pracowników ani produkcji. Przy
  seedzie 509 w pierwszej rotacji osady produkowały wyłącznie zboże.
  Potrzebne są osobne próby uruchamiania gospodarki od zera na różnych
  terenach oraz próby z działającymi kopalniami.

## Odtworzenie strojenia

Polecenie zakłada zmienne `$balanceMaps` i `$balanceBridge` z
[instrukcji uruchamiania](README.md).

```powershell
$balanceKeys = @(
    'buildings.toml:["buildings",0,"behaviors",0,"recipes",0,"outputs","grain"]',
    'buildings.toml:["buildings",0,"biome_efficiencies","hills"]',
    'buildings.toml:["buildings",4,"behaviors",0,"recipes",0,"outputs","wood"]',
    'buildings.toml:["buildings",4,"biome_efficiencies","hills"]',
    'buildings.toml:["buildings",13,"behaviors",0,"recipes",0,"inputs","grain"]',
    'buildings.toml:["buildings",13,"behaviors",0,"recipes",0,"outputs","bread"]',
    'buildings.toml:["buildings",22,"behaviors",0,"recipes",0,"inputs","grain"]',
    'buildings.toml:["buildings",22,"behaviors",0,"recipes",0,"inputs","wood"]',
    'buildings.toml:["buildings",22,"behaviors",0,"recipes",0,"outputs","beer"]',
    'configuration.toml:["economy","trade_limits","caravan_cargo"]',
    'configuration.toml:["economy","trade_limits","caravan_slots"]'
)
$balanceOptions = foreach ($balanceKey in $balanceKeys) { '--key'; $balanceKey }
python -m ml_brain.balancing search --bridge $balanceBridge --output target/balance-search --turns 36 --holdout-turns 160 --seeds 177 251 --holdout-seeds 401 509 601 --sensitivity 11 --trials 12 --workers 4 @balanceMaps @balanceOptions
```
