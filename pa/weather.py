"""Today's real weather and sun times for the office city (Indore by default).

Uses Open-Meteo (free, no key). Only the city's coordinates are sent, nothing
personal. The result is kept for 15 minutes; on any failure the office just
falls back to the clock (weather is decoration, never a reason to break).
"""
from __future__ import annotations

import logging
import time
from datetime import datetime
from typing import Any

import httpx

from .market import IST

log = logging.getLogger(__name__)

URL = "https://api.open-meteo.com/v1/forecast"
REFRESH_SECONDS = 15 * 60
RETRY_SECONDS = 5 * 60


def kind_of(code: int) -> str:
    """WMO weather code -> one of the looks the office can draw."""
    if code in (0, 1):
        return "clear"
    if code == 2:
        return "partly"
    if code == 3:
        return "cloudy"
    if code in (45, 48):
        return "fog"
    if 51 <= code <= 57:
        return "drizzle"
    if 61 <= code <= 67 or 80 <= code <= 82:
        return "rain"
    if 71 <= code <= 77 or code in (85, 86):
        return "snow"
    if 95 <= code <= 99:
        return "storm"
    return "cloudy"


LABELS = {"clear": "Clear", "partly": "Partly cloudy", "cloudy": "Cloudy", "fog": "Fog",
          "drizzle": "Drizzle", "rain": "Rain", "snow": "Snow", "storm": "Thunderstorm"}


def _epoch(local_iso: str) -> float:
    """'2026-12-30T07:06' in IST -> epoch seconds."""
    return datetime.fromisoformat(local_iso).replace(tzinfo=IST).timestamp()


def parse(data: dict, city: str) -> dict:
    cur, daily = data["current"], data["daily"]
    code = int(cur["weather_code"])
    kind = kind_of(code)
    return {
        "city": city,
        "temp": round(float(cur["temperature_2m"])),
        "code": code,
        "kind": kind,
        "label": LABELS[kind],
        "is_day": bool(cur.get("is_day", 1)),
        "cloud": int(cur.get("cloud_cover") or 0),
        "rain_mm": float(cur.get("precipitation") or 0),
        "wind": round(float(cur.get("wind_speed_10m") or 0)),
        "sunrise": _epoch(daily["sunrise"][0]),
        "sunset": _epoch(daily["sunset"][0]),
        "fetched_at": time.time(),
    }


class Weather:
    def __init__(self, http: httpx.Client, city: str = "Indore", lat: float = 22.72, lon: float = 75.86):
        self.http, self.city, self.lat, self.lon = http, city, lat, lon
        self.latest: dict | None = None
        self._next = 0.0

    def due(self) -> bool:
        return time.time() >= self._next

    def refresh(self) -> dict | None:
        params = {
            "latitude": self.lat, "longitude": self.lon,
            "current": "temperature_2m,weather_code,is_day,cloud_cover,precipitation,wind_speed_10m",
            "daily": "sunrise,sunset", "timezone": "Asia/Kolkata", "forecast_days": 1,
        }
        try:
            r = self.http.get(URL, params=params, timeout=10)
            r.raise_for_status()
            self.latest = parse(r.json(), self.city)
            self._next = time.time() + REFRESH_SECONDS
        except Exception as exc:  # network, bad JSON, missing keys
            log.warning("Weather update failed: %s", type(exc).__name__)
            self._next = time.time() + RETRY_SECONDS
            # Old weather older than 3 hours is no longer "today's": drop it.
            if self.latest and time.time() - self.latest["fetched_at"] > 3 * 3600:
                self.latest = None
        return self.latest
