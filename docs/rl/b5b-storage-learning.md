# Jeden priorytet magazynowy w TD-FALCON na CUDA

> Eksperyment historyczny na rewizji `d75fd18`. Aktualny trening opisuje [instrukcja batch](batch.md).

M0 Compact i M2 Contextual nie nauczyły się wybierać lepszego priorytetu
w nowych stanach. W podstawowym zestawie oba priorytety były legalne,
a M2 rozróżniał potrzeby osady i oba wektory akcji. Pierwszą utratę sygnału
w tym zestawie widać przy przypisaniu nagrody do decyzji przez `TURN_RETURN`.
W osobnej parze stanów, różniących się wyłącznie recepturą, rozróżnienie
znika już w encoderze.

## Odtworzenie

Uruchom w worktree `.local/srl` na bazie
`26e857159a45c6b23505e0feb5e983e1e0a86a38` z lokalnymi plikami tego eksperymentu.
Użyty interpreter zawiera PyTorch 2.12.0+cu130.

```powershell
..\mgs-gpu-venv\Scripts\python.exe -m ml_brain.scripts.b5b_storage_learning --seeds 42 43 44 --repeats 24 --credit turn_return
```

To historyczny pomiar. [Porównanie z SARSA(λ)](td-falcon-sarsa-lambda.md) opisuje nową metodę domyślną.

Wyniki są w `target/b5b-storage-learning.json`. Drugie wykonanie z inną
ścieżką wyjściową dało identyczny JSON. Pamięć ART wszystkich sześciu modeli
znajdowała się na `cuda:0`, NVIDIA GeForce RTX 4070 Ti SUPER, CUDA 13.0.
Testy magazynu Rust przeszły 3/3, a bazowy test projekcji Python–Rust 1/1.

Rust deterministycznie wykonuje obie wersje każdego stanu przez dwie tury.
Skrypt porównuje pełne polecenie wysłane przez `CandidatePacket` z kolejnością
zastosowaną w Rust i wykorzystuje odpowiadające mu odtworzenie podczas uczenia.
Maska B.5B zostawia tylko wybór pierwszego materiału. Resztę kolejności
uzupełnia według katalogu, obsadę młyna ustala na jeden, a drugą turę zamyka
wymuszonym STOP. Osobna kontrola opcjonalnego `PolicySpace` znalazła
obie relacje pierwszeństwa między chlebem i kamieniem we wszystkich stanach.

Sześć stanów treningowych i cztery walidacyjne ustalono w teście Rust.
Różnią się pojemnością, produkcją i potrzebami. Wymóg konsumpcji kamienia
w części osad jest regułą testową i pozwala odwrócić właściwy wybór.
Osobno wykonano kontrolę pojemności i dwie próby zmiany receptury.

## Skutki w Rust

W parach ilości pierwszy jest chleb. Wiersze podają stan na koniec danej
tury. W obu wariantach z pojemnością 18 nagroda rozchodzi się w turze 2,
po wcześniejszej różnicy w przyjęciach w turze 1.

| Przypadek | Priorytet | Tura | Przyjęto | Odrzucono | Zapas | Konsumpcja | Potrzeby | Szczęście | Nagroda |
|---|---|---:|---|---|---|---|---:|---:|---:|
| Pojemność 18 | Chleb | 1 | 18 / 0 | 0 / 18 | 18 / 0 | 0 / 0 | 0% | 0 | −0,150000 |
| Pojemność 18 | Kamień | 1 | 0 / 18 | 18 / 0 | 0 / 18 | 0 / 0 | 0% | 0 | −0,150000 |
| Pojemność 18 | Chleb | 2 | 0 / 0 | 0 / 0 | 8 / 0 | 10 / 0 | 100% | 100 | 0,395070 |
| Pojemność 18 | Kamień | 2 | 0 / 0 | 0 / 0 | 0 / 18 | 0 / 0 | 0% | 0 | 0 |
| Kontrola, pojemność 37 | Dowolny | 1 | 18 / 18 | 0 / 0 | 18 / 18 | 0 / 0 | 0% | 0 | −0,150000 |
| Kontrola, pojemność 37 | Dowolny | 2 | 0 / 0 | 0 / 0 | 8 / 18 | 10 / 0 | 100% | 100 | 0,395070 |

Przy dyskoncie 0,99 zwroty dla pojemności 18 to 0,241119 przy priorytecie
chleba i −0,150000 przy priorytecie kamienia. W kontroli oba dają 0,241119.
JSON zawiera również ludność, złoto i składniki nagrody dla każdej tury.

