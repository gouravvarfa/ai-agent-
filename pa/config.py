"""Settings for the AI Agent Office, read from environment variables / .env.

Secrets (API keys, the app PIN) live only in .env or Render's Environment
settings, never in code, git or logs.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load_dotenv(path: Path) -> None:
    """Tiny .env loader: KEY=VALUE lines, # comments. Real env vars win."""
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


@dataclass(frozen=True)
class Settings:
    app_pin: str = ""
    office_password_hash: str = ""  # replaces app_pin once it is set
    chat_password_hash: str = ""
    session_secret: str = ""
    database_url: str = ""  # empty: the SQLite file at db_path
    owner_name: str = "Yogesh Septa"
    on_render: bool = False
    public_url: str = ""  # this server's own address, for the chat's live connection
    scanner_base_url: str = "https://stockscanner-efea.onrender.com"
    eod_json_url: str = "https://raw.githubusercontent.com/gouravvarfa/stockscanner/main/frontend/public/eod/one_red.json"
    site_url: str = "https://a-group-scanner.vercel.app"
    github_repo: str = "gouravvarfa/stockscanner"
    # the agents' AI (pa/llm): which providers, in which order; one without its key is skipped
    llm_providers: str = "gemini,groq,ollama,claude"
    llm_agent_routes: str = ""      # "developer=groq, pa=gemini": the provider an agent asks first
    gemini_api_key: str = ""
    gemini_models: str = "gemini-3.8-flash,gemini-3.5-flash-lite"
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai"
    groq_api_key: str = ""
    groq_models: str = "openai/gpt-oss-120b,openai/gpt-oss-20b"
    groq_base_url: str = "https://api.groq.com/openai/v1"
    ollama_model: str = ""          # empty: Ollama isn't used
    ollama_base_url: str = "http://127.0.0.1:11434/v1"
    ollama_api_key: str = ""        # only for Ollama's cloud
    claude_enabled: bool = False    # True when a Claude key (or CLAUDE_LOGIN=1) is set
    claude_model: str = "claude-opus-5-5"
    claude_effort: str = "low"
    sarvam_api_key: str = ""
    sarvam_stt_model: str = "saaras:v4"
    sarvam_stt_mode: str = "translit"
    sarvam_tts_model: str = "bulbul:v4-flash"
    sarvam_tts_speaker: str = "ishita_enhi_customer"  # a female voice: the PA (Ananya) is a woman
    sarvam_tts_language: str = "en-IN"  # the PA speaks English, like the rest of the office
    # the Engineering Agent (pa/engineering). Tokens are never settings: projects name the variable that holds one
    engineering_enabled: bool = False
    engineering_dir: Path = ROOT / "data" / "engineering"   # her own copies of the repositories
    engineering_runner: str = "docker"                      # docker / local / off: where tests and builds run
    engineering_reviews: str = "off"                        # off / auto / full: which colleagues look at a change
    engineering_sync_minutes: float = 0                     # how often to look for other people's changes; 0: never by itself
    engineering_embed_model: str = ""                       # an Ollama model for searching by meaning; empty: words and names
    llm_prices: str = ""                                    # claude=5/25,...: money for a million tokens read / written
    db_path: Path = ROOT / "data" / "pa.sqlite3"
    holidays_path: Path = ROOT / "data" / "nse_holidays.txt"
    http_timeout: float = 15.0
    status_cache_seconds: int = 30
    weather_city: str = "Indore"
    weather_lat: float = 22.72
    weather_lon: float = 75.86

    @property
    def voice_enabled(self) -> bool:
        return bool(self.sarvam_api_key)

    @property
    def ai_configured(self) -> bool:
        chosen = {n.strip() for n in self.llm_providers.split(",")}
        return bool(chosen & {name for name, on in (("gemini", self.gemini_api_key), ("groq", self.groq_api_key),
                                                    ("ollama", self.ollama_model), ("claude", self.claude_enabled)) if on})


def _float(value: str | None, default: float) -> float:
    try:
        return float(value) if value else default
    except ValueError:
        return default


