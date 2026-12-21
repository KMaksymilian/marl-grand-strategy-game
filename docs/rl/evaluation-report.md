# EVAL-01 — raport realizacji

Gałąź `feature/td-falcon-marl`, punkt wyjścia `e2a8cd5`. Wyniki E1–E6 dotyczą prób rozwojowych.
Stan odbioru US-07 opisuje sekcja E7. Zobacz też [plan prac i kolejność czytania](plan-prac.md).

## E0: protokół i weryfikacja

Przed oceną zamrożono [protokół](protocol.md) i [konfigurację](evaluation-config.json).
Referencja 20/5/100 bez zmian; osobny profil 500 tur ma własne mapy treningowe,
kalibracyjne, walidacyjne i 20 nowych map testowych. Rust V3 zweryfikował 39
otwarć; 6 kandydatów odrzucono z powodu pozycji stolicy. W E0 na mapach testowych
wykonano wyłącznie inicjalizację. Niezależny reviewer odtworzył zgodność z
archiwalnymi manifestami oraz wykrył lukę walidatora horyzontu/seedów; PM
naprawił ją (14/14 testów).

## Punkt wyjścia

- `cargo build --release -p simulation_core --bin simulation_bridge`: OK.
- `python -m unittest discover -s ml_brain/tests -p 'test_td*.py'`: 26/26 OK.
- `python -m ml_brain.scripts.verify_td --bridge target/release/simulation_bridge.exe`: OK.
- `python -m ml_brain.reference_art.compare` w istniejącym środowisku artlib: OK, indeksy 0/1/2/0/3, Q 0.5/0.2/0.8/0.6/0.5; SARSA 0.474, Q-learning 0.531.
- `cargo fmt --all -- --check`: OK na kodzie wyjściowym.

Windows 11, Python 3.12.16, NumPy 2.2.6, Rust/Cargo 1.96.1, 32 logiczne CPU.
Linux niezweryfikowany: `wsl --list --quiet` zwraca `Wsl/E_ACCESSDENIED`.

Z archiwum `.ai/runs/td/final/test.json` ponownie obliczono: 192 partie,
960 wystąpień państw, 12 z dodatnią produkcją, 13 z transakcją, 0 końcowych
budynków, 0 sukcesów. W historycznych trzech grach:

| Polityka | Construct | Anulowanie własnej nowej budowy | Ostatnia tura r > 0 | Produkcja | Zerowa r, t21–100 |
|---|---:|---:|---:|---:|---:|
| Random | 798 | 286 | 17 | 0 | 400 |
| Solo | 904 | 261 | 17 | 0 | 400 |
| Self-play | 1076 | 407 | 16 | 0 | 400 |

## Kalibracja rozwojowa profilu 500 tur

Mapa kalibracyjna 3012, świat 4927696873665692530, seed polityki
9670840406810506071. Po 2500 decyzji na partię. Obie strategie: 5/5
przetrwało, brak sukcesów, produkcja/handel = 0, końcowa populacja/P0 = 0.49.

| Polityka | Śr. G | Śr. N | Śr. P | Śr. r | Krytyczny deficyt | Ostatnia r > 0 | Odsetek r = 0 | Czas |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Pass | 0.980260 | 0.020365 | 0.504667 | 0.012322 | 98.00% | 11 | 97.8% | 32.83 s |
| Random faction-v2 | 0.972157 | 0.026558 | 0.466923 | 0.014594 | 97.36% | 16 | 97.2% | 34.18 s |

Random: 21 110 komend, 56 odrzuconych, 4076 budów, 862 anulowania własnej
nowej budowy (21,15%). Artefakty lokalne `.ai/runs/eval-01/calibration/`,
odtworzenie w istniejącym checkout: `.venv/Scripts/python.exe .ai/runs/eval-01/calibration/run.py pass` oraz `random`.
Jedna mapa nie stanowi dowodu przewagi ani zaliczenia US-07.

## E1: osiągalność, generator i sygnał nagrody

Mapa treningowa 2114, świat 2026, seed polityki 99, horyzont 100.
Średnie po pięciu państwach każdej partii (nie niezależne replikacje):

