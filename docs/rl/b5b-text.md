# Wejścia tekstowe w B.5B

Wariant `contextual-v1` jest dostępny przez API Pythona. Dotychczasowy
`JevBackend` (adaptive, sequential, batch) oraz `OpenAIBackend`
(zakodowany pakiet DecisionCodec) pozostają dostępne. Warianty bazowe
zachowują swoje identyfikatory, konfiguracje i formaty odpowiedzi.

```python
from ml_brain import SettlementModelAgent, NationModelAgent
from ml_brain.backends.jev import JevBackend
from ml_brain.backends.contextual import ContextualOpenAI

# Przykład konfiguracji do użycia po osobnej zgodzie na płatne usługi.
jev = JevBackend(strategy="contextual-v1", max_requests=12)
llm = ContextualOpenAI(model="gpt-4.1-mini", max_requests=12, max_output_tokens=128)
# W obu rolach przekazujemy jeden z tych backendów do konstruktora agenta.
agent = SettlementModelAgent(jev)
```

Dla V3 oba warianty wywołują `build_packet` z domyślnym
`DomainConfig(bins=16)`. Odpowiada to konfiguracji porównania TD.
Wybory wymuszone rozstrzyga kursor bez zapytania. Pozostałe etapy
korzystają z tej samej serializacji `provide(state)` w polach JEV
`state` i OpenAI `input`. Obejmuje ona też indeksy, wartości,
historię i pozostały limit poleceń. TD koduje cechy liczbowe i zachowuje
odwzorowanie indeksów w głowicy. Tekst widzi jawne etykiety, więc może
rozróżnić pola o identycznych cechach liczbowych. Żaden backend nie
dostaje obiektu symulacji. `DecisionContext` tekstu nie podaje liczby
pozostałych tur, dlatego przy budowie pakietu używamy `None`.

JEV zwraca nazwę opcji Choice. Powyżej 255 opcji wybiera najpierw
grupę, przy czym pełny zbiór pozostaje widoczny. OpenAI zwraca
obiekt z jednym indeksem całkowitym. Sprawdzamy przynależność do
aktualnej maski również przy szerokiej dziedzinie bez enum.
Ostateczny wybór sprawdza jeszcze CandidatePacket. Po błędzie lub
wyczerpaniu limitu nie zwracamy prefiksu polecenia. Fallback pozostaje
w istniejącym mechanizmie obsługi błędów agenta w symulacji.

Termin jest wspólny dla całego pakietu. Zachowano brak automatycznego
ponawiania potencjalnie płatnych POST, limity rozmiaru odpowiedzi
i ograniczenie liczby wątków. OpenAI wymaga jawnego limitu zapytań,
JEV stosuje dotychczasowe `max_requests`. Przy przekroczeniu budżetu
wielostopniowe polecenie może pozostać niedokończone. Raportowanie
obejmuje liczbę wywołań i dostępne dane o tokenach. Limit odpowiedzi
OpenAI dotyczy każdego żądania. Limity liczby prób nie wyznaczają
ceny ani nie gwarantują zmieszczenia wejścia w oknie modelu.

## Weryfikacja bez sieci

Z katalogu srl z dostępnym simulation_bridge uruchom

```powershell
python -m unittest -v ml_brain.tests.test_b5b_text ml_brain.tests.test_brains_openai ml_brain.tests.test_brains_jev
python -m ml_brain.scripts.b5b_probe
```

19 testów zakończyło się powodzeniem. Atrapy przechodzą przez istniejące
kodery żądań i dekodery odpowiedzi. Test z Rust potwierdził przyjęcie
polecenia zatrudnienia dla obu backendów i dodatnią produkcję Grain.
Nie łączono się z usługami, więc nie sprawdzono ich dostępności,
rzeczywistej tokenizacji, kosztu, czasu ani jakości wyborów.

[Pomiar](b5b-probe.json) dla 10 niewymuszonych etapów dał łącznie
346 775 bajtów kontekstu, 389 492 bajtów żądań JEV i 389 322 bajtów
żądań OpenAI. To suma pierwszych żądań dla różnych etapów, a nie koszt
pojedynczej tury. `request_bytes(state)` mierzy UTF-8 treści JSON bez
nagłówków HTTP. Uwzględnia nazwy cech i zera w stałym schemacie.
