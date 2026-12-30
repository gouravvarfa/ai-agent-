"""The Agent Office web app (FastAPI).

Run locally:   .venv\\Scripts\\python run_office.py
On Render:     uvicorn pa.web:create_app --factory --host 0.0.0.0 --port $PORT
"""
from __future__ import annotations

import asyncio
import base64
import contextlib
import logging
from pathlib import Path
from typing import Any

import anthropic
from fastapi import FastAPI, File, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .auth import COOKIE, SESSION_SECONDS, Auth
from .brain import PABrain
from .config import Settings, get_settings
from .market import load_holidays
from .meeting import MeetingError
from .memory import Memory
from .office import Office, OfficeError
from .scanner import ScannerClient
from .voice import STT_MAX_SECONDS, SarvamVoice, VoiceError

log = logging.getLogger(__name__)
STATIC = Path(__file__).resolve().parent / "static"
MAX_AUDIO_BYTES = 16000 * 2 * (STT_MAX_SECONDS + 2) + 1024  # 16 kHz mono 16-bit WAV, a little over 30 s

CSP = ("default-src 'self'; img-src 'self' data:; media-src 'self' data: blob:; style-src 'self'; "
       "script-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")


class PinIn(BaseModel):
    pin: str = Field(max_length=64)


class TextIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    voice: bool = False


class StartIn(BaseModel):
    voice: bool = False


class ConfirmIn(BaseModel):
    save: bool


def friendly_error(exc: Exception) -> tuple[int, str]:
    """Turn an AI/voice failure into a short Hinglish message for the screen."""
    if isinstance(exc, (OfficeError, MeetingError)):
        return 400, str(exc)
    if isinstance(exc, VoiceError):
        return 502, "The voice service (Sarvam) had a problem. Try again in a moment, or type instead."
    if isinstance(exc, TypeError) and "authentication" in str(exc).lower():
        return 503, ("The Claude API key isn't set yet. Add ANTHROPIC_API_KEY to .env on the laptop, or to the "
                     "Environment settings on Render.")
    if isinstance(exc, anthropic.AuthenticationError):
        return 503, "The Claude API key is wrong or has been turned off. Please add a new key."
    if isinstance(exc, anthropic.PermissionDeniedError):
        return 503, "The Claude account has a permission problem. Please check console.anthropic.com."
    if isinstance(exc, anthropic.RateLimitError):
        return 503, "Claude is busy right now. Please try again in a minute."
    if isinstance(exc, anthropic.APIConnectionError):
        return 503, "Couldn't connect to Claude. Please check the internet."
    if isinstance(exc, anthropic.BadRequestError) and "credit" in str(exc).lower():
        return 503, "The Claude account is out of credits. Add credits under Billing at console.anthropic.com."
    if isinstance(exc, anthropic.APIStatusError):
        return 502, "Claude ran into a problem. Please try again in a moment."
    log.exception("unexpected error", exc_info=exc)
    return 500, "Something went wrong. Please try again."


def _call(fn, *args, **kwargs) -> Any:
    try:
        return fn(*args, **kwargs)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001 - every failure becomes a readable message
        status, message = friendly_error(exc)
        raise HTTPException(status, message) from None


def build_office(settings: Settings) -> Office:
    scanner = ScannerClient(
        settings.scanner_base_url, settings.eod_json_url, load_holidays(settings.holidays_path),
        timeout=settings.http_timeout, cache_seconds=settings.status_cache_seconds,
    )
    memory = Memory(settings.db_path)

    def brain_factory(system_prompt: str, team_activity) -> PABrain:
        return PABrain(scanner, memory, model=settings.claude_model, effort=settings.claude_effort,
                       system_prompt=system_prompt, team_activity=team_activity)

    return Office(settings, scanner, memory, brain_factory)


