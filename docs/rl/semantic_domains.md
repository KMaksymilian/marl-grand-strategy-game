# Domeny sekwencyjne

Bez konfiguracji pozostaje pełny kursor. Ten sam obiekt
`domains=DomainConfig(bins=16, strategy="context", space=None)` należy przekazać
do `initial_state`, `build_packet` oraz `rl.replay_trace`. W `run_episode`
wystarczy jedno przekazanie, obejmujące TRAIN, EVAL i bootstrap.

1. `policy_packet` otwiera CandidatePacket według kontraktu. Po każdym wyborze
   ponownie pobieramy aktualny etap. Liczność surową podaje `raw_count`.
   Budżet państwa pochodzi z kursora po zakończonych subsydiach, bez symulacji
   skutków rozliczenia. Dla osady ten interfejs zwraca brak informacji.
2. Opcjonalny PolicySpace wymaga V3. Ogranicza np. lokalizacje i ceny, może
   też zastąpić rozwinięcie magazynu strategią. Wtedy `policy_count` opisuje
   inny parametr niż surowy. `environment_forced` mówi o pojedynczej opcji
   surowego etapu, `forced` o pojedynczej opcji pokazanej polityce.
3. Na tym wyniku numeric.discretize redukuje tylko wielkości liczbowe.
   Uniform używa rang, log rozkłada rangi geometrycznie po przesunięciu o 1,
   context rezerwuje dodatkowo legalne wartości 1, poziomy cen z profilu,
   iloraz złota i jednostek, zapasy, potrzeby, deficyt, pracowników lub
   ułamki budżetu zależnie od parametru. Są to heurystyki. Powtórzone rangi
   uzupełniamy równomiernie. Krańce to pierwsza i ostatnia opcja kursora.
   Dla rate_bits obowiązuje istniejąca siatka rzeczywistych stawek,
   z rzeczywistymi bitami binary32 i preferencją +0. Może pozostać jeden punkt.
4. `Head.valid_indices` zachowuje dziury. Selection lokalizuje surową wartość
   przez local_index, następnie kursor weryfikuje ją ponownie. Replay sprawdza
   także zgodność całego etapu. Nie powstaje gęsta maska uint32.

## Pokrycie cen

Pomiar deterministyczny. Dla n i strategy z tabeli uruchomiono
`discretize(CandidateStage("price_per_unit", range(2**32)), n, strategy=strategy, anchors=(*TRADE_PRICE_LEVELS, 200)).options`.
Para oznacza liczbę trafionych poziomów z 11 w TRADE_PRICE_LEVELS oraz
liczbę reprezentantów w przedziale 1–100.

| n | uniform | log | context |
|---|---|---|---|
|8|0 / 0|0 / 1|6 / 6|
|16|0 / 0|1 / 3|11 / 11|
|32|0 / 0|3 / 6|11 / 12|
|64|0 / 0|4 / 12|11 / 14|

16 to najmniejsza sprawdzona liczba pokrywająca te poziomy w context.
Siatka używa ich wprost, więc jest to kontrola pokrycia, bez wniosku
o zysku ekonomicznym.
