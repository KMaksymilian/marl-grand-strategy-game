# Automatyczne balansowanie gry

Gałąź `feature/game-balancing` rozpoczyna się od `develop` w rewizji
`c18c95b`. Narzędzie uruchamia powtarzalne serie symulacji z heurystykami
państw i osad, mierzy skutki zmian reguł oraz sprawdza kandydata na
odłożonych scenariuszach.

Obowiązują bazowe reguły gry. [Raport po wdrożeniu](final-balance-results.md)
opisuje wybór, zmiany i ograniczenia. [Pierwsza seria](results.md)
zachowuje wyniki historyczne, a [nadpisania kandydata](configuration.json)
pozwalają ją odtworzyć.
Odtworzenie awarii startu i pomiary poprawionej polityki opisują
[diagnoza mapy generowanej](bootstrap-diagnosis.md) oraz
[porównanie polityk](bootstrap-results.md). Kolejna iteracja obejmuje
[koszt późniejszych inwestycji i próbę łańcucha chleba](investment-results.md).

Rejestr dla aktualnego zestawu reguł obejmuje 780 pól z 10 plików,
w tym 388 z dopuszczonym zakresem strojenia.

## Uruchamianie

Wymagany jest Python 3.12 lub nowszy oraz lokalny most z bieżącego checkoutu.
Polecenia poniżej są przeznaczone dla PowerShella. Na Linuksie plik wykonywalny
mostu ma nazwę `simulation_bridge`.

```powershell
cargo build --locked -p simulation_core --bin simulation_bridge
$balanceBridge = 'target/debug/simulation_bridge.exe'
$balanceMaps = foreach ($balanceMap in @('development', 'shortage', 'asymmetric', 'recovery')) {
    '--scenario'
    "scenarios/game-balancing/$balanceMap.toml"
}
python -m ml_brain.balancing inventory --output target/balance-inventory.json @balanceMaps
python -m ml_brain.balancing search --bridge $balanceBridge --output target/balance-search --group production @balanceMaps
python -m ml_brain.balancing tournament --bridge $balanceBridge --output target/balance-tournament --scenario scenarios/game-balancing/asymmetric.toml --profile balanced --profile diplomacy --profile military --profile passive
```

W `search` dwie ostatnie mapy są zarezerwowane do walidacji. `--group` i
`--key` zawężają strojenie do grup i kluczy z rejestru. Pełny rejestr obejmuje
również wartości startowe podanych scenariuszy. W eksperymencie porównawczym
utrzymujemy je stałe, żeby nie zmieniać warunków między konfiguracjami.
Narzędzie `materialize` odtwarza izolowaną kopię ośmiu reguł; opcjonalne
`--scenario` i `--scenario-overrides` stosują zmiany wartości startowych do
kopii wybranego scenariusza. Identyfikator bazowych reguł jest sprawdzany przed
zapisem.

```powershell
python -m ml_brain.balancing materialize --configuration target/balance-search/configuration.json --output target/balance-rules --scenario scenarios/game-balancing/recovery.toml
python -m unittest discover -s ml_brain/tests -q
```

Podaj ten sam katalog `--output` i te same argumenty po przerwaniu serii.
Ukończone epizody są zapisywane atomowo według skrótów reguł, scenariusza,
mostu i kodu Pythona oraz seedów, horyzontu i obsady. Dla niezależnych serii
uruchomionych jednocześnie użyj odrębnych katalogów wyjściowych.

## Audyt wejść

Graf Graphify w checkoutcie zwracał starsze ścieżki i nie pokazał kontraktu
dwóch ról. Powiązania poniżej sprawdzono w źródłach aktualnego `develop`.

