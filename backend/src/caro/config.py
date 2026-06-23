from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Database
    database_url: str = Field(
        default="postgresql+psycopg://cosai:cosai_dev_password@localhost:5432/cosai_dev",
        description="Async PostgreSQL connection URL",
    )

    # Runtime
    environment: str = Field(default="development", description="development | production")
    log_level: str = Field(default="INFO", description="DEBUG | INFO | WARNING | ERROR")

    # LLM — only used by privacy_router module
    openrouter_api_key: str = Field(default="", description="OpenRouter API key")
    embedding_model: str = Field(
        default="openai/text-embedding-3-small",
        description="OpenRouter-compatible embedding model ID",
    )

    # ── Generic LLM provider overrides (dev: point at Ollama Cloud, etc.) ────────
    # Any OpenAI-compatible /chat/completions endpoint works. Defaults keep
    # OpenRouter behaviour. To use Ollama Cloud set in .env:
    #   LLM_BASE_URL=https://ollama.com/v1
    #   LLM_API_KEY=<your ollama cloud key>
    #   LLM_MODEL_ECONOMY=gpt-oss:120b
    #   LLM_MODEL_PREMIUM=gpt-oss:120b
    #   MOCK_EMBEDDINGS=true   (Ollama embed dims != pgvector 1536)
    llm_base_url: str = Field(
        default="https://openrouter.ai/api/v1",
        validation_alias=AliasChoices("llm_base_url", "LLM_BASE_URL"),
        description="Base URL of an OpenAI-compatible LLM API (no trailing path)",
    )
    llm_api_key: str = Field(
        default="",
        validation_alias=AliasChoices("llm_api_key", "LLM_API_KEY"),
        description="API key for llm_base_url; falls back to openrouter_api_key when empty",
    )
    llm_model_economy: str = Field(
        default="anthropic/claude-haiku-4-5",
        validation_alias=AliasChoices("llm_model_economy", "LLM_MODEL_ECONOMY"),
        description="Model ID for the economy tier",
    )
    llm_model_premium: str = Field(
        default="anthropic/claude-sonnet-4-5",
        validation_alias=AliasChoices("llm_model_premium", "LLM_MODEL_PREMIUM"),
        description="Model ID for the premium tier",
    )
    mock_embeddings: bool = Field(
        default=False,
        validation_alias=AliasChoices("mock_embeddings", "MOCK_EMBEDDINGS"),
        description="Return zero-vector embeddings (use when the LLM provider has no 1536-dim embed model)",
    )

    # Second Brain vault — token budget for the "Note vault" section of the
    # system prompt, separate from the conversational-episode budget.
    note_vault_token_budget: int = Field(
        default=1500,
        validation_alias=AliasChoices("note_vault_token_budget", "NOTE_VAULT_TOKEN_BUDGET"),
        description="Max tokens reserved for vault notes in the memory context",
    )

    # Auth
    jwt_secret: str = Field(
        default="CHANGE_ME_IN_PRODUCTION",
        description="JWT signing secret — must be changed in production",
    )

    # Internal service-to-service auth (Next.js → FastAPI provisioning hook)
    internal_api_key: str = Field(
        default="dev-internal-key-change-in-prod",
        description="Shared secret for internal Next.js → FastAPI calls",
    )

    # Dev helpers
    mock_llm: bool = Field(
        default=False,
        description="When True, Privacy Router returns mock LLM responses (no API calls)",
    )
    debug_llm_prompts: bool = Field(
        default=False,
        description=(
            "When True, the WS endpoint sends a 'debug_context' frame before each LLM call "
            "containing the full assembled prompt (system prompt, memory, tool results, "
            "conversation history). Enable with DEBUG_LLM_PROMPTS=true in .env."
        ),
        validation_alias=AliasChoices("debug_llm_prompts", "DEBUG_LLM_PROMPTS"),
    )
    mock_gmail: bool = Field(
        default=False,
        description="When True, Gmail tools return static fixture data (no OAuth required)",
    )
    mock_outlook: bool = Field(
        default=False,
        validation_alias=AliasChoices("mock_outlook", "MOCK_OUTLOOK"),
    )
    mock_imap: bool = Field(
        default=False,
        validation_alias=AliasChoices("mock_imap", "MOCK_IMAP"),
    )
    mock_gcal: bool = Field(
        default=False,
        validation_alias=AliasChoices("mock_gcal", "MOCK_GCAL"),
    )
    mock_slack: bool = Field(
        default=False,
        validation_alias=AliasChoices("mock_slack", "MOCK_SLACK"),
    )

    # Google OAuth — single unified connector (Gmail + Calendar + future services)
    google_client_id: str = Field(default="", description="Google OAuth client ID")
    google_client_secret: str = Field(default="", description="Google OAuth client secret")
    google_redirect_uri: str = Field(
        default="http://localhost:8000/api/connectors/google/callback",
        description="OAuth redirect URI for the unified Google connector",
    )
    google_gcal_redirect_uri: str = Field(
        default="http://localhost:8000/api/connectors/gcal/callback",
        description="OAuth redirect URI for the standalone Google Calendar connector",
    )

    # Frontend
    frontend_url: str = Field(
        default="http://localhost:3000",
        description="Base URL of the Next.js frontend (used for OAuth redirect targets)",
    )

    # Microsoft OAuth (Outlook / Teams connector — same client)
    microsoft_client_id: str = Field(default="", description="Microsoft OAuth client ID")
    microsoft_client_secret: str = Field(default="", description="Microsoft OAuth client secret")
    microsoft_redirect_uri: str = Field(
        default="http://localhost:8000/api/connectors/outlook/callback",
        description="OAuth redirect URI for Outlook connector",
    )

    # Slack OAuth
    slack_client_id: str = Field(default="", description="Slack OAuth client ID")
    slack_client_secret: str = Field(default="", description="Slack OAuth client secret")
    slack_redirect_uri: str = Field(
        default="http://localhost:8000/api/connectors/slack/callback",
        description="OAuth redirect URI for Slack connector",
    )

    # Web search — optional. When set, web_search uses Tavily (agent-oriented
    # results + synthesized answer). When empty, falls back to DuckDuckGo (no key).
    tavily_api_key: str = Field(
        default="",
        validation_alias=AliasChoices("tavily_api_key", "TAVILY_API_KEY"),
        description="Tavily API key for web search; empty → DuckDuckGo fallback",
    )

    # Composio — server-side API key, unlocks 100+ integrations for all users.
    # Set COMPOSIO_API_KEY in .env; no per-user connector needed.
    composio_api_key: str = Field(
        default="",
        description="Composio API key — server-wide, enables 100+ app integrations",
    )

    @property
    def is_production(self) -> bool:
        return self.environment == "production"


_settings: Settings | None = None


def get_settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings
