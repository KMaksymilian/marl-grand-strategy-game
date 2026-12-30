# MARL Grand Strategy — przekazanie projektu po Batchu B

**Oceniony HEAD `fd88d1017100b58a95177ca9493b24e906ef5b00`.** Przejmujesz rolę technicznego i badawczego PM. Prowadź projekt po polsku. Celem jest powtarzalna symulacja, w której osady i państwa uczą się online przez Sequential TD-FALCON. Badamy przewagę nad prostymi botami i koszt zdobywania oraz używania wiedzy.

**Decyzja PM.** Przyjąć warunkowo infrastrukturę B. Następne prace to B.5A i B.5B równolegle. Odłożyć zwiększanie liczby epizodów i agentów do pomiaru kosztu i potwierdzenia, że wybrane działania mogą poprawić wynik. Przeczytaj [rejestr problemów i plan eksperymentów](PM-PROBLEMY.md).

## Jak zacząć

- Użytkownik zwykle prosi PM o plan, gotowe polecenia dla agentów i odbiór. Przy zleceniu wykonania stosuj AGENTS.md, zaplanuj zależności z agentem PM i rozdziel niezależne zadania. Jeden właściciel edycji każdego pliku. Zlecaj osobno review i weryfikację.
- Pracuj w istniejącym worktree. Nadrzędny katalog ma niezależne prace na `feature/td-falcon-marl`. Zachowaj lokalne zmiany. Push i merge tylko na wyraźne polecenie. Nie twórz drugiego worktree tej gałęzi.
- Sprawdź instrukcje modułów i dostępne przewodniki docs/ai. Dla relacji zacznij od ograniczonego Graphify. Graf nie znalazł BatchMetrics ani ModelRegistry, więc sprawdzaj źródła.

~~~powershell
Set-Location C:/Users/Admin/source/repos/marl-grand-strategy/.local/srl
git worktree list
git status -sb
git diff --stat
git diff --cached --stat
git log -8 --oneline
git diff --stat 0590269 fd88d10
git ls-remote --heads https://github.com/KMaksymilian/marl-grand-strategy-game.git 'refs/heads/feature/*falcon*' refs/heads/feature/sequential-rl-infrastructure
graphify query "BatchMetrics TDFalconLearner" --budget 180
~~~

Przed zapisaniem notatek lokalna gałąź `feature/sequential-rl-infrastructure` była czysta i o 7 commitów przed lokalną referencją origin. Publikacja B na GitHubie nie została potwierdzona. Ostatnio potwierdzona zdalna gałąź A to `feature/td-falcon-batch-a` na `0590269`. Przy innym HEAD sprawdź różnicę względem ocenionej wersji.

## Co już działa

| Zakres | Kod i dowód |
|---|---|
| Infrastruktura i model | Do `764728d` powstały trajektorie, TRAIN/EVAL, [dwie strategie TD](../../ml_brain/episodes/transitions.py), [model i checkpoint](../../ml_brain/algorithms/td_falcon/model.py). To adaptacja wyszukiwania po stanie i akcji. |
| Reprezentacja i nagroda | Do `dc34c69` powstały [Compact i Detailed](semantic.md), warunkowe domeny, maski i dyskretyzacja. [Scale(100)](td_falcon_scale_analysis.md) dotyczy osady. |
| Batch A | `0590269`. [Adapter](../../ml_brain/policies/td_online.py), kontrolery per aktor, aktualizacja po rozliczeniu tury, współdzielone obliczenia stanu w ART. [Pilot](online.md) jednej osady przez 100 tur dał 526 aktualizacji i 320 kategorii. |
| B0 | `d016249`. Kontrakty uczenia i ochrona własności modelu po timeout. Kolizje opisane, część nadal występuje. |
| B1–B8 | `f075b5f`, `fd88d10`. [Rejestr modeli](../../ml_brain/episodes/model_registry.py), [runner](../../ml_brain/scripts/batch.py), trwała eksploracja, zapis na granicy epizodu, wznowienie, zamrożona walidacja, raporty i konfigurowalny timeout. Pilot obejmuje jedną uczącą się osadę. |

**Odbiór lokalny.** Most zbudowany, 275/275 testów Python przeszło. Odczytano 50 rekordów TRAIN i 18 EVAL. Nie powtarzano pełnego długiego treningu ani pełnej suity Rust. [Test procesowy autora](batch_verify.md) porównał 20 × 3 tury, 10 + restart + 10 oraz 20 bez EVAL. Końcowe modele były bajtowo identyczne, po 401 aktualizacji i 372 kategorie.

**Wynik badawczy pozostaje otwarty.** Przy 50 × 25 turach osada zmienia zachowanie, ale wszystkie 18 ocen ma ten sam końcowy dobrobyt 0,0804023 i zwrot −0,0951495. TRAIN i EVAL zajęły łącznie 90 min 49 s bez powtórzeń i checkpointów. Model urósł do 9477 kategorii. Nie ma dowodu przewagi nad STOP, polityką losową ani heurystyką.

