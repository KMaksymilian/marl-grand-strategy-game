# Etapy 3B i 3C — raport dla PM

> Eksperyment historyczny na rewizji `d75fd18`. Aktualny trening opisuje [instrukcja batch](batch.md).

Baza 0d416019697b41249c6dc7cb65afd029a89cea11, gałąź feature/sequential-rl-infrastructure.
Lokalny develop f281ff19ec514286d2af02f8b3eb1500b1402497. W policies różnicą
na starcie były encoder.py i sequential.py. Graf starszy od źródeł nie
zawierał DecisionState. Relacje zweryfikowano w kodzie. Commity 1872928
i 72fe445 zawierają domeny i encoder. Rewizję raportu można odczytać przez
`git log -1 --format=%H -- docs/rl/semantic.md`.

## Kontrakt potwierdzony w kodzie

[Inwentaryzacja i normalizacja O](semantic_observations.md),
[historia H, budżet B, kontekst D i akcje](semantic_dynamic.md),
[maski, domeny i siatki](semantic_domains.md).

| Rola i profil | O | H+B+D | stan | akcja |
|---|---:|---:|---:|---:|
| obie role sequential-v1 | — | — | 76 | 19 |
| osada Compact | 113 | 75 | 188 | 46 |
| osada Detailed | 193 | 112 | 305 | 61 |
| państwo Compact | 53 | 75 | 128 | 46 |
| państwo Detailed | 72 | 112 | 184 | 61 |

W v1 sześć skrótów po cztery liczby i 32 bity pierwszego słowa skrótu
historii zajmują 56/76 współrzędnych. Identyfikator aktora, obserwacja,
kandydaci, polecenia, domena i historia wpływają na odległość bez gwarancji
lokalnego podobieństwa. Sumy zapasów i potrzeb gubią strukturę.
W akcji 12/19 to skróty kontekstu i wartości, cztery kolejne kodują indeks.
Pozostaje oryginalny [baseline](encoder.md). W v2 skrót dotyczy tylko
schematu. ART sam tworzy dopełnienia. Scale, nagrody i cele TD pozostają bez zmian.

| Mechanizm | Wykorzystanie lub rozszerzenie | Pominięcie i powód |
|---|---|---|
| numeric.Encoder, EncodedObservation, Matrix | wspólne _scale na nieujemnej półosi, model_value, ACTION_TYPES | zmienne tabele i podpisane kanały nie pasują do stałego wejścia ART |
| economy, overview, details, CatalogCache | ten sam kontrakt lokalny, oddzielne agregaty i szczegóły | formaty tabel i katalogi nie są potrzebne do projekcji, jedna migawka w cache |
| CandidatePacket, policy_packet, PolicySpace, profiles | bieżący kursor, dostępne saldo, opcjonalne rankingi i strategie | bez profilu brak dodatkowych ograniczeń poza wybraną siatką |
| Head, Selection, NumericActionSpace, MaskedAgent | valid_indices, local_index, walidacja indeksu i wspólne discretize | bez gęstego Head.mask i dodatkowej pętli agenta |
| DecisionCodec, replay_trace | odtwarzanie przez ten sam kursor i sprawdzenie etapów | brak serializacji decyzji modelu do tekstowego formatu kodeka |
| TDFalcon | select_index zachowuje pozycję nawet dla równych wektorów, select_action deleguje do niego | bez zmian reguł ART, remis zachłanny nadal wybiera pierwsze maksimum |

Przykład inicjalizacji jednego modelu dla roli z obserwacji i kontekstu mostu.

```python
from ml_brain.algorithms.td_falcon import Config, TDFalcon
from ml_brain.policies.encoding import Encoder, Profile
from ml_brain.policies.sequential import DomainConfig, initial_state, build_packet
from ml_brain.policies.rl import replay_trace

domains = DomainConfig(16, "context")
s = initial_state(obs, ctx, remaining, domains=domains)
enc = Encoder(s, Profile("compact"))
spec = enc.schema()
model = TDFalcon(Config(enc.state_dim, enc.action_dim,
                        state_vigilance=.999, action_vigilance=.999))
choice, trace = build_packet(obs, ctx, remaining, lambda s: enc.select_index(model, s),
                             domains=domains)
assert choice == replay_trace(obs, ctx, tuple(d.action for d in trace), domains=domains)
```

