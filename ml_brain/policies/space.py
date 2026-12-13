"""Versioned experimental restrictions shared by V3 clients."""

from dataclasses import dataclass


@dataclass(frozen=True)
class PolicySpace:
    version: str = "discrete-v1"
    quantities: bool = True
    prices: bool = True
    single_offer: bool = True
    trade_pairs: bool = True
    storage: bool = True
    compress: bool = True
    top_k: int | None = 8

    def __post_init__(self):
        if self.version != "discrete-v1":
            raise ValueError("unknown policy space")
        if self.top_k is not None and (type(self.top_k) is not int or self.top_k < 1):
            raise ValueError("top_k must be positive or null")
        if any(type(value) is not bool for key, value in vars(self).items()
               if key not in ("version", "top_k")):
            raise ValueError("expected boolean policy switches")
