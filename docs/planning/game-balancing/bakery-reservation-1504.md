# Rezerwacja pola dla piekarni na seedzie 1504

## Metoda

Punktem odniesienia jest aktywna polityka `acd23c3`. Wszystkie próby
korzystają z tego samego mostu release, dwóch rotacji ról, seeda polityk
17 i 500 tur. Zestawy reguł to bazowe TOML i zapisany kandydat. Koszyk
ma w każdym przebiegu ten sam mianownik z otwarcia. Próba odtwarza też
wcześniejszą zmianę rankingu `prior-ranking`, w której plantacja i
piekarnia dostawały priorytet przed innymi kwalifikującymi się projektami.

W próbie `reserve` polityka wybiera obóz drwali w pierwszej turze tak
samo jak `acd23c3`. Z pozostałych pól eksperyment wybiera parę stanowisk,
maksymalizując wydajność plantacji, a przy remisie wydajność piekarni.
Tylko pole piekarni jest wyłączone z rozważania dla innych projektów.
Kolejność zleceń, warunki finansowania, obsada i decyzje handlowe wynikają
z niezmienionej polityki. `reserve-chain` jest osobną próbą, która tym
samym mechanizmem chroni również stanowisko plantacji.

## Dlaczego wypiek zgasł w poprzedniej próbie

`prior-ranking` zlecił plantację w turze 1 i piekarnię w turze 5.
Na żadnym zestawie reguł żadna osada nie uruchomiła produkcji drewna.
Na koniec tury 10 obie zużyły zapas drewna. Niedostatek drewna nałożył
się na istniejący niedobór żywności. Populacja spadła poniżej 100
w turze 12 na bazie i w turze 14 u kandydata. Od następnej tury
gospodarstwa zgłaszały wyłącznie popyt na drewno. Polityka przestała
uwzględniać chleb jako potrzebę mieszkańców przy obliczaniu obsady.
Nadal uwzględniała niedawne zużycie i ograniczoną produkcję na handel.
Wypiek ruszył w turze 10, ostatni wypadł w turach 18–22, a po 500
turach w każdej osadzie zostało 49 mieszkańców.
[Progi potrzeb](../../../settlement_needs.toml) ·
[Obsada](../../../ml_brain/balancing/policies.py) ·
[Kolejność alokacji i produkcji](../../../core/src/settlement/model/turn/mod.rs).

Na bazie w rotacji 0, po przekroczeniu progu, w turze 13 obie
plantacje zeszły z 25 do 0 pracowników. Piekarnie zatrzymały po 11
i zużyły po 2200 z 2250 jednostek zboża. W turze 14 przy 50
jednostkach wsadu piekarnie zeszły do 0, a plantacje wróciły do 25.
Kolejne wypieki odbywały się z przerywaną obsadą. W turze 32 obie
plantacje i piekarnie miały obsadę 0 mimo 7950 i 16 940 zboża oraz
4236 i 9996 chleba w magazynach. U kandydata obie osady zakończyły
produkcję zboża najpóźniej w turze 32 i zachowały na koniec po 9793
i 20 691 zboża. Brak drewna rozpoczął załamanie. Po zmianie progu
potrzeb chwilowy brak wsadu zatrzymał obsadę, a późniejszy dostępny
zapas sam nie przywrócił popytu na wypiek.

## Wyniki po 500 turach

| Reguły | Rotacja | Koszyk `acd23c3` | Koszyk tylko piekarnia | Koszyk oba pola | Tury wypieku oba pola, prow. 1 / 3 | Najdłuższy niedobór przy obu polach | Populacja końcowa przy obu polach | Transakcje przy obu polach |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Baza | 0 | 29,98% | 23,63% | 34,97% | 385 / 395 | 400 | 200 | 4 |
| Baza | 1 | 29,98% | 23,63% | 34,66% | 381 / 396 | 389 | 199 | 4 |
| Kandydat | 0 | 31,61% | 23,63% | 35,96% | 390 / 405 | 154 | 200 | 5 |
| Kandydat | 1 | 31,61% | 23,63% | 35,47% | 395 / 394 | 88 | 200 | 2 |

W każdym wariancie z rozruchem drewna obozy drwali zostały zlecone
w turze 1 na tych samych polach co w `acd23c3` i produkowały od tury 4.
Pod koniec żadnej tury w tych przebiegach zapas drewna nie wyniósł zero.
Sama rezerwacja dla piekarni pozostawiła pole wolne, ale glinianka
w turze 8 lub 9 zajęła jedyne pozostałe produktywne stanowisko
plantacji. Nie powstało ani zboże, ani chleb. `acd23c3` produkował
zboże od tur 19–25 i również nie uruchamiał wypieku. Najdłuższy
niedobór w obu tych wariantach wynosił 494 tury we wszystkich parach.

Przy ochronie obu pól w prowincji 1 obóz drwali pozostał na `(26,4)`,
plantacja zajęła `(25,5)`, a piekarnia `(26,6)` o mnożniku 0,695.
W prowincji 3 te projekty zajęły kolejno `(1,18)`, `(1,19)` i
`(1,20)` z mnożnikami 1. Zbiór zaczynał się w turze 12 lub 13,
a wypiek w 18 lub 21, po rozchodzie startowego zboża. Po pierwszym
wypieku przerwy trwały najwyżej jedną turę. W ostatnich 100 turach
każda osada piekła przez 80–85 tur. Każda wyprodukowała 971 600–1 281 375
zboża brutto, otrzymała 41 694–54 273 w dopłatach i odnotowała najwyżej
476 jednostek różnicy między zwrotami z handlu i rezerwacjami zboża.
Populacja wciąż wielokrotnie oscylowała wokół progu 100 mieszkańców.

Sprawdzono 16 epizodów, wszystkie po 500 tur bez odrzuconych komend.
Cztery odtworzenia `acd23c3` dały te same koszyki, populację,
długość niedoborów i liczniki komend co zapisane wyniki `exact`.
Zmiany są ograniczone do narzędzi badawczych. Przeszło 77 testów
Python z mostem release.

## Odtworzenie

```powershell
cargo build --locked --release -p simulation_core --bin simulation_bridge
$bridge = 'target/release/simulation_bridge.exe'
$out = 'target/commute-study'
python -m docs.planning.game-balancing.bakery_reservation --bridge $bridge --output "$out/bakery-reservation-1504.json"
python -m docs.planning.game-balancing.bakery_reservation --bridge $bridge --output "$out/bakery-reservation-chain-1504.json" --modes reserve-chain
```

Pliki JSON zapisują każdą turę każdej osady, pozycje i stan obsady,
komendy budowy i obsady, stan zapasów, zbiory i wypiek, zużycie domowe
i produkcyjne, podatek, handel oraz dopłaty.
