"""Asia/Kolkata timezone, NSE session windows, and completed-candle utilities."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")

TIMEFRAME_MINUTES: dict[str, int] = {
    "1m": 1,
    "5m": 5,
    "15m": 15,
}

# Pine Script session windows: "0915-0930:23456", "0930-1430:23456", "1510-1530:23456"
# Days 2..6 in Pine Script correspond to Monday(0)..Friday(4) in Python weekday().
MARKET_OPEN_TIME = time(9, 15)
ORB_END_TIME = time(9, 30)
ENTRY_END_TIME = time(14, 30)
EXIT_START_TIME = time(15, 10)
MARKET_CLOSE_TIME = time(15, 30)


def now_ist() -> datetime:
    return datetime.now(tz=IST)


def today_ist() -> date:
    return now_ist().date()


def ensure_ist(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=IST)
    return dt.astimezone(IST)


def is_trading_weekday(dt: datetime) -> bool:
    return ensure_ist(dt).weekday() < 5


def is_in_orb_range(dt: datetime) -> bool:
    """Equivalent to Pine: not na(time(timeframe.period, '0915-0930:23456', 'Asia/Kolkata'))."""
    local = ensure_ist(dt)
    if local.weekday() >= 5:
        return False
    t = local.time()
    return MARKET_OPEN_TIME <= t < ORB_END_TIME


def is_can_enter(dt: datetime) -> bool:
    """Equivalent to Pine: not na(time(timeframe.period, '0930-1430:23456', 'Asia/Kolkata'))."""
    local = ensure_ist(dt)
    if local.weekday() >= 5:
        return False
    t = local.time()
    return ORB_END_TIME <= t < ENTRY_END_TIME


def is_exit_time(dt: datetime) -> bool:
    """Equivalent to Pine: not na(time(timeframe.period, '1510-1530:23456', 'Asia/Kolkata'))."""
    local = ensure_ist(dt)
    if local.weekday() >= 5:
        return False
    t = local.time()
    return EXIT_START_TIME <= t < MARKET_CLOSE_TIME


def is_nse_market_open(dt: datetime | None = None) -> bool:
    local = ensure_ist(dt or now_ist())
    if local.weekday() >= 5:
        return False
    t = local.time()
    return MARKET_OPEN_TIME <= t < MARKET_CLOSE_TIME


def market_status_label(dt: datetime | None = None) -> str:
    local = ensure_ist(dt or now_ist())
    if local.weekday() >= 5:
        return "WEEKEND_CLOSED"
    t = local.time()
    if t < time(9, 0):
        return "CLOSED"
    if time(9, 0) <= t < MARKET_OPEN_TIME:
        return "PRE_OPEN"
    if MARKET_OPEN_TIME <= t < ORB_END_TIME:
        return "OPENING_RANGE"
    if ORB_END_TIME <= t < ENTRY_END_TIME:
        return "LIVE_TRADING"
    if ENTRY_END_TIME <= t < MARKET_CLOSE_TIME:
        return "NO_NEW_ENTRIES"
    return "CLOSED"


def is_candle_completed(bar_open_ist: datetime, timeframe: str, reference_now: datetime | None = None) -> bool:
    """Return True only once the bar's closing timestamp has passed."""
    minutes = TIMEFRAME_MINUTES.get(timeframe)
    if minutes is None:
        raise ValueError(f"Unsupported timeframe: {timeframe}. Use 1m, 5m, or 15m.")
    local_open = ensure_ist(bar_open_ist)
    ref = ensure_ist(reference_now or now_ist())
    bar_close = local_open + timedelta(minutes=minutes)
    return bar_close <= ref


def timeframe_minutes(timeframe: str) -> int:
    if timeframe not in TIMEFRAME_MINUTES:
        raise ValueError(f"Unsupported timeframe: {timeframe}. Use 1m, 5m, or 15m.")
    return TIMEFRAME_MINUTES[timeframe]


def candle_close_time_ist(bar_open_ist: datetime, timeframe: str) -> datetime:
    """Return the IST closing timestamp of a completed candle."""
    return ensure_ist(bar_open_ist) + timedelta(minutes=timeframe_minutes(timeframe))


def compute_data_freshness(
    last_bar_open_ist: datetime | None,
    timeframe: str,
    stale_seconds: int = 600,
    reference_now: datetime | None = None,
) -> tuple[str, int | None]:
    """Classify market-data freshness honestly as LIVE, DELAYED, or STALE.

    Delay is measured in seconds from the last COMPLETED candle's closing timestamp
    to reference_now (IST). Prior-session data is always STALE.
    """
    if last_bar_open_ist is None:
        return ("STALE", None)
    ref = ensure_ist(reference_now or now_ist())
    bar_open = ensure_ist(last_bar_open_ist)
    bar_close = candle_close_time_ist(bar_open, timeframe)
    delay_seconds = max(0, int((ref - bar_close).total_seconds()))

    if bar_open.date() != ref.date():
        return ("STALE", delay_seconds)

    tf_secs = timeframe_minutes(timeframe) * 60
    live_threshold = max(tf_secs + 90, 180)
    stale_threshold = max(stale_seconds, live_threshold + 60)

    if delay_seconds <= live_threshold:
        return ("LIVE", delay_seconds)
    if delay_seconds <= stale_threshold:
        return ("DELAYED", delay_seconds)
    return ("STALE", delay_seconds)
