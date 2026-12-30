# Batch B — problemy, diagnoza i plan naprawczy B.5

> Eksperyment historyczny na rewizji `d75fd18`. Aktualny trening opisuje [instrukcja batch](batch.md).

Punkt odniesienia to lokalny commit `fd88d10`. [Przekazanie projektu](PM-HANDOFF.md) zawiera kolejkę i zasady pracy. Ten dokument oddziela błędy implementacji od obserwacji eksperymentalnych. Propozycje i progi docelowe nie są wynikami.

**Najważniejsza decyzja.** Jeden agent powinien zmierzyć i usunąć zbędną pracę podczas wyboru akcji. Równolegle drugi powinien pokazać na kontrolowanych poleceniach, że w badanym świecie da się poprawić dobrobyt. Oba pytania da się zacząć badać bez kolejnego długiego treningu. Jeżeli osada nie ma osiągalnej ścieżki poprawy w 25 turach, samo szybsze przeszukiwanie pamięci nie rozwiąże problemu.

## 1. Na czym opieramy diagnozę

[Plan](https://github.com/KMaksymilian/marl-grand-strategy-game/blob/d75fd18/docs/rl/batch.json) używa reference-trade, osady 0, botów referencyjnych, głównego seeda 42, Compact, 16 reprezentantów, limitu trzech poleceń, obu progów 0,999, TURN_RETURN, α TD = 0,5 i Scale(100). Epsilon maleje od 0,2 do 0,02 w ciągu 1000 wyborów. Most działał w trybie debug. [Raport](batch_results.md) opisuje 50 epizodów po 25 tur i ocenę przed treningiem oraz co 10 epizodów na tych samych trzech seedach. Łącznie 1250 tur TRAIN i 450 tur EVAL.

Z dziennika `target/b0/episodes.jsonl` odtworzono poniższe wyniki. Średnia wyboru jest ważona liczbą wyborów. Nie obejmuje całego czasu diagnostyki.

| Epizody TRAIN | Kategorie na koniec | Przyrost | Czas 10 epizodów | Średni select_ns w ms |
|---|---:|---:|---:|---:|
| 1–10 | 1311 | 1311 | 116 s | 14,08 |
| 11–20 | 3514 | 2203 | 611 s | 46,28 |
| 21–30 | 5134 | 1620 | 592 s | 49,50 |
| 31–40 | 7215 | 2081 | 1409 s | 95,99 |
| 41–50 | 9477 | 2262 | 2109 s | 132,80 |

TRAIN zajął 4837,3 s, EVAL 612,2 s. Suma 90 min 49 s pomija checkpointy, nieukończoną część epizodu 30 i 544,3 s wcześniejszych wykonań epizodów 21–29. Ostatnie dziesięć epizodów kosztowało ponad 18 razy więcej niż pierwsze. Średni wybór zwolnił 9,4 razy. Na różnicę wpływają także liczby wyborów i obciążenie komputera.

**Ograniczenia dowodu.** Jeden długi trening. Trzy seedy walidacyjne powtarzane sześć razy nie dają 18 niezależnych treningów. Pilot rozpoczęto z lokalnymi zmianami na bazie 0590269. Po awarii dodano pomiary procesu i zmieniono timeout. SHA startu nie odtwarza całego roboczego kodu. W kolejnych badaniach zapisuj również stan zmian, wersję Pythona, konfigurację mostu i sprzęt. Kontrolę odtwarzalności wykonano osobno na krótszym przebiegu.

## 2. P0 — diagnostyka wymusza kosztowne wyszukiwanie

**Potwierdzony błąd.** [batch.py](../../ml_brain/scripts/batch.py#L124) przekazuje p.trace do BatchMetrics, ale zawsze przekazuje trace=True do TDFalconLearner. Przy konfiguracji trace=false ograniczenie logów nie wyłącza obliczeń. [select_action](../../ml_brain/policies/td_online.py#L40) kończy pomiar select_ns przed dodatkowym inspect_action. Gdy nie ma dopasowania, może jeszcze wykonać recognizes_state. [Implementacja modelu](../../ml_brain/algorithms/td_falcon/model.py#L72) potwierdza dodatkowe przejścia po kategoriach. Mierzony fragment nie obejmuje również całego kosztu pobierania metryk i emisji zdarzenia.

**Pomiar kontrolny.** Odczytano cp-50/model.json, ustawiono EVAL, użyto otwarcia osady 0 przy seedzie 1124355416, pustego odbiorcy zdarzeń i tego samego encodera. Cztery serie po trzy wywołania w kolejności bez trace, z trace, z trace, bez trace dały średnio 87,0 / 230,7 / 232,1 / 87,3 ms. Wszystkie zwróciły indeks 25. Różnica około 2,65× dotyczy jednego stanu i małej próby. Nie daje podstaw do prognozowania takiego samego przyspieszenia epizodu.

**Proponowana naprawa w pierwszym małym commicie**

1. Sprawdź odbiorców pól zdarzeń w [batch_metrics.py](../../ml_brain/episodes/batch_metrics.py) i [td_falcon_online.py](https://github.com/KMaksymilian/marl-grand-strategy/blob/d75fd18830f80b3d0bd0d6c06ac7d307f36a87ae/ml_brain/scripts/td_falcon_online.py). Prosta podmiana flagi może odebrać metrykom parametr i opcje potrzebne do liczenia kolizji.
2. Rozdziel tanie dane decyzji od kosztownej diagnostyki. Indeks, parametr, status wymuszenia, rozmiar domeny i informację o duplikatach pobieraj z już przygotowanych obiektów. Nie materializuj pełnej domeny Rust.
3. Dla wyboru zachłannego zwracaj opcjonalne dane zwycięzcy i dopasowania z wykonanego wyszukiwania. Podczas eksploracji lub braku pomiaru oznacz brak danych. Nie wpisuj zera jako informacji o braku rezonansu.
4. Zmierz zewnętrznym zegarem całe select_action wraz z emit. Osobno raportuj kodowanie, wyszukiwanie, diagnostykę, bootstrap i learn. Ustal, czy get_metrics skanuje wszystkie Q przy każdym wywołaniu. Wyłącz zapisy ciężkich danych poza próbkami diagnostycznymi.
5. Dodaj test liczący wywołania inspect_action i recognizes_state w trybie lekkim. Porównaj wykonane polecenia, RNG, aktualizacje, liczniki i stan checkpointu z trybem pełnym. Uwzględnij eksplorację, remisy, trafienia i brak dopasowania.

**Odbiór.** Brak skanów wywołanych wyłącznie przez wyłączony trace. Ten sam wynik logiczny na stałych seedach. Podaj medianę i p95 pełnej decyzji oraz czas całego epizodu. Pokaż koszt EVAL osobno. Nie zmieniaj w tym porównaniu encodera, nagrody ani progów.

## 3. P0 — zachowanie się zmienia, dobrobyt w EVAL stoi w miejscu

**Pomiar.** Wszystkie 18 rekordów EVAL mają końcowy dobrobyt 0,08040229885 i zwrot około −0,09514948917. W TRAIN wystąpiło osiem różnych wartości końcowych. Dla jednego z powtarzanych seedów przebieg wygląda tak:

| Po treningu | Przykładowe polecenia w 25 turach | Udział tur bez poleceń |
|---|---|---:|
| 0 | Brak | 100% |
| 10 | 14 zmian receptury i 1 zmiana kolejności magazynu | 40% |
| 20 | Karawany, budowy, wyburzenia i zmiany pracowników | 36% |
| 30 | 14 zmian kolejności magazynu i 2 czyszczenia ofert | 40% |
| 40 | Między innymi budowa i anulowanie projektu | 88% |
| 50 | 24 czyszczenia ofert, wyburzenie i zmiana magazynu | 0% |

W ostatnim sprawdzonym rekordzie osada miała 55 mieszkańców, szczęście 0, złoto 450, 55 dostępnych pracowników i 0 zatrudnionych. Brakowało Wood i Bread. Produkcja była pusta. To końcowa migawka jednego przebiegu. Nie dowodzi braku produkcji w każdej turze. Liczba wybranych poleceń też nie rozstrzyga o ich realizacji ani o skutku.

**Hipotezy do rozdzielenia**

- Seedy zmieniają losowość bez zmiany istotnych warunków startowych. Porównaj lokalne obserwacje, zasoby, budynki, dostępne receptury, pracowników i sąsiadów na starcie.
- Przygotowanie produkcji wymaga kilku powiązanych działań. Sprawdź nakłady, dostępność receptur, pracowników, wejścia do produkcji i czas rozliczenia. Zbadaj, czy limit poleceń lub dyskretyzacja usuwa potrzebny wybór.
- Parametr legalny w kursorze może nie dać skutku po wspólnym rozliczeniu. Połącz każde polecenie z wynikiem z Rust, zmianą stanu i przyczyną odrzucenia albo braku efektu.
- Możliwa jest realna poprawa produkcji lub zapasów bez wpływu na populację, szczęście albo złoto w ciągu 25 tur. Oddziel brak skutku od opóźnionego skutku i braku wrażliwości metryki.
- Nagroda lub raport może odnosić się do nieodpowiedniego aktora albo momentu. Niezależnie odtwórz składniki z obserwacji przed i po turze. Zweryfikuj ID, okres kontroli, brakujące obserwacje i wersję nagrody.

**Eksperyment rozstrzygający B.5B**

1. Użyj [reference-trade](../../scenarios/reference-trade.toml), trzech seedów walidacyjnych z [raportu](batch_results.md), osady 0 i tych samych botów otoczenia. Zachowaj TEST na koniec. Sprawdź zgodność stanu początkowego każdej pary.
2. Uruchom STOP, Random Legal, istniejącą heurystykę po sprawdzeniu jej możliwości, ręcznie ułożony legalny plan i zamrożony cp-50. Pusty model może wybrać STOP przez kolejność remisów. Zachowaj osobną jawną politykę STOP.
3. Najpierw wykonaj najkrótszy legalny ciąg, który powinien zmienić jeden wskaźnik pośredni, np. zatrudnienie i produkcję. Dobierz go z rzeczywistych obserwacji. Nie zakładaj dostępności konkretnej receptury. Powtórz bez jednego ogniwa jako kontrolę.
4. Zapisz tabelę per tura z poleceniem, wynikiem Rust, nakładami, zatrudnieniem, produkcją, konsumpcją, brakami, populacją, szczęściem, złotem i nagrodą. Podaj pierwszą turę rozbieżności względem STOP.
5. Gdy efekt jest odroczony, wydłuż wyłącznie sparowany test scenariusza. Jeśli nie ma realnej możliwości interwencji, przygotuj mały scenariusz diagnostyczny z dostępnymi wejściami i jedną osiągalną poprawą. Zachowaj oryginalny scenariusz jako kontrolę.

**Decyzja po eksperymencie.** Jeżeli plan poprawia dobrobyt, badamy eksplorację i przypisanie zasług. Jeżeli zmienia tylko produkcję, sprawdzamy horyzont i wrażliwość celu. Jeżeli nic nie zmienia, lokalizujemy pierwsze nieskuteczne ogniwo. Jeśli ręczny plan działa przy pełnej domenie, lecz znika po dyskretyzacji, naprawiamy przestrzeń polityki. Nie wprowadzaj premii za samą aktywność. Mogłaby premiować właśnie powtarzanie czyszczenia ofert.

## 4. P1 — koszt liniowego przeszukiwania i pamięci ART

W [Batchu A](art_online.md) współdzielono część obliczeń stanu między kandydatami. Nadal trzeba sprawdzać kategorie dla nowego stanu. Jeżeli liczba kategorii rośnie proporcjonalnie do liczby kroków, koszt sumy kolejnych skanów może zbliżyć się do kwadratowego. Nie ma jeszcze pomiaru uzasadniającego taką prognozę dla wszystkich scenariuszy.

**Kolejność optymalizacji po naprawie trace**

1. Profiluj osobno select, max_q, learn, serializację, kopie EVAL, most i metryki. Użyj zapisanych cp-1, cp-10, cp-30 i cp-50. Dla każdego podaj rzeczywistą liczbę kategorii i rozmiar domeny. Próbkuj otwarcia, ilości, ceny, wybór celu, trafienia i brak dopasowania.
2. Jeżeli dominują skany, wykonaj prototyp blokowego wyszukiwania na zwartych tablicach float64. NumPy jest kandydatem do porównania po sprawdzeniu zależności. Zwiększaj pojemność porcjami. Nie twórz wielkiej macierzy wszystkich kombinacji akcji, kategorii i wymiarów.
3. Zachowaj ścieżkę skalarną jako wzorzec. Porównaj zwycięzcę, Q, próg dopasowania, remisy, brak dopasowania, tracking, kolejne aktualizacje i ponowny odczyt. Zmiana kolejności sumowania względem math.fsum może zmienić kategorię na granicy progu. Dla wyników granicznych sprawdź ponownie ścieżką referencyjną.
4. Dopiero po pomiarze zdecyduj o Rust, SIMD lub indeksowaniu. Pomijaj kategorie tylko wtedy, gdy można wykazać, że nie wygrają w istniejącej semantyce. Przybliżone wyszukiwanie, float32, usuwanie i łączenie kategorii wymagają odrębnego eksperymentu.
5. Zmierz wariant debug i release mostu na identycznych poleceniach. Nie przypisuj całej poprawy ART, jeśli jednocześnie zmieniła się kompilacja symulacji.

**Pamięć.** Dla cp-50 raport oszacował 123,36 MiB kategorii, RSS procesu Python po ostatnim TRAIN 433,66 MiB, maksimum próbek po wznowieniu 435,32 MiB. Różnica nie jest dowodem wycieku. Mierz przed i po zapisie, migawce EVAL, logowaniu i zwolnieniu obiektów. Osobno sprawdź liczbę procesów potomnych, wątków oraz alokacje między identycznymi epizodami zamrożonego modelu. Nie mnoż całego RSS przez liczbę aktorów.

Dawne cele orientacyjne to poniżej 20 ms na pełny wybór przy około 9500 kategoriach, poniżej 40 MiB kategorii i poniżej 15 min dla pilota 50 × 25 z EVAL. To aspiracje do sprawdzenia po ustaleniu porównywalnego pomiaru. Nie są warunkami poprawności ani obietnicą czasu wykonania.

## 5. P1 — przyrost kategorii i słaby transfer między epizodami

Spośród 13 498 aktualizacji 9477 utworzyło kategorię, a 4021 zmieniło istniejącą. Udział ponownego użycia wynosił 29,79%. Dotyczy aktualizacji, nie wszystkich predykcji. Nie wiemy, czy każda nowa kategoria jest potrzebna. Wysokie ponowne użycie także może oznaczać zlanie różnych decyzji.

[Krótkie porównanie progów](batch_vigilance.md) nie wykazało poprawy średniego dobrobytu. Przy ρ stanu 0,99 model częściej wracał do istniejącej wiedzy, ale tworzył średnio 64,1 kategorii na epizod wobec 47,7 dla 0,999 i 46,5 dla 0,95. Zmieniała się liczba wyborów. Obniżenie progu nie gwarantuje zmniejszenia całkowitego kosztu.

**Plan B.5C**

- Zbierz niewielki, stały zbiór legalnych stanów i akcji obu ról z kilku etapów decyzji. Zachowaj dokładną historię w replay. Dla tej samej kolejności przykładów porównaj dopasowanie kanału stanu, kanału akcji i końcowy wybór kategorii.
- Oddziel dwa badania. W pierwszym odtwórz te same przykłady, aby odizolować reprezentację. W drugim pozwól agentowi działać i zmieniać przyszłe obserwacje. Porównuj koszt na 1000 dobrowolnych wyborów oraz na turę.
- Porównaj powtarzany świat z różnymi startami. W kopiach diagnostycznych zmieniaj po jednym elemencie, np. pozostałe tury, historię, zapasy, kontekst domeny. Nie usuwaj kolejności A→B i B→A z produkcyjnego schematu.
- Zacznij od Compact 0,999/0,999 i 0,99/0,999. Następnie osobno zbadaj próg akcji oraz kwantyzację cech względem potrzeb. Zachowaj granice zera, wystarczających zasobów i legalności. Raportuj przypadki, w których różne wymagane decyzje stały się nierozróżnialne.
- Schemat z nowym znaczeniem współrzędnych otrzymuje nową wersję. Nie kontynuuj starego checkpointu na zmienionym encoderze. Do oceny jakości porównuj odrębne treningi na tych samych warunkach.

## 6. P1 — kandydaci o różnych skutkach i identycznym wektorze

[Analiza kolizji](batch_metrics.md) dotyczy 100 tur Batcha A. W siedmiu domenach site wystąpiło 27 nadmiarowych wektorów, a w pięciu domenach project_id kolejnych siedem. Nie były to duplikaty legalnych wartości. Nie przenoś tych liczb na długi trening B.

**Lokalizacje.** Pięć pól różniło się pozycją przy tych samych rozpoznanych właściwościach terenu. Nie wiadomo, czy pozycja zmienia przyszłe koszty, dostępność lub produkcję. Sprawdź równoległe przebiegi różniące się tylko wyborem pola. Jeśli skutki są równoważne, grupowanie może być pożądane. Jeżeli różne, zakoduj widoczną cechę wyjaśniającą efekt.

**Projekty.** Piekarnie i kuźnia różniły się materiałami, pozostałymi nakładami i czasem. Przy identycznym stanie oraz wektorze akcji model widzi jedno Q. Pierwsze maksimum może systematycznie preferować kolejność opcji. Sama eksploracja nie pozwoli przechowywać odrębnych wartości dla tych projektów.

**Naprawa.** Dla celu dostępnego przy otwarciu tury koduj typ, pozostały czas i znaczące nakłady. Jeśli projekt powstał w pakiecie, sprawdź, jakie dane ujawnia kursor. W udokumentowanym przypadku brakowało opisu jednego z dwóch legalnych projektów. Uzgodnij minimalny kontrakt publicznego opisu z Rust, jeżeli nie wystarcza legalna historia. Nie czytaj ukrytego świata, nie symuluj skutków w Pythonie i nie używaj surowego ID jako miary podobieństwa. Dodaj testy permutacji kolejności kandydatów, różnych kosztów, brakującego opisu i dokładnego replay.

## 7. P1 — eksploracja, Scale i przypisanie zasług

W pilotażu wystąpiło 358 wyborów eksploracyjnych na 13 498, czyli około 2,65%. Epsilon osiąga minimum po 1000 wyborów, co odpowiada około 7,4% budżetu tego treningu. Długość pakietów zmienia liczbę okazji do eksploracji. Szybkie wygaszenie może utrudniać odkrycie kompletnego łańcucha produkcji. To hipoteza.

Końcowy zakres Q wyniósł około 0,499719–0,500058 bez nasycenia. Przy Scale(100) odpowiada to w przybliżeniu −0,0562 do +0,0116 w jednostkach gry. Bliskość 0,5 sama w sobie nie świadczy o utracie precyzji. Nieznana akcja z początkowym Q równym 0,5 może wyprzedzać poznaną akcję z niewielką ujemną wartością.

1. Zapisuj odsetek zwycięstw bez dopasowania, liczbę remisów i różnicę między dwiema najlepszymi wartościami. Rozbij po rodzaju polecenia. Sprawdź, co prowadzi do wielokrotnego czyszczenia ofert.
2. Po wykazaniu osiągalnej poprawy porównaj obecny harmonogram i dłuższą eksplorację przy równym budżecie wyborów. Zachowaj niezależne, zamrożone EVAL. Nie zmieniaj jednocześnie nagrody, skali i progów.
3. Porównaj TURN_RETURN z ONE_STEP_TD na tym samym zadaniu. Wspólny cel tury nie przypisuje indywidualnej zasługi każdemu poleceniu. Sprawdź pakiety zawierające działanie korzystne i neutralne.
4. Zachowaj [granicę Scale](td_falcon_scale_analysis.md) do czasu sprawdzenia zakresu targetów z niedokładnym bootstrapem. Nie dobieraj L na podstawie samych zaobserwowanych Q. Zmieniona skala wymaga odrębnej konfiguracji i kontroli przepełnień.

## 8. P1 — timeout, koszt powtórzeń i bezpieczeństwo wyników

W epizodzie 30 przekroczono limit 30 s dla aktora. Zadziałało zabezpieczenie UnsafeDecisionError. Po wznowieniu z cp-20 przy limicie 300 s epizody 21–29 odtworzyły wyniki logiczne. Dłuższy limit pozwolił ukończyć próbę. Nie usunął źródła opóźnienia.

- Mierz p95 i maksimum czasu całego pakietu oraz liczbę jego kroków. W przypadku wolnej decyzji zapisz typ parametru, legalną i ograniczoną domenę, liczbę kategorii, aktywną diagnostykę oraz czasy poszczególnych faz.
- Zachowaj ochronę przed przejęciem modelu przez inny wątek po timeout. Nie ucz na zastępstwach. Przed resume zabezpiecz kopię niezatwierdzonych logów potrzebnych do diagnozy.
- Porównaj czas serializacji z kosztem utraty ostatnich epizodów. Przy długich epizodach rozważ częstszy zapis na granicy epizodu. Przed zmianą harmonogramu potwierdź zgodność RNG i wyników z treningiem nieprzerwanym.
- Nie wykonuj resume na archiwalnym target/b0 w celu benchmarku. Wczytaj model do izolowanego EVAL. Wersję konfiguracji porównaj z manifestem. Dla innego schematu uruchom nowy eksperyment.

## 9. Minimalna kontrola danych dla kolejnego agenta

Z poziomu worktree można sprawdzić liczby bez uruchamiania symulacji. Poniższe polecenie tylko czyta lokalne wyniki.

~~~powershell
@'
import json
from pathlib import Path
from statistics import mean

rows = [json.loads(s) for s in Path("target/b0/episodes.jsonl").read_text(encoding="utf-8").splitlines()]
train = [r for r in rows if r["mode"] == "train"]
valid = [r for r in rows if r["mode"] == "eval"]
for group in (train, valid):
    print(group[0]["mode"], len(group), sum(r["elapsed_s"] for r in group),
          len(set(r["welfare_end"] for r in group)))
for offset in range(0, len(train), 10):
    block = train[offset:offset+10]
    times = [r["stats"]["select_ns"] for r in block]
    ms = sum(t["n"] * t["mean"] for t in times) / sum(t["n"] for t in times) / 1e6
    print(block[-1]["episode"], block[-1]["final"]["categories"],
          round(sum(r["elapsed_s"] for r in block)), round(ms, 2))
for n in sorted(set(r["episode"] for r in valid)):
    block = [r for r in valid if r["episode"] == n]
    print(n, mean(r["welfare_end"] for r in block),
          mean(r["discounted_return"] for r in block))
'@ | python -
~~~

## 10. Kiedy wrócić do długiego treningu

- **Wydajność.** Porównywalny benchmark na zapisanych modelach, brak zbędnych skanów, test zgodności wyników i oszacowany czas kolejnej próby. Podaj sprzęt, liczbę pomiarów, rozgrzewkę i rozmiary domen.
- **Gospodarka.** Co najmniej jeden kontrolowany scenariusz, w którym znana legalna sekwencja poprawia mierzone kryterium względem STOP. Jeżeli nie uda się tego wykazać, oddaj reprodukcję pierwszej przeszkody i popraw ją przed strojeniem hiperparametrów.
- **Badanie.** Mały pilot ma wspólne warunki startowe, zdefiniowany budżet czasu i wyborów, niezależne treningi oraz stałą walidację. Raportuj też nieudane próby. Seedy końcowego TEST pozostają niewykorzystane.
- **Decyzja PM.** Po przejściu tych kontroli wybierz jeden kolejny eksperyment według dominującego problemu. Przy braku odkrywania użytecznej sekwencji zbadaj eksplorację. Przy braku transferu zbadaj encoder i progi. Przy dużym koszcie mimo ograniczenia diagnostyki zbadaj backend ART.
