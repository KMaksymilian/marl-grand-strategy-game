# Protokół pełnej decyzji gospodarczej

Podział ustalono przed doborem parametrów. Każdy epizod trwa 100 tur i obejmuje
20 prowincji, 20 osad i pięć państw. Badana jest osada 0. Wszystkie pozostałe
osady i państwa działają referencyjnie. Wariant zamienia położenie osady 0
(prowincję oraz stolicę) z położeniem wskazanej osady z bazowego scenariusza
kontynentu. Numery aktorów, składy państw i geometria mapy pozostają wspólne.
Osada 0 otrzymuje podaną populację i zapas drewna w jednostkach profilu TOML.
Pozostałe zasoby bierze z bazowego profilu. Definicje maszynowe zawiera
[manifest wariantów](../../scenarios/experiments/continental-variants.json).

| Wariant | Indeks zamienianej osady | Populacja | Drewno |
|---|---:|---:|---:|
| train-0 | 0 | 100 | 16000 |
| train-5 | 5 | 90 | 13000 |
| validation-0 | 0 | 100 | 14000 |
| validation-4 | 4 | 100 | 16000 |
| test-1 | 1 | 100 | 12000 |
| test-2 | 2 | 110 | 16000 |
| test-3 | 3 | 95 | 14000 |

Do treningu służą wyłącznie warianty train. Pierwsza walidacja zmienia zapas
w znanej lokalizacji. Druga zmienia lokalizację przy takim samym początkowym
zapasie i populacji jak train-0. Warianty testowe mają odłożone lokalizacje.
Dla każdej pary seedy świata i referencyjnych aktorów są identyczne; pochodzą
z funkcji `derive(42, split, index)` oraz `derive(42, split+"-bots", index)`.
Indeks biegnie od zera w kolejności manifestu wewnątrz zbioru.

Przed strojeniem uruchamiamy bezczynność, heurystykę i kontrolę produkcyjną.
Ostatnia wybiera pole o największej opisanej produktywności z legalnych pól
w zredukowanym menu ucznia i największą legalną obsadę gotowego obozu. Rejestrujemy
skróty początkowej obserwacji i zbioru legalnych opcji, rzeczywiste zatrudnienie,
pierwszą produkcję i odrzucenia. Kontrola musi dać dodatnią produkcję oraz
wyższy końcowy dobrobyt niż obie polityki bazowe w każdym wariancie.

Kandydat do pełnego treningu musi najpierw sam wybrać dodatnie zatrudnienie
na walidacji gotowego obozu. Dla pełnej decyzji porównujemy zamrożone checkpointy
na obu wariantach walidacyjnych. Wybieramy największą minimalną przewagę
końcowego dobrobytu nad lepszą z dwóch baz pośród modeli, które kończą budowę
i uzyskują dodatnią produkcję w obu wariantach. Przy remisie wybieramy mniejszą
liczbę kategorii, następnie wcześniejszy checkpoint. Jeśli brak kwalifikującego
się modelu, diagnozujemy pierwszą błędną decyzję na walidacji. Awans do testu
wymaga zarejestrowania identyfikatora i skrótu wybranego modelu przed testem.

Próg zgodności stanu porównujemy przy stałym progu akcji, wspólnych seedach
i budżecie prób. Zapisujemy Q oraz produktywność wybranej legalnej lokalizacji.
Rozpatrujemy oddzielnie stabilność wyboru przy zmianie zapasu oraz jego
dostosowanie do przeniesionego pola. Warianty zmieniają wiele cech przestrzennych
łącznie; wynik na nich mierzy generalizację decyzji, a identyfikacja konkretnej
cechy wymaga kontrolowanej zmiany tej cechy.

Po wyborze modelu każdy wariant testowy przechodzi osobną ocenę pełnej
zamrożonej polityki bez eksploracji. Sukces wymaga przyjęcia obu poleceń,
ukończonego obozu, rzeczywistych pracowników, dodatniej produkcji drewna oraz
ścisłej przewagi końcowego dobrobytu nad bezczynnością i heurystyką w każdym
wariancie. Kontrola produkcyjna wyznacza osobny punkt porównania.

Z katalogu worktree w PowerShell:

~~~powershell
$env:SIMULATION_BRIDGE = (Resolve-Path target/release/simulation_bridge.exe).Path
python -m ml_brain.scripts.continental_protocol target/economic-protocol --audit
~~~

Polecenie materializuje scenariusze i zapisuje osobne podsumowanie JSON oraz
100-wierszowe ślady JSONL każdego ramienia. Pole `turn` oznacza liczbę zakończonych
tur. Polecenie wydane przy początkowym `turn=0` może dać ukończony obóz
przy `turn=1`. Pierwszy przydział w raporcie oznacza pierwszą dodatnią obsadę
rzeczywiście otrzymaną przez obóz.
