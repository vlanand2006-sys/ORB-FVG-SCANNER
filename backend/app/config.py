"""Application settings loaded from environment variables."""

from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

Timeframe = Literal["1m", "5m", "15m"]
Universe = Literal["NIFTY500", "NIFTY100"]

_DEFAULT_SQLITE_PATH = (Path(__file__).resolve().parents[1] / "orb_fvg_screener.db").as_posix()
_DEFAULT_SQLITE_URL = f"sqlite+pysqlite:///{_DEFAULT_SQLITE_PATH}"


def normalize_database_url(raw_url: str) -> str:
    """Normalize Postgres/Neon URLs for SQLAlchemy + psycopg3 while preserving SSL params."""
    url = raw_url.strip()
    if url.startswith("postgres://"):
        url = "postgresql+psycopg://" + url[len("postgres://") :]
    elif url.startswith("postgresql://") and "+psycopg" not in url and "+asyncpg" not in url:
        url = "postgresql+psycopg://" + url[len("postgresql://") :]

    if url.startswith("postgresql+psycopg://"):
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
        query_params = dict(parse_qsl(parts.query, keep_blank_values=True))
        if host.endswith(".neon.tech") and "sslmode" not in query_params:
            query_params["sslmode"] = "require"
            url = urlunsplit(
                (parts.scheme, parts.netloc, parts.path, urlencode(query_params), parts.fragment)
            )
    return url


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Database (checks DATABASE_URL, then Neon Vercel prefixed ORB_FVG_SCREENER_DB_DATABASE_URL, else local SQLite)
    database_url: str | None = Field(
        default=None,
        alias="DATABASE_URL",
    )
    neon_database_url: str | None = Field(
        default=None,
        alias="ORB_FVG_SCREENER_DB_DATABASE_URL",
    )
    database_url_unpooled: str | None = Field(
        default=None,
        alias="DATABASE_URL_UNPOOLED",
    )
    neon_database_url_unpooled: str | None = Field(
        default=None,
        alias="ORB_FVG_SCREENER_DB_DATABASE_URL_UNPOOLED",
    )

    # Strategy defaults (matching Pine Script v6 inputs)
    default_timeframe: Timeframe = Field(default="5m", alias="DEFAULT_TIMEFRAME")
    use_vwap: bool = Field(default=True, alias="USE_VWAP")
    use_vol: bool = Field(default=True, alias="USE_VOL")
    vol_mult: float = Field(default=1.5, ge=0.1, le=20.0, alias="VOL_MULT")
    max_wait_candles: int = Field(default=6, ge=1, le=50, alias="MAX_WAIT_CANDLES")
    risk_reward: float = Field(default=2.0, ge=0.5, le=20.0, alias="RISK_REWARD")
    risk_pct: float = Field(default=0.5, ge=0.05, le=10.0, alias="RISK_PCT")
    initial_capital: float = Field(default=100000.0, ge=1000.0, alias="INITIAL_CAPITAL")

    # Stock discovery & price filter
    min_price: float = Field(default=200.0, ge=0.0, alias="MIN_PRICE")
    max_price: float = Field(default=7000.0, ge=1.0, alias="MAX_PRICE")
    moneycontrol_url: str = Field(
        default="https://www.moneycontrol.com/stocks/market-stats/volume-shockers-nse/",
        alias="MONEYCONTROL_URL",
    )
    nifty500_csv_url: str = Field(
        default="https://archives.nseindia.com/content/indices/ind_nifty500list.csv",
        alias="NIFTY500_CSV_URL",
    )
    nifty100_csv_url: str = Field(
        default="https://archives.nseindia.com/content/indices/ind_nifty100list.csv",
        alias="NIFTY100_CSV_URL",
    )

    # Caching & freshness
    discovery_cache_seconds: int = Field(default=180, ge=10, alias="DISCOVERY_CACHE_SECONDS")
    candle_cache_seconds: int = Field(default=45, ge=10, alias="CANDLE_CACHE_SECONDS")
    delayed_data_seconds: int = Field(default=390, ge=60, alias="DELAYED_DATA_SECONDS")
    stale_data_seconds: int = Field(default=600, ge=60, alias="STALE_DATA_SECONDS")
    yahoo_batch_size: int = Field(default=20, ge=1, le=50, alias="YAHOO_BATCH_SIZE")
    universe_cache_seconds: int = Field(default=21600, ge=300, alias="UNIVERSE_CACHE_SECONDS")

    # Worker settings
    worker_interval_seconds: int = Field(default=60, ge=15, alias="WORKER_INTERVAL_SECONDS")
    worker_off_hours_sleep_seconds: int = Field(default=300, ge=30, alias="WORKER_OFF_HOURS_SLEEP_SECONDS")
    worker_ignore_market_hours: bool = Field(default=False, alias="WORKER_IGNORE_MARKET_HOURS")
    worker_require_postgres: bool = Field(default=False, alias="WORKER_REQUIRE_POSTGRES")

    # Security & CORS
    admin_api_key: str = Field(default="", alias="ADMIN_API_KEY")
    cors_origins: str = Field(
        default="http://localhost:3000,http://127.0.0.1:3000",
        alias="CORS_ORIGINS",
    )

    @property
    def database_url_source(self) -> str:
        """Non-secret identifier showing which database env var is active."""
        if self.database_url and self.database_url.strip():
            return "DATABASE_URL"
        if self.neon_database_url and self.neon_database_url.strip():
            return "ORB_FVG_SCREENER_DB_DATABASE_URL"
        return "LOCAL_SQLITE_DEFAULT"

    @property
    def normalized_database_url(self) -> str:
        """Resolve and normalize database URL (DATABASE_URL -> Neon prefixed -> local SQLite)."""
        raw = (
            self.database_url
            if (self.database_url and self.database_url.strip())
            else (
                self.neon_database_url
                if (self.neon_database_url and self.neon_database_url.strip())
                else _DEFAULT_SQLITE_URL
            )
        )
        return normalize_database_url(raw)

    @property
    def normalized_unpooled_url(self) -> str | None:
        raw = (
            self.database_url_unpooled
            if (self.database_url_unpooled and self.database_url_unpooled.strip())
            else (
                self.neon_database_url_unpooled
                if (self.neon_database_url_unpooled and self.neon_database_url_unpooled.strip())
                else None
            )
        )
        if not raw:
            return None
        return normalize_database_url(raw)

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
