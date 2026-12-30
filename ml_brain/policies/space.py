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

    trade_limit: int | None = 12

    def __post_init__(self):
        if self.version not in ("discrete-v1", "economic-v2"):
            raise ValueError("unknown policy space")
        if self.top_k is not None and (type(self.top_k) is not int or self.top_k < 1):
            raise ValueError("top_k must be positive or null")
        if self.trade_limit is not None and (type(self.trade_limit) is not int or self.trade_limit < 1):
            raise ValueError("trade_limit must be positive or null")
        if any(type(value) is not bool for key, value in vars(self).items()
               if key not in ("version", "top_k", "trade_limit")):
            raise ValueError("expected boolean policy switches")
