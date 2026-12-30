# B.5B — czego nauczyła się osada?

Na mapie `reference-trade` jedna osada uczyła się podejmować decyzje gospodarcze metodą TD-FALCON. Pozostałymi aktorami kierowały polityki referencyjne. Porównano pięć sposobów przedstawienia sytuacji i dostępnych akcji (M0–M4) oraz wariant M5 w dłuższych próbach. Walidacje miały takie samo otwarcie mapy. Wyniki opisują to otwarcie; transfer na inne mapy pozostaje do sprawdzenia.

## Wyniki

| Próba | Wynik |
|---|---|
| Handel przez 100 tur | Ręczna sprzedaż ziarna po 3 dała 1410 złota, heurystyka 1110, a bezczynność 450. Sprzedaż poprawiła dobrobyt przez wzrost zasobów złota. Niedobory chleba i drewna utrzymały się. |
| Priorytet magazynu | Gdy oba towary konkurowały o miejsce, zachowanie chleba zamiast kamienia podniosło zaspokojenie potrzeb w kolejnej turze z 0% do 100%. Przy wystarczającej pojemności kolejność była obojętna. |
| Uczenie priorytetu | Po 144 decyzjach na model M0 i M2 wybrały lepszy priorytet w 2/4, 0/4 i 2/4 nowych sytuacji dla seedów 42, 43 i 44. Stała reguła „najpierw chleb” osiągała 2/4. |
| Dłuższy trening | W głównym porównaniu żaden z finalistów nie uzyskał przewagi w dobrobycie. M0 pozostał tańszym punktem odniesienia. M4 częściej wykorzystywał istniejące kategorie w części prób. |

W krótkich próbach na Pythonie, CPU i CUDA modele podejmowały te same decyzje. Wznowienie M4 w osobnym procesie dało ten sam model co trening ciągły. Próby na większych mapach nadal obejmowały tylko jedną uczącą się osadę.

## Odtworzenie

Historyczne instrukcje, konfigurację i szczegółowe wyniki można odczytać z rewizji `d75fd18`. Z katalogu repozytorium wykonaj `git show d75fd18:docs/rl/b5b-run.md`. Lokalne raporty znajdują się w `docs/rl/b5b-results/`. Bieżące polecenia treningowe opisuje [instrukcja treningu osady](batch.md).
