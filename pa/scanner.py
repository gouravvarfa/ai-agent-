"""Read-only client for the stock scanner's status endpoints.

Nothing here changes the scanner: no restart, no deploy, no scan start.
"""
from __future__ import annotations

import time as _time
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any, Callable

import httpx

from .market import IST, is_market_open, last_trading_day, now_ist

EOD_READY_AT = time(21, 45)  # both GitHub Actions EOD runs (19:15, 21:15 IST) should be done by now
TICK_STALE_SECONDS = 120
MEMORY_WARN_MB = 450


@dataclass
class CallResult:
    ok: bool
    data: Any = None
    error: str | None = None
    seconds: float | None = None

    def as_dict(self) -> dict:
        out = {"ok": self.ok}
        if self.data is not None:
            out["data"] = self.data
        if self.error:
            out["error"] = self.error
        if self.seconds is not None:
            out["response_seconds"] = round(self.seconds, 2)
        return out


class ScannerClient:
    def __init__(
        self,
        base_url: str,
        eod_json_url: str = "",
        holidays: set[date] | None = None,
        timeout: float = 15.0,
        cache_seconds: int = 30,
        transport: httpx.BaseTransport | None = None,
        clock: Callable[[], datetime] = now_ist,
    ):
        self.base_url = base_url.rstrip("/")
        self.eod_json_url = eod_json_url
        self.holidays = holidays or set()
        self.cache_seconds = cache_seconds
        self.clock = clock
        self._http = httpx.Client(timeout=timeout, transport=transport, follow_redirects=True)
        self._cache: dict[str, tuple[float, CallResult]] = {}

    # ---- raw calls -------------------------------------------------------
    def _get(self, url: str) -> CallResult:
        cached = self._cache.get(url)
        if cached and _time.monotonic() - cached[0] < self.cache_seconds:
            return cached[1]
        started = _time.monotonic()
        try:
            resp = self._http.get(url)
            elapsed = _time.monotonic() - started
            if resp.status_code != 200:
                result = CallResult(False, error=f"HTTP {resp.status_code}", seconds=elapsed)
            else:
                result = CallResult(True, data=resp.json(), seconds=elapsed)
        except httpx.TimeoutException:
            result = CallResult(False, error="timeout (jawab nahi aaya)", seconds=_time.monotonic() - started)
        except (httpx.HTTPError, ValueError) as exc:
            result = CallResult(False, error=type(exc).__name__, seconds=_time.monotonic() - started)
        self._cache[url] = (_time.monotonic(), result)
        return result

    def health(self) -> CallResult:
        return self._get(f"{self.base_url}/api/health")

    def live_status(self) -> CallResult:
        return self._get(f"{self.base_url}/api/live/status")

    def memory(self) -> CallResult:
        return self._get(f"{self.base_url}/api/memory")

    def scan_jobs(self) -> CallResult:
        return self._get(f"{self.base_url}/api/scan/jobs")

    def eod(self) -> CallResult:
        if not self.eod_json_url:
            return CallResult(False, error="EOD_JSON_URL set nahi hai")
        res = self._get(self.eod_json_url)
        if res.ok and isinstance(res.data, dict):
            # keep only the freshness fields, not the whole stock list
            res = CallResult(True, data={"data_as_of": res.data.get("data_as_of")}, seconds=res.seconds)
        return res

    # ---- interpretation ----------------------------------------------------
    def expected_eod_date(self) -> date:
        now = self.clock().astimezone(IST)
        if now.time() >= EOD_READY_AT:
            return last_trading_day(now.date(), self.holidays)
        return last_trading_day(now.date() - timedelta(days=1), self.holidays)

    def snapshot(self) -> dict:
        """One combined, interpreted picture of the scanner, for the PA and /status."""
        now = self.clock().astimezone(IST)
        market_open = is_market_open(now, self.holidays)
        problems: list[str] = []
        warnings: list[str] = []

        health = self.health()
        if not health.ok or (isinstance(health.data, dict) and health.data.get("status") != "ok"):
            problems.append(f"Scanner server jawab nahi de raha ({health.error or health.data})")
        elif health.seconds and health.seconds > 3:
            warnings.append(f"Server slow hai: {health.seconds:.1f}s mein jawab")

        live = self.live_status()
        live_info: dict[str, Any] = {}
        if live.ok and isinstance(live.data, dict):
            d = live.data
            live_info = {
                "connection_state": d.get("connection_state"),
                "market_state": d.get("market_state"),
                "last_tick_at": d.get("last_tick_at"),
                "subscribed_symbols": len(d.get("subscribed_symbols") or []),
            }
            age = _seconds_since(d.get("last_tick_at"), now)
            live_info["last_tick_age_seconds"] = age
            if market_open:
                # no subscribed symbols means no ticks are expected, so silence is not a stall
                if live_info["subscribed_symbols"] and (age is None or age > TICK_STALE_SECONDS):
                    problems.append("Market khula hai par live data ruka hua hai (aakhri tick purana)")
                if d.get("connection_state") != "CONNECTED":  # CONNECTED / RECONNECTING / DISCONNECTED / STOPPED
                    problems.append(f"Angel One live connection: {d.get('connection_state')}")
        elif health.ok:
            warnings.append(f"Live status nahi mila ({live.error})")

        mem = self.memory()
        mem_info: dict[str, Any] = {}
        if mem.ok and isinstance(mem.data, dict):
            mem_info = {"memory_mb": mem.data.get("memory_mb"), "running_scans": mem.data.get("running_scans")}
            mb = mem.data.get("memory_mb")
            if isinstance(mb, (int, float)) and mb > MEMORY_WARN_MB:
                warnings.append(f"Memory zyada hai: {mb:.0f} MB (limit 512 MB)")

        jobs = self.scan_jobs()
        jobs_count = len(jobs.data) if jobs.ok and isinstance(jobs.data, list) else None

        eod = self.eod()
        eod_info: dict[str, Any] = {"expected": self.expected_eod_date().isoformat()}
        if eod.ok:
            as_of = str(eod.data.get("data_as_of") or "")[:10]
            eod_info["data_as_of"] = as_of or None
            eod_info["fresh"] = bool(as_of) and as_of >= eod_info["expected"]
            if not eod_info["fresh"]:
                warnings.append(f"EOD data purana hai: {as_of or 'pata nahi'} (chahiye {eod_info['expected']})")
        else:
            eod_info["error"] = eod.error

        return {
            "checked_at_ist": now.strftime("%Y-%m-%d %H:%M"),
            "market_open": market_open,
            "overall": "problem" if problems else ("warning" if warnings else "ok"),
            "problems": problems,
            "warnings": warnings,
            "server": health.as_dict(),
            "live": live_info or live.as_dict(),
            "memory": mem_info or mem.as_dict(),
            "running_scan_jobs": jobs_count,
            "eod": eod_info,
        }


