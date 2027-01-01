"""Tests for Moneycontrol parser, deduplication, and Yahoo Finance sanitization."""

from __future__ import annotations

import json
from datetime import datetime

import pandas as pd

from app.providers.moneycontrol import parse_moneycontrol_html, to_yahoo_symbol
from app.providers.yahoo import filter_completed_candles, sanitize_yahoo_frame
from app.time_utils import IST


def test_moneycontrol_next_data_parsing_dedup_and_ranking() -> None:
    payload = {
        "props": {
            "pageProps": {
                "marketStatsData": {
                    "selectedIndices": {"name": "NIFTY 500", "id": 7},
                    "marketStatsOverviewData": {
                        "list": [
                            {
                                "symbol": "RELIANCE",
                                "stockName": "Reliance Industries",
                                "currentPrice": "1,280.50",
                                "currPerChange": "3.45",
                                "volume": "12,345,678",
                                "volMultiplier": "4.20",
                                "avgVol": "2,939,447",
                                "exchange": "NSE",
                                "dttime": "Dec 24, 15:30",
                            },
                            {
                                # Duplicate symbol should be deduplicated
                                "symbol": "RELIANCE",
                                "stockName": "Reliance Dup",
                                "currentPrice": "1,281.00",
                                "exchange": "NSE",
                            },
                            {
                                # BSE row should be skipped
                                "symbol": "BSESTOCK",
                                "stockName": "BSE Only",
                                "currentPrice": "500.00",
                                "exchange": "BSE",
                            },
                            {
                                "symbol": "TCS",
                                "stockName": "Tata Consultancy",
                                "currentPrice": "4,150.00",
                                "perChange": "-1.25%",
                                "volume": "3,000,000",
                                "volMultiplier": "2.15",
                                "avgVol": "1,400,000",
                                "ex": "N",
                            },
                        ]
                    },
                }
            }
        }
    }
    html = f'<html><head><script id="__NEXT_DATA__" type="application/json">{json.dumps(payload)}</script></head></html>'
    res = parse_moneycontrol_html(html, source_url="https://example.test")
    assert res.error is None
    assert len(res.stocks) == 2
    assert res.stocks[0].symbol == "RELIANCE"
    assert res.stocks[0].yahoo_symbol == "RELIANCE.NS"
    assert res.stocks[0].rank == 1
    assert res.stocks[0].price == 1280.5
    assert res.stocks[0].pct_change == 3.45
    assert res.stocks[0].volume == 12345678.0
    assert res.stocks[0].volume_multiple == 4.2
    assert res.stocks[1].symbol == "TCS"
    assert res.stocks[1].pct_change == -1.25
    assert to_yahoo_symbol("INFY") == "INFY.NS"
    assert to_yahoo_symbol("INFY.NS") == "INFY.NS"


def test_filter_completed_candles_only() -> None:
    ref = datetime(2026, 12, 23, 9, 43, tzinfo=IST)
    df = pd.DataFrame(
        [
            {"timestamp": datetime(2026, 12, 23, 9, 30, tzinfo=IST), "open": 100, "high": 102, "low": 99, "close": 101, "volume": 1000},
            {"timestamp": datetime(2026, 12, 23, 9, 35, tzinfo=IST), "open": 101, "high": 103, "low": 100, "close": 102, "volume": 1200},
            # 09:40 candle closes at 09:45 > 09:43 -> MUST BE EXCLUDED
            {"timestamp": datetime(2026, 12, 23, 9, 40, tzinfo=IST), "open": 102, "high": 105, "low": 101, "close": 104, "volume": 500},
        ]
    )
    completed = filter_completed_candles(df, timeframe="5m", reference_now=ref)
    assert len(completed) == 2
    assert completed["timestamp"].iloc[-1].minute == 35


def test_sanitize_yahoo_frame_handles_negative_volume_and_bad_ohlc() -> None:
    ref = datetime(2026, 12, 23, 12, 0, tzinfo=IST)
    df = pd.DataFrame(
        [
            {"Datetime": datetime(2026, 12, 23, 9, 15, tzinfo=IST), "Open": 100, "High": 102, "Low": 99, "Close": 101, "Volume": -50},
            {"Datetime": datetime(2026, 12, 23, 9, 20, tzinfo=IST), "Open": 0, "High": 102, "Low": 99, "Close": 101, "Volume": 100},
            {"Datetime": datetime(2026, 12, 23, 9, 25, tzinfo=IST), "Open": 101, "High": 104, "Low": 100, "Close": 103, "Volume": 500},
        ]
    )
    clean = sanitize_yahoo_frame(df, timeframe="5m", reference_now=ref)
    assert len(clean) == 2
    assert pd.isna(clean["volume"].iloc[0])
    assert clean["volume"].iloc[1] == 500.0
