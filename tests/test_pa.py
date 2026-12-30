import base64
import json
from datetime import date, datetime
from types import SimpleNamespace as NS

import httpx
import pytest

from pa.brain import PABrain
from pa.market import IST, is_market_open, last_trading_day
from pa.memory import Memory
from pa.scanner import ScannerClient, format_snapshot
from pa.voice import SarvamVoice, split_text



# ---------------------------------------------------------------- market
def test_market_hours_ist():
    assert is_market_open(datetime(2026, 12, 23, 10, 0, tzinfo=IST), set())
    assert not is_market_open(datetime(2026, 12, 23, 16, 0, tzinfo=IST), set())
    assert not is_market_open(datetime(2026, 12, 26, 10, 0, tzinfo=IST), set())  # Saturday
    assert not is_market_open(datetime(2026, 12, 23, 10, 0, tzinfo=IST), {date(2026, 12, 23)})


def test_last_trading_day_skips_weekend():
    assert last_trading_day(date(2026, 12, 27), set()) == date(2026, 12, 25)


# ---------------------------------------------------------------- scanner
def scanner_with(routes: dict, now: datetime) -> ScannerClient:
    def handler(request: httpx.Request) -> httpx.Response:
        for key, value in routes.items():
            if key in str(request.url):
                if isinstance(value, int):
                    return httpx.Response(value)
                return httpx.Response(200, json=value)
        return httpx.Response(404)

    return ScannerClient("https://scanner.test", "https://raw.test/eod/one_red.json",
                         transport=httpx.MockTransport(handler), clock=lambda: now, cache_seconds=0)


HEALTHY = {
    "/api/health": {"status": "ok"},
    "/api/live/status": {"connection_state": "CONNECTED", "market_state": "open",
                         "last_tick_at": "2026-12-23T10:59:30+05:30", "subscribed_symbols": ["A", "B"]},
    "/api/memory": {"memory_mb": 300, "running_scans": 0},
    "/api/scan/jobs": [],
    "one_red.json": {"data_as_of": "2026-12-22", "stocks": [1, 2, 3]},
}


def test_snapshot_ok_during_market():
    s = scanner_with(HEALTHY, datetime(2026, 12, 23, 11, 0, tzinfo=IST)).snapshot()
    assert s["overall"] == "ok", s
    assert s["market_open"] and s["live"]["last_tick_age_seconds"] == 30
    assert s["eod"] == {"expected": "2026-12-22", "data_as_of": "2026-12-22", "fresh": True}
    assert "stocks" not in json.dumps(s)  # full EOD list is not passed along
    assert "Scanner status" in format_snapshot(s)


def test_snapshot_detects_stale_ticks_and_down_server():
    routes = dict(HEALTHY)
    routes["/api/live/status"] = dict(HEALTHY["/api/live/status"], last_tick_at="2026-12-23T10:40:00+05:30")
    s = scanner_with(routes, datetime(2026, 12, 23, 11, 0, tzinfo=IST)).snapshot()
    assert s["overall"] == "problem"
    assert any("live data has stopped" in p for p in s["problems"])

    down = scanner_with({"/api/health": 503}, datetime(2026, 12, 23, 11, 0, tzinfo=IST)).snapshot()
    assert down["overall"] == "problem" and "not responding" in down["problems"][0]


def test_no_subscriptions_is_not_a_stall():
    routes = dict(HEALTHY)
    routes["/api/live/status"] = dict(HEALTHY["/api/live/status"], last_tick_at=None, subscribed_symbols=[])
    s = scanner_with(routes, datetime(2026, 12, 23, 11, 0, tzinfo=IST)).snapshot()
    assert s["problems"] == []


def test_stale_ticks_ignored_when_market_closed_and_eod_stale_warns():
    routes = dict(HEALTHY, **{"one_red.json": {"data_as_of": "2026-12-21"}})
    routes["/api/live/status"] = dict(HEALTHY["/api/live/status"], last_tick_at="2026-12-23T15:30:00+05:30")
    s = scanner_with(routes, datetime(2026, 12, 23, 22, 0, tzinfo=IST)).snapshot()
    assert s["problems"] == []
    assert s["eod"]["expected"] == "2026-12-23" and s["eod"]["fresh"] is False
    assert s["overall"] == "warning"


# ---------------------------------------------------------------- brain
class FakeClaude:
    """Mimics client.beta.messages.create with a scripted list of responses."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        self.beta = NS(messages=NS(create=self._create))

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        return self.responses.pop(0)


def text_resp(text, stop="end_turn"):
    return NS(stop_reason=stop, content=[NS(type="text", text=text)])


def tool_resp(name, tool_id="t1"):
    return NS(stop_reason="tool_use", content=[NS(type="tool_use", name=name, id=tool_id, input={})])


def make_brain(responses, scanner=None):
    scanner = scanner or NS(snapshot=lambda: {"overall": "ok"})
    fake = FakeClaude(responses)
    return PABrain(scanner, Memory(":memory:"), model="claude-opus-5-5", client=fake), fake


def test_brain_runs_tool_then_answers():
    brain, fake = make_brain([tool_resp("get_scanner_status"), text_resp("The scanner is running fine.")])
    history = []
    assert brain.reply(history, "status batao") == "The scanner is running fine."
    tool_result = fake.calls[1]["messages"][2]["content"][0]
    assert tool_result["type"] == "tool_result" and json.loads(tool_result["content"]) == {"overall": "ok"}
    call = fake.calls[0]
    assert call["fallbacks"] == "default" and call["betas"] == ["server-side-fallback-2026-07-01"]
    assert call["output_config"]["effort"] == "low"
    assert len(history) == 4  # user, assistant(tool_use), user(tool_result), assistant(text)


def test_brain_tool_error_is_reported_not_raised():
    def boom():
        raise RuntimeError("x")
    brain, fake = make_brain([tool_resp("get_scanner_status"), text_resp("I couldn't get that information.")], NS(snapshot=boom))
    assert brain.reply([], "status") == "I couldn't get that information."
    assert fake.calls[1]["messages"][2]["content"][0]["is_error"] is True


def test_brain_refusal_keeps_history_valid():
    brain, _ = make_brain([text_resp("", stop="refusal")])
    history = []
    assert "Sorry" in brain.reply(history, "kuch")
    assert history == []


def test_voice_marker_added():
    brain, fake = make_brain([text_resp("ok")])
    brain.reply([], "hello", voice=True)
    assert fake.calls[0]["messages"][0]["content"] == "[voice] hello"


# ---------------------------------------------------------------- voice
def test_sarvam_requests():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.setdefault("keys", []).append(request.headers.get("api-subscription-key"))
        if request.url.path == "/speech-to-text":
            body = request.content.decode("latin-1")
            assert 'name="mode"' in body and "translit" in body and "saaras:v4" in body
            return httpx.Response(200, json={"transcript": "namaste", "language_code": "hi-IN"})
        payload = json.loads(request.content)
        assert payload["output_audio_codec"] == "mp3" and payload["language_code"] == "en-IN"
        return httpx.Response(200, json={"audios": [base64.b64encode(b"ID3").decode()]})

    v = SarvamVoice("k", transport=httpx.MockTransport(handler))
    assert v.transcribe(b"OGG") == "namaste"
    assert v.speak("Yes, of course.") == b"ID3"
    assert seen["keys"] == ["k", "k"]


def test_split_text_respects_limit():
    chunks = split_text("Ek. " * 1000, 2500)
    assert all(len(c) <= 2500 for c in chunks) and len(chunks) >= 2
