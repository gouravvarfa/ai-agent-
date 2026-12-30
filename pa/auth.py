"""PIN login for the office app: signed session cookie + lockout after wrong PINs.

Without APP_PIN the app answers only this computer (localhost), and on Render
it refuses to work at all, so the office is never open to the internet.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
import time

COOKIE = "office_session"
SESSION_SECONDS = 7 * 24 * 3600
WINDOW = 15 * 60
MAX_FAILS_PER_IP = 5
MAX_FAILS_TOTAL = 20
LOCAL_HOSTS = {"127.0.0.1", "::1", "localhost", "testclient"}


class Auth:
    def __init__(self, pin: str, secret: str = "", on_render: bool = False, clock=time.time):
        self.pin = pin
        self.on_render = on_render
        self.clock = clock
        # without SESSION_SECRET a random one is made: sessions then end when the app restarts
        self.secret = (secret or secrets.token_hex(32)).encode()
        self._fails: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    @property
    def pin_required(self) -> bool:
        return bool(self.pin)

    @property
    def misconfigured(self) -> bool:
        """On the internet (Render) a PIN is mandatory."""
        return self.on_render and not self.pin

    # ---- tokens ---------------------------------------------------------------
    def _sign(self, issued: str) -> str:
        pin_tag = hashlib.sha256(self.pin.encode()).hexdigest()[:16]  # changing the PIN ends old sessions
        return hmac.new(self.secret, f"v1:{issued}:{pin_tag}".encode(), hashlib.sha256).hexdigest()

    def make_token(self) -> str:
        issued = str(int(self.clock()))
        return f"{issued}.{self._sign(issued)}"

    def token_valid(self, token: str | None) -> bool:
        if not token or "." not in token:
            return False
        issued, sig = token.split(".", 1)
        if not issued.isdigit() or not hmac.compare_digest(sig, self._sign(issued)):
            return False
        return 0 <= self.clock() - int(issued) <= SESSION_SECONDS

    # ---- who may use the app --------------------------------------------------------
    def allowed(self, token: str | None, client_host: str | None) -> bool:
        if self.misconfigured:
            return False
        if not self.pin:
            return (client_host or "") in LOCAL_HOSTS
        return self.token_valid(token)

    # ---- PIN check with lockout ------------------------------------------------------
    def check_pin(self, pin: str, ip: str) -> tuple[bool, str]:
        now = self.clock()
        with self._lock:
            for key in list(self._fails):
                self._fails[key] = [t for t in self._fails[key] if now - t < WINDOW]
            mine = self._fails.get(ip, [])
            total = sum(len(v) for v in self._fails.values())
            if len(mine) >= MAX_FAILS_PER_IP or total >= MAX_FAILS_TOTAL:
                return False, "Too many wrong PINs. Please try again in 15 minutes."
            if self.pin and hmac.compare_digest(pin.encode(), self.pin.encode()):
                self._fails.pop(ip, None)
                return True, ""
            self._fails.setdefault(ip, []).append(now)
            left = MAX_FAILS_PER_IP - len(self._fails[ip])
            return False, f"Wrong PIN. {left} {'try' if left == 1 else 'tries'} left."
