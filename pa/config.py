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
    session_secret: str = ""
    owner_name: str = "Yogesh Septa"
    on_render: bool = False
    scanner_base_url: str = "https://stockscanner-efea.onrender.com"
    eod_json_url: str = "https://raw.githubusercontent.com/gouravvarfa/stockscanner/main/frontend/public/eod/one_red.json"
    site_url: str = "https://a-group-scanner.vercel.app"
    github_repo: str = "gouravvarfa/stockscanner"
    claude_model: str = "claude-opus-5-5"
    claude_effort: str = "low"
    sarvam_api_key: str = ""
    sarvam_stt_model: str = "saaras:v4"
    sarvam_stt_mode: str = "translit"
    sarvam_tts_model: str = "bulbul:v4-flash"
    sarvam_tts_speaker: str = "ishita_enhi_customer"  # a female voice: the PA (Ananya) is a woman
    sarvam_tts_language: str = "en-IN"  # the PA speaks English, like the rest of the office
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
        return bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))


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
        session_secret=env("SESSION_SECRET", "").strip(),
        # "CEO" was the old placeholder (it may still be set on Render): treat it as no name, so the real one shows
        owner_name=(lambda v: d.owner_name if v.upper() in ("", "CEO") else v)(env("OWNER_NAME", d.owner_name).strip()),
        on_render=bool(env("RENDER")),  # Render sets RENDER=true on every service
        scanner_base_url=env("SCANNER_BASE_URL", d.scanner_base_url).strip().rstrip("/"),
        eod_json_url=env("EOD_JSON_URL", d.eod_json_url).strip(),
        site_url=env("SITE_URL", d.site_url).strip(),
        github_repo=env("GITHUB_REPO", d.github_repo).strip(),
        claude_model=env("CLAUDE_MODEL", d.claude_model).strip(),
        claude_effort=env("CLAUDE_EFFORT", d.claude_effort).strip(),
        sarvam_api_key=env("SARVAM_API_KEY", "").strip(),
        sarvam_stt_model=env("SARVAM_STT_MODEL", d.sarvam_stt_model).strip(),
        sarvam_stt_mode=env("SARVAM_STT_MODE", d.sarvam_stt_mode).strip(),
        sarvam_tts_model=env("SARVAM_TTS_MODEL", d.sarvam_tts_model).strip(),
        sarvam_tts_speaker=env("SARVAM_TTS_SPEAKER", d.sarvam_tts_speaker).strip(),
        sarvam_tts_language=env("SARVAM_TTS_LANGUAGE", d.sarvam_tts_language).strip(),
        db_path=Path(env("PA_DB_PATH", str(d.db_path))),
        holidays_path=Path(env("NSE_HOLIDAYS_FILE", str(d.holidays_path))),
        weather_city=env("WEATHER_CITY", d.weather_city).strip() or d.weather_city,
        weather_lat=_float(env("WEATHER_LAT"), d.weather_lat),
        weather_lon=_float(env("WEATHER_LON"), d.weather_lon),
    )
