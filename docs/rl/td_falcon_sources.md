# TD-FALCON — źródła i odwzorowanie równań

## Zakres weryfikacji

- [Tan, Lu i Xiao (2008), abstrakt](https://pubmed.ncbi.nlm.nih.gov/18269955/) potwierdza wspólne kategorie stanu, akcji i nagrody, wykorzystanie SARSA i Q-learningu oraz uczenie z opóźnioną informacją zwrotną. W projekcie wybrano wariant z maksimum po legalnych akcjach dla celu jednokrokowego.
- [Tan (2007), pełny tekst IJCAI](https://www.ijcai.org/Proceedings/07/Papers/173.pdf) stanowi podstawę numeracji wzorów poniżej. Sekcja 3 opisuje enumerację we wcześniejszym TD-FALCON. Implementujemy tę metodę. Bezpośrednie wyszukiwanie akcji z §3.2 pozostaje poza zakresem.
- [Xiao i Tan (2007), abstrakt](https://pubmed.ncbi.nlm.nih.gov/18179074/) opisuje zespoły agentów i zależność wyników od reprezentacji stanu oraz nagrody. Eksperymenty pojedynczego modelu nie weryfikują kooperacji.
- [Sutton i Barto (2018), wyd. 2](https://mitpress.mit.edu/9780262039246/reinforcement-learning/), [tekst §6.5](https://studylib.net/doc/27107482/rlbook2020), wzór (6.8), opisuje klasyczny krok Q-learningu. W kopii tekstowej część znaków matematycznych zniknęła. Zapis błędu sprawdzono również bezpośrednio pod wzorem (10) Tana.

Dla dwóch prac dostępnych przez PubMed zweryfikowano jedynie abstrakty. Nie przypisujemy im szczegółów implementacji ani numerów równań.

## Mapa wzorów Tana (2007)

Ścieżki są względne wobec `ml_brain/algorithms/td_falcon/`. Dla nieujemnych wektorów `|x| = Σᵢ xᵢ`, a `(x ∧ w)ᵢ = min(xᵢ,wᵢ)`. Kod dopełniający `(x,1−x)` ma normę równą wymiarowi wyjściowego wektora przed kodowaniem, także dla samych zer.

| Podstawa | Działanie | Kod |
|---|---|---|
| (1) | Aktywacja kategorii j to suma po kanałach k składników `cₖ \|xₖ ∧ wⱼₖ\| / (αₖ + \|wⱼₖ\|)`. | `art.py`, `choice` |
| (2) | Wygrywa największa aktywacja spośród niewykluczonych węzłów. | `art.py`, `search` |
| (3) | Każdy sprawdzany kanał musi spełnić `Mⱼₖ = \|xₖ ∧ wⱼₖ\| / \|xₖ\| ≥ ρₖ`. | `art.py`, `match`, `search` |
| §2 po (3) | Odrzucenie wyklucza węzeł na czas bieżącego wyszukiwania. W oryginalnym match tracking próg stanu rośnie tuż powyżej uzyskanego dopasowania, a następne wyszukiwanie zaczyna się od bazowego progu. | `art.py`, `search` |
| (4) | Dla stanu i akcji `w′ = (1−β)w + β(x ∧ w)`. Przy inicjalizacji jedynkami i β=1 otrzymujemy wprost x. | `art.py`, `update` |
| §3.1 | Z prawdopodobieństwem ε losujemy akcję, w przeciwnym razie maksymalizujemy Q. | `TDFalcon.select_action` |
| (9), (10) | Dla gotowego celu y błąd to `δ = y−Q`. Zwykły przyrost `α_td δ` zastępujemy przez `α_td δ (1−Q)`. | `model.py`, `bounded_q`, `TDFalcon.learn` |
| Tabela 1, kroki 5–6 oraz §4 | Sieć uczy się oszacowanej wartości. Kanał nagrody zawiera parę dopełniającą. | `TDFalcon.learn`, `TDFalcon.predict_q` |

W eksperymencie na polu minowym Tan stosował α kanałów (0,1 / 0,001 / 0,001), β=1, równe udziały po 1/3, progi (0,25 / 0,2 / 0,5), α TD=0,5 i dyskonto 0,9. To parametry konkretnego zadania z bezpośrednim dostępem do kodu. Konfiguracja projektu uwzględnia enumerację i potrzebę rozróżniania legalnych akcji.

## Adaptacje i granice

W funkcji `search` obliczenia z `choice` i `match` korzystają ze wspólnej sumy `fsum(map(min, ...))`. W ocenie uczestniczą tylko stan i akcja, ponieważ Q jest wyjściem. Domyślnie wyłączamy match tracking, aby odrzucenie innej akcji w identycznym stanie nie utrudniało dalszego wyszukiwania. Po włączeniu próg stanu rośnie do `max(ρ, nextafter(M, 1))`, najwyżej do 1. Przy idealnym dopasowaniu kolejne idealne dopasowanie pozostaje możliwe.

Projekt odczytuje pierwszą współrzędną pary wartości i zapisuje całą nową parę `(Q′,1−Q′)`. Zastosowanie (4) do pierwszej współrzędnej dałoby zawsze `w′ ≤ w` i zablokowałoby wzrost Q. Przykładowo przejście od 0,5 do 0,575 przez minimum dałoby przy β=1 parę (0,5 / 0,425), która już nie sumuje się do jedności. Nadpisanie jest decyzją projektową.

W (10) Tan wykorzystuje cel `r + γ maxₐ Q(s′,a)`. Tutaj za cel odpowiada zewnętrzna funkcja `episodes.transitions.training_batch`. W terminalu znika składnik przyszłej wartości. Przypisanie wspólnego celu całej turze jest konwencją projektu. Po przekształceniu celu do przedziału [0,1] krok ma postać `Q′ = (1−λ)Q + λy`, gdzie `λ = α_td(1−Q)` należy do [0,1]. Wynik pozostaje w zakresie jako kombinacja wypukła. Dla Q=0 otrzymujemy α_td y, a Q=1 pozostaje stałe także przy ujemnym błędzie. Ten mechanizm oraz współdzielone kategorie ograniczają możliwość przenoszenia wniosków o zbieżności tablicowego Q-learningu.

