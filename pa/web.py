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

from fastapi import FastAPI, File, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import registry
from .auth import COOKIE, SESSION_SECONDS, Auth, Identity
from .brain import PABrain
from .chat import routes as chat_routes
from .chat.responder import TeamResponder
from .chat.service import ChatService, deliver_waiting
from .chat.ws import Hub
from .config import Settings, get_settings
from .db import open_database
from .engineering import routes as engineering_routes
from .engineering.chat import Toolbox
from .engineering.projects import first_projects
from .engineering.service import Engineering
from .llm.gateway import Gateway
from .llm.setup import build_gateway
from .llm.types import AllFailed, NotConfigured
from .market import load_holidays
from .meeting import MeetingError
from .memory import Memory
from .models import AppSetting
from .office import Office, OfficeError
from .scanner import ScannerClient
from .voice import STT_MAX_SECONDS, SarvamVoice, VoiceError

log = logging.getLogger(__name__)
STATIC = Path(__file__).resolve().parent / "static"
MAX_AUDIO_BYTES = 16000 * 2 * (STT_MAX_SECONDS + 2) + 1024  # 16 kHz mono 16-bit WAV, a little over 30 s

CSP = ("default-src 'self'; img-src 'self' data:; media-src 'self' data: blob:; style-src 'self'; "
       "script-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")


NO_PASSWORD = "No password is set. Add OFFICE_PASSWORD_HASH in the Environment settings on Render."
PAGES = {"/": "index.html", "/office": "office.html", "/chat": "chat.html",
         "/engineering": "engineering.html"}  # vercel.json serves the same four


class PasswordIn(BaseModel):
    password: str = Field(max_length=64)


class TextIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    voice: bool = False


class StartIn(BaseModel):
    voice: bool = False


class ConfirmIn(BaseModel):
    save: bool


def friendly_error(exc: Exception) -> tuple[int, str]:
    """Turn an AI/voice failure into a short message for the screen."""
    if isinstance(exc, (OfficeError, MeetingError)):
        return 400, str(exc)
    if isinstance(exc, VoiceError):
        return 502, "The voice service (Sarvam) had a problem. Try again in a moment, or type instead."
    if isinstance(exc, (NotConfigured, AllFailed)):
        return 503, str(exc)   # written for the user by the gateway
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


def build_office(settings: Settings, gateway: Gateway) -> Office:
    scanner = ScannerClient(
        settings.scanner_base_url, settings.eod_json_url, load_holidays(settings.holidays_path),
        timeout=settings.http_timeout, cache_seconds=settings.status_cache_seconds,
    )
    memory = Memory(settings.db_path)

    def brain_factory(system_prompt: str, team_activity, agent: str) -> PABrain:
        return PABrain(scanner, memory, gateway, system_prompt, team_activity, agent)

    return Office(settings, scanner, memory, brain_factory)