schema() zawiera kolejność wszystkich cech, słowniki, normalizację,
konfigurację i id do porównania obok checkpointu. Wymaga dostępnych źródeł
Pythona. Zmiana nawet komentarza może unieważnić id. Profil odrzuca inną
rolę lub konfigurację domen. Cache przechowuje jedną obserwację według ID
i pełnej treści, w tym tury. Używać osobnej instancji na aktora i epizod.
resolution=16 lub 64 zaokrągla tylko logarytmiczne cechy O, zarezerwowane
są oba końce skali. Flagi pokrycia i udziały pozostają bez kwantyzacji.

Osada porównuje Wood z potrzebą, wybiera publikację, dodanie pozycji,
Wood, stronę i liczbę jednostek. Dopiero wtedy powstaje głowa ceny.
Siatka sprawdza m.in. 1 i iloraz złota przez ilość. Państwo po wyborze
subsydium ocenia widoczne cechy odbiorcy, następnie kwotę i ewentualne
materiały. W obu przypadkach model dostaje bieżące O,H,B,D oraz wektory
tylko z valid_indices. Pozycja wyniku wskazuje indeks Head, local_index
prowadzi do dokładnej wartości options, a choose otwiera kolejny etap.
resolve odrzuca niejednoznaczny wektor. max_q używa tego samego zbioru.
STOP pozostaje wyborem, jeśli są alternatywy. Singleton polityki pomija
wybór i uczenie. environment_forced odróżnia przyczynę w Decision.

## Pomiary generalizacji

