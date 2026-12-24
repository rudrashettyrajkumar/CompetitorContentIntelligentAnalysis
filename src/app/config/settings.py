"""Application settings: env vars (secrets/runtime) + YAML config (app + models)."""

import os
from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import BaseModel, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# parents[3] assumes src/app/config/settings.py under the repo root — true for an
# editable install (`make install`). A non-editable install (the Docker image)
# puts this file under site-packages, so allow APP_ROOT to point at the tree that
# holds config/ prompts/ frontend/.
PROJECT_ROOT = (
    Path(os.environ["APP_ROOT"]).resolve()
    if os.environ.get("APP_ROOT")
    else Path(__file__).resolve().parents[3]
)
CONFIG_DIR = PROJECT_ROOT / "config"
PROMPTS_DIR = PROJECT_ROOT / "prompts"


MIN_ADMIN_TOKEN_LENGTH = 24


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,  # a rejected secret must not be echoed into the logs
    )

    openrouter_api_key: str = ""
    nvidia_api_key: str = ""
    groq_api_key: str = ""
    llm_fake_mode: bool = False
    database_url: str = "sqlite:///data/app.db"
    log_level: str = "INFO"
    apify_token: str = ""
    acknowledge_linkedin_tos: bool = False
    scheduler_enabled: bool = True

    # Sign-in. Without a token nobody can sign in, so the API is read-only demo data.
    admin_token: SecretStr | None = None
    session_hours: int = Field(default=12, ge=1, le=24 * 30)
    cookie_secure: bool = True  # see .env.example for plain-http use

    # Abuse limits, per client address and per minute.
    rate_limit_reads: int = Field(default=600, ge=1)
    rate_limit_writes: int = Field(default=30, ge=1)
    rate_limit_logins: int = Field(default=10, ge=1)
    # Reverse proxies in front of the app. 0 ignores X-Forwarded-For, which clients can fake.
    trusted_proxy_hops: int = Field(default=0, ge=0)
    # A header the hosting proxy always sets itself (Render: CF-Connecting-IP). Wins over the
    # hop count. Leave empty when clients can reach the app directly, because they could fake it.
    client_ip_header: str = ""
    max_upload_bytes: int = Field(default=5 * 1024 * 1024, ge=1024)

    @field_validator("admin_token")
    @classmethod
    def _strong_or_unset(cls, v: SecretStr | None) -> SecretStr | None:
        if v is None or not v.get_secret_value().strip():
            return None
        if len(v.get_secret_value()) < MIN_ADMIN_TOKEN_LENGTH:
            raise ValueError(f"ADMIN_TOKEN needs at least {MIN_ADMIN_TOKEN_LENGTH} characters")
        return v

    @property
    def any_llm_key(self) -> bool:
        return bool(self.openrouter_api_key or self.nvidia_api_key or self.groq_api_key)


class ProviderConfig(BaseModel):
    base_url: str
    api_key_env: str
    rpm: int = 20


class ModelsConfig(BaseModel):
    provider_order: list[str]
    providers: dict[str, ProviderConfig]
    tiers: dict[str, dict[str, list[str]]]

    @field_validator("provider_order")
    @classmethod
    def _non_empty(cls, v: list[str]) -> list[str]:
        if not v:
            raise ValueError("provider_order must not be empty")
        return v

    def models_for(self, tier: str) -> list[tuple[str, str]]:
        """Ordered (provider, model_id) attempts for a tier, following provider_order."""
        if tier not in self.tiers:
            raise KeyError(f"Unknown model tier: {tier!r}")
        tier_map = self.tiers[tier]
        return [
            (provider, model_id)
            for provider in self.provider_order
            for model_id in tier_map.get(provider, [])
        ]


class AppConfig(BaseModel):
    collection: dict = {}
    llm: dict = {}
    engagement: dict = {}
    analysis: dict = {}
    campaigns: dict = {}
    cross: dict = {}
    loop: dict = {}
    format_groups: dict = {}
    strategy: dict = {}
    company: dict = {}


class CompanyContext(BaseModel):
    """Our company's profile (config/company.yaml) — what the strategy is generated FOR."""

    name: str
    industry: str = ""
    services: list[str] = []
    target_audience: str = ""
    differentiators: list[str] = []
    tone: str = ""


class Taxonomies(BaseModel):
    """Configured classification vocabularies (config/taxonomies.yaml)."""

    formats: list[str]
    topics: list[str]
    cta_types: list[str]
    keyword_categories: list[str]


def _load_yaml(path: Path) -> dict:
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


@lru_cache
def get_settings() -> Settings:
    return Settings()


@lru_cache
def get_models_config(path: Path | None = None) -> ModelsConfig:
    return ModelsConfig.model_validate(_load_yaml(path or CONFIG_DIR / "models.yaml"))


@lru_cache
def get_app_config(path: Path | None = None) -> AppConfig:
    return AppConfig.model_validate(_load_yaml(path or CONFIG_DIR / "app.yaml"))


@lru_cache
def get_taxonomies(path: Path | None = None) -> Taxonomies:
    return Taxonomies.model_validate(_load_yaml(path or CONFIG_DIR / "taxonomies.yaml"))


@lru_cache
def get_company_context(path: Path | None = None) -> CompanyContext:
    return CompanyContext.model_validate(_load_yaml(path or CONFIG_DIR / "company.yaml"))