def create_app(settings: Settings | None = None, office: Office | None = None, voice: Any = None,
               start_agents: bool = True) -> FastAPI:
    settings = settings or get_settings()
    office = office or build_office(settings)
    if voice is None and settings.voice_enabled:
        voice = SarvamVoice(settings.sarvam_api_key, settings.sarvam_stt_model, settings.sarvam_stt_mode,
                            settings.sarvam_tts_model, settings.sarvam_tts_speaker,
                            tts_language=settings.sarvam_tts_language)
    auth = Auth(settings.app_pin, settings.session_secret, settings.on_render)
    if auth.misconfigured:
        log.error("APP_PIN is not set: the office stays locked on Render until it is")

    @contextlib.asynccontextmanager
    async def lifespan(_app: FastAPI):
        task = asyncio.create_task(office.run()) if start_agents else None
        yield
        if task:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    app = FastAPI(title="Agent Office", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.office = office

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = CSP
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "microphone=(self), camera=(), geolocation=()"
        if request.url.path.startswith("/api/") or request.url.path == "/":
            response.headers["Cache-Control"] = "no-store"
        return response

    def require(request: Request) -> None:
        if auth.misconfigured:
            raise HTTPException(503, "APP_PIN is not set. Add APP_PIN in the Environment settings on Render.")
        host = request.client.host if request.client else None
        if not auth.allowed(request.cookies.get(COOKIE), host):
            raise HTTPException(401, "Please log in with your PIN first.")

    def audio_b64(text: str, wanted: bool) -> str | None:
        if not (wanted and voice and text):
            return None
        try:
            return base64.b64encode(voice.speak(text)).decode()
        except Exception:  # noqa: BLE001 - the text is still shown, the browser can speak it
            log.exception("TTS failed")
            return None

    # ---- pages ---------------------------------------------------------------------
    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(STATIC / "index.html", media_type="text/html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.get("/manifest.webmanifest", include_in_schema=False)
    def manifest() -> FileResponse:
        return FileResponse(STATIC / "manifest.webmanifest", media_type="application/manifest+json")

    # ---- session ---------------------------------------------------------------------
    @app.get("/api/health")
    def health() -> dict:
        return {"status": "ok"}

    @app.get("/api/session")
    def session(request: Request) -> dict:
        host = request.client.host if request.client else None
        return {
            "pin_required": auth.pin_required,
            "misconfigured": auth.misconfigured,
            "logged_in": auth.allowed(request.cookies.get(COOKIE), host),
        }

    @app.post("/api/login")
    def login(body: PinIn, request: Request, response: Response) -> dict:
        if auth.misconfigured:
            raise HTTPException(503, "APP_PIN is not set. Add APP_PIN in the Environment settings on Render.")
        if not auth.pin_required:
            return {"ok": True}
        ok, message = auth.check_pin(body.pin.strip(), request.client.host if request.client else "?")
        if not ok:
            raise HTTPException(401, message)
        secure = settings.on_render or request.url.scheme == "https"
        response.set_cookie(COOKIE, auth.make_token(), max_age=SESSION_SECONDS, httponly=True,
                            secure=secure, samesite="strict", path="/")
        return {"ok": True}

    @app.post("/api/logout")
    def logout(response: Response) -> dict:
        response.delete_cookie(COOKIE, path="/")
        return {"ok": True}

    # ---- office ------------------------------------------------------------------------
    @app.get("/api/state")
    def state(request: Request) -> dict:
        require(request)
        return office.state()

    @app.get("/api/meetings")
    def meetings(request: Request) -> list:
        require(request)
        return office.memory.recent_meetings(10)

    @app.post("/api/tasks/{task_id}/done")
    def task_done(task_id: int, request: Request) -> dict:
        require(request)
        if not office.memory.complete_task(task_id):
            raise HTTPException(404, "Task not found.")
        office.log("pa", f"The CEO marked task #{task_id} as done", "ok")
        return {"ok": True}

    @app.post("/api/agents/{agent_id}/chat")
    def chat(agent_id: str, body: TextIn, request: Request) -> dict:
        require(request)
        return {"reply": _call(office.chat, agent_id, body.text.strip())}

    @app.post("/api/agents/{agent_id}/reset")
    def reset(agent_id: str, request: Request) -> dict:
        require(request)
        office.reset_chat(agent_id)
        return {"ok": True}

    # ---- meeting room --------------------------------------------------------------------
    @app.post("/api/meeting/start")
    def meeting_start(body: StartIn, request: Request) -> dict:
        require(request)
        result = _call(office.meeting.start, body.voice)
        return {**result, "audio": audio_b64(result["text"], body.voice)}

    @app.post("/api/meeting/say")
    def meeting_say(body: TextIn, request: Request) -> dict:
        require(request)
        reply = _call(office.meeting.say, body.text.strip(), body.voice)
        return {"reply": reply, "audio": audio_b64(reply, body.voice)}

    @app.post("/api/meeting/voice")
    def meeting_voice(request: Request, audio: UploadFile = File(...)) -> dict:
        require(request)
        if voice is None:
            raise HTTPException(400, "The Sarvam key isn't set, so voice is off on the server.")
        data = audio.file.read(MAX_AUDIO_BYTES + 1)
        if len(data) > MAX_AUDIO_BYTES:
            raise HTTPException(413, f"The recording is longer than {STT_MAX_SECONDS} seconds. Please keep it shorter.")
        heard = _call(voice.transcribe, data, "speech.wav", "audio/wav")
        if not heard:
            return {"heard": "", "reply": None, "audio": None}
        reply = _call(office.meeting.say, heard, True)
        return {"heard": heard, "reply": reply, "audio": audio_b64(reply, True)}

    @app.post("/api/meeting/end")
    def meeting_end(request: Request) -> dict:
        require(request)
        return _call(office.meeting.end)

    @app.post("/api/meeting/confirm")
    def meeting_confirm(body: ConfirmIn, request: Request) -> dict:
        require(request)
        return office.meeting.confirm(body.save)

    return app
