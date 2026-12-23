# Podstawy naukowe decyzji sekwencyjnych

W pozycjach 2–5 zweryfikowano pełne teksty PDF. Dla pozycji 1 i 6
udało się potwierdzić metadane i abstrakty w PubMed. Wnioski z tych
dwóch prac ograniczamy do treści abstraktów.

## Opóźniona informacja zwrotna i wybór akcji

1. A. H. Tan, N. Lu, D. Xiao (2008).
   [Integrating Temporal Difference Methods and Self-Organizing Neural Networks for Reinforcement Learning With Delayed Evaluative Feedback](https://doi.org/10.1109/TNN.2007.905839).
   [Abstrakt](https://pubmed.ncbi.nlm.nih.gov/18269955/) opisuje połączenie
   ART z metodami różnic czasowych oraz uczenie z opóźnioną informacją zwrotną.
   W symulacji dopiero rozliczenie wspólnej tury pozwala ocenić skutki pakietu.
   Zapis przejść oddziela ten moment od przyszłej aktualizacji modelu.
2. A. H. Tan (2007).
   [Direct Code Access in Self-Organizing Neural Networks for Reinforcement Learning](https://www.ijcai.org/Proceedings/07/Papers/173.pdf).
   Autor opisuje wyszukiwanie pasującego węzła bez osobnego szacowania wartości
   każdej akcji. Przyszła polityka może zmieniać sposób wyszukiwania. Nadal
   musi wskazać legalnego kandydata z bieżącej domeny. Dlatego interpretacja
   wyboru wymaga znajomości etapu i znaczenia kandydata.

## Rozkład działania i upływ czasu

3. S. J. Majeed, M. Hutter (2020).
   [Exact Reduction of Huge Action Spaces in General Reinforcement Learning](https://arxiv.org/pdf/2012.10200).
   Autorzy kodują akcję jako ciąg symboli o ustalonej długości i analizują
   relację dyskontowania w obu procesach. Nasze pakiety mają zmienną długość,
   więc nie zakładamy, że dowód równoważności obejmuje symulację.
   Przyjmujemy własną konwencję zegara. Dla dowolnej liczby wyborów
   wewnętrznych iloczyn domyślnych współczynników do kolejnej tury wynosi
   `1^n × 0,99 = 0,99`. Nagroda za turę pojawia się raz, po rozliczeniu.
4. C. Bamford, A. Ovalle (2021).
   [Generalising Discrete Action Spaces with Conditional Action Trees](https://arxiv.org/pdf/2104.07294).
   W drzewie warunkowym wcześniejsze wybory ograniczają kolejne gałęzie.
   W naszym przypadku po wyborze typu polecenia obowiązuje domena jego
   parametrów. Po dodaniu polecenia trzeba ponownie pobrać legalne opcje
   z istniejącego mechanizmu budowy pakietu. Maska sprzed wyboru może być
   już nieaktualna.
5. F. Pardo, A. Tavakoli, V. Levdik, P. Kormushev (2018).
   [Time Limits in Reinforcement Learning](https://proceedings.mlr.press/v80/pardo18a/pardo18a.pdf).
   Autorzy rozróżniają skończony horyzont zadania i limit narzucony przy
   zbieraniu próbek. W pierwszym przypadku agent potrzebuje informacji
   o pozostałym czasie, a na końcu zadania dyskonto wynosi zero.
   W drugim można wykorzystać wartość ostatniego poprawnego stanu do
   oszacowania dalszego zwrotu. Błąd mostu bez potwierdzonego wyniku
   nie dostarcza wiarygodnej próbki do uczenia.

## Wielu aktorów

6. D. Xiao, A. H. Tan (2007).
   [Self-Organizing Neural Architectures and Cooperative Learning in a Multiagent Environment](https://pubmed.ncbi.nlm.nih.gov/18179074/).
   Autorzy badali zespoły TD-FALCON w nawigacji po polu minowym i w zadaniu
   pościgu. W naszej symulacji państwo i osada mogą mieć ten sam numer.
   Osobna trajektoria dla pary rola–identyfikator pozwala zachować lokalną
   perspektywę każdego aktora nawet przy przyszłej nagrodzie zespołowej.
   Skuteczność współpracy w tej grze wymaga osobnego eksperymentu.
