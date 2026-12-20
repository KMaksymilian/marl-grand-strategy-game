# EVAL-01 · Ocena RL, MARL i hierarchii państwo–osada

**Status otwarte. Priorytet P0. Właściciel kolejny Orchestrator.**
Audyt obejmuje `feature/td-falcon-marl` do `8fb67ae` względem `f281ff1`.
Identyfikatory poniżej są lokalne. Dokument jest specyfikacją pracy do wykonania.

## Polecenie dla następnego agenta

> Zrealizuj EVAL-01 w kolejności zależności poniżej. Zacznij od E0, potem
> uruchom równolegle E1 i E2. Pierwszym wynikiem ma być odtwarzalna odpowiedź
> na pytanie, czy legalna sekwencja planów pozwala utrzymać produkcję drewna
> i chleba. Przed dużym treningiem wyjaśnij, gdzie pęka ten łańcuch.
> Kontynuuj do porównania zamrożonych polityk i polskiego raportu.
> Zachowaj zasady Rust, widoczność ról, V3 i dotychczasową linię bazową.
> Stosuj AGENTS.md, PM, Graphify, osobnych wykonawców i niezależne review.
> Zapisuj lokalne commity za zweryfikowane etapy. Modele, logi i dane
> trzymaj poza Git. Nie publikuj zmian ani nie scalaj gałęzi bez zlecenia.

### Co już wiemy

[Wyniki pilotażu](results.md) potwierdzają działanie treningu, wznowienia
i zamrożenia. Różnica N modelu względem Random wynosi +0,00449,
95% CI [−0,02348, +0,02298]. Nie ma podstaw do wniosku o przewadze.
Przy powtórzeniu analizy lokalnego `final/test.json` uzyskano 192 partie
i 960 wystąpień państw. Wszystkie przetrwały, żadne nie osiągnęło sukcesu
gospodarczego. Tylko 12 miało dodatnią sumę produkcji, 13 odnotowało
transakcje rynkowe. Wszystkie zakończyły grę z zerem budynków.
To zliczenia wystąpień, zależne od map, składów i powtarzanych baz.

W trzech dodatkowych ocenach na 2114/2026 z seedem polityki 99 zliczono
wszystkie pięć państw. Kolumna anulowań dotyczy tylko potwierdzonego
anulowania właśnie zleconej budowy w tym samym pakiecie tej samej osady.

| Ocena | Polecenia construct | Anulowania własnej nowej budowy | Ostatnia tura z r > 0 |
|---|---:|---:|---:|
| Random | 798 | 286 | 17 |
| Model po pięciu epizodach i czterech Random | 904 | 261 | 17 |
| Pięć modeli po jednym epizodzie self-play | 1076 | 407 | 16 |

We wszystkich trzech grach produkcja wyniosła zero. W turach 21–100 każdy
z 1200 odczytów nagrody wyniósł zero. To przesłanka do sprawdzenia generatora,
kolejności budowy, zatrudnienia i zaopatrzenia. Nie dowodzi niemożliwości
rozwoju ani błędu silnika. [Reguły budynków](../../buildings.toml)
wymagają desek i bloków kamiennych dla piekarni. [Stan startowy](../../settlement_start.toml)
nie zawiera tych materiałów. [Popyt](../../settlement_needs.toml)
obejmuje drewno i chleb od początku.

### Trzy osobne pytania badawcze

| Pytanie | Stan gałęzi | Wymagany kontrast |
|---|---|---|
| RL. Czy model wykorzystuje doświadczenie? | Jeden TD-FALCON wybiera plan frakcji przeciw Random. Po 500 decyzjach ma 440 kategorii, 459/852 par w ostatnim epizodzie bez dopasowania. | Ten sam profil i obsada, model początkowy, zamrożony po treningu, Random, pass i celowa heurystyka. |
| MARL. Czy uczenie równoczesne pomaga? | Self-play działa dla pięciu frakcji. [Macierz](../../ml_brain/episodes/td_experiment.py) trenuje pojedyncze modele przeciw Random. Cross-play zestawia dwa takie modele. | Porównać trening solo i self-play, później samodzielnych agentów osad. Oceniać każdy model, także z innymi seedami i przeciwnikami. |
| HRL. Czy cel państwa zmienia zachowanie osad i wynik? | [Generator](../../ml_brain/policies/plans.py) synchronizuje wybór profilu osad. Dwie role w V3 nie tworzą uczonej hierarchii. | Te same polityki lokalne i dostępne polecenia bez celu, z celem stałym, losowym i uczonym. |

