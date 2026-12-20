# EVAL-01 — prerejestracja protokołu (v1)

Stan bazowy: `e2a8cd5`, `feature/td-falcon-marl`. Protokół zapisany przed wyborem
modeli i wykonaniem nowej oceny testowej. Konkretny podział, skróty geometrii,
identyfikatory kontrastów i budżet zawiera [evaluation-config.json](evaluation-config.json).
Prace E0–E7 opisuje [evaluation-next.md](evaluation-next.md). Wnioski z pilotów
[results](results.md) i [calibration](calibration.md) są danymi rozwojowymi,
nie niezależną replikacją. [Science](science.md) określa zakres zgodności z
TD-FALCON; nie przypisujemy naszej adaptacji pełnej zgodności z R1.

## Hipotezy i kryteria

Miara główna każdego kontrastu to średnie N po pełnym horyzoncie (eliminacja:
zera po końcu, techniczne ucięcie: wynik rozwojowy, nie testowy). Kierunek
hipotez: H1: zamrożony uczony model > początkowy, bez aktualizacji, Random i pass;
H2: komplet pięciu modeli self-play > solo w dopasowanym środowisku, z kontrolą
cross-play; H3: samodzielne osady > skoordynowany profil frakcji; H4: uczony cel
państwa > brak celu, cel stały i losowy przy wspólnych działaniach i informacji.
H0 dla każdego: brak dodatniego efektu. Minimalny praktyczny efekt to +0,05 N
(5 punktów procentowych); przewagę deklarujemy tylko przy efekcie co najmniej
0,05, dolnym 95% CI > 0 i spełnionych warunkach ochronnych: różnica końcowej
populacji/P0 ≥ −0,05, udziału krytycznych deficytów ≤ +0,05, udziału przeżycia ≥ 0.
Dla eliminacji w warunku ochronnym stosujemy populację 0; nie usuwamy takich gier.
Raportujemy również przedziały niepewności warunków ochronnych. Niezależnie
zachowujemy sukces V1: przeżycie pełnego horyzontu, G ≥ 0,5, N ≥ 0,8,
końcowe P ≥ 0,8 oraz krytyczny deficyt (najgorsze dobro < 0,5) ≤ 20% tur.
Kalibracja 500 tur sprawdza te same składowe i częstość zer; nie zmienia progów po teście.

Metryki drugorzędne: G/N/P, populacja/P0, konsumpcja i produkcja według dobra,
straty, wolumen handlu wewnętrznego/zewnętrznego, liczba transakcji, utraty osad,
przeżycie, liczba poleceń, odrzucenia i anulowania. Nagrodę i zdyskontowany zwrot
pokazujemy osobno dla każdego wzoru. Waga G/N/P wynosi 0,30/0,45/0,25,
cele G=1000, P=1,2 i udział minimum 0,5. Zmienność: średnia, mediana, SD,
liczba niezależnych treningów i map; bootstrap 2000 losowań bloków niezależnie
po obu skrzyżowanych wymiarach (seed treningu i mapa) z zachowaniem par, rotacji,
nie po turach. Przy zbyt małej próbie wynik opisowy. Nie uznajemy obserwowanych
miejsc ani przeliczanych nagród za nowe niezależne partie.

## Profile i brak przecieku

- Referencja `reference100`: bez edycji `continental-training.toml`, 20 osad,
  5 państw, 100 tur, V3, limit 5 poleceń na aktora, `faction-v2` pozostaje kontrolą.
  Mapy 2114/2118 rzeczywiste uczenie, 2115 kalibracja, 2119/2122 walidacja;
  3001/3003/3004/3005 nowy test eksploracyjny.
- `thesis500`: `continental-evaluation.toml`, z tymi samymi regułami, otwarciem,
  limitem 5 i 500 turami. Niezależny trening/kalibracja, walidacja i checkpointy.
  Pięć nowych map treningowych, dwie kalibracyjne, trzy walidacyjne, 20 testowych.
  Nie używać modeli 100 tur jako modeli po treningu na 500 tur.