| Polityka | N | Populacja/P0 | Krytyczny deficyt | r | Produkcja drewna | Produkcja chleba |
|---|---:|---:|---:|---:|---:|---:|
| Pass | 0.101823 | 0.650 | 0.900 | 0.06161 | 0 | 0 |
| Random faction-v2 | 0.120964 | 0.522 | 0.884 | 0.06777 | 0 | 0 |
| Deterministyczna gospodarka | 0.252116 | 1.5845 | 0.912 | 0.347880 | 5358700 | 0 |
| Random faction-economy-v1 | 0.119767 | 0.507 | 0.896 | 0.085536 | 406800 | 0 |

Guarded Random nie anulował nowej budowy i ukończył 38 projektów, lecz 352/400
nagród po 20. turze wyniosło zero. Zwykła deterministyczna gospodarka ukończyła
69 projektów, nie miała odrzuceń i zachowała dodatni r do końca, ale nie produkowała
chleba. Wyniki nie przemawiają za samą ochroną przed anulowaniem jako rozwiązaniem.

Dowód osiągalności: osada 18, pozostałe osady wykonują pass. Sondy otwarcia wykazały
co najwyżej trzy produktywne pola na osadę. W turze 1 zbudowano logging camp
(14,18), sawmill (13,19) i plantation (15,17). Tura 2: drewno 4000 i zboże 1566;
t4: deski 4000. W t5 rozebrano tartak i na tym polu rozpoczęto kamieniarza;
t8: bloki kamienne 2000, t9: rozebrano kamieniarza i zbudowano piekarnię.
Chleb początkowy wyczerpał się w t11, t12 wyprodukowano 5000 chleba. 84 polecenia,
0 odrzuceń, 5 ukończonych budów, 396000 drewna i 200600 chleba wyprodukowanych.
Od t12 do t100 zapas końcowy chleba nie był zerowy. W t100 populacja 340 (start 100),
produkcja drewna 4000 i chleba 2000; konsumpcja drewna 3400/3400 oraz chleba
1710/3400. Częściowa odnawialna produkcja nie oznacza zaspokojenia całego popytu.
To świadek zależny od mapy i wcześniej sondowanych lokalizacji, nie polityka ogólna.

Surowe ślady `.ai/runs/eval-01/E1/diagnostic-2114/`; odtwarzanie przez
`ml_brain/scripts/eval_economy.py`. Reguły symulacji nie zostały zmienione.

Weryfikacja niezależna: 880 legalnych pól w sondzie, tylko 29 z dodatnią
produktywnością (3,3%). Wszystkich 77 niepustych pakietów świadka dla osady 18
nie było w propozycjach `faction-v2`; pokrycie 423/500 decyzji państw wynika
głównie z pozostałych państw wykonujących pass. To bariera przestrzeni akcji,
nie brak możliwości rozwoju w Rust.

## E2: infrastruktura eksperymentalna i testy

- Oddzielny horyzont i weryfikacja rozmiaru otwarcia, zachowany domyślny 20/5/100.
- Harmonogram map, osobne strumienie RNG, fingerprint wejść, rygorystyczne
  wznowienie. Osobny przenośny eksport wyłącznie do zamrożonej oceny; odbiorca
  musi zbudować binarkę z identyfikowanych źródeł (skrót źródeł nie uwierzytelnia
  dowolnej binarki). Walidacja konfiguracji modelu, a nie tylko deklaracji Settings.
- Journal per gra z kluczem treści, atomowe zapisy i wznowienie, CSV i JSON,
  deduplikacja niezależnych od wariantu nagrody baz. Telemetria strat, produkcji,
  zapotrzebowania i wolumenu per dobro. Rust raportuje wykonanie na rynku gospodarza
  raz, bez ponownego zliczania dostawy zwrotnej nadawcy. Bootstrap losuje wspólne
  bloki map i seedów treningu, nie pojedyncze tury.
- Niezależny reviewer wykrył ucięcie kandydata gospodarczego przez budżet oraz
  niespójny embedded model config. Oba przypadki poprawiono i dodano regresje.
- CPU10: rzeczywisty zapisany model, zamrożona ocena 100 tur / 500 decyzji,
  hash `857b147ffaff4536bc7d7dc77884744f628a60ce979109f3c1f0efe9cfcce441`.
