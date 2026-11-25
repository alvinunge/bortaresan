from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings, loaded from environment variables and backend/.env."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    mongodb_uri: str = "mongodb://localhost:27017"
    mongodb_db: str = "hammarby_dev"

    jwt_secret: str = ""
    jwt_expire_minutes: int = 60 * 24 * 7
    cookie_secure: bool = False  # set true when served over HTTPS
    cookie_name: str = "access_token"

    stripe_secret_key: str = ""
    stripe_webhook_secret: str = ""
    frontend_url: str = "http://localhost:3010"
    booking_ttl_minutes: int = 30

    google_api_key: str = ""
    # Pinned versions (never *-latest) so evaluations are reproducible.
    gemini_model: str = "gemini-3.8-flash"
    gemini_fallback_models: list[str] = ["gemini-3.5-flash-lite", "gemini-3.5-flash"]
    gemini_timeout_seconds: float = 20  # per model call; a slow model counts as transient
    chat_turn_timeout_seconds: float = 90  # whole chat turn, retries and fallbacks included
    gemini_embedding_model: str = "gemini-embedding-001"

    cors_origins: list[str] = []  # empty = no CORS (frontend proxies /api)


# Returns the cached settings instance (overridable in tests via cache_clear).
@lru_cache
def get_settings() -> Settings:
    return Settings()
