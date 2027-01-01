"""Login for the whole website: the password decides whether the office or the chat system opens.

Passwords are kept as scrypt hashes (OFFICE_PASSWORD_HASH, CHAT_PASSWORD_HASH). The older APP_PIN still
opens the office until OFFICE_PASSWORD_HASH is set. The browser holds a random token in a cookie; the
database holds only its hash, so a session can be ended on the server.

With no password at all the app answers only this computer (localhost), and on Render it refuses to
work, so it is never open to the internet.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import secrets
import threading
import time
from dataclasses import dataclass

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from .models import AccessRole, LoginSession, User

log = logging.getLogger(__name__)

COOKIE = "office_session"
SESSION_SECONDS = 7 * 24 * 3600
WINDOW = 15 * 60
MAX_FAILS_PER_IP = 5
MAX_FAILS_TOTAL = 20
LOCAL_HOSTS = {"127.0.0.1", "::1", "localhost", "testclient"}
SCRYPT_N, SCRYPT_R, SCRYPT_P = 2 ** 14, 8, 1  # 16 MB and well under a second for each check


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, maxmem=256 * n * r, dklen=32)


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = _scrypt(password, salt, SCRYPT_N, SCRYPT_R, SCRYPT_P)
    b64 = lambda raw: base64.urlsafe_b64encode(raw).decode()  # noqa: E731
    return f"scrypt:{SCRYPT_N}:{SCRYPT_R}:{SCRYPT_P}:{b64(salt)}:{b64(digest)}"


def _parse_hash(stored: str) -> tuple[int, int, int, bytes, bytes]:
    kind, n, r, p, salt, digest = stored.split(":")
    if kind != "scrypt":
        raise ValueError("not a scrypt hash")
    parsed = int(n), int(r), int(p), base64.urlsafe_b64decode(salt), base64.urlsafe_b64decode(digest)
    _scrypt("", parsed[3], *parsed[:3])  # a damaged hash fails here, at startup, not at someone's login
    return parsed


def password_matches(password: str, stored: str) -> bool:
    n, r, p, salt, digest = _parse_hash(stored)
    return hmac.compare_digest(_scrypt(password, salt, n, r, p), digest)


@dataclass(frozen=True)
class Identity:
    role: str       # office / chat
    user_id: int
    session_id: int | None = None


class Auth:
    def __init__(self, sessions: sessionmaker[Session], pin: str = "", office_hash: str = "", chat_hash: str = "",
                 secret: str = "", on_render: bool = False, clock=time.time):
        self.db = sessions
        self.on_render = on_render
        self.clock = clock
        # without SESSION_SECRET a random one is made: sessions then end when the app restarts
        self.secret = (secret or secrets.token_hex(32)).encode()
        self.pin = "" if office_hash else pin
        self.hashes: dict[str, str] = {}
        for role, setting, stored in (("office", "OFFICE_PASSWORD_HASH", office_hash),
                                      ("chat", "CHAT_PASSWORD_HASH", chat_hash)):
            if not stored:
                continue
            try:
                _parse_hash(stored)
            except ValueError:
                raise ValueError(f"{setting} is not a valid hash. Make one with tools/hash_password.py.") from None
            self.hashes[role] = stored
        self._fails: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    @property
    def password_required(self) -> bool:
        return bool(self.pin or self.hashes)

    @property
    def misconfigured(self) -> bool:
        """On the internet (Render) an office password is mandatory."""
        return self.on_render and not (self.pin or "office" in self.hashes)

    def _tag(self, role: str) -> str:
        credential = self.hashes.get(role) or (self.pin if role == "office" else "")
        return hmac.new(self.secret, f"v2:{role}:{credential}".encode(), hashlib.sha256).hexdigest()

    @staticmethod
    def _token_hash(token: str) -> str:
        return hashlib.sha256(token.encode()).hexdigest()

    # ---- sessions ---------------------------------------------------------------------
    @staticmethod
    def _user(db: Session, role: str) -> User:
        """A password belongs to a role, not a person, so it logs in that role's first user: the owner."""
        return db.scalars(select(User).join(AccessRole).where(AccessRole.code == role).order_by(User.id).limit(1)).one()

    def start_session(self, role: str) -> str:
        token, now = secrets.token_urlsafe(32), int(self.clock() * 1000)
        with self.db.begin() as db:
            db.execute(delete(LoginSession).where(LoginSession.expires_at < now))
            user = self._user(db, role)
            db.add(LoginSession(token_hash=self._token_hash(token), credential_tag=self._tag(role), user_id=user.id,
                                role_id=user.role_id, created_at=now, expires_at=now + SESSION_SECONDS * 1000))
        return token

    def end_session(self, token: str | None) -> None:
        if not token:
            return
        with self.db.begin() as db:
            row = db.scalar(select(LoginSession).where(LoginSession.token_hash == self._token_hash(token)))
            if row and row.revoked_at is None:
                row.revoked_at = int(self.clock() * 1000)

    def identify(self, token: str | None) -> Identity | None:
        if not token or self.misconfigured:
            return None
        with self.db() as db:
            found = db.execute(
                select(LoginSession, AccessRole.code).join(AccessRole, LoginSession.role_id == AccessRole.id)
                .where(LoginSession.token_hash == self._token_hash(token))).first()
        if found is None:
            return None
        row, role = found
        if row.revoked_at is not None or row.expires_at < self.clock() * 1000:
            return None
        if not hmac.compare_digest(row.credential_tag, self._tag(role)):
            return None
        return Identity(role, row.user_id, row.id)

    def still_valid(self, who: Identity) -> bool:
        """For a live connection that was opened a while ago."""
        if who.session_id is None:
            return not self.password_required
        with self.db() as db:
            row = db.get(LoginSession, who.session_id)
            return row is not None and row.revoked_at is None and row.expires_at >= self.clock() * 1000

    def open_locally(self, client_host: str | None) -> bool:
        """No password set anywhere: both apps are open, but only on this computer."""
        return not self.on_render and not self.password_required and (client_host or "") in LOCAL_HOSTS

    def local_identity(self, role: str) -> Identity:
        with self.db() as db:
            return Identity(role, self._user(db, role).id)

    # ---- password check with lockout ----------------------------------------------------
    def _role_for(self, password: str) -> str | None:
        """Checks every password each time, so the time taken doesn't tell which one is set or right."""
        office = hmac.compare_digest(password.encode(), self.pin.encode()) if self.pin else False
        matched = {role: password_matches(password, stored) for role, stored in self.hashes.items()}
        office = office or matched.get("office", False)
        if office and matched.get("chat"):
            log.error("The office and chat passwords are the same: the chat can't open until one is changed")
        return "office" if office else "chat" if matched.get("chat") else None

    def check_password(self, password: str, ip: str) -> tuple[str | None, str]:
        """(role, "") when the password is right, otherwise (None, message)."""
        now = self.clock()
        with self._lock:  # one check at a time: guesses can't run side by side past the limit
            for key in list(self._fails):
                self._fails[key] = [t for t in self._fails[key] if now - t < WINDOW]
                if not self._fails[key]:
                    del self._fails[key]
            mine = self._fails.get(ip, [])
            total = sum(len(v) for v in self._fails.values())
            if len(mine) >= MAX_FAILS_PER_IP or total >= MAX_FAILS_TOTAL:
                return None, "Too many wrong passwords. Please try again in 15 minutes."
            role = self._role_for(password)
            if role:
                self._fails.pop(ip, None)
                return role, ""
            self._fails.setdefault(ip, []).append(now)
            left = MAX_FAILS_PER_IP - len(self._fails[ip])
            return None, f"Wrong password. {left} {'try' if left == 1 else 'tries'} left."