| Obszar | Co wykorzystujemy | Co trzeba sprawdzić lub uzupełnić |
| --- | --- | --- |
| Tura i komendy | Most v2 ładuje scenariusz i przyjmuje wspólną paczkę komend obu ról. Silnik rozstrzyga najpierw decyzje państw, następnie decyzje osad, zachowując istniejącą walidację domenową. | Mierzyć odrzucenia pojedynczych komend oddzielnie od błędu kroku lub nieznanego wyniku mostu. [Kontrakt tury](../../architecture/implementation/turn_contract.md) |
| Scenariusze | Istnieją mapy autorskie i generowane, jawny seed, początkowe zasoby, budynki, skarbiec państwa i możliwość przyłączenia osady do wcześniej utworzonego państwa. V2 wykonuje decyzje dostarczone przez agentów od tury zerowej. | Potrzebne są scenariusze tworzące presję na różne mechaniki i sprawdzające, czy dana mechanika faktycznie wystąpiła. [Ładowanie scenariusza](../../../core/src/application/scenario.rs) |
| Reguły | `rules_directory` kieruje do ośmiu plików wczytywanych przez scenariusz. `settlement_start.toml` zasila domyślne początki w aplikacji, a scenariusze podają start jawnie. `deposit_colors.toml` jest paletą widoku. | Rejestr musi wskazać efektywne wejście dla wartości początkowych, parametry niewykorzystywane przez dany scenariusz oraz powód wyłączenia pól technicznych i strukturalnych. [Wejście aplikacji](../../../main_app/src/main.rs) |
| Agenci | Python zapewnia osobne interfejsy i przypisania obu ról. Referencja państwa przyznaje subsydia. Referencja osady obsadza produkcję i reaguje na niedobory oraz oferty. | Zmierzyć kompetencje względem pasywnego i losowego odniesienia. Dodać profile pokrywające decyzje inwestycyjne, obronne, ekspansywne i dyplomatyczne. [Polityki referencyjne](../../../ml_brain/policies/reference.py) |
| Dane | Ewaluator raportuje m.in. pokrycie potrzeb, populację, zapasy, produkcję, konsumpcję, handel, podatki, utrzymanie i wyniki komend. Dziennik umożliwia odtworzenie wybranego epizodu. | Do szerokich serii potrzebne są agregaty w czasie i po aktorach. Pokrycie bitew, odbudowy i skutków dyplomacji trzeba wykazać odrębnymi pomiarami. [Ewaluator](../../../ml_brain/episodes/metrics.py), [odtwarzanie](../../../ml_brain/episodes/replay.py) |
| Eksperyment | Istniejące porównanie paruje seedy i zmienia przypisanie pojedynczego aktora. | Balansowanie porównuje izolowane zestawy reguł, rotuje obsadę startową i wznawia ukończone pozycje macierzy z wyników. [Porównanie par](../../../ml_brain/episodes/evaluation.py) |

```mermaid
flowchart LR
    Registry["Rejestr parametrów TOML"] --> Candidate["Zestaw reguł przebiegu"]
    Matrix["Mapa, seed i obsada"] --> Episode["Epizod Pythona"]
    Candidate --> Episode
    Policies["Heurystyki obu ról"] --> Episode
    Episode <-->|"Kontrakt tury v2"| Rust["Most i symulacja Rust"]
    Episode --> Metrics["Agregaty i wyniki przebiegów"]
    Metrics --> Selection["Analiza wrażliwości i wybór kandydatów"]
    Selection --> Candidate
    Selection --> Holdout["Długie przebiegi na niezależnych wejściach"]
```

Weryfikacja wejścia na rewizji bazowej z lokalnym `simulation_bridge.exe`
ukończyła jedną turę scenariusza referencyjnego. Pełne odtworzenie
potwierdziło tę turę. Porównanie `reference` z `idle-nation` dla seeda
2026 ukończyło 1 z 1 par. Referencja przekazała 3 jednostki złota subsydium,
a wariant pasywny 0. Obie strony miały 0 odrzuconych komend. Użyte
polecenia są w [instrukcji CLI ML Brains](../ml-brains/cli.md).

## Karty zadań i kryteria odbioru

| Zadanie | Zależności | Kryterium odbioru |
| --- | --- | --- |
| GB-01. Audyt i plan | aktualny `develop` | Potwierdzony scenariusz dwóch ról, odtworzenie i porównanie referencyjne. |
| GB-02. Parametry i izolowane konfiguracje | GB-01 | Parser rozlicza wszystkie liście TOML w wybranych wejściach. Zmiany zachowują typy, limity i zależności. Każdy przebieg dostaje własny zestaw reguł z identyfikowalnym pochodzeniem. |
| GB-03. Heurystyki | GB-01 | Agenci obu ról działają deterministycznie przy ustalonym seedzie. Profile mają odrębne zachowanie w odpowiednich scenariuszach. Kompetencje potwierdzają metryki działań i efektów względem odniesień pasywnego oraz losowego. |
| GB-04. Scenariusze, agregacja i macierz | GB-01, integracja GB-02 i GB-03 | Równoległe przebiegi dają zgodne metryki domenowe przy tych samych wejściach. Rotacja wyrównuje przydziały do pozycji, a restart zachowuje ukończone wyniki właściwe dla danej konfiguracji. |
| GB-05. Eksperyment i konfiguracja | GB-02–04 | Wyniki obejmują bazę, czułość, kandydatów i porównanie na wejściach niezależnych od strojenia. Raport wskazuje przebiegi, zakresy, odrzucenia, niepewność i kryteria wyboru. |
| GB-06. Przegląd i walidacja | GB-05 | Powtórzyć próbę od czystego checkoutu, zestawić rezultaty i wskazać mechaniki bez wystarczających danych. Wersjonować konfigurację po przejściu zadeklarowanych kryteriów. |

