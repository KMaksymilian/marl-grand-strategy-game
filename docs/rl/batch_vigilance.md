# B5. Wpływ progu rezonansu stanu

## Odtworzenie

Z katalogu głównego po zbudowaniu mostu w trybie debug. Każde polecenie wymaga nowego katalogu.

```powershell
$env:SIMULATION_BRIDGE = (Resolve-Path target/debug/simulation_bridge.exe).Path
python -m ml_brain.scripts.batch_vigilance .local/experiments/vig-b
# Dłuższy wariant do dalszych badań
python -m ml_brain.scripts.batch_vigilance .local/experiments/vig-long --episodes 50 --turns 25
```

Skrypt zapisuje tabelę w pliku `results.md`, osobne konfiguracje i katalogi przebiegów z surowymi metrykami oraz wykresy trzech powtórzeń w `42-<próg>/curves.html`.

## Protokół

W scenariuszu `reference-trade` osada 0 uczy się online przez 5 epizodów po 8 tur. Pozostali aktorzy korzystają z polityk referencyjnych. Ustalono próg akcji 0,999, profil Compact, context 16, Scale(100), TURN_RETURN, γ tury 0,99 i limit 3 poleceń. Każdy seed główny wyznacza wspólny dla trzech progów plan światów, eksploracji i polityk. EVAL pokazuje średni dobrobyt końcowy dla tych samych trzech seedów walidacyjnych przed treningiem i po nim, osobno dla każdego seeda głównego.

ART podaje końcową liczbę kategorii. Ponowne użycie to udział aktualizacji istniejących kategorii w całym treningu. Pamięć szacuje koszt kategorii w MiB. Czas wyboru jest średnią dla wszystkich dobrowolnych wyborów TRAIN. Puste tury oznaczają brak poleceń w TRAIN. TRAIN i EVAL sumują czasy epizodów wraz z obsługą środowiska. Łączny czas obejmuje również konfigurację i zapis checkpointów. Równolegle trwały inne pomiary na tej maszynie, więc czasy są orientacyjne.

| ρ stanu | seed | EVAL 0 | EVAL koniec | ART | aktualizacje | ponowne % | MiB | wybór ms | puste % | TRAIN s | EVAL s | razem s |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 0.999 | 42 | 0.086069 | 0.086069 | 212.00 | 214.00 | 0.93 | 2.48 | 2.75 | 20.00 | 3.41 | 17.52 | 21.08 |
| 0.999 | 43 | 0.086069 | 0.085974 | 207.00 | 212.00 | 2.36 | 2.44 | 2.98 | 20.00 | 3.64 | 25.16 | 28.94 |
| 0.999 | 44 | 0.086069 | 0.086069 | 297.00 | 298.00 | 0.34 | 3.48 | 3.97 | 22.50 | 6.12 | 16.13 | 22.42 |
| 0.999 | średnia | 0.086069 | 0.086037 | 238.67 | 241.33 | 1.21 | 2.80 | 3.23 | 20.83 | 4.39 | 19.60 | 24.15 |
| 0.99 | 42 | 0.086069 | 0.086069 | 255.00 | 361.00 | 29.36 | 3.22 | 4.77 | 12.50 | 7.33 | 2.79 | 10.28 |
| 0.99 | 43 | 0.086069 | 0.086069 | 382.00 | 446.00 | 14.35 | 4.65 | 5.56 | 12.50 | 11.27 | 7.27 | 18.72 |
| 0.99 | 44 | 0.086069 | 0.086069 | 325.00 | 482.00 | 32.57 | 4.03 | 5.53 | 15.00 | 11.04 | 3.20 | 14.42 |
| 0.99 | średnia | 0.086069 | 0.086069 | 320.67 | 429.67 | 25.43 | 3.97 | 5.29 | 13.33 | 9.88 | 4.42 | 14.47 |
| 0.95 | 42 | 0.086069 | 0.086069 | 195.00 | 554.00 | 64.80 | 2.54 | 3.94 | 35.00 | 7.30 | 3.31 | 10.76 |
| 0.95 | 43 | 0.086069 | 0.084530 | 269.00 | 497.00 | 45.88 | 3.41 | 5.41 | 10.00 | 9.79 | 7.22 | 17.18 |
| 0.95 | 44 | 0.086069 | 0.086069 | 233.00 | 918.00 | 74.62 | 3.05 | 7.56 | 5.00 | 20.87 | 4.37 | 25.40 |
| 0.95 | średnia | 0.086069 | 0.085556 | 232.33 | 656.33 | 61.77 | 3.00 | 5.64 | 16.67 | 12.65 | 4.97 | 17.78 |

## Interpretacja

W 45 epizodach TRAIN i 54 EVAL (łącznie 792 tury) zarejestrowano zero fallbacków i zero nielegalnych decyzji osady. Porównanie harmonogramów potwierdziło zgodność seedów oraz budżetów tur w obrębie każdego powtórzenia.

Obniżanie progu zwiększyło odsetek ponownie użytych kategorii dla wszystkich trzech seedów. Jednocześnie rosła liczba aktualizacji. Próg 0,99 przyniósł największą średnią liczbę kategorii na epizod (64,1 wobec 47,7 dla 0,999 i 46,5 dla 0,95). Koszt EVAL zależy także od długości pakietów. Dla seeda 42 i progu 0,999 zamrożony model po treningu wykonał 294 dobrowolne wybory na epizod wobec 8 na początku.

Żaden wariant nie poprawił średniego dobrobytu. Dla 0,99 wartość pozostała równa wyjściowej we wszystkich powtórzeniach. Przy 0,95 średnią obniża pojedynczy wynik seeda 43. Trzy treningi i osiem tur na epizod nie dają podstaw do rozstrzygnięcia przewagi gospodarczej. Do dłuższego porównania warto zachować 0,999 jako punkt odniesienia i 0,99 jako wariant z wyższym ponownym użyciem. Warto sprawdzić, czy dodatkowe kategorie przy 0,99 nadal rosną równie szybko oraz jak zmienia się koszt przy wyrównaniu liczby wyborów.
