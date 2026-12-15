# Hipotezy i warunki ich oceny

Hipotezy dotyczą tego projektu. [Wyniki pilotażu](results.md) mają charakter opisowy. Przed badaniem płatnym należy ustalić margines równoważności jakości, budżet oraz liczebność na podstawie wariancji między grami. Próg 70% dotyczy aspiracji dla zużycia tokenów wejściowych Jeva.

| Hipoteza | Porównanie i główna miara | Co przemawia przeciw hipotezie |
|---|---|---|
| H1. Widok zależny od etapu zmniejsza koszt bez istotnego pogorszenia decyzji. | B wobec A oraz I wobec I-full. Potwierdzone tokeny wejścia na decyzję i zastosowaną akcję. Osobno gra na sparowanych seedach. | Brak spadku kosztu, więcej odrzuceń lub pogorszenie jakości poza założony margines. Rozmiar JSON jest wskaźnikiem pośrednim. |
| H2. Drzewo warunkowe obniża koszt reprezentacji dużych domen. | Dla małych przypadków wyliczyć legalne liście i sprawdzić zgodność zbioru. Dla dużych porównać liczbę reprezentowanych wartości, czas i pamięć. | Utrata legalnej ścieżki bez włączonej siatki, wzrost kosztu lub zbędna materializacja zakresu. |
| H3. Wspólny stan dla kilku pytań zmniejsza liczbę żądań i opóźnienie. | E wobec A, p50 i p95 na aktora, żądania, pytania, tokeny. | Mniej żądań przy większym opóźnieniu lub koszcie ogranicza użyteczność. |
| H4. Adaptacja daje korzystniejszy kompromis kosztu i jakości. | F wobec A i E oraz I wobec I-sequential. Porównać wyniki przy ustalonym budżecie i zestawie legalnych wartości. | Dominuje jedna strategia stała lub poprawa występuje tylko po usunięciu opcji. |
| H5. Równoległe pobieranie decyzji zwiększa liczbę tur/s przy zachowaniu semantyki. | H, ten sam stan wejściowy, odpowiedzi i polityka, jeden i czterech wykonawców. | Różnica bajtów kroku, stanu lub zastosowanych akcji, wzrost liczby timeoutów albo brak przyspieszenia. |
| H6. Ponowne użycie danych i połączeń ogranicza narzut. | C wobec B, G wobec A, I wobec I-cold i I-close. Czas kodowania, zestawienia połączeń oraz całkowity czas. | Brak oszczędności po rozgrzaniu, błędna wersja katalogu, wyciek danych między aktorami lub rosnąca pamięć. |

W analizie jakości należy raportować jednocześnie wyniki gospodarcze (populacja, zaspokojenie potrzeb, skarb), strategiczne (kontrola osad, utrzymanie stolicy, przetrwanie), częstość STOP, polecenia zastosowane i błędy. Minimalizowanie kosztu samodzielnie premiowałoby natychmiastowe kończenie pakietów.