GB-02 i GB-03 można realizować równolegle. Pierwszej serii zmian parametrów
używa się po ustaleniu wyników bazowych na reprezentatywnych scenariuszach
i sprawdzeniu kompetencji heurystyk. Wynik jednoturowego audytu dotyczy
wejść infrastruktury. Wyniki balansu pochodzą z serii GB-05.

## Metryki i wybór konfiguracji

Wynik koszyka dla osady i tury jest średnią z
`min(1, konsumpcja / zapotrzebowanie)` dla wszystkich dóbr o dodatnim
zapotrzebowaniu w stanie początkowym przy regułach bazowych. Zniknięcie osady
daje zerowy wynik. Raport podaje średnią, 10. percentyl metodą najbliższej
rangi, najdłuższy ciąg tur z wynikiem poniżej 0,5 oraz porównanie początku i
końca epizodu. To miara zaopatrzenia w koszyk potrzeb, który obejmuje także
surowce nienależące do żywności. Liczniki rozróżniają wydatki projektów,
ukończenia, transakcje wykonane, zdarzenia dyplomatyczne i uczestnictwa w
bitwach. Jedna bitwa może wystąpić w raportach kilku uczestników.

Kandydat przechodzi analizę wrażliwości pojedynczych pól, perturbacje grupowe
i łączenie zmian między grupami. Wyszukiwanie używa jawnego seeda i frontu
Pareto. Składowe to średnie i dolne pokrycie potrzeb, końcowa populacja
względem startu ograniczona do 120% oraz udział epizodów z ukończoną
inwestycją. Wynik do wyboru kandydata jest ważoną sumą tych
składowych z wagami odpowiednio 0,50, 0,25, 0,15 i 0,10. Własne
deterministyczne próbkowanie pozwala użyć istniejącego środowiska bez
dodatkowych pakietów lub usług. Liczba prób określa zakres wniosków.

Przed strojeniem dwie kontrole zmieniają osobno polityki państw lub osad na
pasywne, a trzecia uruchamia polityki losowe. Warunkiem strojenia są wyższe
pokrycie koszyka niż przy pasywnych osadach, wynik co najmniej równy kontroli
losowej oraz wykonane komendy państw. Kandydat po wyszukiwaniu przechodzi
dłuższą walidację na innych mapach, seedach i profilach. Przy braku poprawy
lub naruszeniu limitów konfiguracja do odtworzenia wskazuje reguły bazowe.

## Protokół eksperymentu

- **Scenariusze.** Plan obejmuje rozwój pokojowy i niedobór, handel między
  różnymi gospodarkami, konkurencję strategii, konflikt i odbudowę,
  asymetryczny start oraz długi horyzont. Rejestrować liczbę przebiegów,
  w których wystąpił oczekiwany bodziec lub zdarzenie. Na mapach autorskich
  zmiana seeda sama nie zmienia geografii.
- **Jednostka porównania.** Kluczem przebiegu są reguły, scenariusz,
  horyzont, seed świata, seed polityk oraz przypisanie według roli i
  identyfikatora. Wspólne klucze scenariusza i obsady dają różnice w parach.
  Raportować liczbę pełnych, niepełnych i wykluczonych przebiegów.
- **Metryki.** Mierzyć średnią i dolny ogon pokrycia potrzeb, czas trwania
  niedoborów, zmianę populacji, przepływy zapasów, ukończone inwestycje,
  handel, zmiany właścicieli i powrót do stanu sprzed kryzysu, jeśli
  obserwacje scenariusza na to pozwalają. Zmiana reguł potrzeb zmienia
  koszyk z chwili resetu, więc ocena między konfiguracjami potrzebuje
  wspólnego koszyka bazowego albo ograniczenia na dopuszczalną zmianę
  potrzeb. Błędy silnika, dyskwalifikacje konfiguracji, kryteria wyboru
  i metryki diagnostyczne mają odrębne znaczenie. Funkcje nagrody modeli
  pozostają częścią przyszłej pracy treningowej.
- **Wybór.** Po uruchomieniu bazy zmieniać pojedyncze parametry w ich
  dopuszczalnych przedziałach. Następnie optymalizować grupy powiązanych
  mechanik i sprawdzić ich kombinacje. Dla każdej serii zapisać zmiany
  parametrów, reguły dyskwalifikacji oraz kryteria Pareto. Utrzymać dodatnie
  kluczowe koszty, konsumpcję i trudność scenariuszy.
- **Walidacja.** Dłuższy horyzont, odłożone seedy, odmienne mapy i profile
  sprawdzają decyzję o wyborze. Rozbieżności względem celu należy powiązać
  ze scenariuszem, liczbą obserwacji i konkretną mechaniką.
