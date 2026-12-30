# 1. Od kontraktu decyzji do pierwszej uczącej się osady

## Decyzja i jej skutek

Na początku trzeba było ustalić, co jest jednym krokiem uczenia. Osada lub państwo widzi stan z początku tury i składa pakiet poleceń. Wybiera rodzaj polecenia, a następnie jego parametry spośród legalnych opcji. Może zakończyć pakiet przez STOP. Gra rozlicza działania wszystkich aktorów w Rust. Dopiero po rozliczeniu wiadomo, które polecenia wykonała i jak zmieniła się sytuacja aktora. Historia pakietu pozwala odróżnić kolejne wybory podjęte na podstawie tej samej obserwacji.

## Kontrole TD-FALCON

Najpierw model sprawdzono w zadaniach ze znanymi wypłatami. W zadaniu B najlepsza akcja zależała od jednego z trzech kontekstów. Dla każdego z pięciu badanych ziaren średnia nagroda zamrożonej polityki wzrosła z 0,333 do 1,000. W zadaniu C nagroda przychodziła dopiero po drugim wyborze. Model nauczył się sekwencji CB. Obie kontrole pokazują, że implementacja potrafi wykorzystać sygnał w tych warunkach. Skuteczność w gospodarce z wieloma aktorami wymaga osobnego pomiaru. [Wyniki kontroli syntetycznych](https://github.com/KMaksymilian/marl-grand-strategy-game/blob/8ae36ef/docs/rl/td_falcon_results.md)

## Reprezentacja i nagroda

Eksperymenty z reprezentacją semantyczną badały, jak przekazać polityce znaczenie wyboru, gdy lista budynków, zasobów lub celów zależy od osady. Maska ogranicza wybór do dostępnych opcji. Sposób kodowania nadal decyduje, które sytuacje model potrafi odróżnić. Nagroda osady mierzy zmianę dobrobytu między turami. Powiązanie jej z decyzją wymaga zachowania tożsamości aktora i kolejności wykonanych wyborów. [Reprezentacja semantyczna](https://github.com/KMaksymilian/marl-grand-strategy-game/blob/8ae36ef/docs/rl/semantic.md)

## Pierwszy trening online

Następnie połączono model z mostem Rust. W pilocie jedna osada uczyła się przez 100 tur. Model wykonał 526 aktualizacji i utworzył 320 kategorii. Te liczniki potwierdzają, że doświadczenia z gry docierały do modelu. Ocena jakości strategii wymaga porównania zamrożonej polityki z botami na wspólnych scenariuszach i ziarnach. Trening wielu osad i państw był kolejnym celem projektu. [Pilot online](https://github.com/KMaksymilian/marl-grand-strategy-game/blob/8ae36ef/docs/rl/online.md)
