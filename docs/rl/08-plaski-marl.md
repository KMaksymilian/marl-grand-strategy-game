# Płaski MARL na kontynencie

Eksperyment obejmuje 20 fizycznych osad w 20 prowincjach i 5 państw
referencyjnych. Uczniowie współdzielą model TD-FALCON na CUDA. Każdy otrzymuje
własną obserwację, legalne opcje oraz lokalną zmianę dobrobytu. Politykę
początkową, ograniczenie do 8192 kategorii i schemat kompaktowej projekcji
zaczerpnięto z [potwierdzonego treningu jednej osady](07-pelna-decyzja.md).
Trening MARL używa zwykłej nagrody `SettlementReward`, bez dodatkowego
potencjału produkcji z wcześniejszego programu nauki.

## Wspólna tura i granice kontroli

Wszyscy wybierają na podstawie wspólnego otwarcia. Odczyty prognozy Rust
pozostają wewnątrz tej samej tury. Jedno wywołanie kroku świata zatwierdza
pakiety wszystkich aktorów. Dopiero wtedy runner aktualizuje wagi w kolejności
roli i rosnącego ID. Kolejne dobrowolne akcje w SARSA są rzeczywistymi wyborami
tej samej osady. Horyzont śladów wynosi 20 tur, γ środowiska 0,99,
λ środowiska 0,98, a γ i λ wewnątrz pakietu wynoszą 1. Losowanie eksploracji
ε=0,02 ma osobny generator dla każdego epizodu, osady i okresu kontroli.
Liczby faktycznych wyborów i eksploracji zapisuje `per_actor` w metrykach
checkpointu. Historyczne liczniki wyborów importowanego modelu dotyczą jego
wcześniejszej polityki eksploracji.

Przypisanie kontrolera podąża za fizyczną osadą. Przy zmianie właściciela
końcowa nagroda starego okresu korzysta tylko z porównywalnego składnika
populacyjnego. Jego ostatnie przejście jest terminalne. Nowy okres dostaje
nowy generator, pustą historię i puste ślady. Naturalny koniec epizodu również
zamyka ślady. Limit techniczny używa zachowania SARSA na granicy rolloutu
i w razie wymuszonej akcji może wymagać dodatkowego wspólnego kroku zamykającego.
Pełne ramiona porównawcze obejmują 100 tur. Obsługiwany zapis treningu wypada
po zakończeniu epizodu, gdy nie ma już trajektorii do przeniesienia.
Pula kategorii jest wspólna. Zapełnienie blokuje przyjęcie nowych kategorii,
zachowując możliwość aktualizacji dopasowanych. Indeksy kategorii są stabilne.

Na kontrolowanej mapie w turze 0 osada 0 wyczyściła oferty i dostała
+0,060370432, a osada 1 zakończyła pakiet i dostała −0,025929825. Test sprawdził
każdą z nagród w aktualizacji właściwej osady. W turze 4 osada 1 zakończyła
pakiet pod rządami państwa 1 i otrzymała −0,000666667 z zerowym bootstrapem.
W turze 5 pod rządami państwa 0 wyczyściła oferty w nowym okresie.
Odwrócenie faktycznej kolejności wywołań aktorów oraz enumeracji rozstrzygnięć
dało te same pakiety, wyniki i wagi. Krótki trening dwóch osad, wznowiony
w osobnym procesie, odtworzył bajt w bajt oba checkpointy i obydwa dzienniki
decyzji i aktualizacji. Raporty kontrolne znajdują się w
`target/flat-marl-final/isolation.json` i `target/flat-marl-final/restart.json`.

## Procedura odtworzenia