- Scan otwarć od 3000 rosnąco; wykluczenia przed decyzjami polityk wyłącznie
  `CapitalOutsideProvince` (3000, 3002, 3008, 3030, 3031, 3036). Kolejne legalne
  mapy przypisano według ustalonej liczebności. 3040–3042 to nieprzypisane otwarcia
  rezerwowe, nie wyniki ewaluacyjne. Skróty faktycznej geometrii policzone
  z odpowiedzi Rust V3, bez akcji; wszystkie 39 przypisanych otwarć sprawdzono
  ponownie we właściwym profilu. Manifesty archiwalne `td/final/design.json` oraz
  `td/pilot/design.json` podają 2114/2115/2118/2119/2120/2122/2123/2124; ich ziarna
  i geometrie nie mogą wejść do nowego testu. Walidator odrzuca zbieżność
  geometrii także przy różnych seedach oraz pomiędzy profilami.
- Wyłącznie mapy train do aktualizacji; calibration do diagnostyki rozkładu
  G/N/P z pass/Random/heurystyką, validation do wyboru checkpointu. Nie wybierać
  parametrów po zobaczeniu testu. E7 otwiera test dopiero po zamrożeniu manifestu
  wybranych modeli i wariantów. Na każdą mapę i rotację użyć identycznych world
  i policy seedów w wszystkich kontrastach, niezależnych od treningu.
  Seed treningu 1001, 1002, 1003; przy rozszerzeniu 1004, 1005. Funkcja `seed_for`
  z przestrzenią nazw `train`, `calibration`, `validation`, `test`, mapą i rolą RNG;
  wspólny strumień losowania oceny powtarza się tylko jako celowe parowanie.

## Budżet i kolejność uruchomień

Budżet wstępny: 5 epizodów na model, trzy niezależne ziarna, różne mapy train
cyklicznie i rotacja pięciu miejsc. Po 500 tur model solo wykonuje do 2500
aktualizacji; w self-play każdy model ma ten sam budżet, lecz zestaw 5 ma łącznie
do 12 500 aktualizacji. Dla 100 tur odpowiednio 500 i 2500. Trening samoistnych
osad/HRL rozliczać również przez wywołania decyzji i aktualizacje per poziom;
przy 500 tur i pełnym stanie 20 osad maksymalnie 50 tys. lokalnych decyzji
na 5 epizodów oraz do 2500 decyzji menedżera (co 5 tur dla pięciu państw).
Nie udawać równego kosztu obliczeniowego przy równej liczbie kroków świata.
Checkpoint kandydacki po 1, 3 i 5 epizodach; maksimum średniego sukcesu, potem N,
w remisie najwcześniejszy. Sweeps tylko na train (progi, eksploracja, liczba
kandydatów 5/9, Q początkowe); wybór końcowy tylko validation. Zapisujemy
liczbę rzeczywiście wykonanych kroków i decyzji, nie nominalną po eliminacji.

| Kontrast | Kontrola |
|---|---|
| E1 pass / Random / deterministyczna gospodarka | Wspólny start train, legalny V3; produkcja po wyczerpaniu zapasu, dostępność łańcucha, zatrudnienie, anulowanie, N/populacja/głód. |
| E1 poprawiony generator Random / `faction-v2` Random | To samo środowisko i seedy; odseparowany wpływ generatora od uczenia. |
| E3 RL solo / model wstępny / bez aktualizacji / Random / pass / celowa heurystyka | Ta sama obsada i profil; heurystyka poza profilem oznaczona osobno. |
| E4 solo / kompletny self-play / cross-play między treningami | Wszystkie indeksy, pięć rotacji, modele niezależne; kontrola z Random i heurystyką. |
| E5 niezależne osady / frakcja | Stała polityka państwa, lokalne nagrody i obserwacje, bez iloczynu pakietów. |
| E6 brak celu / stały / losowy / uczony | Równe dostępne komendy, informacja i budżet lokalny; cele co 5 tur, jedna nagroda menedżera za odcinek. |

Przed dużym treningiem E1 musi pokazać odnawialną produkcję drewna i chleba
po wyczerpaniu zapasów. Jeśli nie, dopuszczalne są małe próby rozwojowe i prace
niezależne, ale kosztowna macierz i wnioski o skuteczności pozostają wstrzymane.

