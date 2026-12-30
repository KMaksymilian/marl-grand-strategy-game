# 2. Pilotaż i eksperymenty Batch B

**Pilot.** Na mapie `reference-trade` jedna osada trenowała przez 50 epizodów po 25 tur. Oceniano zamrożoną politykę na trzech stałych seedach. Po przekroczeniu limitu czasu wznowiono trening z checkpointu po 20. epizodzie. Powtórzone epizody 21–29 miały zgodne decyzje, nagrody i liczniki.

**B.5A — koszt decyzji.** Dla 9477 kategorii ART i 10 legalnych opcji mediana wyboru wyniosła 118,4 ms w Pythonie, 6,32 ms na CPU i 3,43 ms na CUDA (Ryzen 9 7950X, RTX 4070 Ti SUPER). Pomiar obejmował kodowanie i wybór poza symulacją Rust. W osobnej próbie ze 100 opcjami CPU było szybsze w całym badanym zakresie.

**B.5B — jakość decyzji.** W głównym porównaniu żaden z finalistów nie uzyskał przewagi w dobrobycie. W eksperymencie kontrolnym po 100 turach ręczna sprzedaż ziarna dała 1410 złota, heurystyka 1110, a bezczynność 450. W osobnym zadaniu magazynowym modele M0 i M2 wybrały lepszy priorytet w 2/4, 0/4 i 2/4 sytuacji dla trzech kolejnych seedów. Stała reguła „najpierw chleb” osiągała 2/4.

Sprzedaż pokazała, że decyzja może poprawić wynik dopiero po kilku turach. Kolejny etap badał przypisywanie takiej nagrody wcześniejszym wyborom. [Historyczny protokół i wyniki](https://github.com/KMaksymilian/marl-grand-strategy-game/blob/d75fd18/docs/rl/b5b-pm.md)