def get_settings() -> Settings:
    load_dotenv(ROOT / ".env")
    env = os.environ.get
    d = Settings()
    return Settings(
        app_pin=env("APP_PIN", "").strip(),
        office_password_hash=env("OFFICE_PASSWORD_HASH", "").strip(),
        chat_password_hash=env("CHAT_PASSWORD_HASH", "").strip(),
        session_secret=env("SESSION_SECRET", "").strip(),
        database_url=env("DATABASE_URL", "").strip(),
        # "CEO" was the old placeholder (it may still be set on Render): treat it as no name, so the real one shows
        owner_name=(lambda v: d.owner_name if v.upper() in ("", "CEO") else v)(env("OWNER_NAME", d.owner_name).strip()),
        on_render=bool(env("RENDER")),  # Render sets RENDER=true on every service
        public_url=env("RENDER_EXTERNAL_URL", "").strip().rstrip("/"),  # Render sets this too
        scanner_base_url=env("SCANNER_BASE_URL", d.scanner_base_url).strip().rstrip("/"),
        eod_json_url=env("EOD_JSON_URL", d.eod_json_url).strip(),
        site_url=env("SITE_URL", d.site_url).strip(),
        github_repo=env("GITHUB_REPO", d.github_repo).strip(),
        llm_providers=env("LLM_PROVIDERS", "").strip().lower() or d.llm_providers,
        llm_agent_routes=env("LLM_AGENT_ROUTES", "").strip().lower(),
        gemini_api_key=env("GEMINI_API_KEY", "").strip(),
        gemini_models=env("GEMINI_MODELS", "").strip() or d.gemini_models,
        gemini_base_url=env("GEMINI_BASE_URL", "").strip() or d.gemini_base_url,
        groq_api_key=env("GROQ_API_KEY", "").strip(),
        groq_models=env("GROQ_MODELS", "").strip() or d.groq_models,
        groq_base_url=env("GROQ_BASE_URL", "").strip() or d.groq_base_url,
        ollama_model=env("OLLAMA_MODEL", "").strip(),
        ollama_base_url=env("OLLAMA_BASE_URL", "").strip() or d.ollama_base_url,
        ollama_api_key=env("OLLAMA_API_KEY", "").strip(),
        claude_enabled=bool(env("ANTHROPIC_API_KEY") or env("ANTHROPIC_AUTH_TOKEN") or env("CLAUDE_LOGIN") == "1"),
        claude_model=env("CLAUDE_MODEL", d.claude_model).strip(),
        claude_effort=env("CLAUDE_EFFORT", d.claude_effort).strip(),
        sarvam_api_key=env("SARVAM_API_KEY", "").strip(),
        sarvam_stt_model=env("SARVAM_STT_MODEL", d.sarvam_stt_model).strip(),
        sarvam_stt_mode=env("SARVAM_STT_MODE", d.sarvam_stt_mode).strip(),
        sarvam_tts_model=env("SARVAM_TTS_MODEL", d.sarvam_tts_model).strip(),
        sarvam_tts_speaker=env("SARVAM_TTS_SPEAKER", d.sarvam_tts_speaker).strip(),
        sarvam_tts_language=env("SARVAM_TTS_LANGUAGE", d.sarvam_tts_language).strip(),
        # on Render only when asked for: its free plan has neither Docker nor a disk that lasts
        engineering_enabled=env("ENGINEERING_ENABLED", "").strip() != "0" if not env("RENDER")
        else env("ENGINEERING_ENABLED", "").strip() == "1",
        engineering_dir=Path(env("ENGINEERING_DIR", "").strip() or d.engineering_dir),
        engineering_runner=env("ENGINEERING_RUNNER", "").strip().lower() or d.engineering_runner,
        engineering_reviews=env("ENGINEERING_REVIEWS", "").strip().lower() or "auto",
        engineering_sync_minutes=_float(env("ENGINEERING_SYNC_MINUTES"), 15),
        engineering_embed_model=env("ENGINEERING_EMBED_MODEL", "").strip(),
        llm_prices=env("LLM_PRICES", "").strip(),
        db_path=Path(env("PA_DB_PATH", str(d.db_path))),
        holidays_path=Path(env("NSE_HOLIDAYS_FILE", str(d.holidays_path))),
        weather_city=env("WEATHER_CITY", d.weather_city).strip() or d.weather_city,
        weather_lat=_float(env("WEATHER_LAT"), d.weather_lat),
        weather_lon=_float(env("WEATHER_LON"), d.weather_lon),
    )
