import os
from dataclasses import dataclass


def _normalize_db_url(url: str) -> str:
    if url.startswith("postgres://"):
        return url.replace("postgres://", "postgresql+asyncpg://", 1)
    if url.startswith("postgresql://") and "+asyncpg" not in url:
        return url.replace("postgresql://", "postgresql+asyncpg://", 1)
    return url


@dataclass(frozen=True)
class Settings:
    database_url: str = _normalize_db_url(
        os.getenv(
            "DATABASE_URL",
            "postgresql+asyncpg://xchange:xchange_dev@localhost:5432/xchange",
        )
    )
    redis_url: str = os.getenv("REDIS_URL", "redis://localhost:6379/0")
    escrow_auto_release_days: int = int(os.getenv("ESCROW_AUTO_RELEASE_DAYS", "7"))
    # Basic AML / velocity defaults (in minor units, e.g. cents)
    aml_daily_limit_minor: int = int(os.getenv("AML_DAILY_LIMIT_MINOR", "500000"))  # $5,000.00
    aml_max_orders_per_hour: int = int(os.getenv("AML_MAX_ORDERS_PER_HOUR", "10"))
    aml_max_failed_per_hour: int = int(os.getenv("AML_MAX_FAILED_PER_HOUR", "5"))


settings = Settings()