- Trzy partie heurystyki po 500 tur: identyczna kanoniczna projekcja obserwacji
  V3 i metryk bez czasów, hash `8ba81fb7e3d26bbfd0c02a60bd592bbc296376bbf1b0c26ce78e354e57b52c48`.
  Nie jest to pełny stan wewnętrzny silnika (m.in. RNG); NFR-04 spełniony częściowo.
- `cargo fmt --all -- --check`, `cargo clippy --all-targets --all-features -- -D warnings`,
  `cargo test --workspace --all-features`: wszystkie exit 0 po zmianie telemetrii.
  Logi `.ai/runs/eval-01/regression/`. Regresja `test_td*.py`: 37/37 po poprawkach.
- Pełne odkrywanie testów Python w tym momencie: 246 wykonanych, 2 pominięte,
  exit 0. Zob. `regression/python-tests.log`.

Rzeczywista macierz rozwojowa E2c: 2 treningi, 2 walidacje kalibracyjne i
11 unikalnych meczów porównawczych (16 logicznych komórek, 55 fizycznych
wierszy państwo–gra) na mapie 2119, jedna rotacja. 69,47 s; identyczne wznowienie
1,76 s, wszystkie 13 SHA artefaktów gier bez zmian, bez ponownych symulacji.
Świat 12777516253440771663, polityka 6521824679888845795.

| Polityka | N | Pop/P0 | Krytyczny deficyt | r |
|---|---:|---:|---:|---:|
| Trained | .09099 | .49 | .925 | .05782 |
| Random | .09610 | .49 | .91 | .05865 |
| Pass | .10182 | .65 | .90 | .06161 |
| Before | .07948 | .49 | .94 | .05206 |
| Economic reference | .06079 | .49 | .96 | .04663 |
| Cross | .09028 | .49 | .925 | .05761 |

Zero sukcesów. Sparowane N: trained−Random −.00511, trained−Pass −.01083,
trained−before +.01150. Małe liczebności nie pozwalają na wnioski o generalizacji.
Artefakty `.ai/runs/eval-01/E2c/dev100/`.

## E3: pierwszy trening rozwojowy

Profil `faction-economy-v1`, mapa treningowa 2114, seed modelu 1001,
100 decyzji (jeden epizod na wariant). Nie są to niezależne replikacje.

| Wariant | N | r | Nieznane pary | Kategorie | Śr. Q | Śr. bezwzględny błąd TD |
|---|---:|---:|---:|---:|---:|---:|
| Bazowy | .122623 | .070699 | 78.93% | 89 | .499979 | .02709 |
| Niższa vigilance .90/.95 | .131447 | .072252 | 46.25% | 62 | .499122 | .02613 |
| Bez aktualizacji | .106965 | .061466 | 100% | 0 | .5 | — |

Wyniki uczących się wariantów wskazują na znaczną fragmentację kategorii i Q
bliskie inicjalnemu poziomowi. Po pierwszym epizodzie brak podstaw do wnioskowania
o przewadze. Nie rozwiązano pełnego R1: brakujących równań z publikacji nie
udało się zweryfikować ponownie, zachowana jawna luka w [science.md](science.md).
Artefakty `.ai/runs/eval-01/E3/dev100/`.

Zamrożona walidacja E3: mapa 2119, rotacja 0, świat 5390471222908606890,
polityka 14685757085824038974. Całość 83,15 s.

| Wariant | G | N | Final P | Pop/P0 | Krytyczny deficyt | r | Produkcja |
|---|---:|---:|---:|---:|---:|---:|---:|
| Bazowy | .91605 | .10537 | .46458 | .5575 | .90 | .06217 | 0 |
| Niższa vigilance | .77942 | .11857 | .40833 | .49 | .89 | .06786 | 1875 |
| Bez aktualizacji / początkowy | .88963 | .09467 | .44167 | .53 | .91 | .05621 | 0 |

Wszyscy przeżyli, zero sukcesów i transakcji. Wybrano niższą vigilance
(checkpoint 1, SHA-256 `694fbc66906eb999b02355483b9eb615637efb100696b501d0376ff05c8674ea`).
Różnica N względem początkowego +.023903 < prerejestrowane +.05. Spadek populacji
−.04 mieści się w zabezpieczeniu −.05. Jedna mapa, jeden seed, jedna rotacja:
wynik rozwojowy, nie dowód skuteczności. Pamięć tablic wag: bazowy 572448 B,
niższa vigilance 398784 B, bez aktualizacji 0 B. Średni czas generacji 18.34 / 17.86 /
18.43 ms, decyzji 1.688 / 1.618 / 1.039 ms (zależny od obciążenia).

