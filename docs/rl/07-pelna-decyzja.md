# Pełna decyzja gospodarcza jednej osady

Parametry oraz dane porównawcze opisuje [protokół oceny](06-protokol.md).
Na walidacji zamrożony model osiągnął 0,432488423 dobrobytu i 495 000 drewna
zarówno po zmianie zapasu, jak i po przeniesieniu osady. Na obu mapach
obóz był aktywny po pierwszej turze i produkował od drugiej.

## Co dało się przenieść między osadami

W dotychczasowym economic_v2 najlepsze pole na train-0 i najlepsze pole na
validation-4 miały dopasowanie stanu 1,000 i akcji 0,98527.
Przy dotychczasowym progu akcji 0,999 wzorzec nie przechodził między mapami.
W walidacji obsady obniżenie progu stanu z 0,999 do 0,97 przy stałym
progu akcji 0,999 dało ten sam wybór 50 osób po ośmiu epizodach. Obniżenie
progu akcji do 0,98 połączyło wszystkie sześć poziomów obsady. Wartość Q
każdego wyniosła 0,5367331925, a reguła remisu wybrała zero. Rust przyjął
polecenie, produkcja pozostała zerowa.

Pierwszy dwuepizodowy pilotaż pełnej decyzji (progi 0,97 i 0,999) nie dostarczył
przykładu skutecznej sekwencji. Na validation-0 w pierwszej turze model wybrał
kuźnię (Q 0,555201), wyceniając obóz na 0,5. Rust przyjął budowę.
Cztery epizody z eksploracją ukierunkowaną na sekwencje produkcyjne nauczyły
model wybrać obóz w pierwszej decyzji, lecz z pełnym wektorem model ponawiał
budowę w tym samym pakiecie. Na validation-0 ukończył z dobrobytem 0,213999
i zerową produkcją. Ślady z opcjami, Q, decyzjami i wynikami Rust są w
`target/economic-.97-.999/full-2-validation-0.json` oraz
`target/economic-guided/full-4-validation-0.json`.

Wybrany wariant używa jawnej projekcji obserwacji dla tego eksperymentu.
Zachowuje etap decyzji, informację o wcześniejszym poleceniu w pakiecie,
projektach, gotowych budynkach i obsadzie. Kod opcji zachowuje jej rodzaj,
względną produktywność pola i względną wielkość ilościowego wyboru.
Produktywność pochodzi z istniejącego opisu legalnego pola. Współrzędne
i numer pola nie wchodzą do wektora. Dla tej reprezentacji Q najlepszego
pola na obydwu walidacjach wyniosło 0,641093. Po odwróceniu menu model wybrał
to samo fizyczne pole. Jest to test przenoszenia wskazanej cechy, a nie
eksperyment z automatycznym odkrywaniem cech priorytetu magazynowego.

## Trening i odtworzenie

Na RTX 4070 Ti SUPER wybrana linia treningowa wykonała 8 dwuturowych epizodów
obsady i 4 epizody pełnej decyzji po 14 tur. Czas mierzony wewnątrz epizodów
wyniósł odpowiednio 3,138 i 8,118 s (bez walidacji, uruchomienia interpretera
i zapisu). Szczyt alokacji tensora wg PyTorch wyniósł 161 280 bajtów.
Pomiar dotyczy alokatora PyTorch i nie obejmuje kontekstu sterownika.
Pula końcowa wyniosła 12/8192, liczba wymian i odmów przyjęcia 0.
Checkpoint zajmuje 13 872 bajty. Oprócz wybranych 12 epizodów wykonano
30 epizodów porównawczych oraz powtórzenie czwartego epizodu po wznowieniu.

