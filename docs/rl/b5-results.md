# TD-FALCON — koszt decyzji i wyniki treningu osady

**B.5A.** Dla modelu z 9477 kategoriami ART i 10 legalnymi opcjami mediana czasu jednej decyzji wyniosła **118,4 ms w Pythonie, 6,32 ms na CPU i 3,43 ms na CUDA** (Ryzen 9 7950X, RTX 4070 Ti SUPER, float64). Pomiar obejmował kodowanie i wybór akcji poza symulacją Rust. W osobnej próbie ze 100 opcjami CPU było szybsze w całym badanym zakresie. Pełne pomiary zawiera [historyczny benchmark](https://github.com/KMaksymilian/marl-grand-strategy-game/blob/6f7cafc/docs/rl/b5-benchmark.md).

**B.5B.** Na mapie `reference-trade` trenowała jedna osada. Żaden z finalistów nie uzyskał przewagi w dobrobycie. W kontroli po 100 turach ręczna sprzedaż ziarna dała 1410 złota, heurystyka 1110, a bezczynność 450. W osobnej próbie magazynowej modele M0 i M2 wybrały lepszy priorytet w 2, 0 i 2 z czterech sytuacji walidacyjnych dla kolejnych seedów. Stała reguła „najpierw chleb” dawała 2/4.

[Odtworzenie B.5B](https://github.com/KMaksymilian/marl-grand-strategy-game/blob/d75fd18/docs/rl/b5b-run.md) · [Aktualna instrukcja treningu](batch.md)