Minimalna jedna para metod z trzema niezależnymi treningami × 20 map × 5 rotacji
= 300 gier na zestawienie, 150 tys. tur świata, do 750 tys. decyzji frakcji.
Trzy zestawienia (jedna metoda + dwie kontrolne) dają do 900 gier, 450 tys. tur;
wszystkie 19 kontrastów w konfiguracji są znacznie większym przedsięwzięciem,
nie mnożymy jednak identycznych baz przez wariant nagrody. Docelowo pięć seedów
daje 500 gier na zestawienie. Do oceny efektywności osad dochodzi 20 decyzji/turę,
HRL do 5 decyzji/5 tur. Na podstawie pilotażowych logów 100 tur zapis per gra
około 1,3 MB (500 tur ≈ 6,5 MB, 900 gier ≈ 5,85 GB przy podobnych stanach),
checkpoint self-play po 100 tur około 2,28 MB; rozrost FusionART może
zwiększyć czas wyszukiwania i rozmiar. Pomiar rozwojowy na 2114/2026, 10 tur Random, 50 decyzji, bez zapisu: 0,753 s. Liniowa ekstrapolacja 500 tur ≈ 37,7 s na grę; 900 gier ≈ 9,4 h szeregowo lub 2,35 h przy idealnym przyspieszeniu na 4 procesach (nie uwzględnia modelu ani wzrostu stanu; nie jest pomiarem macierzy). Dostępne miejsce C: ok. 131,8 GB podczas preflight. Przed każdą falą mierzyć rzeczywisty p50/p95
czasu gry, RSS i zapisane bajty, przewidzieć koszt przy maks. czterech procesach
jednocześnie. W razie ograniczeń sprzętu/czasu raportować niezrealizowane komórki,
nie zmniejszać testu i nie deklarować spełnienia US-07.

## Odbiory i odpowiedzialność

E0 protokół i sprawdzanie otwarć → E1 gospodarka oraz E2 runner równolegle →
E3 płaskie RL → E4 MARL frakcji oraz E5 lokalne osady równolegle → E6 HRL → E7
niezależna weryfikacja/review/raport. Orchestrator koordynuje kontrakty, integruje
zmiany i jeden commit po odbiorze. E2 właściciel parametryzacji scenariusza i
runnera: `scenarios/continental-evaluation.toml` to odrębne wejście (tylko
horyzont inny niż referencyjny), `evaluation-config.json` definiuje identyfikatory
profilów, mapy i budżet; import `eval_protocol.load()` waliduje rozłączność.
E4/E5 uzgadniają adapter przed wspólną edycją. E7 oddziela US-07 od B1 i bilansu
silnika. Test CPU dla 10 osad i instalacje obu platform to niezależne odbiory.
Brak dostępnej platformy należy wskazać, a nie zaliczać testu przez analogię.

### Odtworzenie E0

```powershell
$py = '.venv/Scripts/python.exe'
& $py -m unittest ml_brain.tests.test_eval_protocol
& $py -m ml_brain.episodes.eval_protocol --binary target/release/simulation_bridge.exe
```

Weryfikacja drugiej komendy wyłącznie inicjalizuje światy, bez wywołań polityki
lub tury. Graphify: `graphify query 'MarlEnvironment' --depth 1 --budget 300`;
relacje sprawdzono bezpośrednio w `marl.py`, `training.py`, `td_experiment.py`.


## Aneks przed otwarciem testu 500 tur

Ze względu na wymagany przez użytkownika limit bieżącego okna 5 h przyjmujemy
osobną serię minimalną US-07. Pierwotny plan pełnych rotacji pozostaje zapisany
powyżej. Oba warianty mają osobne identyfikatory i nie łączymy ich wyników.
W serii minimalnej uczymy trzy niezależne zespoły pięciu agentów self-play
(1001, 1002, 1003) na pierwszej mapie treningowej 3006 po jednym pełnym epizodzie
500 tur. Domyślne progi .96/.99, Q=.5, profil faction-economy-v1, limit 9.
Jedyny checkpoint każdego zespołu musi przejść zamrożoną walidację na 3014.
Nie wybieramy najlepszego seeda. Utrwalamy identyfikatory wszystkich 15 modeli
przed otwarciem 20 testowych map. Na każdej z nich rozgrywamy pięć gier
(trzy zamrożone zespoły, jednolity Random i jednolita heurystyka gospodarcza).
Obie kontrole korzystają ze wspólnego profilu. Wspólna rotacja to indeks mapy
modulo 5 w kolejności z konfiguracji. Każda rotacja występuje na czterech mapach.
Nie szacujemy osobno efektu rotacji. Średnia po pięciu miejscach daje jedną
obserwację gry. Obie kontrole parujemy z każdym treningiem bez powtarzania
symulacji. Całość obejmuje 100 testowych gier i 50 000 testowych tur świata.
Progi sukcesu, warunki ochronne i skrzyżowany bootstrap pozostają bez zmian.
W tej serii nie oceniamy na zamkniętym teście osobnych modeli osad ani HRL.
