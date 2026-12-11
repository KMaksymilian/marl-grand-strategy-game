# Kryteria próby priorytetów komend

Punkt odniesienia to `8530fd1`. Zmiana dotyczy tylko `SettlementHeuristic.decide` i deterministycznych profili. Jeżeli stara oferta sprzedaży sięga zapasu potrzebnego na bieżącą konsumpcję mieszkańców, a jej dozwolona aktualizacja wypada z limitu czterech komend, agent odkłada zmianę kolejności magazynowania. Gdy nie ma jej w wybranym zestawie, ustępuje ostatnia komenda z wyjątkiem już wybranej budowy plantacji. Względna kolejność pozostałych komend, w tym zwolnień i przydziałów pracowników, zostaje zachowana. Propozycja inwestycji i dobór pola korzystają z obecnej polityki.

## Warunki w próbach kontrolowanych

- `30142/0`, prowincja 2, tura 28 na zapisanych regułach. Na tym samym otwarciu skutecznie odświeżyć ofertę, udostępnić mieszkańcom 7 500 zboża i zachować obsadę obu plantacji.
- `32309/0`, prowincja 0, tura 22 na zapisanych regułach. Na tym samym otwarciu odblokować 5 626 zboża do konsumpcji i uzyskać akceptację budowy plantacji na (27,20) w tej samej turze. W obu próbach zmieścić się w czterech przyjętych komendach. Porównać obecną politykę, odrzuconą poprzednią próbę i nową kolejność.

## Warunki w niezależnej walidacji

Walidacja wykorzystuje [niezmienione progi poprzedniego batcha](continuity-gates.json). Traktujemy je łącznie jako warunek wdrożenia. Sprawdzamy osobno bazowe i zapisane reguły, osiem świeżych seedów z produktywnym łańcuchem w obu osadach, cztery starty bez pola pod plantację oraz cztery mapy autorskie. Seedy generowane są wybierane rosnąco od 34000 na podstawie resetu i geometrii przed uruchomieniem polityki. Mapy autorskie mają seedy 35001 i 35007. Każdy przebieg trwa 500 tur w obu rotacjach. `mix-150` służy wyłącznie do odtworzenia diagnozy.

Na wykonalnych mapach średnie stałe pokrycie żywności, koszyk i suma produkcji netto zboża i chleba w ostatnich 100 turach mają co najmniej dorównać odniesieniu. Najsłabsza para może stracić najwyżej 5 pp końcowego stałego pokrycia żywności. Średnie i najgorsze spadki całego koszyka i pozostałych potrzeb mają limity 2 i 5 pp, z ostrzejszym progiem 0 pp dla średniego końcowego koszyka na wykonalnych startach. Średni i najgorszy iloraz populacji końcowej mają dolne progi 95% i 90%. Średni udział strat żywności w produkcji netto może wzrosnąć o 5 pp. Odrzucenia decyzji przez walidator Python mają pozostać bez wzrostu. [Manifest świeżych startów](command-priority-starts.json)

SHA-256 zamrożonej kopii `policies.py` to `93efdf9222ba898cca45c6972cc9a6cfaaa044f7d93911c5cfffaff70a17bb6c`. SHA-256 progów to `26859bb16460367e5498a4cdb89f12ca92b976241f79299e48c69d8acfdf35d27`. [Łata eksperymentalna](command-priority.patch)
