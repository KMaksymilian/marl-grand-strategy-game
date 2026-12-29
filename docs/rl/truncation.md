# Rozliczenie przerwanego przebiegu SARSA(λ)

> Eksperyment historyczny na rewizji `d75fd18`. Aktualny trening opisuje [instrukcja batch](batch.md).

Runner resetuje symulację przy każdym wywołaniu. Dlatego zapisuje model po
rozliczeniu przebiegu. Checkpoint batch zawiera również licznik epizodów,
kontrakt i pozycję w metrykach. Wznowienie wykorzystuje RNG zapisany w modelu
i następny seed środowiska. Nie obsługujemy zapisu świata w środku tury.

* W chwili osiągnięcia limitu zbieramy pary aktor–okres kontroli z aktywnymi
  śladami. Pusta ścieżka nie zużywa RNG na wybór akcji kontynuacji.
* Gdy wszyscy oczekujący mogą wybierać, próbkujemy akcje przed pierwszą
  korektą wspólnego modelu. Również dobrowolny STOP jest prawidłowym wyborem.
* Jeżeli choć jedna osada musi wykonać STOP, rozgrywamy rzeczywistą wspólną
  turę. Dla aktora, który już może wybierać, pierwsza wykonana decyzja
  zastępuje próbkę graniczną. Nie rozpoczyna nowego uczonego przejścia.
  Pozostali kontrolerzy nadal działają, więc ich faktyczne akcje mogą
  zużyć RNG. Fallback i timeout po potwierdzonym kroku przekazują nagrodę
  do oczekującego przejścia. Nie tworzą śladów.
* Kolejne wymuszenia sumują rzeczywiste zdyskontowane nagrody. Obowiązuje
  ten sam horyzont wygasania śladów co podczas ciągłego przebiegu. Limit
  techniczny sam z siebie nie zeruje wartości kontynuacji. Zakończenie
  świata, utrata aktora i zmiana właściciela kończą okres kontroli.
* Raport zachowuje przyczynę przerwania. Pole `turns` liczy budżet,
  `closure_turns` liczy dodatkowe kroki. Zdarzenia `turn` i `actor_turn`
  rozdziela flaga `closure`. Sumy nagród obejmują potwierdzone kroki
  łącznie z domknięciem. Awaria kroku wciąż przerywa zapis.

Po zbudowaniu simulation_bridge uruchom
`python -m unittest ml_brain.tests.test_rollout_closure ml_brain.tests.test_sarsa ml_brain.tests.test_online_pilot ml_brain.tests.test_batch`.
Testy ograniczają legalne maski w rzeczywistych turach oraz porównują
prototypy, metryki i zwroty dla identycznych seedów przy różnym budżecie.