def _seconds_since(iso: str | None, now: datetime) -> int | None:
    if not iso:
        return None
    try:
        moment = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=IST)
    return int((now - moment).total_seconds())


def format_snapshot(s: dict) -> str:
    """Plain Hinglish text for /status, no AI needed."""
    icon = {"ok": "✅", "warning": "⚠️", "problem": "🔴"}[s["overall"]]
    lines = [f"{icon} Scanner status ({s['checked_at_ist']} IST)"]
    lines.append("Market: " + ("khula" if s["market_open"] else "band"))
    srv = s["server"]
    lines.append("Server: " + (f"chal raha hai ({srv.get('response_seconds')}s)" if srv.get("ok") else f"BAND ({srv.get('error')})"))
    live = s["live"]
    if "connection_state" in live:
        age = live.get("last_tick_age_seconds")
        age_txt = f"{age // 60} min pehle" if isinstance(age, int) and age >= 60 else (f"{age}s pehle" if age is not None else "kabhi nahi")
        lines.append(f"Live data: {live['connection_state']}, aakhri tick {age_txt}, {live['subscribed_symbols']} symbols")
    mem = s["memory"]
    if "memory_mb" in mem:
        lines.append(f"Memory: {mem['memory_mb']} MB / 512 MB")
    if s["running_scan_jobs"] is not None:
        lines.append(f"Chal rahe scans: {s['running_scan_jobs']}")
    eod = s["eod"]
    if "data_as_of" in eod:
        lines.append(f"EOD data: {eod['data_as_of']} " + ("(taaza)" if eod.get("fresh") else f"(purana, chahiye {eod['expected']})"))
    for p in s["problems"]:
        lines.append(f"🔴 {p}")
    for w in s["warnings"]:
        lines.append(f"⚠️ {w}")
    return "\n".join(lines)
