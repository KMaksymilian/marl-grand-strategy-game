# TD-FALCON Core

> Eksperyment historyczny na rewizji `d75fd18`. Aktualny trening opisuje [instrukcja batch](batch.md).

[Mapa równań i źródeł](td_falcon_sources.md) · [Eksperymenty i benchmark](td_falcon_results.md) · [Kontrakt Sequential RL](README.md)

## Użycie

```python
from ml_brain.algorithms.td_falcon import Config, Mode, Scale, TDFalcon

model = TDFalcon(Config(2, 1, seed=7))
state, actions = (.1, .9), [(0.,), (1.,)]
action = model.select_action(state, actions)
model.learn(state, action, .8)
model.save("agent.json")
restored = TDFalcon.load("agent.json")
restored.mode = Mode.EVAL
print(restored.score_actions(state, actions), restored.get_metrics())
```

Model przyjmuje niepuste sekwencje liczb z [0,1]. Dla ustalonych granic cechy
`art.normalize` stosuje (x−low)/(high−low) i odrzuca przekroczenia.
Stan i akcja po kodowaniu dopełniającym mają długości 2S i 2A.
Każdy węzeł F2 przechowuje ich prototypy i dwie współrzędne wartości.
Q jest wyłącznie wyjściem, więc udział i próg kanału Q są stale zerowe.
`search` sortuje węzły malejąco według wyboru, przy remisie według kolejności
utworzenia. Reset pomija niedopasowany węzeł. Przy progu 1 wymagamy
identycznych wektorów, żeby zaokrąglenie sumy nie połączyło różnych akcji.
Dla zerowego wejścia pomocniczy match zwraca 1, po kodowaniu norma zawsze
jest dodatnia. Brak rezonansu daje initial_q. Tylko learn zatwierdza wtedy
domyślny węzeł jedynkowy przez szybki zapis trzech kanałów. Kolejny taki
węzeł pozostaje niejawny. Nie ma usuwania kategorii.

## Parametry Config

| Pole | Domyślnie | Znaczenie |
|---|---:|---|
| state_dim, action_dim | wymagane | dodatnie S, A przed kodowaniem |
| state_alpha, action_alpha | 0,001 | dodatnie stałe mianownika wyboru |
| state_share | 0,5 | udział stanu, akcja otrzymuje 1−udział |
| state_vigilance, action_vigilance | 0,75 / 1 | minima dopasowania |
| tracking | False | lokalne podnoszenie progu po resecie |
| state_beta, action_beta | 1 / 1 | tempo ART przy ponownym użyciu |
| initial_q, alpha_td | 0,5 / 0,5 | prior i tempo bounded TD |
| epsilon_start, epsilon_end | 0,20 / 0,02 | krańce interpolacji liniowej |
| epsilon_steps, seed | 1000 / 0 | długość harmonogramu i ziarno |
| saturation | 0,01 | maksymalna odległość od 0 lub 1 |
| zewnętrzny Discount | 1 / 0,99 / 0 | krok wewnętrzny, tura, terminal |

To ustawienia startowe do eksperymentów. Równe udziały i małe dodatnie
stałe traktują oba wejścia symetrycznie. β=1 umożliwia uczenie jednorazowe.
Dla t wyborów TRAIN udział końcowego epsilon wynosi min(t/epsilon_steps,1).
Eksploracja losuje jednostajnie po pozycjach. Zachłannie wygrywa pierwsze
maksimum. EVAL ustawia epsilon na zero, nie pobiera liczb losowych i odrzuca
learn. Predykcja i score_actions nie zmieniają liczników w żadnym trybie.

## Skala zwrotów i kontrakt etapu 3

Zewnętrzny adapter Learner powinien mapować DecisionState i legalne indeksy
na wektory w stabilnej kolejności. Trzeba zachować mapowanie odwrotne do
indeksów, zapewnić rozróżnialność akcji i pomijać wybory wymuszone.
Dla podpisanych zwrotów ustalić jeden wspólny B>0 i użyć Scale(B).
Przykład przepływu dla funkcji kodujących stan s, akcję a i listę legalnych
wektorów legal oraz oryginalnego pakietu steps