[MoSCoW](../thesis/moscow.md) przypisuje niezależne decyzje gospodarcze
osad do MUST, a cele państw do SHOULD. HRL wchodzi tutaj do zakresu na
życzenie użytkownika. Nie zakładaj obecności IPPO lub MAPPO na podstawie
nazw innych gałęzi. Zachowaj [ADR 0006](../decisions/0006-thesis-information-scope.md)
i [ADR 0008](../decisions/0008-faction-plans.md) dla płaskiej linii bazowej.

## Kolejka prac i warunki przejścia

### E0 · PM i Architect · protokół przed eksperymentem

Właściciel `docs/rl/protocol.md` oraz wersjonowanej konfiguracji. Zweryfikuj
stan Git i lokalne instrukcje. Dwa dokumenty z `docs/planning/ml-brains/td-falcon-*.md`
były nieśledzone na stanowisku audytu. Nie zakładaj ich obecności po klonowaniu.
Przeczytaj [metodę](science.md), [kalibrację](calibration.md) i
[specyfikację pracy, US-06–08](../thesis/specyfikacja-wymagan-i-zakres-projektu.md).

- Zachowaj niezmieniony tor referencyjny 20/5/100 na `continental-training.toml`.
  Dla US-07 przygotuj osobny profil 500 tur z własnym treningiem, kalibracją,
  walidacją i checkpointami. Zmiana samego limitu oceny zmienia problem TD.
- Zapisz hipotezy i kierunki kontrastów. Proponowana miara główna to średnie N
  po całym horyzoncie. Ustal przed testem minimalny istotny praktycznie efekt
  i warunki ochronne dla populacji, deficytów oraz przeżycia. Raportuj także
  sukces według dotychczasowych progów. Nie zmieniaj ich po obejrzeniu testu.
- Wydziel train, validation i zamknięty test. Odłóż użyte już mapy 2114,
  2115, 2118, 2119, 2120, 2122, 2123, 2124 poza nowy test. Sprawdź również
  pozostałe manifesty. Waliduj stolice w Rust i rozłączność skrótów geometrii.
  Zapisz przyczyny wykluczeń przed oceną polityk.
- Ustal budżet na model, kroki świata, liczbę wywołań decyzji i koszt
  obliczeniowy. Przed startem wylicz macierz, czas i miejsce na dysku.
  Oddziel porównania z heurystyką działającą poza wspólnym profilem.
- Odbiór wymaga zapisanej konfiguracji, kryterium wyboru checkpointu,
  kompletnej listy porównań i testu odrzucającego pokrywanie się zbiorów.

### E1 · Investigator i Implementer · gospodarka · po E0

Właściciel `policies/plans.py`, testów generatora i diagnostyki ekonomicznej.
Ścieżki Python liczone są od [ml_brain](../../ml_brain).

1. Odtwórz powyższe liczniki. Włącz ślad aktora, numeru polecenia, projektu,
   wyniku i przyczyny odrzucenia. Policz kolejno dostępność, wybór, wykonanie,
   anulowanie, ukończenie, zatrudnienie, produkcję i konsumpcję per dobro.
2. Na train porównaj pass, Random i deterministyczny plan gospodarczy.
   Sprawdź miejsce budowy, drewno, kamień, deski, bloki, zboże, piekarnię
   i zatrudnienie. Wykaż konkretną sekwencję przez most V3. Zmierz, w których
   turach jej polecenia mieszczą się w `faction-v2`.
