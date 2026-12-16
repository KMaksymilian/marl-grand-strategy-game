# Weryfikacja TD-FALCON

## Punkt odniesienia

[Melton, Tanksley i Wunsch (2025), JOSS 10(114), 7764](https://doi.org/10.21105/joss.07764)
opisują [Adaptive Resonance Lib](https://github.com/NiklasMelton/AdaptiveResonanceLib).
Użyto [artlib 0.1.12](https://pypi.org/project/artlib/0.1.12/) (MIT) na Windows,
CPython 3.12.16, NumPy 2.5.5. [Lista wersji](../../ml_brain/reference_art/requirements.txt)
dotyczy wyłącznie eksperymentu porównawczego. W katalogu głównym repozytorium
wykonaj w PowerShell następujące polecenia. Sieci wymaga tylko instalacja.

~~~powershell
.venv/Scripts/python -m venv .ai/runs/td/B/venv
.ai/runs/td/B/venv/Scripts/python -m pip install -r ml_brain/reference_art/requirements.txt
.ai/runs/td/B/venv/Scripts/python -m ml_brain.reference_art.compare
~~~

[Test odniesienia](../../ml_brain/reference_art/compare.py) korzysta bezpośrednio
z trzech FuzzyART w TD_FALCON, jego FusionART.partial_fit, complement_code,
get_rewards oraz calculate_SARSA. Porównuje [Falcon](../../ml_brain/policies/td_falcon.py)
z tą implementacją przy granicach wejść 0 i 1, α ART 0,001, β 1, udziałach
(0,5 / 0,5 / 0) i progach (0,9 / 0,95 / 0). Przed próbą przyjęto zgodność
indeksów dokładną, atol 1e-12 i rtol 0 dla kodów, wag i wartości.

Wynik wykonania na pięciu kolejnych trójkach wejściowych był zgodny.
Indeksy po uczeniu wyniosły 0, 1, 2, 0, 3. Odczyty Q wyniosły 0,5 / 0,2 /
0,8 / 0,6 / 0,5. Osobno zmiana stanu i zmiana akcji wymusiły nowe kategorie.
Czwarty przykład przeszedł test dopasowania do pierwszej kategorii. Dla
sygnałów 0,5 i 0,7 minimum składowych R wyniosło [0,5 / 0,3], więc środek
przedziału [0,5 / 0,7] to 0,6. Test sprawdza skutki progów i pełne wagi po
każdej zmianie. Nie obejmuje wszystkich remisów ani trajektorii gry.

## Źródła i granice zgodności

| Publikacja i sprawdzone fragmenty | Decyzja w td_falcon.py | Sprawdzenie |
|---|---|---|
| [R1, Tan, Lu i Xiao (2008)](https://doi.org/10.1109/TNN.2007.905839), [pełny tekst](https://www.researchgate.net/publication/3304034_Integrating_Temporal_Difference_Methods_and_Self-Organizing_Neural_Networks_for_Reinforcement_Learning_With_Delayed_Evaluative_Feedback), III-A/B, V-A/B i V-D | search, predict, learn oraz wybór spośród dostępnych akcji, domyślne Q 0,5 | compare.py porównuje dopasowanie i odczyt dla znanych par |
| R1 V-C (9–12, 17), [R5, Tan (2007)](https://ijcai.org/proceedings/2007/0173.pdf) §3, (10) | td_update, maksimum kolejnego stanu i osobna kontrola bounded | compare.py wymusza eksplorację w SARSA |
| R5 §2 (1–4), §3.1 | suma ważona ilorazów wyboru, maksimum, testy progowe w kanałach i uczenie przez minimum elementowe, eksploracja ε-greedy | compare.py porównuje numery kategorii i wagi z FusionART |

W pełnym tekście R1 narzędzie odczytało opis i numery równań, ale pominęło
symbole matematyczne, w tym w (6–7). Weryfikacja zapisu wszystkich równań
R1 pozostaje otwarta. W R5 dostępny był dokładny zapis (1–4) i (10).
Odczyt środka przedziału przyjęto według artlib. Projekt używa stałych progów
przy ponownym wyszukiwaniu oraz testuje dopasowanie również w predykcji.
R5 opisuje także podnoszenie progu stanu po niedopasowaniu i bezpośredni
dostęp do kodu. Tu enumerujemy dopuszczone plany.

W eksperymencie porównawczym wszystkie trzy kanały używają fuzzy AND.
W treningu Learner włącza replace_value, aby kolejne sygnały TD mogły
zmieniać R w obu kierunkach także wewnątrz dotychczasowego przedziału.
Przy β równym 1 nadpisuje R. To adaptacja poza zakresem porównania wag.

Dla gęstych wypłat skala natychmiastowej nagrody wynosi 1−γ. Przy Q=0,5,
r=1, γ=0,95 i α TD=0,1 oba warianty otrzymują 0,05. W wykonanej próbie
artlib SARSA dla wybranej następnej akcji 0,2 dała 0,474. Projektowy
Q-learning dla maksimum 0,8 dał 0,531. Przy terminalu daje 0,455.
R5 (10) mnoży zmianę przez 1−Q. Kontrola bounded z tą samą skalą nagrody
dałaby 0,5155. Historyczny wzór z surowym r=1 dałby 0,563 i przy gęstych
dodatnich nagrodach nie zapewnia sam z siebie odpowiedniego zakresu celu.
Skale, parametry i sposób obsługi terminalu są decyzjami projektu.