[Protokół](../../scenarios/experiments/flat-marl-protocol.json) określa dwa
warianty uczące, dwa walidacyjne, trzy testowe, role oraz regułę wyboru.
Na walidacji porównujemy końcowy dobrobyt tej samej fizycznej osady
względem przebiegu referencyjnego. Z dwóch kolejnych checkpointów wybieramy
najwyższą średnią różnicę w 40 parach, następnie najwyższą minimalną różnicę,
następnie późniejszy checkpoint. W teście nie wykonujemy aktualizacji ani
losowań eksploracyjnych. Ewaluator weryfikuje pełną serializację modeli przed
i po epizodzie. Dwa ramiona mieszane przypisują wybraną politykę kolejno do
parzystych i nieparzystych ID. Mecze z poprzednim checkpointem także mają
zamianę stron. Osobne ramię daje źródłowy model jednej osady osadzie 0.

W PowerShell, w worktree `.local/srl`, przy dostępnej instalacji CUDA PyTorch:

~~~powershell
cargo build --release --locked --bin simulation_bridge
$env:SIMULATION_BRIDGE = (Resolve-Path target/release/simulation_bridge.exe).Path
$py = (Resolve-Path ../mgs-gpu-venv/Scripts/python.exe).Path
& $py -m ml_brain.scripts.continental_protocol target/economic-protocol
& $py -m unittest -v ml_brain.tests.test_marl_isolation ml_brain.tests.test_frozen_production
& $py -m ml_brain.scripts.batch marl target/repeat-2 --learners 2 --episodes 1
& $py -m ml_brain.scripts.batch marl target/repeat-5 --learners 5 --episodes 1
& $py -m ml_brain.scripts.batch marl target/repeat-20 --learners 20 --episodes 1
& $py -m ml_brain.scripts.batch marl target/repeat-20 --learners 20 --episodes 2
& $py -m ml_brain.scripts.flat_marl_benchmark target/repeat-20 target/repeat-eval
& $py -m ml_brain.scripts.marl_outcomes target/repeat-eval
~~~

`--ids 0,3,7` wskazuje konkretne uczące się osady. Dotychczasowy trening jednej
osady zachowuje swoją ścieżkę CLI. Budżet HRL należy wyrównywać w turach
świata i faktycznych dobrowolnych wyborach, z osobnym rozliczeniem kosztu
inicjalizacji źródłowym checkpointem. Pojedynczy przebieg testowy mierzy
skutki na ustalonym stanie początkowym; 20 osad na jednej mapie oddziałuje
ze sobą. Rozrzut między nimi nie stanowi 20 niezależnych powtórzeń statystycznych.

## Pomiary treningowe

| Osady | Epizod | Tury | Decyzje z wymuszonymi | Dobrowolne / aktualizacje | Czas [s] | Krok Rust [s] | Korekty SARSA [s] | RAM procesu [MiB] | VRAM alokowane [MiB] | Kategorie | Checkpoint [B] |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 2 | 1 | 100 | 3162 | 2092 | 63.2 | 4.83 | 35.79 | 1085.8 | 9.77 | 249 | 129533 |
| 5 | 1 | 100 | 8604 | 5208 | 148.6 | 4.84 | 103.17 | 1131.3 | 9.77 | 266 | 137685 |
| 20 | 1 | 100 | 35092 | 24438 | 564.4 | 5.46 | 414.40 | 1309.3 | 9.91 | 430 | 218203 |
| 20 | 2 | 100 | 51744 | 29835 | 688.6 | 4.96 | 488.10 | 1395.1 | 9.89 | 486 | 245635 |

Wszystkie przebiegi miały zero wymian i odmów przyjęcia kategorii. RAM to szczyt zbioru roboczego procesu Python. VRAM to szczyt alokacji tensora wg PyTorch; rezerwa alokatora wynosiła 24 MiB. Czas Rust obejmuje wspólny krok wraz z mostkiem. Korekty SARSA i krok Rust stanowią część łącznego czasu. Dwa epizody docelowe obejmują 200 tur świata i 54 273 dobrowolne decyzje. Pilotaże i importowany checkpoint mają osobne budżety. Metryki każdej osady zawiera training-actors.csv.

