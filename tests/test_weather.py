"""Real weather for the office scenery: parsing, caching and failing quietly."""
import httpx

from pa.weather import Weather, kind_of

SAMPLE = {
    "current": {"temperature_2m": 23.9, "weather_code": 61, "is_day": 1, "cloud_cover": 80,
                "precipitation": 1.2, "wind_speed_10m": 9.4},
    "daily": {"sunrise": ["2026-12-30T07:06"], "sunset": ["2026-12-30T17:51"]},
}


def test_codes_map_to_looks():
    assert [kind_of(c) for c in (0, 2, 3, 45, 53, 63, 81, 73, 95)] == [
        "clear", "partly", "cloudy", "fog", "drizzle", "rain", "rain", "snow", "storm"]


def test_refresh_parses_and_sends_only_coordinates():
    seen = []

    def handler(request):
        seen.append(request.url)
        return httpx.Response(200, json=SAMPLE)

    w = Weather(httpx.Client(transport=httpx.MockTransport(handler)))
    data = w.refresh()
    assert data["city"] == "Indore" and data["temp"] == 24 and data["kind"] == "rain"
    assert data["label"] == "Rain" and data["sunset"] - data["sunrise"] == (10 * 60 + 45) * 60
    q = dict(seen[0].params)
    assert q["latitude"] == "22.72" and q["longitude"] == "75.86" and q["timezone"] == "Asia/Kolkata"
    assert not w.due()


def test_failure_keeps_office_working():
    w = Weather(httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500))))
    assert w.refresh() is None and w.latest is None
