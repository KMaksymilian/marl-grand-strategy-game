# P1 — kontekst decyzji gospodarczych

> Eksperyment historyczny na rewizji `d75fd18`. Aktualny trening opisuje [instrukcja batch](batch.md).

Profil `economic_v2` jest opcjonalny. Ustaw `"profile": "economic_v2"`
w konfiguracji batch lub `--profile economic_v2` w td_falcon_online.
Oba programy włączają prognozę w sesji Rust i używają kontraktu decyzji V3.
M0 (`compact`) i M2 (`contextual`) zachowują poprzednie reprezentacje.

| Decyzja | M2 | Uzupełnienia w v2 |
|---|---|---|
| Magazyn | Zapasy, potrzeby, historia, dostawy oczekujące | Produkcja możliwa po przydziale, bilans, straty, przyjęcie do magazynu |
| Zatrudnienie | Obsada i produktywność | Przydzielone wejścia i praca, wolni pracownicy, różnice produkcji |
| Receptura | Typy i ilości materiałów | Wariant po zmianie receptury i wpływ na zużycie oraz bilans |
| Budowa | Koszt, czas i wymagania | Liczba lokalizacji, dostęp do pracy i prognoza niedoborów |
| Pole | Biom, cechy terenu | Dostęp, produktywność względna, rzadkość i alternatywne zastosowania |
| Karawana | Oferta po wskazaniu partnera i zasobu | Porównanie trójek partner–materiał–strona przed wyborem |
| Własny rynek | Zapas i poziomy cen | Własna oferta, alternatywy, wolumen i warunkowy skutek transakcji |

## Od pakietu do modelu

1. Rust zwraca [warunkową prognozę](economic-forecast.md) stanu otwarcia.
   CandidatePacket zachowuje legalność, a PolicyPacket stosuje ograniczenia
   eksperymentu. Konfigurację udostępnia PolicySpace z wersją economic-v2,
   single_offer=False, storage=False, top_k=8 i trade_limit=12. Wartość
   None dla danego limitu wyłącza przycinanie. Magazyn ma pełny wybór
   kolejności zasobów. Karawana może zawierać wiele ofert.
2. Po ukończeniu komendy z kolejnym etapem pakietu refresh_plan odświeża
   projekcję na podstawie całej listy własnych komend. Aktualizuje tylko
   widok prognozy. Otwarcie i prawdziwe rezerwacje kursora pozostają
   rozdzielone. replay_trace przyjmuje ten sam argument forecast=env.forecast
   do kontroli domen zależnych od planu przed zatwierdzeniem tury.
3. Dla zatrudnienia, receptury i priorytetu magazynu build_packet przekazuje
   alternatywy wspólnie do Rust. Przy wyborze kolejnego materiału dopisuje
   resztę w porządku katalogowym na potrzeby prognozy. Ostateczne decyzje
   o tej reszcie nadal należą do agenta. Wariant odrzucony ma wyłączoną
   flagę delta_known. Stan przechowuje podsumowania wariantów. Dla magazynu
   dodatkowo zachowuje przyjęcie, stratę i stan końcowy wybranego zasobu.
4. ContextEncoder rozszerza widok kontekstowy o przepływy zasobów i
   cechy aktywnej decyzji. Jedno wywołanie ocenia jednego kandydata.
   Zmiana podpisana x używa 0,5 + 0,5x/(1+|x|), udziały x/(x+y)
   przyjmują zero dla pustej sumy. Znajomość oferty, podaży, wariantu
   i dostępu ma osobne wskaźniki. Identyfikatory służą do wyszukania
   danych i wykonania. Pominięto lokalne indeksy z historii v2.
5. Schemat economic-context-v2 wymaga prognozy 1, zawiera wymiary,
   nazwy kanałów, ustawienia domen i skróty kodu projekcji. Walidacja
   kontraktu odrzuca inną reprezentację. Ze względu na skróty wspólnych
   modułów również wcześniejsze checkpointy profili referencyjnych mogą
   wymagać odtworzenia w oryginalnym checkout. Nie ma konwersji wag.
   Cache encodera przechowuje do 128 stanów. Cache otwarć ma osiem wpisów.
   Plan jest lokalny dla jednego kursora.

## Uczenie i ocena

- [Aktualizacja kierunkowa Q](td-falcon-sarsa-lambda.md) i [rozliczenie wymuszeń](truncation.md)
- [Dobór lokalizacji](building-site-selection.md) i [handel](trade-decision-context.md)
- [Raport A–F i odtworzenie eksperymentów](p1-evaluation-report.md)

Weryfikacja z katalogu worktree w PowerShell po zbudowaniu mostu.

~~~powershell
cargo fmt --all -- --check
cargo clippy --all-targets --all-features -- -D warnings
cargo test --workspace --all-features
cargo build -p simulation_core --bin simulation_bridge
$env:SIMULATION_BRIDGE = (Resolve-Path target/debug/simulation_bridge.exe).Path
& ../mgs-gpu-venv/Scripts/python.exe -m unittest discover -s ml_brain/tests
~~~

Przed szerszym treningiem P2 warto ocenić zakupy i sprzedaż z większą
liczbą rynków, skutki ochrony rzadkich pól oraz koszt projekcji na mapach
kontynentalnych. Testy krótkich decyzji nie dowodzą przewagi w całej grze.