Dodatkowa ablacja (ten sam budżet, seed i mapa, zamrożona walidacja):

| Wariant | N train | N val | r val | Nieznane pary train / val | Kategorie |
|---|---:|---:|---:|---:|---:|
| Wolniejszy spadek ε | .122623 | .105368 | .062172 | .782 / .696 | 82 |
| Pięciu kandydatów | .203172 | .111902 | .063825 | .636 / .965 | 78 |
| Q początkowe .1 | .122623 | .112063 | .067821 | .778 / .809 | 89 |

Wariant pięciu kandydatów w treningu wyprodukował Wood=817000, Grain=74900,
Planks=24962, Bread=0; w walidacji produkcja=0. Niższe Q=.1 miało identyczne
100 wartości nagrody w treningu jak bazowy i mniejszy średni |TD| (.00830
zamiast .02709); nie jest to dowód lepszego działania. Wszystkie warianty:
brak sukcesów. Czas dodatkowej serii 118.12 s. Ścieżka
`.ai/runs/eval-01/E3/dev100-extra/`.

Oddzielny trening 500 tur, mapa 3006, seed 1001, wyjściowe parametry:
N=.024943, r=.0143655, 487/500 zerowych nagród (ostatnia dodatnia t13),
448 kategorii, 2617/4132 nieznanych par (63.33%), Q=.499582,
średnie |TD|=.025052, 2.88 MB tablic wag, 2.26 MB checkpointu. Czas 70.87 s.
SHA-256 `3eb615611e029e91db8cd203471994c500aa4caba3eaf0e8d23f63655ab64fb2`.
Optymistyczne nieznane pary utrzymują maksimum Q bliskie .5 mimo zerowej nagrody.

Walidacja 500 tur na 3014 (świat 2523588026807122803, polityka
14827862821220276106, miejsce 0) dała N=.019408 po treningu i .016545
przed treningiem. Różnica +.002863 nie osiągnęła minimum .05. Średnia
nagroda spadła z .014253 do .011960. Obie polityki zachowały 49% populacji.
Udział krytycznych niedoborów wyniósł odpowiednio 98.4% i 98.8%.
Model wyprodukował 0 jednostek, początkowy 27000. Brak sukcesów i transakcji.
Cała seria trwała 230.46 s. Wyniki w lokalnym katalogu E3/dev500.

W późniejszej wersji skryptu strojenia uzupełniono metadane sprzętu,
środowiska i kodu, wznawianie oraz CSV. Test 300 tur świata na faction-v2
zajął 30.48 s. Ponowne wywołanie zajęło 1.35 s i zachowało czasy modyfikacji
wszystkich trzech artefaktów. Wcześniejsze wyniki wersji 1 zachowano oddzielnie.
Nie da się ich wznowić zmienionym kodem bez naruszenia kontroli zgodności.

## E4. Zespoły pięciu agentów

Dwa niezależne treningi po 100 tur na 2114. Każdy model podejmował własne
decyzje i uczył się wyłącznie ze swoich przejść. Każdy z pięciu modeli dostał
100 aktualizacji. Dla seeda 1001 powstało 79, 89, 93, 88 i 90 kategorii,
dla 1002 odpowiednio 94, 93, 96, 88 i 87. Średnie N w treningu zespołów
wyniosły .136506 i .138894. W treningu solo uzyskano .122623 i .091624.

W czterech grach walidacyjnych na 2119 checkpoint 1 był jedynym kandydatem.
W porównaniu rozwojowym ponownie wykorzystano mapę walidacyjną z odrębnymi
strumieniami oceny. Wykonano 10 unikalnych gier, które reprezentują 12
logicznych komórek. Wszystkie państwa przetrwały, żadne nie osiągnęło
sukcesu. Wolumen handlu wyniósł zero.