## Wynik testowy

Obydwa checkpointy uzyskały na walidacji taką samą średnią przewagę 1,45623 × 10⁻⁷ i takie samo minimum 0. Zgodnie z protokołem wybrano późniejszy cp-2. SHA-256 zamrożonego modelu wynosi a7c45c1ca73bfe7a52cb87c8abeaff131014fd2673c93831d1c6a66e6e3f8736.

Każdy wiersz dotyczy 20 fizycznych osad z zamrożoną polityką, porównanych z tymi samymi osadami referencyjnymi. Niedobory zsumowano w osadoturach.

| Wariant | Średnia Δ | Mediana Δ | Min Δ | Maks Δ | Niedobory drewna / chleba | Ludność końcowa | Drewno wyprodukowane | Odrzucenia / decyzje zastępcze |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| test-1 | 1.520727e-07 | 1.6540299e-07 | 0 | 2.296032e-07 | 1802 / 1800 | 1291 | 0 | 1980 / 0 |
| test-2 | 1.574614e-07 | 1.6540299e-07 | 0 | 1.7197422e-07 | 1801 / 1801 | 1299 | 0 | 1980 / 0 |
| test-3 | 1.5065382e-07 | 1.6540299e-07 | 0 | 2.0122567e-07 | 1801 / 1800 | 1292 | 0 | 1980 / 0 |

W składach mieszanych mediana Δ wśród osad uczonych wynosiła około +1,65 × 10⁻⁷; u bezpośrednio sąsiadujących referencyjnych Δ wyniosła 0 w obu ustawieniach na wszystkich mapach. Po zamianie miejsc cp-1 i cp-2 wyniki dobrobytu tych samych fizycznych osad były jednakowe. W 24 epizodach testowych nie doszło do przejęć. Osobny test integracyjny wykonuje rzeczywiste przejęcie.

Diagnostyka test-1 porównuje osadę 0 przy identycznej obsadzie jej otoczenia. W pierwszej turze cp-2 wyczyścił oferty i zlecił dwie piekarnie; Rust przyjął wszystkie trzy polecenia. Model źródłowy wybrał obóz drwali. Po dziewiątej turze dobrobyt po raz pierwszy był niższy (0,465505 wobec 0,576099), a końcowa różnica wyniosła −0,215337. To porównanie całych polityk. W ramieniu z 20 modelami wszystkie 1980 odrzuceń na test-1 miało przyczynę conflict z wcześniejszym poleceniem w pakiecie.

Surowe ślady, porównania 480 wyników fizycznych osad i podział na okresy kontroli są w target/flat-marl-final. settlements.csv zawiera różnice względem sparowanej osady referencyjnej, groups.csv podaje medianę, rozrzut i najgorsze ID dla każdego ramienia. mixed-neighbours.json wydziela graniczących referencyjnych sąsiadów. first-loss.json zawiera polecenia i rozstrzygnięcia pierwszego rozbieżnego pakietu i pierwszej straty dobrobytu. Porównanie zamrożonych wag oraz 346 testów zakończyło się pomyślnie.

Archiwum target/flat-marl-delivery/flat-marl-benchmark.zip zawiera model początkowy, checkpointy, ślady, scenariusze i manifest skrótów. Aby odtworzyć źródła, użyj rewizji z manifest.json i rozpakuj source-overlay.zip do korzenia tej rewizji. Aby ponownie ocenić dostarczone wagi, uruchom poniższe polecenia z katalogu worktree.

~~~powershell
& $py -m ml_brain.scripts.flat_marl_benchmark target/flat-marl-20 target/fresh-evaluation
& $py -m ml_brain.scripts.marl_budget target/fresh-evaluation target/flat-marl-2 target/flat-marl-5 target/flat-marl-20
& $py -m ml_brain.scripts.marl_outcomes target/fresh-evaluation
~~~