3. Jeśli zawodzi pokrycie, wprowadź osobny profil z pakietami gospodarczymi
   i ochroną przed anulowaniem nowej budowy. Zachowaj anulowanie starszych
   projektów i legalny pass. Porównaj profile przy tych samych seedach.
   Sprawdź, czy korzyść wynika z generatora, czy z uczenia.
4. Odbiór wymaga śladu odnawialnej produkcji Wood i Bread po wyczerpaniu
   zapasu początkowego oraz porównania N, populacji i głodu z pass.
   Jeżeli demonstracja się nie uda, wskaż pierwszy niedostępny krok i dodaj
   minimalny reproduktor. Wstrzymaj kosztowną macierz, kontynuuj prace
   niezależne. Nie zmieniaj gospodarki, żeby wymusić pozytywny wynik.

### E2 · Implementer · runner i wiarygodność pomiaru · po E0, równolegle z E1

Właściciel `episodes/{marl,training,td_experiment,td_metrics}.py` i CLI.
Zweryfikuj ponowne użycie `episodes/journal.py` i `episodes/evaluation.py`.

- Usuń zależność walidacji mapy i meczu od wpisanego na stałe 100.
  Parametryzuj też liczebność otwarcia w `marl.map_hash`. Zachowaj
  walidację 20/5 w profilu referencyjnym. Dla NFR-03 dodaj osobny
  test zamrożonej polityki na CPU dla 10 osad.
  [train_run](../../ml_brain/episodes/training.py) zawsze podaje 2114/2026.
  Dodaj harmonogram map i światów, zapisz jego pozycję i odróżnij mapy
  kalibracyjne od map naprawdę wykorzystanych do uczenia.
- Rozdziel seedy treningu i ewaluacji. Dla tej samej mapy i rotacji zapewnij
  wspólne warunki ewaluacji wszystkich modeli. Unikaj ponownego symulowania
  identycznych baz dla każdej nagrody. W pilotażu Random, before i reference
  miały po 32 wiersze z ośmiu różnych konfiguracji. Przeliczaj nagrody
  z G/N/P i nie zwiększaj sztucznie liczebności próby.
- Zapisuj atomowo każdą partię z kluczem obejmującym profil, budżet, skład,
  checkpointy, seedy i rotację. Dodaj wznowienie macierzy, wykrywanie
  duplikatów, błędów i braków. Zapisz rewizję Git, wersje zależności, sprzęt,
  horyzont i skróty kodu eksperymentu, metryk, modelu, silnika, mapy i reguł.
- Eksportuj CSV i JSON. Dodaj straty materiałów i wolumen handlu per dobro
  na podstawie raportu Rust. Oddziel liczbę transakcji od liczby jednostek,
  przepływy wewnętrzne od zewnętrznych. Sprawdź podwójne liczenie stron.
- Dla NFR-07 uwzględnij, że `training.load` sprawdza również skrót binarki
  mostu. Przygotuj przenośny eksport do oceny z walidacją kontraktu, reguł
  i schematów albo dwa sprawdzone artefakty platformowe. Zachowaj ścisłe
  sprawdzenia przy wznowieniu treningu. Przetestuj czystą instalację,
  symulację bez okna i odczyt modelu na Windows i Linux.
- Odbiór obejmuje przerwanie i wznowienie serii bez powtórzeń, odrzucenie
  niezgodnego checkpointu i brak mutacji przy ocenie. Dla NFR-04 porównaj
  trzy przebiegi heurystyki po 500 tur, kanoniczny stan końcowy i metryki
  bez czasów wykonania. Sprawdź, czy most udostępnia pełny stan do porównania.

### E3 · Implementer · płaskie RL · po E1 i E2