| Obsada | Obserwowane miejsca | Średnie N | Średnia r | Populacja/P0 | Deficyt |
|---|---:|---:|---:|---:|---:|
| Pełny self-play | 10 | .110936 | .068311 | .512 | .901 |
| Cross-play zespołów | 6 | .115360 | .065044 | .500 | .892 |
| Solo z czterema Random | 2 | .087863 | .050643 | .490 | .940 |
| Cross-play dwóch solo | 2 | .082501 | .053400 | .490 | .945 |
| Random | 5 | .157700 | .167161 | .520 | .896 |
| Heurystyka gospodarcza | 5 | .187109 | .238424 | 1.284 | .924 |

Reviewer sprawdził identyfikatory wszystkich pięciu modeli i rozdzielił
kontrasty pełnej obsady od kontrastów modelu 0. Po odtworzeniu z dziennika
różnica średniego N całej obsady wobec Random wyniosła −.046764, przedział
bootstrap 95% [−.049381, −.044147]. Wobec heurystyki −.076173
[−.078790, −.073556]. Dla samego modelu 0 wobec solo z Random uzyskano
+.003178 [−.011832, +.018187]. Jedna mapa i jedna rotacja eliminują możliwość
oceny zmienności między mapami. Liczba miejsc nie jest liczebnością próby.
Pełna opcja runnera umożliwia oddzielne mecze każdego indeksu z czterema
Random. Nie włączono ich do tej sześciowariantowej serii.
Wyniki są w E4/dev100 i E4/reviewed-report.json.

## E5. Samodzielne osady

Każda osada otrzymuje własną obserwację V3, dostępne polecenia i zbiór
lokalnych pakietów, który obejmuje bezczynność. Nie wyliczamy iloczynu
wszystkich wyborów. Państwa nie wydają poleceń. Wszystkie osady przekazują
decyzje w jednym wspólnym żądaniu do Rust. Lokalna nagroda G/N/P używa
złota osady, własnych potrzeb oraz populacji względem otwarcia przypisania.
Po zmianie właściciela poprzednie przypisanie kończy się z zerową wypłatą,
a nowe otrzymuje własną pamięć i podstawę populacji. Wagi nie są współdzielone.

Pełny epizod na 2114 i zamrożona walidacja na 2119 obejmowały po 2000 decyzji
20 agentów. Zapisano 1386 kategorii. Po walidacji liczba i parametry pozostały
bez zmian. Poniższe wyniki N, r oraz deficytów są średnimi państw.
Produkcję i polecenia zsumowano po osadach.

| Przebieg | N | r | Populacja/P0 | Deficyt | Drewno | Chleb | Komendy / odrzucone |
|---|---:|---:|---:|---:|---:|---:|---:|
| Trening | .134657 | .173542 | .728 | .926 | 1335000 | 0 | 4824 / 0 |
| Walidacja | .090799 | .074245 | .573 | .912 | 158100 | 0 | 5783 / 0 |

Średnie lokalne N wyniosły .117626 oraz .088664. Obie gry zakończyły się
przeżyciem 5/5 i zerem sukcesów. Weryfikacja obejmowała różne decyzje osad
tego samego państwa, brak wpływu ukrytego stanu sąsiada, zmianę właściciela,
zapis, wznowienie oraz odrzucanie niekompletnego zapisu. Czas 33.88 s.
Checkpoint E5/final100 ma SHA-256
f1f59a5683301d39386b3ad57985c97564d2d775732dedcf7018c94da913305d.

## E6. Hierarchia państwo–osada

Pięć niezależnych modeli menedżera otrzymuje wyłącznie obserwację swojego
państwa. Osada dostaje cel i pozostały czas. Nie ma dodatkowych zasobów ani
poleceń. Cel obowiązuje pięć tur, kończy się wcześniej przy eliminacji lub
końcu epizodu. Zmiana właściciela kończy poprzednie przypisanie osady.
Dla rzeczywistej długości k menedżer uczy się jeden raz z celu
(1−γ) Σᵢ₌₀ᵏ⁻¹ γⁱ rᵢ + γᵏ max Q(s′,g′). Przy terminalu drugi składnik
znika, przy ucięciu technicznym pozostaje. Próg pokrycia wybranego dobra
wynosi .8 w co najmniej jednej turze odcinka. Sukces celu jest wskaźnikiem
diagnostycznym i nie zmienia wypłaty lokalnej ani długości odcinka.

