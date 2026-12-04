# ML Brains — indeks kart

Historyczne karty wdrożenia. Bieżący interfejs opisuje
[środowisko Rust–Python](../../../architecture/implementation/rust_python_environment.md).

[Architektura](../architecture.md) · [Plan wdrożenia](../implementation-plan.md)

Karty opisują planowaną pracę. Każdy worker oddaje status, zmienione ścieżki,
referencję do zmian, komendy i rzeczywiste wyniki testów oraz blokery.
Zależność oznacza przekazanie zweryfikowanego wyniku do kolejnego wykonawcy.

| ID i zadanie | Zależności | Rola |
| --- | --- | --- |
| [ML-01 — Rust — kontrakt v2 i scenariusz](ML-01.md) | Brak | Implementer Rust |
| [ML-02 — Python — adapter i DTO v2](ML-02.md) | [ML-01](ML-01.md) | Implementer Python |
| [ML-03 — Orkiestrator i agenci testowi](ML-03.md) | [ML-01](ML-01.md) | Implementer Python |
| [ML-04 — Jedna nacja, dwie osady — integracja](ML-04.md) | [ML-02](ML-02.md), [ML-03](ML-03.md) | Verification worker |
| [ML-05 — Metryki i protokół parowanego porównania](ML-05.md) | [ML-04](ML-04.md) | Implementer ewaluacji |
| [ML-06 — Dziennik i odtwarzanie](ML-06.md) | [ML-04](ML-04.md) | Implementer Python |
| [ML-07 — Heurystyki obu ról](ML-07.md) | [ML-04](ML-04.md) | Implementer polityk |
| [ML-08 — Falcon na lokalnym workerze](ML-08.md) | [ML-04](ML-04.md) | Implementer backendu |
| [ML-09 — Backend OpenAI Responses](ML-09.md) | [ML-04](ML-04.md) | Implementer backendu |
| [ML-10 — Odbiór zintegrowanej ścieżki](ML-10.md) | [ML-05](ML-05.md), [ML-06](ML-06.md), [ML-07](ML-07.md), [ML-08](ML-08.md), [ML-09](ML-09.md) | Verification worker |
