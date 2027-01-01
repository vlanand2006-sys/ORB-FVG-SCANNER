"""Persisted runtime settings backed by PostgreSQL app_settings table."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import AppSettingRecord
from app.schemas import SettingsPayload, SettingsUpdateRequest
from app.strategy.engine import StrategyConfig
from app.time_utils import now_ist

_SETTING_KEYS = (
    "default_timeframe",
    "min_price",
    "max_price",
    "use_vwap",
    "use_vol",
    "vol_mult",
    "max_wait_candles",
    "risk_reward",
    "risk_pct",
    "initial_capital",
)


def load_effective_settings(db: Session) -> SettingsPayload:
    env = get_settings()
    values: dict[str, Any] = {
        "default_timeframe": env.default_timeframe,
        "min_price": env.min_price,
        "max_price": env.max_price,
        "use_vwap": env.use_vwap,
        "use_vol": env.use_vol,
        "vol_mult": env.vol_mult,
        "max_wait_candles": env.max_wait_candles,
        "risk_reward": env.risk_reward,
        "risk_pct": env.risk_pct,
        "initial_capital": env.initial_capital,
        "admin_protected": bool(env.admin_api_key.strip()),
    }
    rows = db.query(AppSettingRecord).all()
    for row in rows:
        if row.key in _SETTING_KEYS:
            try:
                values[row.key] = json.loads(row.value_json)
            except json.JSONDecodeError:
                continue
    return SettingsPayload(**values)


def update_settings(db: Session, patch: SettingsUpdateRequest) -> SettingsPayload:
    data = patch.model_dump(exclude_none=True)
    if "min_price" in data and "max_price" in data and data["min_price"] > data["max_price"]:
        raise ValueError("min_price cannot exceed max_price")

    current = load_effective_settings(db)
    new_min = data.get("min_price", current.min_price)
    new_max = data.get("max_price", current.max_price)
    if new_min > new_max:
        raise ValueError("min_price cannot exceed max_price")

    now = now_ist()
    for key, val in data.items():
        if key not in _SETTING_KEYS:
            continue
        rec = db.get(AppSettingRecord, key)
        serialized = json.dumps(val)
        if rec is None:
            db.add(AppSettingRecord(key=key, value_json=serialized, updated_at=now))
        else:
            rec.value_json = serialized
            rec.updated_at = now
    db.commit()
    return load_effective_settings(db)


def to_strategy_config(payload: SettingsPayload) -> StrategyConfig:
    return StrategyConfig(
        use_vwap=payload.use_vwap,
        use_vol=payload.use_vol,
        vol_mult=payload.vol_mult,
        max_wait=payload.max_wait_candles,
        rr=payload.risk_reward,
        risk_pct=payload.risk_pct,
        initial_capital=payload.initial_capital,
    )
