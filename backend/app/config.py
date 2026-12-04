"""Application settings loaded from the environment."""

from decimal import Decimal
from functools import lru_cache

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=("../.env", ".env"), extra="ignore")

    app_env: str = "development"
    log_level: str = "INFO"
    database_url: str = "sqlite:///./data/trading.db"

    dashboard_admin_password: str = ""
    dashboard_session_secret: str = ""
    session_ttl_hours: int = Field(default=12, ge=1, le=168)
    cors_origins: str = "http://localhost:3000"

    use_mock_exchange: bool = True
    coinbase_api_key: str = ""
    coinbase_api_secret: str = ""
    coinbase_key_file: str = ""
    coinbase_portfolio_uuid: str = ""
    paper_starting_sol: Decimal = Decimal("0.777")
    coinbase_timeout_seconds: int = Field(default=10, ge=1, le=60)
    # Both default off. The worker can still run paper cycles when the scheduler is enabled.
    scheduler_enabled: bool = False
    coinbase_order_submission: bool = False
    # Empty key keeps the model off. Prices are lab defaults the operator can replace.
    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"
    openai_input_usd_per_million: Decimal = Decimal("0.15")
    openai_output_usd_per_million: Decimal = Decimal("0.60")
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    # Published Flash-Lite standard rates: $0.30 input and $2.50 output per million tokens.
    gemini_input_usd_per_million: Decimal = Decimal("0.30")
    gemini_output_usd_per_million: Decimal = Decimal("2.50")
    grok_api_key: str = ""
    grok_model: str = "grok-4.7"
    grok_input_usd_per_million: Decimal = Decimal("0")
    grok_output_usd_per_million: Decimal = Decimal("0")

    @field_validator("paper_starting_sol")
    @classmethod
    def _positive_sol(cls, value: Decimal) -> Decimal:
        if value <= 0:
            raise ValueError("PAPER_STARTING_SOL must be positive")
        return value

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def has_coinbase_credentials(self) -> bool:
        if self.coinbase_key_file.strip():
            return True
        return bool(self.coinbase_api_key.strip() and self.coinbase_api_secret.strip())

    @property
    def uses_mock_exchange(self) -> bool:
        return self.use_mock_exchange or not self.has_coinbase_credentials

    @property
    def normalized_api_secret(self) -> str:
        secret = self.coinbase_api_secret
        if "\\n" in secret and "PRIVATE KEY" in secret:
            return secret.replace("\\n", "\n")
        return secret


@lru_cache
def get_settings() -> Settings:
    return Settings()
