# Bibliografia RL / TD-FALCON

[R1] Tan, A.-H., Lu, N., Xiao, D. (2008). Integrating Temporal Difference Methods and Self-Organizing Neural Networks for Reinforcement Learning With Delayed Evaluative Feedback. IEEE Transactions on Neural Networks, 19(2), 230–244. https://doi.org/10.1109/TNN.2007.905839, https://pubmed.ncbi.nlm.nih.gov/18269955/. Główna podstawa algorytmu TD-FALCON i wariantów TD. Zakres weryfikacji podano w science.md.

[R2] Xiao, D., Tan, A.-H. (2007). Self-Organizing Neural Architectures and Cooperative Learning in a Multiagent Environment. IEEE Transactions on Systems, Man, and Cybernetics, Part B, 37(6), 1567–1580. https://doi.org/10.1109/TSMCB.2007.907040. Podstawa eksperymentów z niezależnymi agentami TD-FALCON, reprezentacją skompresowaną i potencjalnymi strategiami współpracy. Ich wyniki w zadaniach nawigacyjnych nie dowodzą wyników w tej grze.

[R3] Fan, Z., Peng, N., Tian, M., Fain, B. (2023). Welfare and Fairness in Multi-objective Reinforcement Learning. AAMAS, 1991–1999. https://arxiv.org/abs/2212.01382, https://scholars.duke.edu/publication/1597727. Inspiracja do nieliniowego równoważenia celów (Nash social welfare). Praca optymalizuje funkcję długoterminowych zwrotów, a nie proponowaną tu agregację na turę.

[R4] Hayes, C. F. et al. (2022). A practical guide to multi-objective reinforcement learning and planning. Autonomous Agents and Multi-Agent Systems, 36, 26. https://doi.org/10.1007/s10458-022-09552-y. Rozróżnienie wielokryterialnego problemu, skalaryzacji i użyteczności zwrotów; uzasadnienie jawnych preferencji i raportowania składowych.

[R5] Tan, A.-H. (2007). Direct Code Access in Self-Organizing Neural Networks for Reinforcement Learning. IJCAI, 1071–1075. https://ijcai.org/proceedings/2007/173. Opis trzech kanałów fusion ART, wyboru akcji, bounded Q-learning i alternatywy direct code access. W MVP action enumeration po legalnych akcjach.

[R6] Terry, J. K. et al. (2021). PettingZoo: Gym for Multi-Agent Reinforcement Learning. NeurIPS 34. https://proceedings.neurips.cc/paper/2021/hash/803f7c4c3ff61b71be53a0c803bfb57f-Abstract.html, https://pettingzoo.farama.org/. Wzorzec API i semantyki sekwencyjnej/równoczesnej, nie wymóg zależności.

[R7] Agarwal, R., Schwarzer, M., Castro, P. S., Courville, A. C., Bellemare, M. G. (2021). Deep Reinforcement Learning at the Edge of the Statistical Precipice. NeurIPS 34. https://proceedings.neurips.cc/paper/2021/hash/f514cec81cb148559cf475e7426eed5e-Abstract.html, https://agarwl.github.io/rliable/. Replikacje, niepewność, bootstrap, solidne raportowanie; adaptacja do projektu, nie twierdzenie o wymaganej liczbie seedów.

[R8] Skalse, J., Howe, N., Krasheninnikov, D., Krueger, D. (2022). Defining and Characterizing Reward Gaming. NeurIPS 35. https://proceedings.neurips.cc/paper_files/paper/2022/hash/3d719fee332caa23d5038b8a90e81796-Abstract-Conference.html. Uzasadnienie oddzielnych miar sukcesu i testów maksymalizacji proxy.

[R9] Ng, A. Y., Harada, D., Russell, S. (1999). Policy Invariance Under Reward Transformations: Theory and Application to Reward Shaping. ICML. https://wordpress.andrewng.org/index.php/publication/policy-invariance-under-reward-transformations-theory-and-application-to-reward-shaping/. Opcjonalny shaping, właściwe dyskonto i warunki zachowania polityki.

[R10] Li, Z., Wellman, M. P. (2024). A Meta-Game Evaluation Framework for Deep Multiagent Reinforcement Learning. IJCAI, 148–156. https://doi.org/10.24963/ijcai.2024/17, https://ijcai.org/proceedings/2024/17. Inspiracja do matchupów, cross-play i oceny niepewności w MARL, bez obowiązku implementowania pełnego meta-game.

[R11] Melton, Tanksley i Wunsch (2025). Adaptive Resonance Lib. JOSS 10(114), 7764. https://doi.org/10.21105/joss.07764. Oprogramowanie referencyjne [artlib 0.1.12](https://pypi.org/project/artlib/0.1.12/).

## Powiązania z implementacją

- R1, R5 i R11 są powiązane z kodem i testami w [notatce naukowej](science.md). Podano tam również ograniczenia odczytu R1.
- R2 motywuje odrębne modele w `training.initial`. Izolację sprawdzają `test_td_falcon` oraz `scripts/verify_td.py`.
- R3, R4 i R8 stanowią kontekst projektu `RewardCalculator`, testów `test_td_reward` i osobnych kryteriów sukcesu w `test_td_metrics`.
- R6 inspiruje rozdzielenie terminalu i ucięcia w `MarlEnvironment`. Zobacz `test_td_marl`.
- R7 i R10 motywują porównania w `td_experiment` i przedziały z `td_metrics.paired_bootstrap`. Testy obejmują podział map, wybór i agregację bloków.
- R9 opisuje opcję do dalszych badań. Wariant v1 nie stosuje shapingu.

Pozycje R2–R4 i R6–R10 pochodzą z przekazanej bibliografii. Nie replikowano ich doświadczeń. Parametry i progi są decyzjami projektu.