W pierwszym etapie model wybiera obsadę gotowego obozu i uczy się z wyniku
produkcji zarejestrowanego w Rust. Na walidacji tego etapu dobierana przez
model jest liczba osób. W drugim etapie SARSA(λ) działa przez zwykły
interfejs sekwencyjny. Podczas eksploracji próbkujemy całe sekwencje
budowa–obsada. Sygnał treningowy to zmiana dobrobytu z dodatkową różnicą
potencjału produkcji, γ=0,99, λ środowiskowe 0,98, horyzont 20 tur. W teście
wszystkie dobrowolne decyzje osady wybiera zamrożony model przez argmax Q.

Z katalogu worktree w PowerShell, po zbudowaniu mostka i przy dostępnym
interpreterze z PyTorch CUDA (poniżej interpreter użyty do pomiaru):

~~~powershell
cargo build --release --locked --bin simulation_bridge
$env:SIMULATION_BRIDGE = (Resolve-Path target/release/simulation_bridge.exe).Path
$py = (Resolve-Path ../mgs-gpu-venv/Scripts/python.exe).Path
& $py -m ml_brain.scripts.continental_protocol target/economic-protocol --audit
$r = 'target/economic-reproduction'
& $py -m ml_brain.scripts.economic_curriculum $r staff --episodes 8 --rho .97 --compact
& $py -m ml_brain.scripts.economic_curriculum $r full --episodes 4 --rho .97 --compact --guided --source "$r/staff-cp-8.json"
& $py -m ml_brain.scripts.economic_curriculum target/economic-reproduction-resume full --episodes 4 --rho .97 --compact --guided --source "$r/full-cp-3.json"
$schema = (Get-Content "$r/full-4-validation-0.json" -Raw | ConvertFrom-Json).schema
$v = 'target/economic-protocol/scenarios'
& $py -m ml_brain.scripts.economic_site_order "$r/full-cp-4.json" "$v/validation-0.toml" "$v/validation-4.toml"
& $py -m ml_brain.scripts.economic_holdout "$r/full-cp-4.json" scenarios/experiments/td-falcon-continental.json $schema "$r/holdout" "$v/test-1.toml" "$v/test-2.toml" "$v/test-3.toml"
& $py -m unittest discover -s ml_brain/tests
~~~

Wybrany plik to `target/economic-compact/full-cp-4.json`. Skrót SHA-256
zapisany przed testem w `target/economic-compact/selection.json` wynosi
`069ff16d8f4ce8ad3fe5665ae8dab2c829d3328bff8471564aa114a0b1306d41`.
Wznowienie od checkpointu 3 odtworzyło plik checkpointu 4 bajt w bajt.

## Wyniki na odłożonych wariantach

Każde ramię obejmuje 100 zakończonych tur. Porównano skróty otwarcia oraz
seedy z audytem protokołu. Serializacja zamrożonego modelu przed i po
ewaluacji była identyczna. Wszystkie trzy polityki kontrolne i model miały
po zero odrzuconych poleceń i decyzji zastępczych.

| Wariant | Dobrobyt modelu | Bezczynność | Heurystyka | Obóz + obsada | Drewno modelu | Tury z dowolnym niedoborem | Tury z niedoborem drewna |
|---|---:|---:|---:|---:|---:|---:|---:|
| test-1 | 0,432488423 | 0,217151515 | 0,217151286 | 0,432488423 | 495 000 | 90 | 0 |
| test-2 | 0,432489239 | 0,220022030 | 0,220021858 | 0,432489239 | 495 000 | 91 | 0 |
| test-3 | 0,379967470 | 0,217581560 | 0,217581359 | 0,379967470 | 123 750 | 90 | 86 |

W każdym wariancie model wybrał produktywne pole i wydał polecenie budowy
w stanie początkowym. Po turze 1 obóz był aktywny. Po turze 2 pracowało
w nim 50 osób i odnotowano pierwszą produkcję drewna. Na test-3 dostępne
pole miało produktywność 0,25. Pełne ślady dla wszystkich czterech ramion
są w katalogach `target/economic-test-1`, `target/economic-test-2` i
`target/economic-test-3`. Zestaw testów Pythona przeszedł 340/340.