Skrypt [semantic_probe.py](https://github.com/KMaksymilian/marl-grand-strategy/blob/d75fd18830f80b3d0bd0d6c06ac7d307f36a87ae/ml_brain/scripts/semantic_probe.py) bada dwa syntetyczne zadania
z głowami buy/sell dla drewna oraz stop/subsidize dla skarbca.
Cztery przykłady treningowe, cztery nowe, kolejność według seedów 7, 42,
137. Osada ma 100, 200, 1400 lub 1500 drewna przy potrzebie 800, reszta
z 1600 to chleb. Test zmienia zapas i populację o jeden oraz ID aktora.
Państwo ma 10, 20, 200 lub 300 złota, sztuczny próg 100, test dodaje
jednostkę złota i mieszkańca w każdej osadzie. Są to kontrolowane
modyfikacje migawki, bez rozliczenia ekonomii.

Trafność na nowych danych w procentach przy action_vigilance 0,999.
W kolumnach podano state_vigilance. Dla wskazanych nowych profili
wynik powtarza się w trzech porządkach.

| Zadanie | 0,75 | 0,90 | 0,95 | 0,99 | 0,999 | 1 |
|---|---:|---:|---:|---:|---:|---:|
| osada v1 |50|50|50|50|50|50|
| osada wszystkie v2 |100|100|100|100|100|50|
| państwo Compact ciągły, 16 i 64 |50|50|50|50|75|50|
| państwo Detailed |50|50|50|50|50|50|

Przy action_vigilance 1 osada ma 50% we wszystkich profilach.
Przy 0,999 i state_vigilance 0,999 Compact tworzy cztery kategorie
dla osady i cztery dla państwa. Dla pierwszej akcji w 16 parach
test–trening osada ma zero błędnych połączeń i rozdzieleń, państwo
cztery połączenia i dwa rozdzielenia. Przy progu stanu 1 jest osiem
kategorii i 16 par bez dopasowania w obu zadaniach Compact.
Brak trafienia oznacza domyślne Q i możliwy remis. W próbie ilości
30→31 dla v2 Q rośnie z 0,5 do 0,625 przy progu akcji 0,999,
przy 1 pozostaje 0,5. V1 nie przenosi tego przykładu nawet przy 0,9.

W 729 słowach sześciu typów wyboru z alfabetu trzech poleceń oraz
64 parach ilości 0..7 nie było kolizji. W 512 trójkach ilości v2
utracił 64 odrębne wektory. Są to sondy samego H z syntetycznym
prefiksem. Dokładna historia pozostaje w Selection. Nie wynika z tego
skuteczność polityki w grze.

## Czas i pamięć

Skrypt [semantic_benchmark.py](https://github.com/KMaksymilian/marl-grand-strategy/blob/d75fd18830f80b3d0bd0d6c06ac7d307f36a87ae/ml_brain/scripts/semantic_benchmark.py) zapisuje też parametry środowiska. Scenariusz
ml-brains-evaluation, seed 7, limit trzech poleceń, 10 pomiarów po
rozgrzaniu. p95 jest tu maksimum. Wszystkie profile otrzymały identyczne
domeny context. Mediana i p95 budowy pakietu w ms przy 16 reprezentantach.

| Pakiet | v1 | Compact | Detailed |
|---|---:|---:|---:|
| budowa |4,76 / 8,46|7,66 / 7,77|13,02 / 15,85|
| rynek |10,82 / 14,12|18,85 / 19,81|31,50 / 43,11|
| subsydium |1,68 / 1,90|2,11 / 2,74|2,57 / 2,85|
| podatek |1,89 / 2,01|3,65 / 4,28|4,60 / 5,60|

Skalowanie wykorzystuje rzeczywiste wejścia i listy 1, 10, 100, 500
syntetycznych kategorii. Dla 500 mediana pełnego wyboru otwarcia
Compact wyniosła 53,82 ms dla osady i 35,13 ms dla państwa.
Pomiar osiągalnych obiektów CPython dla listy jednej kategorii to
15 368 i 11 528 B, dla 500 odpowiednio 7,60 i 5,68 MB. Ekstrapolacja
do 10 tys. daje 152 i 114 MB na model. Cache wyniósł około 79 i 11 kB,
historia wyborów rynku i subsydium 7319 i 3015 B. To przybliżenie
rozmiarów obiektów, bez pełnego RSS. Szczyt alokacji pakietu mierzy
tracemalloc. Koszt wyszukiwania liniowego pozostaje ryzykiem.

## Rekomendacja i walidacja

Do pilotażu etapu 4 proponuję Compact ciągły, context 16 bez PolicySpace
i oba progi 0,999 jako punkt startowy. Pokrycie 11/11 cen referencyjnych,
niższy koszt niż Detailed i brak przewagi kwantyzacji w tych próbach
uzasadniają tę hipotezę. Domyślne parametry pozostają bez zmian.
Przed dłuższym treningiem trzeba sprawdzić transfer między poleceniami,
koszt wzrostu liczby kategorii oraz stratę historii i rozróżnianie celów.
Nie zaimplementowano Learnera ani treningu wieloepizodowego.

Dwie ostatnie komendy zapisują szczegółowe wyniki JSON lokalnie w katalogu
`target/`, który Git ignoruje. Czasy zależą od sprzętu i obciążenia.

```powershell
cargo build --locked --bin simulation_bridge
$env:SIMULATION_BRIDGE = (Resolve-Path target/debug/simulation_bridge.exe).Path
python -m unittest discover -s ml_brain/tests -p "test_*.py"
python -m ml_brain.scripts.sequential_demo --bridge $env:SIMULATION_BRIDGE --max-turns 3
python -m ml_brain.scripts.td_falcon_experiments
python -m ml_brain.scripts.benchmark_encoder --bridge $env:SIMULATION_BRIDGE
python -m ml_brain.scripts.semantic_probe --bridge $env:SIMULATION_BRIDGE > target/semantic_probe.json
python -m ml_brain.scripts.semantic_benchmark --bridge $env:SIMULATION_BRIDGE > target/semantic_benchmark.json
```

Most i wszystkie komendy zakończyły się powodzeniem. 248 testów Python,
zero pominiętych. Demo wykonało 18 poleceń, 63 decyzje i zero fallbacków.
Nie zmieniono Rust i nie uruchamiano osobnej suity Rust.