Trening na 2114 obejmował 100 decyzji menedżerów oraz 2000 lokalnych.
Wynik N=.156717, r=.214416, populacja/P0=.8235. W pięciu ocenach na 2119
użyto tych samych zamrożonych wag lokalnych, ofert działań oraz RNG
(świat 15823185554609744358, polityka 5002724569312553779). Kolumna zmian
porównuje pierwsze decyzje 20 osad względem braku celu.

| Cel | N | r | Populacja/P0 | Deficyt | Osiągnięte / zadane | Zmiany |
|---|---:|---:|---:|---:|---:|---:|
| Brak | .104674 | .102841 | .6365 | .914 | — | 0 |
| Drewno | .093138 | .090518 | .5795 | .940 | 6/100 | 9 |
| Chleb | .101254 | .106976 | .5890 | .936 | 10/100 | 8 |
| Losowy | .082350 | .064120 | .5335 | .932 | 5/65 | 8 |
| Uczony | .104883 | .109110 | .6500 | .934 | 6/75 | 5 |

Uczony cel zmienił 5 decyzji na identycznym otwarciu. Różnica N względem
braku celu to +.000209, przy wzroście krytycznych niedoborów o 2 p.p.
Wszystkie osiągnięcia nastąpiły już w pierwszej turze odcinka. W żadnym
wariancie nie powstał chleb, więc osiągnięcia celu chleb wynikają z zapasów.
Przeżycie 5/5, sukces 0/5, handel zerowy. Ocena dotyczy jednej mapy i jednego
treningu. Osobny trening E5 bez menedżera wykorzystał inne wagi lokalne.

Powtórzenie E6 po naprawie walidacji kompletności checkpointu dało identyczne
bajtowo ślady, JSON wyników i CSV. Łączny czas 97.32 s. SHA-256 E6/final100
525d902b1e371a907a0f2dccbe67d3d9e9dfa7ac600df25533fc54f2d5966024.


## E7. Stan serii US-07

Według ostatniego sprawdzonego zapisu ukończono trzy treningi 500-tur na
mapie 3006 i pięć zamrożonych gier walidacyjnych na 3014. Każdy trening
obejmował pięć modeli po 500 decyzji. Średnie N po pięciu miejscach wyniosły

| Seed zespołu | N treningu | N walidacji | Populacja/P0 w walidacji |
|---|---:|---:|---:|
| 1001 | .021952 | .023291 | .490 |
| 1002 | .024411 | .023044 | .490 |
| 1003 | .020225 | .022683 | .490 |
| Random | — | .021354 | .490 |
| Heurystyka gospodarcza | — | .190079 | 1.286 |

Wszystkie przebiegi walidacyjne zakończyły się bez sukcesu gospodarczego.
Wybrano jedyny checkpoint każdego zespołu i utrwalono jego identyfikator przed
otwarciem testu. Skrót zamrożonego wyboru w katalogu US07 wynosi
`71a3d61f26c3532b944e5c8c1d684875a3cd772f1c17f52a1e29041c268e7b86`.

Test zatrzymał się po 13 ze 100 zaplanowanych gier. Na mapach 3017 i 3018
zapisano po pięć gier, na 3019 trzy. Te mapy zostały już użyte. Nie należy
ich wykorzystywać do strojenia ani zmieniać polityk w trakcie tej serii.
Nie wyliczono końcowej średniej ani przedziałów dla niepełnej macierzy.
US-07 i kompletność całej serii w NFR-09 pozostają otwarte. Instrukcję
wznowienia zawiera [plan prac](plan-prac.md).

W świeżym środowisku Python 3.12 na Windows z NumPy 2.2.6 pełne odkrywanie
testów z mostem Rust zakończyło się wynikiem 270/270 w 98.836 s przed
dodaniem dwóch testów CLI hierarchii. Oba dodatkowe testy przeszły osobno.
Linux pozostaje niesprawdzony. NFR-03 obejmuje też osobny pomiar pamięci B1.
NFR-04 wymaga dodatkowo pełnego stanu silnika. Testy polityk nie rozstrzygają
benchmarku B1 ani pełnego bilansu materiałów i waluty.
