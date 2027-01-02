# Uczenie agentów w symulacji

Aby uruchomić eksperyment, przejdź do [instrukcji treningu osady](04-trening.md). Obecnie uczy się jedna osada w świecie z wieloma aktorami. Pozostałe osady i państwa prowadzą polityki referencyjne.

| Kolejność prac | Co ustalono |
|---|---|
| 1. [Od poleceń do uczenia online](01-podstawy.md) | Jak agent buduje pakiet decyzji i dostaje nagrodę po turze. |
| 2. [Pilotaż i eksperymenty Batch B](02-eksperymenty.md) | Czy trening można wznowić, ile kosztuje wybór i czy osada poprawia dobrobyt. |
| 3. [SARSA(λ) i prognoza gospodarcza](03-decyzje-gospodarcze.md) | Jak przypisać opóźnioną nagrodę i porównać skutki dostępnych działań. |
| 4. [Obecny trening](04-trening.md) | Jak uruchomić, wznowić i ocenić model po konsolidacji. |
| 5. [Pełny epizod na kontynencie](05-kontynent.md) | Jakie decyzje wpływają na dobrobyt i czy uczona osada potrafi je wybrać. |

[Protokół oceny](06-protokol.md) i [wynik pełnej decyzji gospodarczej](07-pelna-decyzja.md) obejmują test jednej uczącej się osady na trzech odłożonych wariantach.

[Płaski MARL](08-plaski-marl.md) opisuje wspólny trening osad, testy izolacji i sparowane porównanie polityk.

Pełne raporty, bibliografia, pomiary i wcześniejsze plany prac są w [archiwum dokumentacji sprzed scalenia opisów](https://github.com/KMaksymilian/marl-grand-strategy-game/tree/8ae36ef/docs/rl).
