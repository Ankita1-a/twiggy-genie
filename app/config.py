from functools import lru_cache

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: SecretStr
    cookie_secure: bool = False  # set to true wherever the app is served over HTTPS
    session_days: int = 14
    mcp_token_days: int = 90
    eval_token_days: int = 7
    confirmation_minutes: int = 10
    demo_delivery_seconds: int = 180  # simulated time from PLACED to DELIVERED

    gemini_api_key: SecretStr = SecretStr("")
    groq_api_key: SecretStr = SecretStr("")
    # Tried in this order. Each falls back to the next when it is busy, limited or failing.
    llm_models: str = (
        "gemini:gemini-3.5-flash-lite,gemini:gemini-3.1-flash-lite,"
        "groq:openai/gpt-oss-120b,gemini:gemma-4-31b-it"
    )
    llm_rpm: int = 10  # calls per minute to each model
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai"
    groq_base_url: str = "https://api.groq.com/openai/v1"

    @property
    def sqlalchemy_url(self) -> str:
        """The connection string as Neon gives it, with the driver we use added."""
        url = self.database_url.get_secret_value().strip().strip("'\"")
        scheme, sep, rest = url.partition("://")
        if not sep or scheme not in {"postgres", "postgresql", "postgresql+psycopg"}:
            raise ValueError("DATABASE_URL must start with postgresql://")
        return f"postgresql+psycopg://{rest}"


@lru_cache
def get_settings() -> Settings:
    return Settings()