Właściciel `policies/td_falcon.py`, `policies/td_encoding.py` i konfiguracji RL.
Porównaj na train próg dopasowania, tempo eksploracji i budżet kandydatów.
Rejestruj rozkład Q, błędy TD, odsetek nieznanych par, kategorie, pamięć
i czas generowania oraz oceny. Osobno sprawdź optymizm Q początkowego przy
długich odcinkach zerowej nagrody. Powtórz bandytę, opóźnioną nagrodę,
test nielegalnej akcji, terminal, ucięcie i porównanie artlib.
Zweryfikuj brakujące symbole R1 w legalnie dostępnym pełnym tekście albo
zostaw jawną lukę w [science.md](science.md). Odbiór wymaga krzywych
względem liczby decyzji, porównania bez aktualizacji i wyboru wyłącznie
na validation. Ujemny wynik jest poprawnym wynikiem badawczym.

### E4 · Implementer · MARL frakcji · po E3

Właściciel `episodes/td_experiment.py`. Dodaj trening i ocenę pełnych
zestawów pięciu niezależnych modeli. Wczytuj wszystkie indeksy checkpointu.
Porównaj solo, self-play, cross-play między różnymi treningami, Random
i heurystykę. Rotuj wszystkie pięć miejsc i pozycje rywali. Sprawdź,
że wszystkie cele powstają przed aktualizacjami, każdy model uczy się
wyłącznie ze swoich przejść, a eliminacja kończy je raz. Odbiór wymaga
macierzy z identyfikatorami obu stron i testu wykrywającego użycie tylko
modelu o indeksie 0. Pięciu współuczących się agentów to jeden trening.

### E5 · Architect i Implementer · samodzielne osady · po E3, równolegle z E4

Właściciel osobnego adaptera decyzji lokalnych i polityk osad. Uzgodnij
interfejs z E4 przed edycją wspólnych plików. Użyj `CandidatePacket`
i jawnej obserwacji osady. Pozwól dwóm osadom tego samego państwa wybrać
różne pakiety bez pełnej enumeracji iloczynu. Składaj jedną turę Rust.
Zacznij od stałej polityki państwa. Opisz współdzielenie wag, stan lokalny
i przydział nagrody. Nie powtarzaj pełnej wypłaty za każdą komendę.
Odbiór wymaga co najmniej dwóch faktycznie uczących się osad, testu braku
wycieku danych sąsiada, zmiany właściciela, zapisu i zamrożonej oceny.

### E6 · Implementer · HRL państwo–osada · po E5

Właściciel proponowanego `policies/hrl.py` i testów obu poziomów.
Państwo wybiera jawny cel, np. odbudowę drewna albo dostawy chleba.
Osada dostaje cel, pozostały czas i własną obserwację. Zacznij od
proponowanego okresu pięciu tur. Ustal wcześniej kryteria osiągnięcia,
przerwania, nagrodę lokalną i sposób przydziału zasobów. Cel nie może
ujawniać ukrytych obserwacji. Rozliczaj wynik państwa raz na odcinek.

Dla rzeczywistej długości k i skali zwrotu v1 proponowany cel menedżera to
`(1−γ) Σᵢ₌₀ᵏ⁻¹ γⁱ rᵢ + γᵏ max Q(s′,g′)`. Przy terminalu pomiń ostatni
składnik. Przy ucięciu zachowaj bootstrap. Przejęcie osady kończy jej
dotychczasowe przypisanie. Przetestuj k = 1, pełny i skrócony odcinek,
reset, eliminację, wznowienie oraz zamrożenie obu poziomów.

Porównaj brak celu, cel stały, losowy i uczony przy tej samej dostępności
poleceń, informacji i budżecie. Sprawdź wpływ zmiany celu przy identycznym
otwarciu i RNG. Raportuj wykonanie celów, czas realizacji i wynik gospodarczy.
Oddziel efekt hierarchii od efektu większej przestrzeni działań.

### E7 · Verification worker, Reviewer, Documentation writer · po E4 i E6

1. Najpierw wykonaj mały test całego protokołu na danych rozwojowych.
   Zapisz identyfikatory wybranych modeli i zamroź konfigurację przed testem.