def create_app(settings: Settings | None = None, office: Office | None = None, voice: Any = None,
               start_agents: bool = True, gateway: Gateway | None = None, engineering: Engineering | None = None) -> FastAPI:
    settings = settings or get_settings()
    gateway = gateway or build_gateway(settings)
    office = office or build_office(settings, gateway)
    if voice is None and settings.voice_enabled:
        voice = SarvamVoice(settings.sarvam_api_key, settings.sarvam_stt_model, settings.sarvam_stt_mode,
                            settings.sarvam_tts_model, settings.sarvam_tts_speaker,
                            tts_language=settings.sarvam_tts_language)
    db = open_database(settings)
    with db.begin() as session_db:
        registry.sync(session_db, settings.owner_name)
        session_db.flush()
        deliver_waiting(session_db)
        saved = session_db.get(AppSetting, chat_routes.PREFERRED)
        if saved and saved.value in {r.provider.name for r in gateway.routes}:
            gateway.preferred = saved.value
    auth = Auth(db, settings.app_pin, settings.office_password_hash, settings.chat_password_hash,
                settings.session_secret, settings.on_render)
    if auth.misconfigured:
        log.error("No office password is set: everything stays locked on Render until it is")

    @contextlib.asynccontextmanager
    async def lifespan(_app: FastAPI):
        task = asyncio.create_task(office.run()) if start_agents else None
        if engineering:
            await asyncio.to_thread(engineering.start)
        yield
        if engineering:
            await asyncio.to_thread(engineering.close)
        app.state.chat.responder.close()
        if task:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    app = FastAPI(title="Agent Office", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.office = office
    app.state.db = db
    hub = Hub()
    app.state.gateway = gateway
    chat_service = app.state.chat = ChatService(db, hub.publish)
    responder = chat_service.responder = TeamResponder(chat_service, office, gateway)
    if engineering is None and settings.engineering_enabled:
        engineering = Engineering(db, gateway, settings)
    app.state.engineering = engineering
    if engineering:
        engineering.chat, engineering.office = chat_service, office
        engineering.projects.seed(first_projects(settings.github_repo, settings.on_render))
        # only Isha gets these tools, and with the rights of the chat's login
        responder.toolbox = lambda agent_id, conversation_id, message_id, text: Toolbox(
            engineering, auth.local_identity("chat"), conversation_id, message_id, text) if agent_id == "developer" else None

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = CSP
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "microphone=(self), camera=(), geolocation=()"
        if request.url.path.startswith("/api/") or request.url.path in PAGES:
            response.headers["Cache-Control"] = "no-store"
        return response

    def client_ip(request: Request) -> str:
        """Whose wrong passwords to count. On Render every visitor arrives through its proxy, so the
        connection's own address is the same for everyone; the proxy names the visitor in a header. That
        header can be faked, which is why Auth also limits the wrong passwords of all visitors together."""
        forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip() if settings.on_render else ""
        return forwarded[:64] or (request.client.host if request.client else "?")

    def require(request: Request, role: str = "office") -> Identity:
        if auth.misconfigured:
            raise HTTPException(503, NO_PASSWORD)
        if auth.open_locally(request.client.host if request.client else None):
            return auth.local_identity(role)
        who = auth.identify(request.cookies.get(COOKIE))
        if who is None:
            raise HTTPException(401, "Please log in first.")
        if who.role != role:
            raise HTTPException(403, f"This login doesn't open the {role}.")
        return who

    def any_login(request: Request) -> Identity:
        """For the Engineering page: both logins may open it, each with its own rights."""
        if auth.open_locally(request.client.host if request.client else None):
            return auth.local_identity("chat")
        who = auth.identify(request.cookies.get(COOKIE))
        return require(request, who.role if who else "chat")

    def audio_b64(text: str, wanted: bool) -> str | None:
        if not (wanted and voice and text):
            return None
        try:
            return base64.b64encode(voice.speak(text)).decode()
        except Exception:  # noqa: BLE001 - the text is still shown, the browser can speak it
            log.exception("TTS failed")
            return None

    # ---- pages ---------------------------------------------------------------------
    # The pages themselves hold no data: each one asks the API, and the API checks the login.
    @app.get("/", include_in_schema=False)
    @app.get("/office", include_in_schema=False)
    @app.get("/chat", include_in_schema=False)
    @app.get("/engineering", include_in_schema=False)
    def page(request: Request) -> FileResponse:
        return FileResponse(STATIC / PAGES[request.url.path], media_type="text/html")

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
        local = auth.open_locally(request.client.host if request.client else None)
        who = auth.identify(request.cookies.get(COOKIE))
        return {
            "password_required": auth.password_required,
            "misconfigured": auth.misconfigured,
            "logged_in": local or who is not None,
            "role": who.role if who else None,  # None with logged_in: no password is set, both apps are open here
        }

    @app.post("/api/login")
    def login(body: PasswordIn, request: Request, response: Response) -> dict:
        if auth.misconfigured:
            raise HTTPException(503, NO_PASSWORD)
        if not auth.password_required:
            return {"ok": True, "role": "office"}
        role, message = auth.check_password(body.password.strip(), client_ip(request))
        if role is None:
            raise HTTPException(401, message)
        auth.end_session(request.cookies.get(COOKIE))
        secure = settings.on_render or request.url.scheme == "https"
        response.set_cookie(COOKIE, auth.start_session(role), max_age=SESSION_SECONDS, httponly=True,
                            secure=secure, samesite="strict", path="/")
        return {"ok": True, "role": role}

    @app.post("/api/logout")
    def logout(request: Request, response: Response) -> dict:
        who = auth.identify(request.cookies.get(COOKIE))
        auth.end_session(request.cookies.get(COOKIE))
        if who:
            hub.close_session(who.session_id)
        response.delete_cookie(COOKIE, path="/")
        return {"ok": True}

    # ---- chat system ---------------------------------------------------------------------
    chat_routes.install(app, db, office, auth, hub, chat_service, gateway, require,
                        ws_base=settings.public_url.replace("http", "ws", 1))

    if engineering:
        engineering_routes.install(app, engineering, any_login)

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
