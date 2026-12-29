# Weryfikacja migracji economic_v2

Porównanie wykorzystuje scenariusz `reference-trade.toml`, seed planu 42,
dwa epizody po pięć tur, trace i most Rust w trybie debug. Seedy światów
wyniosły 499187622 i 1022070786. Obie wersje działały na tym samym
komputerze z Pythonem 3.13 i PyTorch 2.12.0+cpu, z pamięcią float64.
Próbą odniesienia był batch na rewizji `d75fd18` z profilem `economic_v2`
i regułą `sarsa_lambda`.

| Wersja | Wybory zmierzone przez `selection_finished` | Mediana | Średnia | Maksimum | Fallbacki uczącej się osady |
|---|---:|---:|---:|---:|---:|
| d75fd18 | 20 | 4,90 ms | 7,53 ms | 60,46 ms | 0 |
| Po migracji | 20 | 4,71 ms | 4,37 ms | 7,46 ms | 0 |

Jest to pojedynczy krótki pomiar ciągłego treningu, obejmujący rozgrzewkę.
Limit aktora wynosił 30 s. Liczniki treningowe po dziesięciu turach
wyniosły 22 wybory modelu, 20 aktualizacji i 18 kategorii. Pomiar czasu
dotyczy wywołań zarejestrowanych przez diagnostykę.

Na każdej wersji porównano jeden proces wykonujący oba epizody z dwoma
osobnymi procesami (`train --until 1`, następnie `resume`). W obrębie
każdej wersji pliki `cp-2/model.json` były identyczne bajtowo, włącznie
z RNG. Seedy świata i kontrolerów, skróty zdarzeń decyzyjnych, rozkłady
komend, sumy nagród oraz liczniki były zgodne w obu epizodach. Skróty
zdarzeń zgadzały się również między wersjami. Test wzorcowy dokumentuje
różnicę wartości cechy budowy po korekcie liczenia legalnych pól przed top-k.

Osobny proces `eval` utworzył `validation-2.jsonl`. Na każdej wersji
sprawdzono sumy SHA-256 wszystkich 11 plików treningu istniejących przed
oceną, łącznie z dziennikiem, wskaźnikiem `latest` i trzema checkpointami.
Wszystkie sumy pozostały zgodne.

Odczyt sprawdzono również na istniejącym przed migracją przebiegu
`recheck-economic_v2` z rewizji `d75fd18` (CPU, SARSA(λ), sześć epizodów,
90 tur, 639 kategorii). Stara biblioteka odczytała model, a docelowe
`batch info` odrzuciło schemat ze wskazaniem rewizji `d75fd18`. Ten sam
komunikat otrzymano dla wygenerowanego checkpointu po dwóch epizodach.
Pomiary obejmują CPU.