## Trening i zamrożona walidacja

Świeże modele miały wspólne seedy, vigilance stanu i akcji 0,999, bounded
TD z alfa 0,5, `Scale(100)` i dotychczasową `SettlementReward`.
Każdy model wykonał 144 dobrowolne decyzje i 144 aktualizacje.
Każdy priorytet został wypróbowany przynajmniej 7 razy w każdym stanie
treningowym każdego modelu. Warunek uruchomienia dodatkowej próby
z wymuszonym pokryciem nie wystąpił.

| Profil | Trafienia przed | Trafienia po, seedy 42 / 43 / 44 | Trening chleb / kamień, seedy 42 / 43 / 44 |
|---|---:|---:|---|
| M0 Compact | 2/4 w każdym seedzie | 2/4 · 0/4 · 2/4 | 72/72 · 73/71 · 72/72 |
| M2 Contextual | 2/4 w każdym seedzie | 2/4 · 0/4 · 2/4 | 72/72 · 73/71 · 72/72 |
| Zawsze chleb | 2/4 | 2/4 | |

Przed treningiem oba modele zawsze wybierały chleb. Poniżej podano wynik
po treningu wspólny dla M0 i M2. Strata zwrotu to zwrot lepszego wariantu
pomniejszony o zwrot wybranego.

| Stan walidacyjny | Zwrot chleb / kamień | Lepszy | Seedy 42 i 44, wybór / strata | Seed 43, wybór / strata |
|---|---|---|---|---|
| `bread_held_out` | 0,235608 / −0,150000 | chleb | chleb / 0 | kamień / 0,385608 |
| `stone_held_out` | −0,150000 / 0,245833 | kamień | chleb / 0,395833 | chleb / 0,395833 |
| `bread_partial` | 0,250138 / 0,001412 | chleb | chleb / 0 | kamień / 0,248726 |
| `stone_partial` | 0,025679 / 0,254086 | kamień | chleb / 0,228407 | chleb / 0,228407 |

## Gdzie znika sygnał

1. W podstawowym zestawie nagroda w turze decyzji wynosi −0,15
   dla obu akcji. Bootstrap dla stanu wymuszonego STOP wynosi 0 w skali
   surowej. `training_batch` odrzuca jego wymuszoną decyzję, więc model
   nie aktualizuje tej wartości po otrzymaniu nagrody za konsumpcję.
   Wszystkie 864 aktualizacje otrzymały cel −0,15, kodowany jako 0,49925.
2. W `recipe_prefers_bread` i `recipe_prefers_stone` obserwacja Rust zawiera
   przeciwną proporcję produkcji z receptury, 10/20 albo 20/10. Pojemność,
   zapasy i potrzeby są takie same. Pierwszeństwo mniejszej dostawy
   daje zwrot 0,206238 zamiast 0,059948. Oba encodery zwracają identyczny
   stan i identyczną parę wektorów akcji między tymi światami. Kontekst
   magazynu M2 bierze produkcję z poprzedniej tury i rejestr dostaw oczekujących,
   więc nie przekazuje wielkości następnej produkcji z receptury.

Przykład błędu M2, seed 42, `stone_held_out`. Wektory mają 102 pozycje.
Poniżej podano wszystkie niezerowe indeksy, numerowane od zera. Każda
wartość wynosi 1 poza jawnie wskazanym wyjątkiem.

| Akcja | Niezerowe indeksy | Q przed → po | Cel TD surowy / kodowany | Kategoria ART przed → po |
|---|---|---|---|---|
| Chleb, wybrany | 1, 2, 4, 6, 7, 8, 22, 24, 25, 55, 57, 58 | 0,5 → 0,4992500234593408 | −0,15 / 0,49925 | brak → 0 |
| Kamień, lepszy | 1, 2, 4, 6, 7, 8, 10, 12 (0,05601503907376807), 13, 23, 56 | 0,5 → 0,4992500234593408 | −0,15 / 0,49925 | brak → 1 |

W walidacji cel jest sondą dla obu hipotetycznych aktualizacji. Przykładowa
rzeczywista aktualizacja dla kamienia w stanie treningowym `stone_original`
utworzyła kategorię 1 i zmieniła Q z 0,5 na 0,4998125 przy tym samym celu.
Pełne wektory i wszystkie zdarzenia aktualizacji są w JSON.