2. Dla zgodności z US-07 wymagane są co najmniej trzy niezależne treningi
   na metodę, dwa inne rozwiązania i te same minimum 20 nowych seedów testowych
   po 500 tur. Docelowo pięć treningów, 20 różnych map i pięć rotacji.
   Samo 5 × 20 × 5 daje 500 partii na jedno zestawienie. Zmierz koszt
   przed rozszerzeniem ablacji. Raport 100-tur pozostaje oddzielny.
3. Raportuj liczebności, średnie, mediany, rozrzut i sparowane różnice z 95% CI.
   Dla wspólnych map losuj bloki seedów treningu i map jako dwa skrzyżowane
   wymiary, zachowując pary i rotacje. Nie traktuj tur ani miejsc jako
   niezależnych replikacji. Podaj N, krytyczne deficyty, G, P, populację/P0,
   produkcję, straty, wolumen handlu, przeżycie, utraty osad i osobno zwrot.
4. Niezależny reviewer odtwarza tabelę z manifestów i sprawdza brak przecieku,
   uczciwość budżetów, kompletność i zgodność metryk. Dołącz raport po polsku,
   komendy, macierz CSV, wersje i listę ograniczeń. Udokumentuj weryfikację
   na CPU, Windows i Linux oraz braki względem NFR-03/04/07–09.
   Benchmark B1 i bilanse całego silnika prowadź osobno. Nie wyprowadzaj
   ich zaliczenia z samych meczów polityk.

## Start techniczny

W katalogu repozytorium po [instalacji zależności](README.md) uruchom w PowerShell:

~~~powershell
git status -sb
git log -1 --oneline
graphify query 'MarlEnvironment' --depth 1 --budget 300
cargo build --release -p simulation_core --bin simulation_bridge
$py = '.venv/Scripts/python.exe'
& $py -m unittest discover -s ml_brain/tests -p 'test_td*.py'
& $py -m ml_brain.scripts.verify_td --bridge target/release/simulation_bridge.exe
~~~

Po zmianach wykonaj również pełną regresję zgodnie z NFR-08 i sprawdź
`git diff --check`. Dokumentuj każdy nieudany etap wraz z przyczyną
i poleceniem odtworzenia. Nie zastępuj niepełnego testu wynikiem pilotażu.

## Odtworzenie diagnozy z archiwum pilotażu

Poniższy skrypt Python uruchom z katalogu repozytorium tylko tam, gdzie
istnieją lokalne artefakty `.ai/runs/td/`. Korzysta z kolejności odpowiedzi
potwierdzonej przez `contracts._result_items` i z układu planów w `8fb67ae`.
Po czystym klonowaniu zamiast zakładać obecność logów użyj [komend pilotażu](results.md)
w nowych katalogach. Dla gier `random`, `solo`, `self` wykonaj `evaluate`
z seedem 99 odpowiednio bez checkpointu, z checkpointem 5 modelu solo
oraz checkpointem 1 self-play. Dostosuj ścieżki poniżej do nowych plików.

~~~python
import json
from pathlib import Path

root = Path(".ai/runs/td")
tests = json.loads((root / "final/test.json").read_text(encoding="utf-8"))
scores = [f for game in tests for f in game["result"]["factions"]]
print(len(tests), len(scores), {k: sum(f[k] > 0 for f in scores)
      for k in ("production", "market_trades", "final_buildings", "success")})
for run in ("random", "solo", "self"):
    log = root / f"final-{run}/evaluation.jsonl"
    rows = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    builds = cancellations = 0
    for row in rows:
        nation, towns = json.loads(row["plan"])
        outcomes = iter(row["outcomes"][len(nation[1]):])
        for _, packet in sorted(towns):
            queued = set()
            for cmd in packet:
                effect = next(outcomes).get("effect", {})
                if cmd["type"] == "construct":
                    builds += 1
                    if effect.get("effect") == "project_queued":
                        queued.add(effect["project_id"])
                if effect.get("effect") == "project_canceled" and cmd["project_id"] in queued:
                    cancellations += 1
        assert next(outcomes, None) is None
    print(run, builds, cancellations, max(r["turn"] for r in rows if r["reward"] > 0))
~~~
