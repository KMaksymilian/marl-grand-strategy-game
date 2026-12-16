# Kalibracja G/N/P na mapach treningowych

Pilotaż obejmował cztery partie po 100 tur. W każdej
partii pięć miejsc zajęła ta sama polityka. Każda kolumna obejmuje 1000
przejść z dwóch map, po 500 z każdej. Świat miał seed 2026. Powtórzenie
tych samych seedów polityki na obu mapach ogranicza wpływ losowania planów.
To próba opisowa. Heurystyka wybierała własne pakiety poza profilem
`faction-v2`, więc różnice obejmują także przestrzeń dostępnych decyzji.

| Seed mapy | SHA-256 wygenerowanego terenu i granic |
|---|---|
| 2114 | `b4d634fcf286e4b08941c668c952e2d7ab39afe1939a106258c6553a894df857` |
| 2115 | `542a377146f0fb1d6ceb57fc5f4d22599c66b674545aed7ce4d097c8de5a4409` |

| Pomiar | Random | Heurystyka |
|---|---:|---:|
| Średnie G | 0,8810 | 0,9013 |
| Udział tur z G = 1 | 62,4% | 67,0% |
| Średnie N | 0,1141 | 0,1018 |
| Udział tur z N = 0 | 88% | 89% |
| Średnie P | 0,7989 | 0,8800 |
| Średnia populacja końcowa / początkowa | 0,550 | 0,650 |
| Średnie happiness | 10,22 | 10,30 |
| Krytyczne niedobory | 88,6% | 90% |
| Odrzucone komendy / wysłane | 14 / 8663 | 0 / 522 |
| Przeżycie | 10 / 10 | 10 / 10 |
| Sukces gospodarczy | 0 / 10 | 0 / 10 |

Silnik odrzucił 12 poleceń dyplomatycznych i dwa z powodu braku miejsca
na dekret. Propozycja
z domeny V3 nie gwarantuje wykonania. Średnia nagroda była silnie związana
z pokryciem potrzeb. Korelacje Pearsona r z N wyniosły 0,961 i 0,968,
a z G odpowiednio −0,749 i −0,779. Rezerwy na osobę rosły również podczas
spadku populacji. Korelacje dotyczą kolejnych, zależnych obserwacji.

## Wrażliwość

Poniższe średnie r obliczono ponownie dla tych samych trajektorii, zmieniając
jeden parametr lub sposób agregacji. Ten test pokazuje skalę sygnału.
Wpływ na uczenie wymaga osobnego treningu każdej polityki.

| Wariant | Random | Heurystyka |
|---|---:|---:|
| V1, cel G 1000, cel P 1,2 | 0,065390 | 0,061610 |
| Cel G 500 | 0,093347 | 0,087458 |
| Cel G 2000 | 0,046239 | 0,043680 |
| Cel P 1 | 0,065624 | 0,061669 |
| Cel P 1,5 | 0,064607 | 0,061172 |
| Równe wagi | 0,064252 | 0,060898 |
| Sama średnia geometryczna | 0,085168 | 0,079551 |
| Samo minimum | 0,045612 | 0,043669 |
| Suma ważona | 0,515379 | 0,536205 |
| Samo G | 0,880999 | 0,901284 |

Zachowujemy cel G 1000 złota na mieszkańca jako kompromis między wczesnym
nasyceniem a osłabieniem sygnału w pierwszych turach. Zmiany celu P
w zakresie 1–1,5 niewiele zmieniły średnie r. Pozostawiamy cel 1,2,
wagi 0,30/0,45/0,25 i udział minimum 0,5. Wysoki udział zer ogranicza
informację o decyzjach w późnych turach.

Przed testem zachowujemy progi z roadmapy. Sukces wymaga przeżycia
100 tur, średnich G ≥ 0,5 i N ≥ 0,8, końcowego P ≥ 0,8
(czyli populacji ≥ 96% początkowej przy celu 1,2) oraz udziału tur
z najgorszym pokryciem dobra poniżej 0,5 co najwyżej 20%. W tej próbie
wskaźnik sukcesu nie rozróżnia polityk, dlatego raportujemy składowe
osobno. Próg neutralnego happiness 50 wynika z pierwszego pasma zerowego
wzrostu w [konfiguracji](../../settlement_happiness.toml).

[Podsumowanie](../../ml_brain/episodes/td_metrics.py) po eliminacji
uzupełnia metryki znormalizowane zerami, a końcowe surowe stany oznacza
jako brak danych. Statystyki dóbr obejmują wyłącznie tury z popytem.
Przy technicznym przerwaniu średnie dotyczą zaobserwowanego fragmentu.
Przedział 95% dla sparowanej różnicy powstaje z 2000 losowań seedów
treningowych, następnie map w obrębie seeda, po uśrednieniu różnic
z dopasowanych rotacji. Jedna mapa lub seed nie pozwalają oszacować
zmienności na danym poziomie.

## Odtworzenie

Po `cargo build --release -p simulation_core --bin simulation_bridge`
uruchom poniższy kod Python z katalogu repozytorium. Użyj profilu
`faction-v2` z filtrem finansowania i dostępności tras karawan.
Zmiany generatora mogą zmienić trajektorie.

```python
from statistics import fmean
from ml_brain.episodes.marl import MarlEnvironment, bridge, map_hash
from ml_brain.episodes.reward import RewardCalculator
from ml_brain.episodes.td_metrics import summarize
from ml_brain.policies.plans import RandomAgent

for refs in ((), range(5)):
    scores = []
    for seed in (2114, 2115):
        with bridge("target/release/simulation_bridge.exe", seed) as engine:
            env = MarlEnvironment(engine, RewardCalculator(), references=refs)
            policies = {i: RandomAgent(i) for i in env.reset(2026)}
            print(seed, map_hash(env.state))
            rows = {i: [] for i in policies}
            while env.active:
                actions = {i: policies[i].choose(d.options) for i, d in env.active.items()}
                for i, t in env.step(actions).items():
                    rows[i].append(dict(t.info, reason=t.reason))
            scores.extend(summarize(rs, 100, 0.95) for rs in rows.values())
    for key in ("mean_g", "mean_n", "mean_p", "mean_reward", "success"):
        print(key, fmean(s[key] for s in scores))
```
