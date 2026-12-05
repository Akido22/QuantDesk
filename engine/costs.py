"""Transaction-cost model (SPEC FR-5).

Commission is a basis-point rate with an optional floor; spread is charged as a
half-spread on each side; slippage is always adverse. All three are explicit in
the run report so a result cannot silently pretend to be cost-free.
"""

from __future__ import annotations

from dataclasses import dataclass

BPS = 10_000.0


@dataclass(frozen=True, slots=True)
class CostModel:
    commission_bps: float = 5.0
    spread_bps: float = 2.0
    slippage_bps: float = 1.0
    min_commission: float = 0.0

    def __post_init__(self) -> None:
        if self.commission_bps < 0 or self.spread_bps < 0 or self.slippage_bps < 0:
            msg = "cost parameters must be non-negative"
            raise ValueError(msg)
        if self.min_commission < 0:
            msg = "min_commission must be non-negative"
            raise ValueError(msg)

    def execution_price(self, *, side: str, reference: float) -> float:
        """Adverse fill price for a market order."""
        if reference <= 0:
            msg = f"reference price must be positive, got {reference}"
            raise ValueError(msg)
        half_spread = reference * self.spread_bps / (2.0 * BPS)
        slippage = reference * self.slippage_bps / BPS
        if side == "buy":
            return reference + half_spread + slippage
        return max(reference - half_spread - slippage, 1e-12)

    def commission(self, *, notional: float) -> float:
        return max(abs(notional) * self.commission_bps / BPS, self.min_commission)