```python
def max_q(state):
    return scale.decode(max(model.score_actions(s(state), legal(state))))

batch = training_batch(steps, max_q, strategy)
targets = [scale.encode(edge.target) for edge in batch]
for edge, target in zip(batch, targets):
    model.learn(s(edge.state), a(edge.action), target)
```

Funkcja f(G)=½+G/(2B) zachowuje kolejność i wartości oczekiwane po
przekształceniu afinicznym. Odwrotność to B(2q−1). Dla celu surowego
r+dG otrzymujemy f(r+dG)=r/(2B)+(1−d)/2+dq. Kodowanie każdej nagrody
osobno dodałoby przy każdym kroku przesunięcie ½ i mogłoby premiować
dłuższe trajektorie. Dlatego bootstrap wraca do jednostek środowiska,
nagroda pozostaje surowa, a kodowanie następuje raz po training_batch.
Dla terminala d=0, przy ucięciu z następnym stanem pozostaje bootstrap.
TURN_RETURN domyślnie bierze ostatnią krawędź, ONE_STEP_TD każdą
wybieralną po scaleniu wymuszeń. Obie strategie zamrażają cele przed learn.

Przy |r|≤R na turę i γ<1 wystarcza B≥R/(1−γ), jeśli wewnętrzne nagrody
wynoszą zero. Przy γ=1 i najwyżej H nagradzanych turach B≥HR ogranicza
rzeczywisty zwrot. Przybliżony bootstrap może nadal przekroczyć zakres.
Warto dobrać zapas, uwzględnić pozostały horyzont w stanie i monitorować
przekroczenia. Adapter zgłasza ValueError, nie przycina. Bez ograniczenia
zwrotu brak gwarancji dla stałego B. Dobór B wpływa na tempo uczenia
przez czynnik 1−Q, a Q=1 jest pochłaniające. Niezmienność rankingu
dokładnych zwrotów nie gwarantuje identycznej polityki po skończonym treningu.

## Diagnostyka i odtwarzanie

get_metrics liczy aktywacje istniejących węzłów i odrzucenia wyłącznie
w learn. Częstość rezonansu to aktywacje / aktualizacje. Średni błąd
bezwzględny dotyczy wszystkich aktualizacji, statystyki Q i nasycenia
dotyczą bieżących kategorii, bez ważenia popularnością. Pusta baza
raportuje initial_q i zerowe udziały. Udział eksploracji mierzy losowania,
również gdy wypadła akcja zachłanna.

JSON v1 zawiera Config, tryb, wagi, liczniki, sumę błędów i stan random.Random.
Zapis podmienia plik po zapisaniu kopii tymczasowej. Odczyt sprawdza
SHA-256, wersję, wymiary, zakresy i liczniki. Suma wykrywa uszkodzenia,
nie uwierzytelnia autora. Do wznowienia użyć tego samego środowiska Python,
kolejności kandydatów i zewnętrznych ustawień Scale, Discount oraz strategii.
Checkpoint modelu nie zawiera symulatora ani konfiguracji zewnętrznego adaptera.

Dla N kategorii pojedyncze wyszukiwanie kosztuje O(N(S+A)+N log N).
Enumeracja mnoży koszt przez liczbę kandydatów. Wysoka czujność i duże
przestrzenie mogą prowadzić do wzrostu pamięci, niska czujność do łączenia
różnych sytuacji. Przed treningiem gry trzeba skalibrować granice i progi.

## Weryfikacja z katalogu repozytorium

```powershell
python -m unittest ml_brain.tests.test_td_falcon
python -m unittest discover -s ml_brain/tests
python -m ml_brain.scripts.td_falcon_experiments
```
