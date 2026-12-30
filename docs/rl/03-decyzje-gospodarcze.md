# 3. SARSA(λ) i prognoza gospodarcza

**Opóźniona nagroda.** W pierwszych próbach `TURN_RETURN` przypisywał wspólny cel dobrowolnym wyborom z pakietu. Następnie wprowadzono SARSA(λ), która uwzględnia kolejną wybraną akcję i rozprowadza korektę na wcześniejsze decyzje. Doprecyzowano zakończenie trajektorii przy limicie przebiegu, turach wymuszonych i przejęciu osady. W kontrolowanym zadaniu magazynowym M0 i M2 osiągnęły po 4/12 trafień z `TURN_RETURN` i po 12/12 z SARSA(λ).

**Prognoza przed decyzją.** W etapie P1 Rust zaczął obliczać lokalne skutki pakietu i wariantów kolejnej akcji na kopii stanu osady. Enkoder `economic_v2` wykorzystuje m.in. przewidywaną produkcję, zużycie i straty. Przy budowie ocenia pełną domenę legalnych pól przed ograniczeniem listy do ośmiu. Przy handlu uwzględnia możliwości legalnych partnerów przed wyborem odbiorcy.

**Walidacja.** Po dodaniu mieszanych potrzeb do treningu `economic_v2` wybrał najlepszą opcję w 6/6 prób nowej walidacji magazynowej, a wcześniejszy M2 w 3/6. Mierzono pojedynczą decyzję przy znanych skutkach alternatyw. Przewaga gospodarcza w pełnej grze wieloagentowej pozostaje do sprawdzenia. [Wyniki P1](https://github.com/KMaksymilian/marl-grand-strategy-game/blob/d75fd18/docs/rl/p1-evaluation-report.md)

**Konsolidacja.** Docelowy trening połączył prognozę Rust, `economic_v2` i tensorową SARSA(λ). Korekta zbioru legalnych pól zmieniła cechy budowy. Historyczne checkpointy z manifestem v1 odtwarza się na rewizji `d75fd18`. W krótkiej próbie CPU po migracji trening ciągły i wznowiony dały identyczny plik modelu.