## Kontrakty, które trzeba zachować

- Rust rozstrzyga reguły, legalność i skutki. Python odpowiada za politykę, reprezentację, nagrody i trening. Każdy aktor korzysta z własnej obserwacji otwarcia tej samej tury.
- Stan obejmuje obserwację, uporządkowaną historię, dostępny budżet i kontekst rozpoczętego polecenia. Zachowuj duplikaty, cele i parametry. STOP kończy pakiet. Wymuszenia są w historii i replay. Ucz na dobrowolnych wyborach, w tym świadomym STOP. Wyklucz błędy i zastępstwa.
- Jedna nagroda na aktora po rozliczeniu tury. TURN_RETURN daje dobrowolnym wyborom wspólny zamrożony cel. ONE_STEP_TD jest porównaniem. Wewnątrz pakietu γ = 1, pomiędzy turami 0,99, terminal 0. Po ucięciu nie bootstrapuj z nowego świata.
- Cele liczy wyłącznie training_batch. max_q dekoduje Q do jednostek gry, Scale koduje gotowy cel przed learn. Bez cichego przycinania. Przy L = 100 surowe zero odpowiada q = 0,5.
- Oddziel trwały model od (rola, ID) i trajektorii (epizod, rola, ID, okres kontroli). EVAL nie zmienia wag, RNG ani epsilon treningowego. Oddziel TRAIN, walidację i końcowy TEST. Nie dobieraj konfiguracji na TEST.

## Kolejka zadań i zależności

| Priorytet | Zadanie i właściciel | Warunek odbioru |
|---|---|---|
| P0 B.5A | Agent wydajności. Runner, diagnostyka, potem rdzeń ART. | Porównanie tej samej pracy przed i po, identyczne wybory, Q i checkpoint, pełny czas callbacku i epizodu. Najpierw usuń powtarzane skany. |
| P0 B.5B | Agent symulacji. Osobny skrypt, scenariusze i testy. Bez edycji runnera i modelu. | Wspólny start dla STOP, polityki losowej, heurystyki i ręcznego planu. Wskaż łańcuch od wykonanego polecenia do zmiany mierzonego wyniku albo konkretną barierę. |
| P1 B.5C | Agent reprezentacji. Na początku analiza tylko do odczytu. | Wyjaśnij tworzenie nowych kategorii i kolizje projektów. Po B.5A i B.5B porównaj warianty na zamrożonych przykładach i scenariuszu z osiągalną poprawą. |
| C | Uzgodnić cel państwa, sprawdzić widoczność i granicę Scale, przygotować scenariusze i baseline'y obu ról. | Użytkownik zna konsekwencje wariantów nagrody. Testy bodźców, zakresów i działań podatkowych. Obecne unavailable nie jest wynikiem treningu państwa. |
| D | Najpierw jedna osada, potem jedno państwo przy ustalonych pozostałych politykach. | Niezależne treningi, wspólne warunki porównania, TURN_RETURN i ONE_STEP_TD, niewidziane scenariusze, koszt i niepewność. |
| E | Independent MARL po D. | Własny model i nagroda każdego aktora, brak wycieku, stabilność, partnerzy z innych treningów, skalowanie czasu i RAM. |
| F i opcjonalne G | Końcowy TEST i raport. Hierarchical TD-FALCON na końcu, jeśli starczy czasu. | Raportuj także porażki i koszt. Współdzielenie wag i alternatywne algorytmy pozostają osobnymi eksperymentami. |

## Jak zweryfikować bez powtarzania pilota

~~~powershell
cargo build --locked --bin simulation_bridge
$env:SIMULATION_BRIDGE = (Resolve-Path target/debug/simulation_bridge.exe).Path
python -m unittest discover -s ml_brain/tests -p "test_*.py"
python -m ml_brain.scripts.batch_verify target/pm-verify-new --episodes 20 --turns 3
~~~

Do nowej próby wybierz wolny katalog. [Instrukcja CLI](batch.md) i [konfiguracja pilota](https://github.com/KMaksymilian/marl-grand-strategy-game/blob/d75fd18/docs/rl/batch.json) opisują pozostałe operacje. Jeden proces zapisujący na katalog. Parametr --until wskazuje epizod docelowy, a --seconds to miękki limit. Resume obcina niezatwierdzone logi. Replay zapisuje do osobnego katalogu. Fine-tune resetuje eksplorację.

Lokalny `target/b0` jest ignorowany przez Git. Zachowaj `episodes.jsonl`, `cp-50/model.json`, manifest, konfigurację i `curves.html`. Nie uruchamiaj prób w tym samym katalogu. Na innym komputerze mogą być dostępne tylko [wyniki zapisane w repozytorium](batch_results.md). Wtedy zacznij od małej próby i wyraźnie oznacz brak oryginalnego modelu.

Przy odbiorze pytaj o SHA, zakres zmian, komendy, wyniki, pominięte testy i ograniczenia. Sam sprawdź diff i najważniejsze twierdzenia. Oddziel wynik testu, pomiar i hipotezę.
