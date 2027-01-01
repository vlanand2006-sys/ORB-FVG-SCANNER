"""Informational risk & position-size calculation matching the Pine Script."""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class RiskPlan:
    side: str  # "BUY" or "SELL"
    reference_price: float
    stop_loss: float
    target: float
    risk_per_share: float
    quantity: int
    capital_required: float
    max_risk_amount: float
    reward_amount: float
    risk_reward: float
    risk_pct: float
    initial_capital: float


def calculate_risk_plan(
    *,
    side: str,
    close_price: float,
    stop_lvl: float,
    confirm_low: float,
    confirm_high: float,
    initial_capital: float = 100000.0,
    risk_pct: float = 0.5,
    rr: float = 2.0,
) -> RiskPlan | None:
    """Compute reference SL, Target, and quantity matching Pine Script lines:

    sl = goLong ? math.min(stopLvl, low) : math.max(stopLvl, high)
    risk = math.abs(close - sl)
    qty = math.floor(math.min(strategy.equity * riskPct / 100 / risk, strategy.equity / close))
    if qty >= 1:
        tp = goLong ? close + rr * risk : close - rr * risk
    """
    if side not in ("BUY", "SELL"):
        raise ValueError(f"Invalid side: {side}")
    if (
        not math.isfinite(close_price)
        or not math.isfinite(stop_lvl)
        or not math.isfinite(confirm_low)
        or not math.isfinite(confirm_high)
        or close_price <= 0
    ):
        return None

    sl = min(stop_lvl, confirm_low) if side == "BUY" else max(stop_lvl, confirm_high)
    risk = abs(close_price - sl)
    if not math.isfinite(risk) or risk <= 0:
        return None

    raw_risk_qty = (initial_capital * (risk_pct / 100.0)) / risk
    raw_cap_qty = initial_capital / close_price
    qty = math.floor(min(raw_risk_qty, raw_cap_qty))
    if qty < 1:
        return None

    tp = close_price + rr * risk if side == "BUY" else close_price - rr * risk
    return RiskPlan(
        side=side,
        reference_price=round(close_price, 4),
        stop_loss=round(sl, 4),
        target=round(tp, 4),
        risk_per_share=round(risk, 4),
        quantity=int(qty),
        capital_required=round(qty * close_price, 2),
        max_risk_amount=round(qty * risk, 2),
        reward_amount=round(qty * risk * rr, 2),
        risk_reward=rr,
        risk_pct=risk_pct,
        initial_capital=initial_capital,
    )
